"""Test a whole project, from start to finish.

Each role works in its own workspace. The coordinator creates their
workspace, makes test data and writes the bundles. Every other role creates
its workspace from its bundle with pprl init, runs its commands, and sends
its files to the role that receives them. Every workspace is destroyed at
the end. Files move exactly as the transfers table says, and no workspace
ever holds anything its role must not have.
"""

import json
import re
import shutil
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING
from unittest import mock

import pandas as pd
import pytest

from pprl_kit import (
    _bundle,
    _facts,
    _locking,
    _pprl_file,
    _report,
    _system,
    _wording,
)
from pprl_kit import _messages as msg
from pprl_kit._commands import COMMANDS as ROLE_COMMANDS
from pprl_kit._config import read_config
from pprl_kit._destroy import REPORT
from pprl_kit._io import read_csv_frame, read_text, write_text
from pprl_kit._merge_rules import column_rules, merged_columns
from pprl_kit._shared import HASH_COLUMNS, PERSON_KEY, PROJECT_FILE, RELEASE, Member
from pprl_kit._ui import logged_runs
from pprl_kit._workspace import MARKER_NAME
from pprl_kit._workspace import read as read_workspace
from tests import project_flow as steps
from tests.commands import DESTROY_YES
from tests.helpers import (
    MERGE_TABLES,
    RECEIPT_GLOB,
    SYNTH_ID,
    files_in,
    linkage_rows,
    linked_records,
    log_of,
    open_to_others,
    run_in,
    shows,
)
from tests.project_flow import OTHER_ROLES, SITE_ID, Flow

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.security

SITES = ["site_a", "site_b", "site_c"]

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
        """Upload the file or folder at ``path``, from ``sender`` to ``receiver``.

        Every file is sent from the sender's outbox, in the receiver's folder
        there. No log is ever sent.
        """
        assert path.parent.parent.name == "outbox", f"{path} is not in an outbox"
        assert path.parent.name == receiver, f"{path} is not for {receiver}"
        box = self.sent / receiver
        box.mkdir(parents=True, exist_ok=True)
        if path.is_dir():
            shutil.copytree(path, box / path.name)
        else:
            shutil.copy(path, box / path.name)
        self.transfers.add((path.name, sender, receiver))

    def download(self, receiver: str, name: str, into: Path) -> None:
        """Have ``receiver`` download ``name`` into ``into``."""
        into.mkdir(parents=True, exist_ok=True)
        source = self.sent / receiver / name
        if source.is_dir():
            shutil.copytree(source, into / name)
        else:
            shutil.copy(source, into / name)

    def transfer(self, sender: str, path: Path, folder: Path) -> None:
        """Move the file at ``path`` from ``sender`` to the workspace ``folder``.

        The sender uploads the file, and the receiver downloads it into their
        workspace themselves.
        """
        self.upload(sender, path, folder.name)
        self.download(folder.name, path.name, folder)

    def finish(self, role_name: str) -> None:
        """Finish ``role_name``'s part: destroy its workspace, and send the receipt.

        First run each of the role's commands 3 more times; each is refused
        because its outputs exist, which makes the log as long as a real
        project's. Then destroy the workspace and send the receipt, which
        holds the log and must be small enough to email.
        """
        workspace = self.folder / role_name
        role = read_workspace(workspace).role
        for name, command in ROLE_COMMANDS.items():
            if command.role == role:
                for _ in range(3):
                    run_in(workspace, [name])
        log = read_text(log_of(workspace))
        self.run(workspace, ["destroy"], DESTROY_YES)
        [receipt] = workspace.glob(RECEIPT_GLOB)
        assert receipt.name.startswith(f"{role_name}.receipt"), receipt.name
        assert read_text(receipt).endswith(log), "The receipt holds the log"
        assert receipt.stat().st_size < RECEIPT_AT_MOST, receipt.stat().st_size
        self.upload(role_name, receipt, "coordinator")


def _bundle_of(who: str) -> str:
    """Return the bundle name for ``who``, which is a site or another role."""
    if who in OTHER_ROLES:
        return _bundle.bundle_name(who)
    return _bundle.bundle_name("site", who)


def _with_unhashed(project: Project) -> None:
    """Add the patients who can't be hashed to each site's exports."""
    for site in SITES:
        patients = project.folder / site / "patients.csv"
        columns = list(read_csv_frame(patients).columns)
        row = [NO_IDENTIFIERS if c == SYNTH_ID else "" for c in columns]
        write_text(patients, read_text(patients) + ",".join(row) + "\n", replace=True)
        scores = project.folder / site / "tables" / "scores.csv"
        rows = "".join(f"{patient},0\n" for patient in sorted(NOT_HASHED))
        write_text(scores, read_text(scores) + rows, replace=True)


def _prepared_files(project: Project) -> dict[str, _pprl_file.PprlFile]:
    """Read each site's prepared file, which pprl pack deletes."""
    return {
        site: _pprl_file.read(project.folder / site / f"{site}.prepared.pprl")
        for site in SITES
    }


def _packed(project: Project, flow: Flow) -> dict[str, _pprl_file.PprlFile]:
    """Have each site pack, and check what it deleted.

    Return each site's prepared file, as pprl hash wrote it and before pprl
    pack deleted it.
    """
    prepared_files = _prepared_files(project)
    steps.pack(flow)
    _spent_deleted(project)
    return prepared_files


def _spent_deleted(project: Project) -> None:
    """Check that each site's pprl pack deleted what no command can need again.

    These are the site's exports, the files pprl hash made from them, and
    the linkage file. What is left is the workspace's own files and the
    tables file to send. The log names what was deleted.
    """
    for site in SITES:
        workspace = project.folder / site
        left = set(files_in(workspace))
        assert left == {
            f"{site}.{kind}.pprl" for kind in ("invitation", "private_key", "bundle")
        } | {
            f"{site}.log",
            MARKER_NAME,
            "outbox",
            "outbox/coordinator",
            f"outbox/coordinator/{site}.public_key.pprl",
            "outbox/merge",
            f"outbox/merge/{site}.tables.pprl",
        }, left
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
    project: Project, secret: str, prepared_files: dict[str, _pprl_file.PprlFile]
) -> tuple[set, set]:
    """Check that the link and merge agents hold nothing they could join.

    No group id or study_id reaches the merge agent, and no person key
    reaches the link agent, for patients who were hashed or not. The merge
    agent can't tell them apart, and the link agent never hears of those who
    were not hashed. Only the sites' ``secret`` turns the group ids into the
    person keys. ``prepared_files`` are the sites' prepared files, as pprl
    hash wrote them. Return every group id, and every person key.
    """
    all_groups, all_keys = set(), set()
    link_key, merge_key = (
        _pprl_file.read(project.folder / agent / f"{agent}.private_key.pprl")
        for agent in ("link", "merge")
    )
    for site in SITES:
        prepared = prepared_files[site]
        not_hashed = prepared.members[Member.NOT_HASHED]
        assert set(not_hashed["person_id"]) == NOT_HASHED, site
        linkage = linkage_rows(
            _pprl_file.read(
                project.folder / "link" / "outbox" / site / f"{site}.linkage.pprl"
            ),
            _pprl_file.read(project.folder / site / f"{site}.private_key.pprl"),
        )
        hashed = len(prepared.members[Member.STUDY_IDS])
        assert len(linkage) == hashed, "The link agent has the hashed patients alone"
        packed = _locking.unlock_for_agent(
            _pprl_file.read(project.folder / "merge" / f"{site}.tables.pprl"),
            merge_key,
        ).frame("scores")
        assert list(packed.columns) == [PERSON_KEY, "score"], packed.columns
        keys = set(packed[PERSON_KEY])
        assert len(keys) == hashed + len(NOT_HASHED), "Every patient has a key"
        assert all(re.fullmatch("[0-9a-f]{64}", key) for key in keys)
        groups = {*linkage["group_id"], *not_hashed["group_id"]}
        assert not keys & groups, "No group id reaches the merge agent"
        rekeying = _locking.rekeying_key(secret, prepared.header)
        assert keys == {_locking.person_key(rekeying, g) for g in groups}, (
            "The secret turns the group ids into the person keys"
        )
        all_groups |= groups
        all_keys |= keys
        hashes = _locking.unlock_hashes(
            _pprl_file.read(project.sent / "link" / f"{site}.hashes.pprl"), link_key
        )
        assert list(hashes.columns) == list(HASH_COLUMNS), hashes.columns
        assert set(hashes["study_id"]) == set(linkage["study_id"]), (
            "No person key reaches the link agent, nor any patient not hashed"
        )
    return all_groups, all_keys


def _linked_truly(project: Project, agent: Path) -> None:
    """Check that link grouped each shared person's records, and nothing else.

    Clean numbers each site's patients 1 to N. Each group holds one record
    from every site, all of one person. Each site's linkage file gives every
    one of its study_ids a group id, and the others' group ids are distinct.
    """
    files = {
        site: _pprl_file.read(agent / "outbox" / site / f"{site}.linkage.pprl")
        for site in SITES
    }
    person_of = {}
    privates = {}
    for site in SITES:
        prepared = _pprl_file.read(project.folder / site / f"{site}.prepared.pprl")
        study_ids = prepared.members[Member.STUDY_IDS]
        assert sorted(study_ids["study_id"], key=int) == [
            str(i) for i in range(1, len(study_ids) + 1)
        ], f"{site}'s study_ids are 1 to N"
        person_of[site] = dict(
            zip(study_ids["study_id"], study_ids["person_id"], strict=True)
        )
        privates[site] = _pprl_file.read(
            project.folder / site / f"{site}.private_key.pprl"
        )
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
    assert all(len(group) == len(SITES) for group in groups), "One record a site"
    assert all(len(set(group)) == 1 for group in groups), "Each group is one person"


def _texts(workspace: Path) -> dict[str, str]:
    """Return each file's text, decompressing pprl files' headers and members.

    The workspace's own bundle is opened.
    """
    found = {}
    owner = workspace.name
    for p in workspace.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix == ".pprl":
            pprl_file = _pprl_file.read(p)
            if p == workspace / _bundle_of(owner):
                private = _pprl_file.read(workspace / f"{owner}.private_key.pprl")
                pprl_file = _locking.open_bundle(pprl_file, private, owner)
            parts = [json.dumps(pprl_file.header)] + [
                m.to_csv() if isinstance(m, pd.DataFrame) else json.dumps(m)
                for m in pprl_file.members.values()
            ]
            found[p.relative_to(workspace).as_posix()] = "\n".join(parts)
        else:
            text = p.read_bytes().decode("utf-8", errors="replace")
            found[p.relative_to(workspace).as_posix()] = text
    return found


def _separation(
    project: Project, secret: str, names: set, groups: set, keys: set
) -> None:
    """Check that no workspace holds anything its role must not have.

    ``groups`` are the group ids, and ``keys`` the person keys. Each role's
    bundle is opened first, with the role's private key.

    - Neither agent's, nor the recipient's, ever holds the secret, patient
      data or a site's ids.
    - The link agent's never holds a site's tables or a person key, and holds
      no hashes once it has linked them.
    - The merge agent's never holds a hash or a group id.
    - The recipient's never holds a hash, a site's tables, a group id or a
      person key.
    - The coordinator's never holds the secret, a group id or a person key.
    - No site's holds another site's files.
    """
    for role in OTHER_ROLES:
        agent = _texts(project.folder / role)
        assert not any(secret in text for text in agent.values()), "No secret"
        assert not any(".hashes." in name for name in agent), "No hashes"
        assert not any(n in t for n in names for t in agent.values()), "No names"
        assert not any(SITE_ID in text for text in agent.values()), "No site's ids"
        assert _bundle_of(role) in agent, "Its bundle was opened"
    for role in ("link", "recipient"):
        held = _texts(project.folder / role)
        assert not any(".tables." in name for name in held), f"No tables at {role}"
    coordinator = _texts(project.folder / "coordinator")
    assert not any(secret in text for text in coordinator.values()), "No secret"
    for role, barred in (
        ("link", keys),
        ("merge", groups),
        ("recipient", groups | keys),
        ("coordinator", groups | keys),
    ):
        for name, text in _texts(project.folder / role).items():
            assert not any(value in text for value in barred), f"{name} at {role}"
    for site in SITES:
        others = [s for s in SITES if s != site]
        held = _texts(project.folder / site)
        assert secret in held[_bundle_of(site)], "A site's holds the secret"
        assert not any(name.startswith(tuple(others)) for name in held), site


def _receipt_facts(folder: Path, role: str) -> dict:
    """Read the data lines in ``role``'s receipt, keyed by command.

    Each command's is from its last successful run. Every run has a data line
    that says when it started, including destroy, whose names the workspace's
    project, bundle set and key. No data line holds text the user supplied
    or a site's id.
    """
    text = read_text(next((folder / role).glob(RECEIPT_GLOB)))
    found = {}
    for run in logged_runs(text):
        facts = _facts.read(run.lines)
        assert facts is not None, run.header
        assert facts["role"] == role, facts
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


def _counted_in_receipts(folder: Path, people: int) -> None:
    """Check that each command's counts can be read back from the receipts.

    ``people`` is how many people the recipient's merged dataset holds.
    """
    with_rows, hashed = {}, 0
    for site in SITES:
        facts = _receipt_facts(folder, site)
        assert {"hash", "pack"} <= set(facts), facts
        hashing = facts["hash"]
        assert set(hashing["select"]) == set(MERGE_TABLES), hashing
        cohort = hashing["cohort"]
        assert hashing["not_hashed"] == {
            "no_row": 1,
            "no_identifiers": 1,
            "missing_required": 0,
        }, hashing
        assert hashing["kept"] + len(NOT_HASHED) == cohort, hashing
        assert hashing["records"] == hashing["kept"], "Every kept row is hashed"
        assert facts["hash"]["steps"], "Each step's time"
        hashed += facts["hash"]["records"]
        packed = facts["pack"]["packed"]
        assert set(packed) == set(MERGE_TABLES), packed
        for counts in packed.values():
            assert counts["with_rows"] + counts["without_rows"] == cohort
        with_rows[site] = packed["scores"]["with_rows"]
    linkage = _receipt_facts(folder, "link")["link"]["linkage"]
    assert len(linkage["pairs"]) == len(SITES) * (len(SITES) - 1) // 2, linkage
    assert sum(linkage["best"]) > 0, linkage
    linked = {int(n): count for n, count in linkage["groups_by_sites"].items()}
    assert set(linked) == set(range(1, len(SITES) + 1)), linked
    assert sum(n * count for n, count in linked.items()) == hashed, linked
    assert linked[len(SITES)] > 0, "People at every site link at every site"
    merge_facts = _receipt_facts(folder, "merge")["merge"]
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
    tables = _receipt_facts(folder, "recipient")["unpack"]["tables"]
    assert tables["scores"] == people, tables
    ran = [
        facts
        for role in (*SITES, "link", "merge", "recipient")
        for facts in _receipt_facts(folder, role).values()
    ]
    assert {(f["release"], f["code"]) for f in ran} == {
        (RELEASE, _system.code_fingerprint())
    }, "Every role ran the same code, which the data line identifies"
    assert all(f["install"] and f["packages"] for f in ran), ran
    _equal_in_receipts(folder)


def _equal_in_receipts(folder: Path) -> None:
    """Check that the counts that the report takes to be equal are, in the receipts."""
    known = {
        role: {
            key: value
            for facts in _receipt_facts(folder, role).values()
            for key, value in facts.items()
        }
        for role in (*SITES, "link", "merge", "recipient")
    }
    counted = _facts.counts(known)
    pairs = _facts.equal_counts(known)
    assert {name[1] for name, _ in pairs} == {"records", "packed"}, pairs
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


def _in_other_zones(coordinator: Path, source: str) -> None:
    """Check that the report reads times from the data lines, in any zone.

    ``source`` is the report that the receipts make as they were received.
    Two receipts are rewritten as if logged in zones far apart, at the same
    moments, with the times and exit codes in the runs' headers and footers
    blanked. The timeline is unchanged, and names the coordinator's offset
    from UTC.
    """
    before = _timeline(source)
    zones = {"site_a": 13, "link": -11}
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


def _from_other_workspace(coordinator: Path) -> None:
    """Check that a receipt whose key is not the one saved for its owner is not used.

    This is a receipt from another workspace of the same role, such as one
    that was made again with pprl init.
    """
    [path] = coordinator.glob("link.receipt*.txt")
    text = read_text(path)
    write_text(
        path,
        re.sub(
            r'"key_fingerprint": "[0-9a-f]+"', f'"key_fingerprint": "{"0" * 64}"', text
        ),
        replace=True,
    )
    source = _report_source(coordinator)
    assert msg.REPORT_UNUSED["other workspace"](owner="link") in source, source
    write_text(path, text, replace=True)


def _reported(project: Project, coordinator: Path) -> None:
    """Have the coordinator write the report, with a receipt missing and with all.

    The report is written even when site_b's receipt was not received: it
    names it, and takes site_b's records from the link agent's receipt. A
    receipt from another workspace is listed, and not used. The report
    holds no site's ids and no withheld text. With every receipt, it lists
    none as not received. pprl report never replaces an earlier report.
    """
    held_back = "site_b"
    for who in (*SITES, *OTHER_ROLES):
        if who != held_back:
            [name] = [
                p.name for p in (project.sent / "coordinator").glob(f"{who}.receipt*")
            ]
            project.download("coordinator", name, coordinator)
    # A receipt from a workspace that is not one of the project's roles.
    other = coordinator / "other.receipt.txt"
    shutil.copy(next(coordinator.glob("link.receipt*.txt")), other)
    source = _written_report(project, coordinator)
    assert f'flag("{held_back}")' in source, "The report names the receipt missing"
    assert "[Not used], flag(" in source, "The report names the receipt not used"
    other.unlink()
    assert 'via("' in source, "A count taken from another role's receipt"
    for text in (SITE_ID, _wording.WITHHELD):
        assert text not in source, text
    rc, output = run_in(coordinator, ["report"])
    assert rc == 1, output
    assert shows(msg.REPORT_EXISTS, output), output

    (coordinator / REPORT).unlink()
    [name] = [
        p.name for p in (project.sent / "coordinator").glob(f"{held_back}.receipt*")
    ]
    project.download("coordinator", name, coordinator)
    source = _written_report(project, coordinator)
    assert f'flag("{held_back}")' not in source, "Every receipt was received"
    assert 'via("' not in source, "No count is taken from another role's receipt"
    for text in (SITE_ID, _wording.WITHHELD):
        assert text not in source, text
    _from_other_workspace(coordinator)
    _in_other_zones(coordinator, source)


class TestProjects:
    """Whole projects, each role in its own workspace."""

    @pytest.mark.slow
    def test_project(self, tmp_path: Path) -> None:
        """A project, with each role doing its part, ends with only the merged dataset.

        The link agent links the sites' hashes, and the merge agent merges
        their tables, each in a workspace of its own. The recipient receives
        the merged dataset, locked to its own key, with new ids and none of
        the sites' ids. No site receives it.
        """
        project = Project(tmp_path)
        flow = Flow(
            folder=tmp_path,
            sites=SITES,
            run=project.run,
            transfer=project.transfer,
        )
        coordinator = steps.coordinator(flow, SCENARIO)
        outbox = coordinator / "outbox"
        for who in (*SITES, *OTHER_ROLES):
            project.upload("coordinator", outbox / who / f"{who}.guide.pdf", who)
        guides = [
            *outbox.glob("*/*.guide.pdf"),
            coordinator / "coordinator.guide.pdf",
        ]
        assert len(guides) == len(SITES) + len(OTHER_ROLES) + 1, (
            "A guide for every role"
        )
        steps.workspaces(flow)
        names = steps.site_exports(flow, id_prefix=SITE_ID)
        _with_unhashed(project)
        steps.check_exports(flow)
        secret = steps.key_exchange(flow)
        steps.site_commands(flow)

        agent = steps.link(flow)
        assert not any(".hashes." in name for name in files_in(agent)), "Deleted"
        rc, output = run_in(agent, ["link"])
        assert rc == 1, output
        assert shows(msg.FILE_NOT_FOUND, output), output
        for site in SITES:
            assert f"{site}.hashes.pprl" in output, output
        _linked_truly(project, agent)
        groups, keys = _never_joined(project, secret, _packed(project, flow))
        assert [p.name for p in (agent / "outbox" / "coordinator").iterdir()] == [
            "link.public_key.pprl"
        ], "Nothing to send but the public key it sent before"
        rc, output = run_in(coordinator, ["review"])
        assert rc == 1, output
        assert shows(msg.UNKNOWN_COMMAND, output), output

        assert steps.merge(flow) == [
            "coordinator/merge.public_key.pprl",
            "recipient/merged.pprl",
        ], "One merged dataset file, for the recipient alone, and the public key"
        _separation(project, secret, names, groups, keys)

        received = steps.unpack(flow)
        scores = read_csv_frame(received / "scores.csv")
        assert list(scores.columns) == ["person_id", "score"], "No site's details"
        for table, rules in MERGE_TABLES.items():
            merged = read_csv_frame(received / f"{table}.csv")
            expected = merged_columns(rules["primary_key"], column_rules(rules))
            assert list(merged.columns) == expected, (
                f"The guides name {table}'s columns as merge writes them"
            )
        unlinked = len(SITES) * (AT_ONE_SITE + len(NOT_HASHED))
        assert len(scores) == AT_EVERY_SITE + unlinked, "One row per person"
        assert list(scores["score"]).count("0") == len(SITES) * len(NOT_HASHED), (
            "Each patient who was not hashed is in the dataset, linked to nobody"
        )
        assert sorted(scores["person_id"], key=int) == [
            str(i) for i in range(1, len(scores) + 1)
        ], "New ids, 1 to M"

        roles = (*SITES, *OTHER_ROLES, "coordinator")
        for role in roles[:-1]:
            project.finish(role)
        _counted_in_receipts(tmp_path, len(scores))
        _reported(project, coordinator)
        project.finish("coordinator")
        receipt = read_text(next((tmp_path / "link").glob(RECEIPT_GLOB)))
        for text in (
            msg.LINKAGE_SUMMARY,
            msg.REPORT_PAIR,
            msg.HISTOGRAM_TEXT_TITLE,
        ):
            assert shows(text, receipt), "The receipt holds the linkage summary"
        assert project.transfers == {
            *(
                (name, "coordinator", who)
                for who in (*SITES, *OTHER_ROLES)
                for name in (
                    _bundle_of(who),
                    f"{who}.invitation.pprl",
                    f"{who}.guide.pdf",
                )
            ),
            *(
                (f"{who}.public_key.pprl", who, "coordinator")
                for who in (*SITES, *OTHER_ROLES)
            ),
            *((f"{site}.hashes.pprl", site, "link") for site in SITES),
            *((f"{site}.linkage.pprl", "link", site) for site in SITES),
            *((f"{site}.tables.pprl", site, "merge") for site in SITES),
            ("merged.pprl", "merge", "recipient"),
            *(
                (
                    next((tmp_path / role).glob(RECEIPT_GLOB)).name,
                    role,
                    "coordinator",
                )
                for role in roles
            ),
        }
        assert all(
            [f for f in p.rglob("*") if f.is_file()] == list(p.glob(RECEIPT_GLOB))
            for p in (tmp_path / role for role in roles[:-1])
        ), "Each folder is left with its receipt alone"
        assert sorted(
            f.relative_to(coordinator).as_posix()
            for f in coordinator.rglob("*")
            if f.is_file()
        ) == sorted(
            [
                REPORT,
                *(
                    p.relative_to(coordinator).as_posix()
                    for p in coordinator.glob(RECEIPT_GLOB)
                ),
            ]
        ), "The coordinator is left with its receipt and the report"
