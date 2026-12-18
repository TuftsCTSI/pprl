"""Test whole projects, from start to finish, by participant.

Each participant works in their own workspace, and does each step of the
project's protocol as its turn comes (see ``project_flow.walk``). An output
or a way of combining roles is one more set of settings in PROJECTS. Between
the steps, the test checks that every file moved is where pprl wrote it,
and that no workspace ever holds anything that its participant's roles must
not have.
"""

import json
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING
from unittest import mock

import pandas as pd
import pytest

from pprl_kit import _facts, _locking, _pprl_file, _report, _system, _wording
from pprl_kit import _messages as msg
from pprl_kit._commands import COMMANDS as ROLE_COMMANDS
from pprl_kit._config import read_config
from pprl_kit._destroy import REPORT
from pprl_kit._io import read_csv_frame, read_text, write_text
from pprl_kit._merge_rules import column_rules, merged_columns
from pprl_kit._pprl_file import PprlFileError
from pprl_kit._shared import (
    OUTBOX,
    PERSON_KEY,
    PROJECT_FILE,
    RELEASE,
    Member,
    Role,
)
from pprl_kit._ui import logged_runs
from pprl_kit._workspace import MARKER_NAME
from pprl_kit._workspace import read as read_workspace
from tests import project_flow as steps
from tests.helpers import (
    MERGE_TABLES,
    PROJECT_SETTINGS,
    RECEIPT_GLOB,
    SYNTH_ID,
    as_linkage_report,
    files_in,
    linkage_rows,
    linked_records,
    log_facts,
    log_of,
    open_to_others,
    run_in,
    shows,
    with_sites,
)
from tests.project_flow import SITE_ID, STORAGE, Flow
from tests.test_guides import combined

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from pprl_kit._process import Protocol, Step

pytestmark = pytest.mark.security

SITES = ["site_a", "site_b", "site_c"]
_SEPARATE = PROJECT_SETTINGS | with_sites(SITES)
_REPORT = as_linkage_report(_SEPARATE)
# Each project to run, by name: its project.yml.
PROJECTS = {"separate roles": _SEPARATE, "linkage report": _REPORT} | {
    name: combined(project, combination) | {"waive_role_separation": True}
    for name, project, combination in (
        ("merge agent and recipient", _SEPARATE, "merge and recipient"),
        ("coordinator and site", _SEPARATE, "coordinator and site"),
        (
            "coordinator and site, merge agent and recipient",
            _SEPARATE,
            "coordinator and site, merge and recipient",
        ),
        ("link and merge agent", _SEPARATE, "link and merge"),
        (
            "coordinator and site, link and merge agent",
            _SEPARATE,
            "coordinator and site, link and merge",
        ),
        ("linkage report, coordinator and site", _REPORT, "coordinator and site"),
    )
}

# The test data: people at every site, and more at each site alone.
AT_EVERY_SITE = 12
AT_ONE_SITE = 4
# Each site also has patients in its tables who can't be hashed, by the site's
# own id: one with no identifying value, and one with no row in the patient
# file. The ids are the same at every site, which must not link anyone.
NO_IDENTIFIERS = f"{SITE_ID}unnamed"
NO_ROW = f"{SITE_ID}unlisted"
NOT_HASHED = {NO_IDENTIFIERS, NO_ROW}
SCENARIO = {
    "seed": "project",
    "sites": SITES,
    "outputs": ["patients"],
    "generated_individuals": [
        {"sites": SITES, "count": AT_EVERY_SITE},
        *({"sites": [site], "count": AT_ONE_SITE} for site in SITES),
    ],
}

# A receipt must be small enough to email, even with the log of many runs.
RECEIPT_AT_MOST = 100 * 1024


class Project:
    """A project in progress: its folder, and every transfer so far."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.sent = folder / "sent"
        self.transfers = set()  # (file, from, to)

    def run(self, where: Path, argv: list[str], answers: str = "") -> str:
        """Run pprl in ``where`` and return its output.

        Check that other users have no access to anything it made.
        """
        before = files_in(where)
        rc, output = run_in(where, argv, answers)
        assert rc == 0, f"{argv} in {where.name}:\n{output}"
        made = set(files_in(where)) - set(before)
        assert not open_to_others(where, sorted(made)), f"{argv} in {where.name}"
        return output

    def upload(self, sender: str, path: Path, receiver: str) -> None:
        """Upload the file at ``path``, from ``sender`` to ``receiver``.

        Every file is sent from the sender's outbox. No log is ever sent.
        """
        assert path.parent.parent.name == OUTBOX, f"{path} is not in an outbox"
        box = self.sent / receiver
        box.mkdir(parents=True, exist_ok=True)
        shutil.copy(path, box / path.name)
        self.transfers.add((path.name, sender, receiver))

    def transfer(self, sender: str, path: Path, receiver: str, save: bool) -> None:  # noqa: FBT001 (as Flow calls it)
        """Send the file at ``path`` from ``sender`` to ``receiver``.

        The sender uploads the file. With ``save``, the receiver downloads it
        into their workspace themselves.
        """
        self.upload(sender, path, receiver)
        if save:
            shutil.copy(self.sent / receiver / path.name, self.folder / receiver)


# ---------------------------------------------------------------------------
# What each workspace holds
# ---------------------------------------------------------------------------


@dataclass
class Opened:
    """A file in a workspace, as far as some private keys can read it.

    ``members`` holds what can be read: every member of a file that is not
    locked, and the opened members of a bundle or a locked file that one of
    the keys opens. A bundle's are those of each part that a key opens.
    ``text`` is the header and those members, as text.
    """

    name: str
    kind: str | None
    site: str | None
    members: dict
    text: str


def _member_text(member: object) -> str:
    """Return a member of a pprl file as text."""
    if isinstance(member, pd.DataFrame):
        return member.to_csv()
    return json.dumps(member)


def _open(path: Path, name: str, keys: Iterable[_pprl_file.PprlFile]) -> Opened:
    """Read the file at ``path``, called ``name``, opened with ``keys`` if any can."""
    if path.suffix != ".pprl":
        text = path.read_bytes().decode("utf-8", errors="replace")
        return Opened(name, None, None, {}, text)
    pprl_file = _pprl_file.read(path)
    header = pprl_file.header
    members: dict = {}
    if header["kind"] == "bundle":
        # Each part that a key opens. Their members are joined, a member of
        # each name holding what every part's does.
        for role in _locking.bundle_roles(pprl_file):
            for key in keys:
                try:
                    part = _locking.open_bundle(pprl_file, key, role).members
                except PprlFileError:
                    continue
                for member, value in part.items():
                    members[member] = members.get(member, {}) | value
                break
    elif pprl_file.locked:
        for key in keys:
            try:
                unlocked = _locking._unlocked(pprl_file, key, "")
            except PprlFileError:
                continue
            members = {table: unlocked.frame(table) for table in unlocked.tables}
            break
    else:
        members = dict(pprl_file.members)
    text = "\n".join([json.dumps(header), *map(_member_text, members.values())])
    return Opened(name, header["kind"], header.get("site"), members, text)


def _private_keys(workspace: Path) -> list[_pprl_file.PprlFile]:
    """Read every private key file in ``workspace``."""
    return [_pprl_file.read(p) for p in sorted(workspace.glob("*.private_key.pprl"))]


def _opened(workspace: Path, keys: Iterable[_pprl_file.PprlFile]) -> list[Opened]:
    """Read every file in ``workspace``, opening each that ``keys`` can open."""
    keys = list(keys)
    return [
        _open(p, p.relative_to(workspace).as_posix(), keys)
        for p in sorted(workspace.rglob("*"))
        if p.is_file()
    ]


# Words in a file's text that may be values, such as hashes, ids and keys.
_WORD = re.compile(r"[A-Za-z0-9+/=_-]+")
# The sensitive items that the test recognizes by the kind of file that holds them.
_KIND_ITEMS = {
    "prepared": "clinical rows",
    "tables": "clinical rows",
    "merged": "merged tables",
}
# Likewise, by the folder of a file that is not a pprl file.
_FOLDER_ITEMS = {"tables": "clinical rows", "merged": "merged tables"}


# The item whose values each kind of file holds, and how to find them there.
_VALUES = {
    "bundle": ("secret", lambda m: [m.get(Member.KEY, {}).get("secret")]),
    "hashes": ("hashes", lambda m: m[Member.HASHES]["hash"]),
    "linkage": ("group ids", lambda m: m[Member.LINKAGE]["group_id"]),
    "prepared": ("group ids", lambda m: m[Member.NOT_HASHED]["group_id"]),
    "tables": ("person keys", lambda m: [k for t in m.values() for k in t[PERSON_KEY]]),
}


@dataclass
class Reading:
    """A participant's reading of an item, as the protocol allows it.

    ``until`` is the number of the last step after which they can still
    read it, and ``roles`` are the roles they read it in.
    """

    until: int
    roles: set[Role]


def _carry(
    step: Step, readers: dict[str, dict[str, set[Role]]], project: Protocol
) -> None:
    """Update who reads each item, by role, for what ``step`` carries.

    A sender who also holds the role that an item is sent to keeps it, in
    that role.
    """
    receivers = {to for _, to in step.sends}
    senders = {sender for sender, _ in step.sends}
    for role, items in step.carries.items():
        to = {p for p in receivers if role in step.people[p]}
        also = {p for p in senders if role in project.participants[p].roles}
        for item in items:
            held = readers.setdefault(item, {})
            if item not in step.keeps:
                for sender in senders - to - also:
                    held.pop(sender, None)
            for person in to | also:
                held.setdefault(person, set()).add(Role(role))


def _may_read(project: Protocol) -> dict[str, dict[str, Reading]]:
    """Return what each participant may read, and until when, by item.

    A participant reads an item that a step of theirs makes, and one that a
    transfer carries to one of their roles. They stop once a step of theirs
    deletes it, or once they send it on, unless the transfer keeps it for
    them or they also hold the role it is sent to.
    """
    found: dict[str, dict[str, Reading]] = {p: {} for p in project.participants}
    readers: dict[str, dict[str, set[Role]]] = {}
    for step in project.steps:
        for item in step.makes:
            readers[item] = {p: set(roles) for p, roles in step.people.items()}
        _carry(step, readers, project)
        for item in step.deletes:
            for person in step.people:
                readers.get(item, {}).pop(person, None)
        for item, held in readers.items():
            for person, roles in held.items():
                reading = found[person].setdefault(item, Reading(step.number, set()))
                reading.until = step.number
                reading.roles |= roles
    return found


class Holdings:
    """What each workspace can read, checked against what its participant may.

    The test learns each sensitive value as soon as any workspace holds it,
    with the sites whose data it is. It opens every file with every key in
    the project to do so, which no participant can.
    """

    def __init__(self, flow: Flow) -> None:
        self.flow = flow
        self.may = _may_read(flow.protocol)
        self.everyone = frozenset(flow.sites)
        # Each value, with its item and the sites whose data it is
        self.words: dict[str, tuple[str, frozenset[str]]] = {}
        self.phrases: dict[str, tuple[str, frozenset[str]]] = {
            SITE_ID: ("identifiers", self.everyone)
        }
        self.keys: dict[str, _pprl_file.PprlFile] = {}

    @property
    def secret(self) -> str:
        """Return the secret that the sites share."""
        [found] = [w for w, (item, _) in self.words.items() if item == "secret"]
        return found

    def _learn(self, values: Iterable[str], item: str, sites: Iterable) -> None:
        """Record each of ``values`` as part of ``item``, for ``sites``."""
        known = self.phrases if item == "identifiers" else self.words
        for value in values:
            if value:
                held, before = known.get(value, (item, frozenset()))
                assert held == item, f"{value} is both {held} and {item}"
                known[value] = (item, before | frozenset(sites))

    def learn(self) -> None:
        """Record every sensitive value in the project's workspaces so far."""
        workspaces = [
            (person, self.flow.workspace(person))
            for person in self.flow.protocol.participants
        ]
        for person, workspace in workspaces:
            for path in workspace.glob("*.private_key.pprl"):
                self.keys.setdefault(f"{person}/{path.name}", _pprl_file.read(path))
        for person, workspace in workspaces:
            site = self.flow.protocol.participants[person].site
            for opened in _opened(workspace, self.keys.values()):
                if opened.kind in _VALUES and opened.members:
                    item, values = _VALUES[opened.kind]
                    shared = item == "secret" or not opened.site
                    sites = self.everyone if shared else [opened.site]
                    self._learn(values(opened.members), item, sites)
                elif opened.name == "patients.csv" and site is not None:
                    names = read_csv_frame(workspace / opened.name)["name"]
                    self._learn(names, "identifiers", [site])

    def held(self, person: str) -> dict[str, dict[str, frozenset[str]]]:
        """Return what ``person``'s workspace lets them read.

        Give each item found, and for each, the files it is in, with the
        sites whose data it is.
        """
        workspace = self.flow.workspace(person)
        site = self.flow.protocol.participants[person].site
        found: dict[str, dict[str, frozenset[str]]] = {}

        def add(item: str, name: str, sites: frozenset[str]) -> None:
            files = found.setdefault(item, {})
            files[name] = files.get(name, frozenset()) | sites

        for opened in _opened(workspace, _private_keys(workspace)):
            item = _KIND_ITEMS.get(opened.kind or "")
            if item and opened.members:
                add(
                    item,
                    opened.name,
                    frozenset([opened.site] if opened.site else self.everyone),
                )
            folder = opened.name.split("/")[0]
            if opened.kind is None and folder in _FOLDER_ITEMS and "/" in opened.name:
                add(
                    _FOLDER_ITEMS[folder],
                    opened.name,
                    frozenset([site] if site else self.everyone),
                )
            for word in set(_WORD.findall(opened.text)) & self.words.keys():
                add(*self.words[word][:1], opened.name, self.words[word][1])
            for phrase, (item, sites) in self.phrases.items():
                if phrase in opened.text:
                    add(item, opened.name, sites)
        return found

    def check(self, step: Step) -> None:
        """Check every workspace once ``step`` is done.

        No participant can read an item after the protocol's last step in
        which they may, nor ever one that none of their roles may read. Nor
        can they read a site's copy of an item that only their site's role
        may read, for another site. They may read an item before the
        protocol gives it to them: a site's tables hold its own patient ids
        before it exports its patient file, for one.
        """
        self.learn()
        for person, who in self.flow.protocol.participants.items():
            if not self.flow.workspace(person).exists():
                continue
            held = self.held(person)
            for item, files in held.items():
                reading = self.may[person].get(item)
                for name, sites in files.items():
                    where = f"After {step.name}, {person} can read {item} in {name}"
                    assert reading is not None, f"{where}, and never may"
                    assert step.number <= reading.until, (
                        f"{where}, and may only until step {reading.until}"
                    )
                    assert any(role != Role.SITE for role in reading.roles) or (
                        who.site in sites
                    ), f"{where}, of {sorted(sites)}"


# ---------------------------------------------------------------------------
# The sites' data
# ---------------------------------------------------------------------------


def _with_unhashed(flow: Flow) -> None:
    """Add the patients who can't be hashed to each site's exports.

    A project with no tables has no patient without a row in the patient
    file.
    """
    for site in flow.sites:
        workspace = flow.workspace(flow.site_participant(site))
        patients = workspace / "patients.csv"
        columns = list(read_csv_frame(patients).columns)
        row = [NO_IDENTIFIERS if c == SYNTH_ID else "" for c in columns]
        write_text(patients, read_text(patients) + ",".join(row) + "\n", replace=True)
        if not flow.merging:
            continue
        scores = workspace / "tables" / "scores.csv"
        rows = "".join(f"{patient},0\n" for patient in sorted(NOT_HASHED))
        write_text(scores, read_text(scores) + rows, replace=True)


def _check_early(flow: Flow) -> None:
    """Have each site check its exports with pprl hash, before its bundle arrives.

    The check writes nothing: no hash file and no prepared file. Then each
    site deletes the exports it checked, to export again in its turn.
    """
    for site in flow.sites:
        if flow.merging:
            steps.export_tables(flow, site)
        steps.export_patients(flow, site)
    _with_unhashed(flow)
    for site in flow.sites:
        person = flow.site_participant(site)
        workspace = flow.workspace(person)
        before = files_in(workspace)
        flow.pprl(person, "hash")
        assert files_in(workspace) == before, "The check writes no file"
        (workspace / "patients.csv").unlink()
        if flow.merging:
            shutil.rmtree(workspace / "tables")


def _prepared_files(flow: Flow) -> dict[str, _pprl_file.PprlFile]:
    """Read each site's prepared file, which pprl pack deletes."""
    return {
        site: _pprl_file.read(
            flow.workspace(flow.site_participant(site)) / f"{site}.prepared.pprl"
        )
        for site in flow.sites
    }


def _hashed(flow: Flow, prepared: dict[str, _pprl_file.PprlFile]) -> None:
    """Check what each site's pprl hash wrote.

    In a merged dataset project, that is the hash file, and the prepared
    file that pprl pack reads, which ``prepared`` records. In a linkage
    report project, it is the hash file alone.
    """
    if flow.merging:
        prepared.update(_prepared_files(flow))
        return
    for site in flow.sites:
        workspace = flow.workspace(flow.site_participant(site))
        assert (workspace / OUTBOX / "link" / f"{site}.hashes.pprl").is_file()
        assert not (workspace / f"{site}.prepared.pprl").exists(), "Nothing kept"


def _spent_deleted(flow: Flow) -> None:
    """Check that each site's pprl pack deleted what no command can need again.

    These are the site's exports, the files pprl hash made from them, and
    the linkage file. What is left is the workspace's own files and the
    tables file to send. The log names what was deleted. A coordinator who
    is the site's participant has their own files besides, and of the site's,
    no invitation, and the public key in the workspace.
    """
    for site in flow.sites:
        person = flow.site_participant(site)
        workspace = flow.workspace(person)
        left = set(files_in(workspace))
        kept = {
            f"{site}.private_key.pprl",
            f"{site}.bundle.pprl",
            f"{site}.log",
            f"outbox/merge/{site}.tables.pprl",
        }
        if person == flow.coordinator:
            kept |= {f"{site}.public_key.pprl", f"{site}.guide.pdf"}
            left = {name for name in left if site in name}
        else:
            kept |= {
                f"{site}.invitation.pprl",
                MARKER_NAME,
                "outbox",
                "outbox/coordinator",
                f"outbox/coordinator/{site}.public_key.pprl",
                "outbox/merge",
            }
        assert left == kept, left
        logged = read_text(workspace / f"{site}.log")
        for name in (
            "patients.csv",
            *(f"tables/{table}.csv" for table in MERGE_TABLES),
            f"{site}.prepared.pprl",
            f"{site}.linkage.pprl",
            f"outbox/link/{site}.hashes.pprl",
        ):
            assert name in logged, name


def _never_joined(
    project: Project,
    flow: Flow,
    holdings: Holdings,
    prepared_files: dict[str, _pprl_file.PprlFile],
) -> None:
    """Check that the link agent's files and the merge agent's share no key.

    No group id or study_id reaches the merge agent, and no person key
    reaches the link agent, for patients who were hashed or not. The merge
    agent can't tell them apart, and the link agent never hears of those who
    were not hashed. Only the sites' secret turns the group ids into the
    person keys. ``prepared_files`` are the sites' prepared files, as pprl
    hash wrote them. The link agent's private key is read as ``holdings``
    first found it, since one link and merge agent no longer has it. That
    agent never holds the hashes and the tables at once, which Holdings
    checks.
    """
    link, merge = (
        flow.workspace(flow.protocol.holder(role)) for role in ("link", "merge")
    )
    link_key = holdings.keys[f"{link.name}/link.private_key.pprl"]
    merge_key = _pprl_file.read(merge / "merge.private_key.pprl")
    for site in flow.sites:
        workspace = flow.workspace(flow.site_participant(site))
        prepared = prepared_files[site]
        not_hashed = prepared.members[Member.NOT_HASHED]
        assert set(not_hashed["person_id"]) == NOT_HASHED, site
        linkage = linkage_rows(
            _pprl_file.read(link / OUTBOX / site / f"{site}.linkage.pprl"),
            _pprl_file.read(workspace / f"{site}.private_key.pprl"),
        )
        hashed = len(prepared.members[Member.STUDY_IDS])
        assert len(linkage) == hashed, "The link agent has the hashed patients alone"
        packed = _locking.unlock_for_agent(
            _pprl_file.read(workspace / OUTBOX / "merge" / f"{site}.tables.pprl"),
            merge_key,
        ).frame("scores")
        assert list(packed.columns) == [PERSON_KEY, "score"], packed.columns
        keys = set(packed[PERSON_KEY])
        assert len(keys) == hashed + len(NOT_HASHED), "Every patient has a key"
        assert all(re.fullmatch("[0-9a-f]{64}", key) for key in keys)
        groups = {*linkage["group_id"], *not_hashed["group_id"]}
        assert not keys & groups, "No group id is a person key"
        rekeying = _locking.rekeying_key(holdings.secret, prepared.header)
        assert keys == {_locking.person_key(rekeying, g) for g in groups}, (
            "The secret turns the group ids into the person keys"
        )
        hashes = _locking.unlock_hashes(
            _pprl_file.read(project.sent / link.name / f"{site}.hashes.pprl"),
            link_key,
        )
        assert set(hashes["study_id"]) == set(linkage["study_id"]), (
            "No patient who was not hashed reaches the link agent"
        )


def _linked_truly(flow: Flow) -> None:
    """Check that link grouped each shared person's records, and nothing else.

    Clean numbers each site's patients 1 to N. Each group holds one record
    from every site, all of one person. Each site's linkage file gives every
    one of its study_ids a group id, and the others' group ids are distinct.
    """
    agent = flow.workspace(flow.protocol.holder("link"))
    files = {
        site: _pprl_file.read(agent / OUTBOX / site / f"{site}.linkage.pprl")
        for site in flow.sites
    }
    person_of = {}
    privates = {}
    for site, prepared in _prepared_files(flow).items():
        workspace = flow.workspace(flow.site_participant(site))
        study_ids = prepared.members[Member.STUDY_IDS]
        assert sorted(study_ids["study_id"], key=int) == [
            str(i) for i in range(1, len(study_ids) + 1)
        ], f"{site}'s study_ids are 1 to N"
        person_of[site] = dict(
            zip(study_ids["study_id"], study_ids["person_id"], strict=True)
        )
        privates[site] = _pprl_file.read(workspace / f"{site}.private_key.pprl")
        rows = linkage_rows(files[site], privates[site])
        assert list(rows["study_id"]) == sorted(person_of[site], key=int), (
            f"{site}'s linkage file gives each study_id once, in order"
        )
        assert rows["group_id"].is_unique, f"{site}'s group ids are distinct"
    groups = [
        [
            person_of[site][study_id]
            for site, study_id in zip(group["site"], group["study_id"], strict=True)
        ]
        for _, group in linked_records(list(files.values()), privates).groupby(
            "group_id"
        )
    ]
    assert len(groups) == AT_EVERY_SITE, "The people at every site, and only they, link"
    assert all(len(group) == len(flow.sites) for group in groups), "One record a site"
    assert all(len(set(group)) == 1 for group in groups), "Each group is one person"


def _linked(flow: Flow) -> None:
    """Check what pprl link leaves, and that it can't run again.

    It deletes the hash files, and for one link and merge agent the link
    agent's private key too, which the log names with its fingerprint. A
    separate link agent keeps theirs. Run again, link stops: one link and
    merge agent is told that the sites can't be linked again.
    """
    holder = flow.protocol.holder("link")
    agent = flow.workspace(holder)
    assert not any(".hashes." in name for name in files_in(agent)), "Deleted"
    key = agent / "link.private_key.pprl"
    if holder == flow.protocol.holder("merge"):
        assert not key.exists(), "One link and merge agent's link key is deleted"
        [facts] = [f for f in log_facts(agent) if f and f["command"] == "link"]
        assert re.fullmatch("[0-9a-f]{64}", facts["key_fingerprints"]["link"])
        assert key.name in read_text(log_of(agent)), "The log names the key"
    else:
        assert key.is_file(), "A separate link agent keeps their key"
    rc, output = run_in(agent, ["link"])
    assert rc == 1, output
    if holder == flow.protocol.holder("merge"):
        assert shows(msg.LINK_KEY_DELETED, output), output
    else:
        assert shows(msg.FILE_NOT_FOUND, output), output
        for site in flow.sites:
            assert f"{site}.hashes.pprl" in output, output
    _linked_truly(flow)
    coordinator = flow.workspace(flow.coordinator)
    rc, output = run_in(coordinator, ["review"])
    assert rc == 1, output
    assert shows(msg.UNKNOWN_COMMAND, output), output


def _linked_for_report(flow: Flow) -> None:
    """Check what pprl link leaves in a linkage report project.

    It writes no linkage file, and deletes the hash files, but the link
    agent keeps their key. Its summary, in the log, finds the people at
    every site, and only they, at every site.
    """
    agent = flow.workspace(flow.protocol.holder("link"))
    assert not any(".hashes." in name for name in files_in(agent)), "Deleted"
    assert not any(".linkage." in name for name in files_in(agent)), "None written"
    assert (agent / "link.private_key.pprl").is_file(), "The link agent keeps the key"
    [facts] = [f for f in log_facts(agent) if f and f["command"] == "link"]
    by_sites = {int(n): c for n, c in facts["linkage"]["groups_by_sites"].items()}
    every = len(flow.sites)
    assert by_sites[every] == AT_EVERY_SITE, by_sites
    linked = {n for n, count in by_sites.items() if count}
    assert linked == {1, every}, "Nobody links at only some of the sites"
    rc, output = run_in(agent, ["link"])
    assert rc == 1, output
    assert shows(msg.FILE_NOT_FOUND, output), output


def _hashes_refused(project: Project, flow: Flow) -> None:
    """Check that one link and merge agent's pprl merge refuses a hash file.

    A copy of a site's hash file is put back in the workspace, once every
    site's tables are in. pprl merge names it and stops, and the copy is
    deleted again. A separate merge agent is not checked.
    """
    holder = flow.protocol.holder("merge")
    if holder != flow.protocol.holder("link"):
        return
    workspace = flow.workspace(holder)
    name = f"{flow.sites[0]}.hashes.pprl"
    shutil.copy(project.sent / holder / name, workspace / name)
    rc, output = run_in(workspace, ["merge"])
    assert rc == 1, output
    assert shows(msg.MERGE_LINK_FILES_LEFT, output), output
    assert name in output, output
    assert not (workspace / OUTBOX / "recipient").exists(), "Nothing is merged"
    (workspace / name).unlink()


def _merged(flow: Flow) -> None:
    """Check that pprl merge writes one merged dataset file, for the recipient alone.

    It is in the outbox, to send to the recipient. A merge agent who is the
    recipient has it in the workspace, where pprl unpack reads it. One link
    and merge agent also keeps the linkage files in the outbox, to send a
    site its file again.
    """
    holder = flow.protocol.holder("merge")
    workspace = flow.workspace(holder)
    outbox = workspace / OUTBOX
    sent = sorted(p.relative_to(outbox).as_posix() for p in outbox.glob("*/*"))
    keys = [f"coordinator/{holder}.public_key.pprl"]
    if holder == flow.protocol.holder("link"):
        keys += [f"{site}/{site}.linkage.pprl" for site in flow.sites]
    if holder == flow.protocol.holder("recipient"):
        assert sent == sorted(keys), "Nothing more to send"
        assert (workspace / "merged.pprl").is_file(), "The merged file is kept"
    else:
        assert sent == sorted([*keys, "recipient/merged.pprl"]), (
            "One merged dataset file, for the recipient alone, and what was there"
        )


def _unpacked(flow: Flow) -> None:
    """Check the dataset that the recipient unpacks: new ids, and no site's details.

    Unpack deletes the merged file, and the sites' tables files if the
    recipient merged them. A separate merge agent keeps theirs.
    """
    workspace = flow.workspace(flow.protocol.holder("recipient"))
    assert not (workspace / "merged.pprl").exists(), "Unpack deletes the merged file"
    merge = flow.workspace(flow.protocol.holder("merge"))
    left = {site for site in flow.sites if (merge / f"{site}.tables.pprl").exists()}
    if merge == workspace:
        assert not left, "Unpack deletes the tables files that were merged"
    else:
        assert left == set(flow.sites), "The merge agent keeps the tables files"
    received = workspace / "merged"
    scores = read_csv_frame(received / "scores.csv")
    assert list(scores.columns) == ["person_id", "score"], "No site's details"
    for table, rules in MERGE_TABLES.items():
        merged = read_csv_frame(received / f"{table}.csv")
        expected = merged_columns(rules["primary_key"], column_rules(rules))
        assert list(merged.columns) == expected, (
            f"The guides name {table}'s columns as merge writes them"
        )
    unlinked = len(flow.sites) * (AT_ONE_SITE + len(NOT_HASHED))
    assert len(scores) == AT_EVERY_SITE + unlinked, "One row per person"
    assert list(scores["score"]).count("0") == len(flow.sites) * len(NOT_HASHED), (
        "Each patient who was not hashed is in the dataset, linked to nobody"
    )
    assert sorted(scores["person_id"], key=int) == [
        str(i) for i in range(1, len(scores) + 1)
    ], "New ids, 1 to M"


# ---------------------------------------------------------------------------
# Receipts and the report
# ---------------------------------------------------------------------------


def _lengthen_logs(flow: Flow) -> None:
    """Run each participant's commands 3 more times, each refused as its outputs exist.

    This makes each log as long as a real project's.
    """
    for person, who in flow.protocol.participants.items():
        for name, command in ROLE_COMMANDS.items():
            if command.role in who.roles:
                for _ in range(3):
                    run_in(flow.workspace(person), [name])


def _check_receipt(flow: Flow, person: str, log: str) -> None:
    """Check the receipt that ``person``'s pprl destroy left.

    It holds the log, ``log`` as it was before, and is small enough to email.
    """
    [receipt] = flow.workspace(person).glob(RECEIPT_GLOB)
    assert receipt.name.startswith(f"{person}.receipt"), receipt.name
    assert read_text(receipt).endswith(log), "The receipt holds the log"
    assert receipt.stat().st_size < RECEIPT_AT_MOST, receipt.stat().st_size


def _receipt_facts(flow: Flow, person: str) -> dict:
    """Read the data lines in ``person``'s receipt, keyed by command.

    The coordinator's workspace is destroyed last, so theirs are read from
    the log, as the report reads them. Each command's is from its last
    successful run. Every run has a data line that says when it started,
    including destroy, whose names the workspace's project, bundle set and
    every role's key. No data line holds text the user supplied or a site's
    id.
    """
    workspace = flow.workspace(person)
    if person == flow.coordinator:
        text = read_text(workspace / f"{person}.log")
    else:
        text = read_text(next(workspace.glob(RECEIPT_GLOB)))
    found = {}
    for run in logged_runs(text):
        facts = _facts.read(run.lines)
        assert facts is not None, run.header
        assert facts["participant"] == person, facts
        assert datetime.fromisoformat(facts["started"]).utcoffset() is not None
        if facts["command"] == "destroy":
            assert all(facts[key] for key in _report._RECORD), facts
        if facts["exit_code"] == 0:
            found[facts["command"]] = facts
    lead = f"{msg.INFO_TAG} {_facts.LEAD}"
    for line in text.splitlines():
        if line.startswith(lead):
            assert _wording.WITHHELD not in line, line
            assert SITE_ID not in line, line
    return found


def _others(flow: Flow) -> list[str]:
    """List every participant but the coordinator."""
    return [p for p in flow.protocol.participants if p != flow.coordinator]


def _counted_in_receipts(flow: Flow) -> None:
    """Check that each command's counts can be read back from the receipts."""
    with_rows, hashed = {}, 0
    for site in flow.sites:
        facts = _receipt_facts(flow, flow.site_participant(site))
        hashing = facts["hash"]
        cohort = hashing["cohort"]
        # Without tables, everyone in the patient file is in the study.
        not_hashed = NOT_HASHED if flow.merging else {NO_IDENTIFIERS}
        assert hashing["not_hashed"] == {
            "no_row": int(NO_ROW in not_hashed),
            "no_identifiers": 1,
            "missing_required": 0,
        }, hashing
        assert hashing["kept"] + len(not_hashed) == cohort, hashing
        assert hashing["records"] == hashing["kept"], "Every kept row is hashed"
        assert facts["hash"]["steps"], "Each step's time"
        hashed += facts["hash"]["records"]
        if not flow.merging:
            assert "select" not in hashing, "Nothing is selected"
            assert "pack" not in facts, "Nothing is packed"
            continue
        assert "pack" in facts, facts
        assert set(hashing["select"]) == set(MERGE_TABLES), hashing
        packed = facts["pack"]["packed"]
        assert set(packed) == set(MERGE_TABLES), packed
        for counts in packed.values():
            assert counts["with_rows"] + counts["without_rows"] == cohort
        with_rows[site] = packed["scores"]["with_rows"]
    sites = len(flow.sites)
    linkage = _receipt_facts(flow, flow.protocol.holder("link"))["link"]["linkage"]
    assert len(linkage["pairs"]) == sites * (sites - 1) // 2, linkage
    assert sum(linkage["best"]) > 0, linkage
    linked = {int(n): count for n, count in linkage["groups_by_sites"].items()}
    assert set(linked) == set(range(1, sites + 1)), linked
    assert sum(n * count for n, count in linked.items()) == hashed, linked
    assert linked[sites] > 0, "People at every site link at every site"
    if flow.merging:
        _merged_in_receipts(flow, with_rows)
    ran = [
        facts
        for person in flow.protocol.participants
        for facts in _receipt_facts(flow, person).values()
    ]
    assert {(f["release"], f["code"]) for f in ran} == {
        (RELEASE, _system.code_fingerprint())
    }, "Every participant ran the same code, which the data line identifies"
    assert all(f["install"] and f["packages"] for f in ran), ran
    _equal_in_receipts(flow)


def _merged_in_receipts(flow: Flow, with_rows: dict[str, int]) -> None:
    """Check the counts of merge and unpack in the receipts.

    ``with_rows`` gives each site's patients with rows in the one table, as
    pack counted them. The merged dataset is in the recipient's storage.
    """
    stored = flow.folder / STORAGE / flow.protocol.holder("recipient") / "merged"
    people = len(read_csv_frame(stored / "scores.csv"))
    merge_facts = _receipt_facts(flow, flow.protocol.holder("merge"))["merge"]
    merged = merge_facts["merge"]
    assert set(merged) == set(MERGE_TABLES), merged
    for parts in merged.values():
        for part in parts:
            assert part["rows_out"] <= part["rows_in"], part
            assert part["rows_in"] == sum(part["rows_by_site"].values()), part
            assert part["several_sites"] <= part["people"], part
            assert part["people"] <= sum(part["people_by_site"].values()), part
    # The project merges one table, so its counts are the merged dataset's.
    [scores] = merged["scores"]
    assert scores["people_by_site"] == with_rows, "Merge has the people pack wrote"
    by_sites = {int(n): count for n, count in merge_facts["people_by_sites"].items()}
    assert sum(by_sites.values()) == scores["people"] == people, by_sites
    assert sum(n * count for n, count in by_sites.items()) == sum(with_rows.values())
    assert sum(by_sites.values()) - by_sites[1] == scores["several_sites"], by_sites
    recipient = _receipt_facts(flow, flow.protocol.holder("recipient"))
    assert recipient["unpack"]["tables"]["scores"] == people, recipient


def _equal_in_receipts(flow: Flow) -> None:
    """Check that the counts that the report takes to be equal are, in the receipts."""
    known = {
        person: {
            key: value
            for facts in _receipt_facts(flow, person).values()
            for key, value in facts.items()
        }
        for person in flow.protocol.participants
    }
    counted = _facts.counts(known)
    pairs = _facts.equal_counts(known)
    equal = {"records", "packed"} if flow.merging else {"records"}
    assert {name[1] for name, _ in pairs} == equal, pairs
    for name, other in pairs:
        assert counted[name] == counted[other], (name, other)


def _report_source(coordinator: Path) -> str:
    """Return the report that the receipts saved in ``coordinator`` make, as Typst."""
    return _report.build(
        coordinator,
        read_workspace(coordinator),
        read_config(coordinator / PROJECT_FILE),
        generated=datetime.now().astimezone(),
    )


def _written_report(project: Project, coordinator: Path) -> str:
    """Run pprl report in ``coordinator``, and return the Typst of the PDF it writes."""
    with mock.patch.object(_report, "pdf", wraps=_report.pdf) as compiled:
        project.run(coordinator, ["report"])
    assert (coordinator / REPORT).read_bytes().startswith(b"%PDF-"), "A PDF"
    return compiled.call_args.args[0]


# When a run started, at the start of its header in a log or receipt
_RUN_STARTED = re.compile(
    r"^(===== )\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} [+-]\d{4}", re.MULTILINE
)
# How a run ended, in its footer
_RUN_ENDED = re.compile(r"^(----- exit code )-?\d+", re.MULTILINE)
# When a run started, in its data line
_STARTED = re.compile(r'("started": ")([^"]+)(")')


def _timeline(source: str) -> str:
    """Return the report's timeline, with its footnote."""
    return source.split("\n== Timeline\n", 1)[1].split("\n== ", 1)[0]


def _in_other_zones(flow: Flow, coordinator: Path, source: str) -> None:
    """Check that the report reads times from the data lines, in any zone.

    ``source`` is the report that the receipts make as they were received.
    Two receipts, the last site's and the link agent's, are rewritten as if
    logged in zones far apart, at the same moments, with the times and exit
    codes in the runs' headers and footers blanked. The timeline is
    unchanged, and names the coordinator's offset from UTC.
    """
    before = _timeline(source)
    site = flow.site_participant(flow.sites[-1])
    zones = {site: 13, flow.protocol.holder("link"): -11}
    for who, hours in zones.items():
        [path] = coordinator.glob(f"{who}.receipt*.txt")
        zone = timezone(timedelta(hours=hours))
        text = _STARTED.sub(
            lambda m, z=zone: (
                m.group(1)
                + datetime.fromisoformat(m.group(2)).astimezone(z).isoformat()
                + m.group(3)
            ),
            read_text(path),
        )
        text = _RUN_STARTED.sub(r"\1sometime", text)
        text = _RUN_ENDED.sub(r"\1?", text)
        write_text(path, text, replace=True)
    offsets = {m.group(2)[-6:] for m in _STARTED.finditer(text)}
    assert offsets == {"-11:00"}, "The link agent's times are in another zone"
    after = _timeline(_report_source(coordinator))
    assert after == before, "The same moments show the same times"
    local = datetime.now().astimezone().strftime("%z")
    assert f"UTC{local[:3]}:{local[3:]}" in after, after


def _from_other_workspace(flow: Flow, coordinator: Path) -> None:
    """Check that a receipt is not used if any of its keys is not the one saved.

    This is a receipt from another workspace of the same participant, such
    as one that was made again with pprl init. Each role's key is checked:
    the link agent's is changed in the receipt of its participant.
    """
    owner = flow.protocol.holder("link")
    [path] = coordinator.glob(f"{owner}.receipt*.txt")
    text = read_text(path)
    write_text(
        path,
        re.sub(r'("link": ")[0-9a-f]{64}"', rf'\g<1>{"0" * 64}"', text),
        replace=True,
    )
    source = _report_source(coordinator)
    assert msg.REPORT_UNUSED["other workspace"](owner=owner) in source, source
    write_text(path, text, replace=True)


def _report_without(project: Project, flow: Flow) -> None:
    """Have the coordinator write a report with a receipt missing, and one not used.

    The report is written even when site_b's receipt is missing: it names
    it, and takes site_b's records from the link agent's receipt. A receipt
    from a workspace that is not one of the project's is listed, and not
    used. The report holds no site's ids and no withheld text. Then the
    report is deleted, and the receipts are as they were.
    """
    coordinator = flow.workspace(flow.coordinator)
    [held_back] = coordinator.glob("site_b.receipt*.txt")
    aside = project.folder / held_back.name
    held_back.rename(aside)
    other = coordinator / "other.receipt.txt"
    link = flow.protocol.holder("link")
    shutil.copy(next(coordinator.glob(f"{link}.receipt*.txt")), other)
    source = _written_report(project, coordinator)
    assert 'flag("site_b")' in source, "The report names the receipt missing"
    assert "[Not used], flag(" in source, "The report names the receipt not used"
    assert 'via("' in source, "A count taken from another participant's receipt"
    for text in (SITE_ID, _wording.WITHHELD):
        assert text not in source, text
    other.unlink()
    aside.rename(held_back)
    (coordinator / REPORT).unlink()


def _reported(flow: Flow, coordinator: Path) -> None:
    """Check the report that pprl report wrote, with every receipt.

    It lists none as not received, and takes no count from another
    participant's receipt. A linkage report project's has no section on
    packing or merging. pprl report never replaces an earlier report.
    """
    assert (coordinator / REPORT).read_bytes().startswith(b"%PDF-"), "A PDF"
    source = _report_source(coordinator)
    for section in ("Choosing rows", "Packing", "Merging", "Merged dataset"):
        assert (f"== {section} " in source) == flow.merging, section
    assert "== Linking " in source, "Every report has the linkage"
    assert 'flag("site_b")' not in source, "Every receipt was received"
    assert 'via("' not in source, "No count is taken from another receipt"
    for text in (SITE_ID, _wording.WITHHELD):
        assert text not in source, text
    rc, output = run_in(coordinator, ["report"])
    assert rc == 1, output
    assert shows(msg.REPORT_EXISTS, output), output
    _from_other_workspace(flow, coordinator)
    _in_other_zones(flow, coordinator, source)


# ---------------------------------------------------------------------------
# The test
# ---------------------------------------------------------------------------


def _outbox_files(flow: Flow) -> set[tuple[str, str]]:
    """List every file in each participant's outbox, with its participant."""
    return {
        (person, path.name)
        for person in flow.protocol.participants
        for path in (flow.workspace(person) / OUTBOX).glob("*/*")
    }


class Checks:
    """What the test checks once each step is done, and what it keeps to do so.

    After every step, it checks what each workspace holds (see Holdings),
    and records every file in an outbox and each participant's log. After
    some steps, it checks or changes what they leave.
    """

    def __init__(self, project: Project, flow: Flow) -> None:
        self.project = project
        self.flow = flow
        self.holdings = Holdings(flow)
        self.logs: dict[str, str] = {}
        self.in_outboxes: set[tuple[str, str]] = set()
        self.prepared: dict[str, _pprl_file.PprlFile] = {}
        coordinator = flow.workspace(flow.coordinator)
        self.after_steps = {
            "init": lambda _: _check_early(flow),
            "export_patients": lambda _: _with_unhashed(flow),
            "hash": lambda _: _hashed(flow, self.prepared),
            "link": lambda _: _linked(flow),
            "link_for_report": lambda _: _linked_for_report(flow),
            "pack": lambda _: self._packed(),
            "send_tables": lambda _: _hashes_refused(project, flow),
            "merge": lambda _: _merged(flow),
            "unpack": lambda _: _unpacked(flow),
            "end": lambda _: _lengthen_logs(flow),
            "send_receipts": lambda _: self._received(),
            "report": lambda _: _reported(flow, coordinator),
            "destroy": self._destroyed,
            "coordinator_destroy": self._destroyed,
        }

    def after(self, step: Step) -> None:
        """Check the project once ``step`` is done."""
        self.holdings.check(step)
        self.in_outboxes |= _outbox_files(self.flow)
        if step.name in self.after_steps:
            self.after_steps[step.name](step)
        for person in self.flow.protocol.participants:
            workspace = self.flow.workspace(person)
            if (workspace / MARKER_NAME).exists():
                self.logs[person] = read_text(log_of(workspace))

    def _packed(self) -> None:
        _spent_deleted(self.flow)
        _never_joined(self.project, self.flow, self.holdings, self.prepared)

    def _received(self) -> None:
        _counted_in_receipts(self.flow)
        _report_without(self.project, self.flow)

    def _destroyed(self, step: Step) -> None:
        for person in step.people:
            _check_receipt(self.flow, person, self.logs[person])


@pytest.mark.slow
@pytest.mark.parametrize("settings", PROJECTS.values(), ids=PROJECTS.keys())
def test_project(tmp_path: Path, settings: dict) -> None:
    """A project, with each participant doing their part, ends with its output.

    The link agent links the sites' hashes. In a merged dataset project, the
    merge agent merges their tables, and the recipient receives the merged
    dataset, locked to its own key, with new ids and none of the sites' ids.
    No site receives it. In a linkage report project, the report is the
    output. Every file in an outbox is sent, and every participant is left
    with only their receipt, and the coordinator with the report too.
    """
    project = Project(tmp_path)
    flow = Flow(
        folder=tmp_path,
        settings=settings,
        run=project.run,
        transfer=project.transfer,
        id_prefix=SITE_ID,
    )
    checks = Checks(project, flow)
    for step in steps.walk(flow, SCENARIO):
        checks.after(step)

    coordinator = flow.workspace(flow.coordinator)
    [receipt] = coordinator.glob(RECEIPT_GLOB)
    sent = {(sender, name) for name, sender, _ in project.transfers}
    assert checks.in_outboxes - {(flow.coordinator, receipt.name)} <= sent, (
        "Every file in an outbox is sent"
    )
    link_receipt = read_text(
        next(flow.workspace(flow.protocol.holder("link")).glob(RECEIPT_GLOB))
    )
    for text in (msg.LINKAGE_SUMMARY, msg.REPORT_PAIR, msg.HISTOGRAM_TEXT_TITLE):
        assert shows(text, link_receipt), "The receipt holds the linkage summary"
    for person in _others(flow):
        workspace = flow.workspace(person)
        assert [f for f in workspace.rglob("*") if f.is_file()] == list(
            workspace.glob(RECEIPT_GLOB)
        ), f"{person} is left with their receipt alone"
    assert sorted(
        f.relative_to(coordinator).as_posix()
        for f in coordinator.rglob("*")
        if f.is_file()
    ) == sorted([REPORT, receipt.relative_to(coordinator).as_posix()]), (
        "The coordinator is left with their receipt and the report"
    )
