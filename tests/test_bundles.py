"""Test bundles, and the commands on the project that write them.

The coordinator starts a project with pprl invite, which checks every
setting, and then writes every bundle with pprl bundles, in their workspace.
Each bundle holds only its role's settings, and none holds the secret. A
bundle is a pprl file without a checksum. pprl reads a bundle only once it
is sure the bundle is complete and meant for its release.
"""

import copy
import tomllib
import zlib
from importlib.metadata import version
from typing import TYPE_CHECKING

import pandas as pd
import pytest
import yaml

from pprl_kit import _bundle, _locking, _pprl_file, _wording, _workspace
from pprl_kit import _messages as msg
from pprl_kit._config import fingerprint
from pprl_kit._io import load_yaml, read_text, write_text
from pprl_kit._pprl_file import PprlFileError
from pprl_kit._project import check_project
from pprl_kit._shared import DISTRIBUTION, Role
from pprl_kit._ui import ValidationContext
from tests.helpers import (
    EXAMPLES,
    HASHING,
    LINKAGE,
    MERGE_TABLES,
    PROJECT_SETTINGS,
    SITE_TABLES,
    SOURCE_ROOT,
    SYNTH_FIELDS,
    coordinator_key_file,
    coordinator_workspace,
    files_in,
    log_facts,
    log_sections,
    make_workspace,
    open_test_bundle,
    owner_key_files,
    owner_role,
    people,
    project_sites,
    read_test_bundle,
    rewrite_header,
    run_in,
    save_public_keys,
    shows,
    with_sites,
    write_yaml,
)
from tests.test_usability import style_problems

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pprl_kit._wording import Message
    from pprl_kit._workspace import Marker

SITES = ["site_a", "site_b", "site_c"]
PROJECT = PROJECT_SETTINGS | with_sites(SITES)


def _block(project: dict, path: tuple) -> dict:
    """Return the block of ``project``'s settings at ``path``."""
    for key in path:
        project = project[key]
    return project


def _coordinator(folder: Path, **project: object) -> Marker:
    """Make the coordinator's workspace at ``folder``, for a project of three sites.

    The workspace holds project.yml and the bundles written from it.
    """
    return coordinator_workspace(folder, **PROJECT | project)


def _invite(folder: Path, project: dict | str) -> tuple[int, str]:
    """Run pprl invite in a new folder ``folder``, with ``project`` as project.yml.

    ``project`` is the settings, or the file's text. Return (exit code,
    everything shown).
    """
    folder.mkdir(parents=True, exist_ok=True)
    text = project if isinstance(project, str) else yaml.safe_dump(project)
    write_text(folder / "project.yml", text)
    return run_in(folder, ["invite"])


def _outbox(folder: Path) -> Path:
    return folder / "outbox"


def _read(path: Path) -> dict:
    """Read the bundle at ``path``, opened with its owner's test private key."""
    return read_test_bundle(path, path.name.partition(".")[0])


def _bundle_path(folder: Path, name: str) -> Path:
    """Return where pprl bundles writes the bundle ``name``: outbox/<role>/."""
    return _outbox(folder) / name.partition(".")[0] / name


@pytest.mark.security
class TestBundleContents:
    """What each role's bundle holds."""

    def test_each_role_its_own(self, tmp_path: Path) -> None:
        """Each bundle holds only its role's settings.

        None holds the secret, and no site's holds another site's name.
        """
        marker = _coordinator(tmp_path)
        bundles = {
            path.name: _read(path)
            for path in sorted(_outbox(tmp_path).glob("*/*.pprl"))
        }
        assert set(bundles) == {
            "site_a.bundle.pprl",
            "site_b.bundle.pprl",
            "site_c.bundle.pprl",
            "link.bundle.pprl",
            "merge.bundle.pprl",
            "recipient.bundle.pprl",
        }
        assert not list(tmp_path.glob("*.bundle.pprl")), "Every bundle is in the outbox"
        common = {"project", "bundle_set", "release", "role"}
        assert len({b["bundle_set"] for b in bundles.values()}) == 1, "One bundle set"
        for name, bundle in bundles.items():
            assert bundle["project"] == {
                "id": marker.project,
                "name": PROJECT["name"],
                "output": PROJECT["output"],
            }, name
            assert bundle["release"] == version(DISTRIBUTION), name
            assert set(bundle) - common == set(_bundle.ROLE_KEYS[bundle["role"]]), name
        site_bundles = [b for b in bundles.values() if b["role"] == "site"]
        assert [b["site"] for b in site_bundles] == ["site_a", "site_b", "site_c"]
        for name in bundles:
            opened = open_test_bundle(_bundle_path(tmp_path, name), name.split(".")[0])
            data = opened.members["settings"]
            assert "secret" not in data, f"{name} has no secret"
        link = bundles["link.bundle.pprl"]
        assert link["linkage"] == LINKAGE
        assert link["sites"] == ["site_a", "site_b", "site_c"]
        assert "tables" not in link, "The link agent sees no table"
        assert "patient_id" not in link, (
            "The link agent never learns the sites' id column"
        )
        merge = bundles["merge.bundle.pprl"]
        assert merge["sites"] == ["site_a", "site_b", "site_c"]
        assert merge["tables"] == MERGE_TABLES
        assert all(b["patient_id"] == "person_id" for b in site_bundles)
        assert merge["patient_id"] == "person_id"
        assert "linkage" not in merge, "The merge agent does not link"
        assert set(bundles["recipient.bundle.pprl"]) == common, (
            "The recipient's bundle holds no settings of its own"
        )
        assert all(b["tables"] == SITE_TABLES for b in site_bundles), (
            "Each site's bundle gives the columns, primary key and "
            "selection rules of each table it sends"
        )
        assert all(b["fields"] == SYNTH_FIELDS for b in site_bundles), (
            "The fields, as project.yml gives them"
        )

    def test_hashing_settings_to_sites_only(self, tmp_path: Path) -> None:
        """project.yml's hashing settings reach each site, since only sites hash.

        They are there as project.yml writes them.
        """
        given = {
            "hash_length": 512,
            "fill": 0.75,
            "xor_folds": 3,
            "record_salt": {"field": "zip", "length": 3},
        }
        _coordinator(tmp_path, hashing=given)
        for path in _outbox(tmp_path).glob("*/*.pprl"):
            bundle = _read(path)
            site = bundle["role"] == "site"
            assert bundle.get("hashing") == (given if site else None), path
            assert not set(bundle) & set(given), "In no other place"

    def test_linkage_to_link_agent_only(self, tmp_path: Path) -> None:
        """project.yml's linkage settings reach only the link agent.

        Neither agent's bundle says anything about how the sites hash.
        """
        linkage = LINKAGE | {"threshold": 0.85}
        _coordinator(tmp_path, linkage=linkage)
        for path in _outbox(tmp_path).glob("*/*.pprl"):
            bundle = _read(path)
            agent = bundle["role"] == "link"
            assert bundle.get("linkage") == (linkage if agent else None), path
            if bundle["role"] != "site":
                assert set(bundle) & set(_bundle.HASHING_KEYS) == set(), (
                    "Neither agent learns anything about hashing"
                )

    def test_selection_rules_to_sites_only(self, tmp_path: Path) -> None:
        """Every site gets the same rules for pprl hash to apply.

        The merge agent never gets them. Its bundle holds only how to merge.
        """
        rules = {
            "keep": [{"not_empty": "score"}, {"one_of": {"score": ["5", "7"]}}],
        }
        _coordinator(tmp_path, tables={"scores": MERGE_TABLES["scores"] | rules})
        sites = [_read(_bundle_path(tmp_path, f"{site}.bundle.pprl")) for site in SITES]
        expected = SITE_TABLES["scores"] | rules
        assert all(b["tables"] == {"scores": expected} for b in sites)
        agent = _read(_bundle_path(tmp_path, "merge.bundle.pprl"))
        assert agent["tables"] == MERGE_TABLES, "No selection rule"

    def test_nothing_derived_from_the_secret(self, tmp_path: Path) -> None:
        """No bundle, and no workspace made from one, holds anything from the secret.

        Neither holds a checksum or any other value computed from the secret:
        a site's bundle holds the secret only locked to its key. The
        bundle's header has no checksum, and the marker names no bundle set,
        since a workspace is made before its bundle.
        """
        _coordinator(tmp_path)
        path = _bundle_path(tmp_path, "site_a.bundle.pprl")
        header = _pprl_file.read_header(path)
        assert not [key for key in header if "sum" in key or "hash" in key], header
        on_disk = _pprl_file.read(path).members
        assert set(on_disk) == {"key"}
        assert set(on_disk["key"]) == {"locked", "signature"}
        opened = open_test_bundle(path, "site_a").members
        assert set(opened["key"]) == {"secret", "link", "merge"}
        study = tmp_path / "study"
        make_workspace(study)
        marker_text = read_text(study / "pprl-workspace.yml")
        assert "bundle_set" not in marker_text, marker_text

    def test_locked_to_owner(self, tmp_path: Path) -> None:
        """Each bundle is locked, whole, to its owner's public key.

        Its file shows no setting and no key, and no other role's private key
        opens it: a bundle sent to the wrong person is of no use to them.
        """
        _coordinator(tmp_path)
        owners = ("site_a", "site_b", "site_c", "link", "merge", "recipient")
        for owner in owners:
            path = _bundle_path(tmp_path, f"{owner}.bundle.pprl")
            data = zlib.decompress(path.read_bytes().partition(b"\n")[2])
            for shown in (str(PROJECT["name"]).encode(), b"person_id", b"threshold"):
                assert shown not in data, (owner, shown)
            for other in owners:
                if other == owner:
                    continue
                with pytest.raises(PprlFileError) as problem:
                    _bundle.read(path, owner_key_files(other)[0], owner_role(owner))
                assert shows(msg.BUNDLE_OTHER_KEY, str(problem.value)), (owner, other)

    def test_new_set_each_run(self, tmp_path: Path) -> None:
        """Each run of pprl bundles writes a new bundle set, even for the same project.

        This lets pprl tell a stale bundle from a current one.
        """
        _coordinator(tmp_path)
        first = _read(_bundle_path(tmp_path, "site_a.bundle.pprl"))
        for path in _outbox(tmp_path).glob("*/*.pprl"):
            path.unlink()
        rc, output = run_in(tmp_path, ["bundles"])
        assert rc == 0, output
        second = _read(_bundle_path(tmp_path, "site_a.bundle.pprl"))
        assert first["project"] == second["project"], "The same project"
        assert first["bundle_set"] != second["bundle_set"], "A new set"

    def test_sites_in_order(self, tmp_path: Path) -> None:
        """The link agent's bundle lists the sites in the order of `people`.

        The merge agent's lists them in the order of `site_priority`, which
        breaks the merge's ties.
        """
        order = ["site_b", "site_c", "site_a"]
        priority = ["site_c", "site_a", "site_b"]
        _coordinator(tmp_path, people=people(order), site_priority=priority)
        assert _read(_bundle_path(tmp_path, "link.bundle.pprl"))["sites"] == order
        assert _read(_bundle_path(tmp_path, "merge.bundle.pprl"))["sites"] == priority

    def test_people_only_in_guides(self, tmp_path: Path) -> None:
        """No file but a guide holds a participant's name or email address.

        The coordinator writes the invitations and guides, then the bundles.
        The invitations, the bundles, opened as their owners open them, the
        marker and the log hold neither.
        """
        invited = tmp_path / "invited"
        rc, output = _invite(invited, PROJECT)
        assert rc == 0, output
        bundled = tmp_path / "bundled"
        _coordinator(bundled)
        private = [
            text.lower()
            for person in people(SITES)
            for text in (person["name"], person["email"])
        ]
        contents = {}
        for folder in (invited, bundled):
            for name in files_in(folder):
                path = folder / name
                if name == "project.yml" or name.endswith(".guide.pdf"):
                    continue
                if name.endswith(".bundle.pprl"):
                    opened = open_test_bundle(path, path.name.partition(".")[0])
                    contents[name] = repr(opened.members)
                elif name.endswith(".invitation.pprl"):
                    contents[name] = repr(_pprl_file.read(path).members)
                elif path.is_file():
                    contents[name] = path.read_bytes().decode(errors="replace")
        assert any(n.endswith(".invitation.pprl") for n in contents), contents
        assert any(n.endswith(".bundle.pprl") for n in contents), contents
        assert "coordinator.log" in contents, contents
        for name, text in contents.items():
            for shown in private:
                assert shown not in text.lower(), (name, shown)


@pytest.mark.reliability
class TestReadingBundles:
    """Reading a bundle, either as it was written or after a change."""

    def test_saved_again(self, tmp_path: Path) -> None:
        """A bundle re-saved in an editor never turns into different settings.

        If it is saved as text with other line endings, it is refused as
        damaged. If the editor changed only its readable first line, it is
        read as it was.
        """
        _coordinator(tmp_path)
        for name in ("site_a", "site_b", "site_c", "link", "merge", "recipient"):
            path = _bundle_path(tmp_path, f"{name}.bundle.pprl")
            expected = _read(path)
            path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
            try:
                read = _read(path)
            except _bundle.BundleError as problem:
                read = str(problem)
            assert read in (expected, msg.BUNDLE_REASONS["not a bundle"]()), name
        path = _bundle_path(tmp_path, "site_a.bundle.pprl")
        path.write_bytes(path.read_bytes()[:-1] + bytes([path.read_bytes()[-1] ^ 1]))
        with pytest.raises(_bundle.BundleError) as problem:
            _read(path)
        assert str(problem.value) == msg.BUNDLE_REASONS["not a bundle"](), (
            "A changed byte"
        )

    def test_other_release(self, tmp_path: Path) -> None:
        """A bundle for another release is refused.

        A different release may hash differently.
        """
        _coordinator(tmp_path)
        path = _bundle_path(tmp_path, "site_a.bundle.pprl")
        rewrite_header(path, release="0.0.1")
        with pytest.raises(_bundle.BundleError) as problem:
            _read(path)
        assert str(problem.value) == msg.BUNDLE_REASONS["release"](
            release="0.0.1", version=version(DISTRIBUTION)
        )

    def test_not_a_bundle(self, tmp_path: Path) -> None:
        """A file that is not a bundle is refused, however it differs from one."""
        _coordinator(tmp_path)
        valid_path = _bundle_path(tmp_path, "site_a.bundle.pprl")
        valid = _read(valid_path)
        key = open_test_bundle(valid_path, "site_a").members["key"]
        link_path = _bundle_path(tmp_path, "link.bundle.pprl")
        link_settings = open_test_bundle(link_path, "link").members["settings"]
        path = tmp_path / "other.pprl"
        site_a_key = owner_key_files("site_a")[1]

        def written(contents: dict) -> bytes:
            path.unlink(missing_ok=True)
            _bundle.write(
                path,
                [_bundle.Part(contents, key, site_a_key)],
                signing_file=coordinator_key_file(),
            )
            return path.read_bytes()

        of_site_a = {
            "project": valid["project"]["id"],
            "bundle_set": valid["bundle_set"],
            "site": "site_a",
        }
        stored = {
            "name": "x",
            "role": "site",
            **{
                k: v
                for k, v in valid.items()
                if k in _bundle.ROLE_KEYS[Role.SITE] and k != "site"
            },
        }

        def raw(
            settings: dict, site: str | None = "site_a", own_key: dict | None = key
        ) -> Callable[[], object]:
            """Write a bundle with ``settings``, for ``site``, as pprl never would.

            Its ``key`` member is ``own_key``, if any. It is locked to site_a's
            test key, as a bundle pprl wrote would be.
            """
            keyed = {} if own_key is None else {"key": own_key}
            of = of_site_a | {"site": site}
            sealed = _locking.lock_bundle(
                {"site": ({"settings": settings, **keyed}, site_a_key)},
                of,
                coordinator_key_file(),
            )
            return lambda: _pprl_file.write(
                path, "bundle", {"key": sealed}, provenance=of
            )

        cases = {
            "a missing setting": raw(
                {k: v for k, v in stored.items() if k != "fields"}
            ),
            "no role": raw({k: v for k, v in stored.items() if k != "role"}),
            "the coordinator's role": raw(stored | {"role": "coordinator"}),
            "the site among the settings": raw(stored | {"site": "site_a"}),
            "a site's bundle for no site": raw(stored, site=None),
            "an agent's bundle for a site": raw({"name": "x", "role": "recipient"}),
            "a site's bundle without its key": raw(stored, own_key=None),
            "the link agent's bundle with a key": raw(link_settings, site=None),
            "settings in the clear": lambda: _pprl_file.write(
                path,
                "bundle",
                {"key": {"locked": "00", **key}},
                provenance=of_site_a,
            ),
            "a hash file": lambda: _pprl_file.write(
                path,
                "hashes",
                {"hashes": pd.DataFrame({"study_id": ["1"], "hash": ["AA=="]})},
                provenance=of_site_a,
            ),
        }
        for what, make in cases.items():
            path.unlink(missing_ok=True)
            make()
            with pytest.raises(_bundle.BundleError) as problem:
                read_test_bundle(path, "site_a")
            assert str(problem.value) == msg.BUNDLE_REASONS["not a bundle"](), what
        for what, data in {
            "a YAML bundle, as earlier releases wrote": b"role: site\n",
            "empty": b"",
            "cut short": written(valid)[:-10],
        }.items():
            path.write_bytes(data)
            with pytest.raises(_bundle.BundleError) as problem:
                read_test_bundle(path, "site_a")
            assert str(problem.value) == msg.BUNDLE_REASONS["not a bundle"](), what
        with pytest.raises(FileNotFoundError):
            read_test_bundle(tmp_path / "missing.pprl", "site_a")


@pytest.mark.reliability
class TestProjectCommands:
    """The commands on the project: init, bundles and the others."""

    def test_invite(self, tmp_path: Path) -> None:
        """Pprl invite next to project.yml makes the coordinator's workspace.

        The workspace is for a new project, holds every invitation and guide,
        records project.yml's fingerprint, and logs the run.
        """
        for name in ("one", "two"):
            folder = tmp_path / name
            rc, output = _invite(folder, PROJECT)
            assert rc == 0, output
            assert shows(msg.INVITE_STARTED, output), output
            marker = _workspace.read(folder)
            assert marker.roles == ("coordinator",)
            assert marker.site is None
            assert marker.settings == fingerprint(folder / "project.yml")
            [(header, _, body, footer)] = log_sections(folder)
            assert header.endswith(" · coordinator · pprl invite =====")
            assert body == output
            assert footer == "----- exit code 0 -----"
            for owner in (*SITES, "link", "merge", "recipient"):
                for kind in ("invitation.pprl", "guide.pdf"):
                    assert (_outbox(folder) / owner / f"{owner}.{kind}").is_file()
            assert (folder / "coordinator.guide.pdf").is_file()
            invitation = _bundle.read_invitation(
                _outbox(folder) / "link" / "link.invitation.pprl"
            )
            assert invitation["project"]["id"] == marker.project
        projects = {_workspace.read(tmp_path / f).project for f in ("one", "two")}
        assert len(projects) == 2, "Each coordinator's workspace is a new project"

    def test_invite_makes_nothing_on_a_problem(self, tmp_path: Path) -> None:
        """Pprl invite reports every problem together, and then makes nothing.

        A setting is checked, though no invitation or guide needs it, and a
        file that pprl invite would make is never replaced.
        """
        project = PROJECT | {"linkage": {"threshold": 2}}
        folder = tmp_path / "study"
        folder.mkdir()
        write_text(folder / "coordinator.guide.pdf", "an earlier guide\n")
        rc, output = _invite(folder, project)
        assert rc == 1, output
        assert shows(msg.THRESHOLD_INVALID, output), output
        assert shows(msg.OUTPUT_EXISTS, output), output
        assert files_in(folder) == ["coordinator.guide.pdf", "project.yml"]

    @pytest.mark.parametrize("answers", ["no\n", "", "yes\n"])
    def test_invite_asks_to_accept_a_risk(self, tmp_path: Path, answers: str) -> None:
        """Pprl invite explains a risk, and goes on only if the coordinator accepts it.

        The coordinator who is also a site's participant types "yes", and the
        log records the prompt, the answer and the combination accepted.
        With any other answer, or none, pprl invite makes nothing.
        """
        coordinator = {**people()[0], "site": "site_a"}
        others = [p for p in people(SITES)[1:] if p.get("site") != "site_a"]
        project = PROJECT | {
            "people": [coordinator, *others],
            "waive_role_separation": True,
        }
        write_yaml(tmp_path / "project.yml", project)
        rc, output = run_in(tmp_path, ["invite"], answers)
        assert shows(msg.RISK_COORDINATOR_SITE, output), output
        if answers != "yes\n":
            assert rc == 1, output
            assert shows(msg.INVITE_RISK_DECLINED, output), output
            assert files_in(tmp_path) == ["project.yml"]
            return
        assert rc == 0, output
        logged = read_text(tmp_path / "site_a.log")
        assert f"{msg.INVITE_RISK_PROMPT}yes" in logged, logged
        assert shows(msg.RISK_COORDINATOR_SITE, logged), logged
        [facts] = log_facts(tmp_path)
        assert facts is not None, logged
        assert facts["accepted"] == [["coordinator", "site"]], facts

    @pytest.mark.parametrize("answers", ["yes\nno\n", "yes\nyes\n"])
    def test_invite_asks_for_each_risk(self, tmp_path: Path, answers: str) -> None:
        """Pprl invite asks the coordinator to accept each risk at a prompt of its own.

        The coordinator is also a site's participant, and one person is the
        link and merge agent. The coordinator must accept both, and pprl
        invite makes nothing unless they do.
        """
        coordinator = {**people()[0], "site": "site_a"}
        others = [
            {**p, "role": ["link", "merge"]} if p.get("role") == "link" else p
            for p in people(SITES)[1:]
            if p.get("site") != "site_a" and p.get("role") != "merge"
        ]
        project = PROJECT | {
            "people": [coordinator, *others],
            "waive_role_separation": True,
        }
        write_yaml(tmp_path / "project.yml", project)
        rc, output = run_in(tmp_path, ["invite"], answers)
        assert shows(msg.RISK_COORDINATOR_SITE, output), output
        assert shows(msg.RISK_LINK_MERGE, output), output
        assert output.count(msg.INVITE_RISK_PROMPT) == 2, output
        if answers != "yes\nyes\n":
            assert rc == 1, output
            assert shows(msg.INVITE_RISK_DECLINED, output), output
            assert files_in(tmp_path) == ["project.yml"]
            return
        assert rc == 0, output
        [facts] = log_facts(tmp_path)
        assert facts is not None
        assert facts["accepted"] == [["coordinator", "site"], ["link", "merge"]], facts

    def test_invite_in_a_workspace(self, tmp_path: Path) -> None:
        """Pprl invite refuses to start a project where one has begun."""
        _coordinator(tmp_path)
        before = files_in(tmp_path)
        rc, output = run_in(tmp_path, ["invite"])
        assert rc == 1, output
        assert shows(msg.INVITE_IN_WORKSPACE, output), output
        assert files_in(tmp_path) == before

    @pytest.mark.parametrize("command", ["bundles", "report"])
    def test_settings_fixed(self, tmp_path: Path, command: str) -> None:
        """Pprl bundles and pprl report refuse project.yml once it has changed.

        Even a new comment changes it. The same file again is accepted.
        """
        make_workspace(tmp_path, role="coordinator", project=PROJECT)
        save_public_keys(tmp_path, SITES)
        path = tmp_path / "project.yml"
        text = read_text(path)
        write_text(path, text + "# a note\n", replace=True)
        rc, output = run_in(tmp_path, [command])
        assert rc == 1, output
        assert shows(msg.SETTINGS_CHANGED, output), output
        path.unlink()
        rc, output = run_in(tmp_path, [command])
        assert rc == 1, output
        assert shows(msg.CONFIG_NOT_FOUND, output), output
        write_text(path, text)
        rc, output = run_in(tmp_path, ["bundles"])
        assert rc == 0, output

    def test_init_beside_project_file(self, tmp_path: Path) -> None:
        """Pprl init next to project.yml, with no invitation, points to pprl invite."""
        write_yaml(tmp_path / "project.yml", PROJECT)
        rc, output = run_in(tmp_path, ["init"])
        assert rc == 1, output
        assert shows(msg.INIT_PROJECT_FILE, output), output
        assert files_in(tmp_path) == ["project.yml"]

    def test_init_with_neither(self, tmp_path: Path) -> None:
        """Pprl init with no invitation and no project.yml creates nothing."""
        rc, output = run_in(tmp_path, ["init"])
        assert rc == 1, output
        assert shows(msg.INIT_NO_INVITATION, output), output
        assert not style_problems(output, rejected=True), output
        assert files_in(tmp_path) == []

    def test_no_file_argument(self, tmp_path: Path) -> None:
        """The commands on the project take no file: each reads its own."""
        make_workspace(tmp_path, role="coordinator")
        for command in ("invite", "bundles", "report"):
            rc, output = run_in(tmp_path, [command, "project.yml"])
            assert rc == 1, output
            assert shows(msg.EXTRA_ARGUMENTS, output), output

    def test_outside_workspace(self, tmp_path: Path) -> None:
        """The commands on the project but invite are refused outside a workspace."""
        for command in ("bundles", "report"):
            rc, output = run_in(tmp_path, [command])
            assert rc == 1, output
            assert shows(msg.NOT_A_WORKSPACE, output), output

    def test_help(self, tmp_path: Path) -> None:
        """Pprl on its own lists the commands on the project, on one line."""
        rc, output = run_in(tmp_path, [])
        assert rc == 1, output
        role, commands = msg.HELP_GROUPS[1]
        line = next(line for line in output.splitlines() if line.startswith(role))
        assert line.split()[1:] == list(commands), output
        for command in ("invite", "bundles", "report"):
            assert command in commands, commands
        assert "review" not in output, output

    def test_example_project(self, tmp_path: Path) -> None:
        """Pprl invite and pprl bundles accept the example project.yml.

        CI makes its test bundles from it.
        """
        example = read_text(EXAMPLES / "project.yml")
        rc, output = _invite(tmp_path / "invited", example)
        assert rc == 0, output
        write_text(tmp_path / "project.yml", example)
        make_workspace(tmp_path, role="coordinator")
        save_public_keys(tmp_path, project_sites(yaml.safe_load(example)))
        rc, output = run_in(tmp_path, ["bundles"])
        assert rc == 0, output
        assert (_bundle_path(tmp_path, "link.bundle.pprl")).exists()
        assert (_bundle_path(tmp_path, "merge.bundle.pprl")).exists()
        assert (_bundle_path(tmp_path, "recipient.bundle.pprl")).exists()
        for site in ("site_a", "site_b", "site_c"):
            assert (_bundle_path(tmp_path, f"{site}.bundle.pprl")).exists()

    def test_rules_as_written(self, tmp_path: Path) -> None:
        """Rules written unquoted, as the reference doc shows them, are read correctly.

        `on` (found_in's key) and `no` (a one_of value) are never read as
        booleans.
        """
        tables = """
tables:
  visits:
    primary_key: [person_id]
    keep:
      - one_of: {smoker: [yes, no]}
    columns:
      smoker: {prefer: [first_site]}
  scores:
    primary_key: [person_id]
    keep:
      - found_in: {table: visits, on: [person_id]}
    columns:
      score: {prefer: [{highest: score}]}
"""
        project = yaml.safe_dump({k: v for k, v in PROJECT.items() if k != "tables"})
        write_text(tmp_path / "project.yml", project + tables)
        make_workspace(tmp_path, role="coordinator")
        save_public_keys(tmp_path, SITES)
        rc, output = run_in(tmp_path, ["bundles"])
        assert rc == 0, output
        site = _read(_bundle_path(tmp_path, "site_a.bundle.pprl"))
        assert site["tables"]["visits"]["keep"] == [
            {"one_of": {"smoker": ["yes", "no"]}}
        ]
        assert site["tables"]["scores"]["keep"] == [
            {"found_in": {"table": "visits", "on": ["person_id"]}}
        ]

    @pytest.mark.parametrize(
        ("written", "value"),
        [
            ("0", 0),
            ("-12", -12),
            ("0.50", 0.5),
            ("true", True),
            ("no", "no"),
            ("007", "007"),
            ("010", "010"),
            ("1_024", "1_024"),
            ("0x10", "0x10"),
            ("11:00", "11:00"),
            ("11:00.5", "11:00.5"),
        ],
    )
    def test_values_as_written(
        self, tmp_path: Path, written: str, value: object
    ) -> None:
        """Only plain numbers are read as numbers, and only true and false as such.

        Anything else stays text, exactly as written. A code such as 010 is
        never read as 8, nor a time as a number of seconds.
        """
        path = tmp_path / "values.yml"
        write_text(path, f"value: {written}\n")
        contents = load_yaml(path)
        assert contents == {"value": value}
        assert isinstance(contents, dict)
        assert type(contents["value"]) is type(value)

    @pytest.mark.parametrize(
        "value",
        [
            "!!int hidden",
            "!!int ''",
            "!!float hidden",
            "!!bool hidden",
            "!!timestamp hidden",
            "9" * 5000,
            "[" * 3000 + "]" * 3000,
        ],
        ids=["int", "empty", "float", "bool", "date", "long", "nested"],
    )
    def test_unreadable_value(self, tmp_path: Path, value: str) -> None:
        """A value that cannot be read is refused like any other bad layout.

        The message never quotes it.
        """
        rc, output = _invite(tmp_path, f"name: Example\npatient_id: {value}\n")
        assert rc == 1, output
        assert shows(msg.CONFIG_NOT_YAML, output), output
        assert "hidden" not in output, output

    @pytest.mark.parametrize(
        ("written", "repeated"),
        [
            ("  threshold: 0.95\n", "  threshold: 0.95\n  threshold: 0.95\n"),
            ("  scores:\n", "  scores: {primary_key: [person_id]}\n  scores:\n"),
            ("    keep: []\n", "    keep: [{not_empty: score}]\n    keep: []\n"),
            ("{highest: score}", "{highest: note, highest: score}"),
            ("{share: 1,", "{share: 0.5, 'share': 1,"),
        ],
        ids=["linkage", "tables", "table", "inline", "quoted"],
    )
    def test_repeated_key(self, tmp_path: Path, written: str, repeated: str) -> None:
        """A key given twice in the same settings is refused, at any level.

        Keeping either value would silently ignore the other, which could be
        a rule that leaves rows out.
        """
        own = {k: v for k, v in PROJECT.items() if k not in ("tables", "fields")}
        text = yaml.safe_dump(own) + (
            "fields:\n"
            "  name: {share: 1, type: text, required: false}\n"
            "tables:\n"
            "  visits:\n"
            "    primary_key: [person_id]\n"
            "    keep: [{not_empty: person_id}]\n"
            "    columns: {}\n"
            "  scores:\n"
            "    primary_key: [person_id]\n"
            "    keep: []\n"
            "    columns:\n"
            "      score: {prefer: [{highest: score}]}\n"
        )
        assert text.count(written) == 1, text
        for name, contents, code in (
            ("once", text, 0),  # primary_key is in both tables, which is no repeat
            ("twice", text.replace(written, repeated), 1),
        ):
            folder = tmp_path / name
            rc, output = _invite(folder, contents)
            assert rc == code, f"{name}:\n{output}"
            assert _outbox(folder).exists() == (code == 0), name

    def test_every_setting_required(self, tmp_path: Path) -> None:
        """Pprl invite names each setting that project.yml leaves out, at every level.

        All of them are reported at once, with the block that each belongs in.
        Alone, each is enough to refuse the file.
        """
        partitioned = {
            "primary_key": ["person_id", "kind"],
            "keep": [],
            "partition_by": "kind",
            "partitions": {"a": {"columns": {}}},
        }
        scores = MERGE_TABLES["scores"] | {"keep": []}
        salted = HASHING | {"record_salt": {"field": "zip", "length": None}}
        whole = PROJECT | {
            "hashing": salted,
            "tables": {"scores": scores, "kinds": partitioned},
        }
        blocks = {
            (): "The config file project.yml",
            ("fields", "zip"): "The field zip in `fields`",
            ("hashing",): "`hashing`",
            ("hashing", "record_salt"): "`record_salt`",
            ("linkage",): "`linkage`",
            ("tables", "scores"): "The table scores",
            ("tables", "kinds"): "The table kinds",
            ("tables", "kinds", "partitions", "a"): (
                "The entry for a under `partitions` of the table kinds"
            ),
        }

        def problems(project: dict) -> list[str]:
            ctx = ValidationContext()
            check_project(ctx, project)
            return [_wording.shown_text(detail) for _, detail in ctx.rows]

        assert problems(whole) == []
        for path, place in blocks.items():
            for key in _block(whole, path):
                project = copy.deepcopy(whole)
                del _block(project, path)[key]
                found = "\n".join(problems(project))
                assert f"{place} leaves out the setting {key}." in found

        ends = {
            ("fields", "zip"): "type",
            ("hashing", "record_salt"): "length",
            ("linkage",): "threshold",
            ("tables", "scores"): "keep",
            ("tables", "kinds", "partitions", "a"): "columns",
        }
        project = copy.deepcopy(whole)
        for path, key in ends.items():
            del _block(project, path)[key]
        rc, output = _invite(tmp_path, project)
        assert rc == 1, output
        shown = " ".join(output.split())
        for path, key in ends.items():
            assert f"{blocks[path]} leaves out the setting {key}." in shown, output

    @pytest.mark.parametrize(
        ("rules", "message"),
        [
            (
                {"columns": {"score": {"prefer": [{"newest": {}}]}}},
                msg.STRATEGY_UNKNOWN,
            ),
            (
                {
                    "columns": {
                        "score": {
                            "prefer": ["first_site"],
                            "drop": False,
                        }
                    }
                },
                msg.COLUMN_BAD_DROP,
            ),
            (
                {
                    "columns": {
                        "score": {"same_row_as": "note"},
                        "note": {"same_row_as": "score"},
                    }
                },
                msg.SAME_ROW_NO_PREFER,
            ),
            (
                {"partition_by": "person_id", "partitions": ["a"]},
                msg.PARTITIONS_NOT_SETTINGS,
            ),
            (
                {
                    "columns": {"score": {"drop": True}},
                    "partition_by": "person_id",
                    "partitions": {"a": {"columns": {"score": {"drop": True}}}},
                },
                msg.COLUMNS_AND_PARTITIONS,
            ),
        ],
    )
    def test_merge_rules_checked(
        self, tmp_path: Path, rules: dict, message: Message
    ) -> None:
        """Pprl invite refuses merge rules that are wrong without any data."""
        tables = {
            "scores": {
                "primary_key": ["person_id"],
                "keep": [],
                **rules,
            }
        }
        rc, output = _invite(tmp_path, PROJECT | {"tables": tables})
        assert rc == 1, output
        assert shows(message, output), output
        assert files_in(tmp_path) == ["project.yml"], "Nothing is made"

    def test_templates_in_the_wheel(self) -> None:
        """The wheel holds the guides' templates, which pprl invite needs."""
        config = tomllib.loads(read_text(SOURCE_ROOT / "pyproject.toml"))
        data = config["tool"]["setuptools"]["package-data"]["pprl_kit"]
        templates = SOURCE_ROOT / "src" / "pprl_kit" / "templates"
        for pattern in ("*.typ", "parts/*.typ", "steps/*.typ"):
            assert f"templates/{pattern}" in data, data
            assert list(templates.glob(pattern)), pattern
