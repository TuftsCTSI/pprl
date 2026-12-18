"""Test creating a workspace with pprl init.

pprl init runs in a new folder that holds the invitation. It checks the
invitation, makes the folder the workspace, makes the key pair, and reports
each file it created. It asks no questions. Running pprl init in an
existing workspace lists the same files.
"""

import re
import shutil
from typing import TYPE_CHECKING

import pandas as pd
import pytest

from pprl_kit import _bundle, _locking, _pprl_file, _workspace
from pprl_kit import _messages as msg
from pprl_kit._io import write_text
from pprl_kit._shared import HASH_COLUMNS, Member
from tests.helpers import (
    PROJECT_SETTINGS,
    TEST_PROJECT,
    TEST_SET,
    coordinator_key_file,
    coordinator_workspace,
    files_in,
    has_log,
    invitations_workspace,
    log_sections,
    rewrite_header,
    run_in,
    shows,
    write_again,
)
from tests.test_usability import style_problems

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

pytestmark = pytest.mark.reliability


INVITATION = "site_a.invitation.pprl"


@pytest.fixture
def downloads(tmp_path: Path) -> Path:
    """Make a new folder for the workspace, holding site_a's invitation."""
    coordinator = invitations_workspace(tmp_path / "coordinator")
    folder = tmp_path / "study"
    folder.mkdir()
    shutil.copy(coordinator / "outbox" / "site_a" / INVITATION, folder)
    return folder


def _init(folder: Path, argv: Sequence[str] = ()) -> tuple[int, str]:
    """Run pprl init in ``folder``."""
    return run_in(folder, ["init", *argv])


class TestCreating:
    """Pprl init creating a workspace."""

    def test_creates(self, downloads: Path) -> None:
        """Init makes the folder a workspace, and reports what it created.

        It keeps the invitation, makes a site's keys, and asks nothing. The
        log's first section holds everything that was shown.
        """
        rc, output = _init(downloads)
        assert rc == 0, output
        assert sorted(p.name for p in downloads.iterdir()) == [
            "outbox",
            "pprl-workspace.yml",
            INVITATION,
            "site_a.log",
            "site_a.private_key.pprl",
        ]
        invitation = _bundle.read_invitation(downloads / INVITATION)
        marker = _workspace.read(downloads)
        assert (marker.roles, marker.site) == (("site",), "site_a")
        assert marker.project == invitation["project"]["id"]
        assert shows(msg.INIT_CREATED, output), output
        for name, status in (
            (INVITATION, "kept"),
            ("pprl-workspace.yml", "created"),
            ("site_a.log", "created"),
        ):
            assert _file_line(name, status).search(output), output
        assert not style_problems(output, rejected=False), output
        [(header, _, body, footer)] = log_sections(downloads)
        assert header.endswith(" · pprl init =====")
        assert body == output
        assert footer == "----- exit code 0 -----"

    def test_other_pprl_files(self, downloads: Path) -> None:
        """Init finds the invitation among other pprl files, and leaves them be.

        The link agent, for example, may receive hash files before it
        makes its workspace.
        """
        invitation = _pprl_file.read_header(downloads / INVITATION)
        other = downloads / "site_b.hashes.pprl"
        _pprl_file.write(
            other,
            "hashes",
            {Member.HASHES: pd.DataFrame(columns=list(HASH_COLUMNS))},
            provenance={
                "project": invitation["project"],
                "bundle_set": TEST_SET,
                "site": "site_b",
            },
        )
        before = other.read_bytes()
        rc, output = _init(downloads)
        assert rc == 0, output
        assert _file_line(INVITATION, "kept").search(output), output
        assert other.read_bytes() == before, "The other pprl file stays as it was"

    def test_renamed(self, downloads: Path) -> None:
        """An invitation saved under another name is renamed to its proper name.

        A browser does this, for example, with a second download.
        """
        (downloads / INVITATION).rename(downloads / "site_a.invitation (1).pprl")
        rc, output = _init(downloads)
        assert rc == 0, output
        assert (downloads / INVITATION).is_file(), output
        assert _file_line(INVITATION, "renamed from site_a.invitation (1).pprl").search(
            output
        )

    def test_all_or_nothing(
        self, downloads: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """When the last step fails, init leaves the folder as it was.

        The keys it wrote are removed, and the invitation gets back the name
        it was saved under. Then pprl init runs again and makes the workspace.
        """
        saved = downloads / "site_a.invitation (1).pprl"
        (downloads / INVITATION).rename(saved)
        before = files_in(downloads)
        contents = saved.read_bytes()

        def unwritable(*_: object) -> None:
            raise OSError

        with monkeypatch.context() as patched:
            patched.setattr(_workspace, "_write", unwritable)
            rc, output = _init(downloads)
        assert rc == 1, output
        assert files_in(downloads) == before, output
        assert saved.read_bytes() == contents
        rc, output = _init(downloads)
        assert rc == 0, output
        assert _workspace.is_workspace(downloads), output

    def test_log_withholds_user_text(self, tmp_path: Path) -> None:
        """An invitation's name that the user chose is shown, but withheld from the log.

        The name belongs to the user.
        """
        canary = "Canary_Q7"
        coordinator = invitations_workspace(tmp_path / "coordinator")
        folder = tmp_path / "study"
        folder.mkdir()
        shutil.copy(
            coordinator / "outbox" / "site_a" / INVITATION, folder / f"{canary}.pprl"
        )
        rc, output = _init(folder)
        assert rc == 0, output
        assert canary in output, output
        [(_, _, body, _)] = log_sections(folder)
        assert canary not in body, body

    @pytest.mark.parametrize(
        ("role", "file"),
        [
            ("site", "site_b.invitation.pprl"),
            ("link", "link.invitation.pprl"),
            ("merge", "merge.invitation.pprl"),
            ("recipient", "recipient.invitation.pprl"),
        ],
    )
    def test_each_role(self, tmp_path: Path, role: str, file: str) -> None:
        """Init makes each role's workspace, and says whose it is.

        Running pprl on its own there then lists every command, though the
        bundle has not arrived yet.
        """
        coordinator = invitations_workspace(tmp_path / "coordinator")
        folder = tmp_path / "w"
        folder.mkdir()
        shutil.copy(coordinator / "outbox" / file.partition(".")[0] / file, folder)
        rc, output = _init(folder)
        assert rc == 0, output
        owner = msg.owner(role, "site_b")
        project = PROJECT_SETTINGS["name"]
        assert shows(msg.INIT_CREATED(owner=owner, project=project), output), output
        rc, output = run_in(folder, [])
        assert shows(msg.HELP_GROUPS[-1][0], output), output

    def test_other_files(self, downloads: Path) -> None:
        """Init ignores the folder's other files, such as files the system adds.

        Its warning that every file in the folder is deleted at the end is
        enough.
        """
        write_text(downloads / "desktop.ini", "[.ShellClassInfo]\n")
        rc, output = _init(downloads)
        assert rc == 0, output
        assert _workspace.read(downloads).roles == ("site",)


def _invited(folder: Path, roles: Sequence[str], name: str) -> Path:
    """Put in the new folder ``folder`` an invitation for one person with ``roles``.

    It is as pprl invite writes it, named ``name``, for the test project.
    Return the folder.
    """
    folder.mkdir(parents=True)
    _bundle.write_invitation(
        folder / _bundle.invitation_name(name),
        {
            "project": {"id": TEST_PROJECT, "name": PROJECT_SETTINGS["name"]},
            "roles": roles,
            "signing": _locking.public_signing_key(coordinator_key_file()),
        },
    )
    return folder


class TestSeveralRoles:
    """Pprl init for a participant who holds several roles."""

    @pytest.mark.parametrize(
        ("roles", "name"),
        [(("merge", "recipient"), "merge"), (("link", "merge"), "merge")],
    )
    def test_creates(self, tmp_path: Path, roles: tuple[str, ...], name: str) -> None:
        """Init makes one workspace, with a key pair for each role.

        Each role's private key is named for the role, and the one public
        key file, named for the participant, holds each role's public key.
        Only the merge agent's has a signing key. The marker lists every
        role, and init says whose workspace it is, and which key is whose.
        """
        folder = _invited(tmp_path / "w", roles, name)
        rc, output = _init(folder)
        assert rc == 0, output
        assert not style_problems(output, rejected=False), output
        public_name = f"outbox/coordinator/{name}.public_key.pprl"
        assert files_in(folder) == sorted(
            [
                "outbox",
                "outbox/coordinator",
                public_name,
                "pprl-workspace.yml",
                f"{name}.invitation.pprl",
                f"{name}.log",
                *(f"{role}.private_key.pprl" for role in roles),
            ]
        )
        marker = _workspace.read(folder)
        assert marker.roles == roles
        assert marker.site is None
        project = PROJECT_SETTINGS["name"]
        owner = msg.holder(roles)
        assert shows(msg.INIT_CREATED(owner=owner, project=project), output), output
        public = _pprl_file.read(folder / public_name, "public_key")
        assert set(public.members[Member.KEY]) == set(roles)
        fingerprints = set()
        for role in roles:
            private = _pprl_file.read(
                folder / f"{role}.private_key.pprl", "private_key"
            )
            own = _locking.role_key(public, role)
            assert _locking.fingerprint(private) == _locking.fingerprint(own), role
            assert ("signing" in own.members[Member.KEY]) == (role == "merge"), role
            fingerprints.add(_locking.fingerprint(own))
            key = f"{role}.private_key.pprl"
            what = msg.INIT_ROLE_KEY(who=msg.owner(role))
            assert re.search(rf"{re.escape(key)} +created: {re.escape(what)}", output)
        assert len(fingerprints) == len(roles), "Each role has a key of its own"
        rc, again = _init(folder)
        assert rc == 0, again
        assert shows(msg.INIT_HERE(owner=owner), again), again
        for role in roles:
            assert _file_line(f"{role}.private_key.pprl", "already here").search(again)

    def test_logged_for_every_role(self, tmp_path: Path) -> None:
        """The log's header names every role of the workspace."""
        folder = _invited(tmp_path / "w", ("merge", "recipient"), "merge")
        rc, output = _init(folder)
        assert rc == 0, output
        [(header, *_)] = log_sections(folder)
        assert " · merge agent and recipient · pprl init =====" in header, header


def _file_line(name: str, status: str) -> re.Pattern[str]:
    """Match the start of init's line about the file ``name``."""
    return re.compile(rf"{re.escape(name)} +{re.escape(status)}: ")


class TestRefusing:
    """When pprl init refuses to make a workspace."""

    def _nothing_created(self, folder: Path, kept: str | None = INVITATION) -> None:
        assert not (folder / "pprl-workspace.yml").exists(), "Nothing is created"
        assert not has_log(folder), "Nothing is logged"
        assert not (folder / "outbox").exists(), "No key is written"
        if kept:
            assert (folder / kept).exists(), "The invitation stays as it was"

    def test_no_invitation(self, downloads: Path) -> None:
        """Init stops if there is no invitation in the folder."""
        (downloads / INVITATION).unlink()
        rc, output = _init(downloads)
        assert rc == 1, output
        assert shows(msg.INIT_NO_INVITATION, output), output
        self._nothing_created(downloads, kept=None)

    def test_bundle_first(self, tmp_path: Path) -> None:
        """Init made from a bundle alone stops, and asks for the invitation."""
        coordinator_workspace(tmp_path / "coordinator")
        folder = tmp_path / "study"
        folder.mkdir()
        bundle = "site_a.bundle.pprl"
        shutil.copy(tmp_path / "coordinator" / "outbox" / "site_a" / bundle, folder)
        rc, output = _init(folder)
        assert rc == 1, output
        assert shows(msg.INIT_BUNDLE_FIRST, output), output
        assert not style_problems(output, rejected=True), output
        self._nothing_created(folder, kept=bundle)

    def test_several(self, tmp_path: Path, downloads: Path) -> None:
        """Init stops if there is more than one invitation in the folder."""
        other = "site_b.invitation.pprl"
        shutil.copy(tmp_path / "coordinator" / "outbox" / "site_b" / other, downloads)
        rc, output = _init(downloads)
        assert rc == 1, output
        assert shows(msg.INIT_SEVERAL_INVITATIONS, output), output
        assert INVITATION in output, output
        assert other in output, output
        self._nothing_created(downloads)

    def test_invitation_problems(self, downloads: Path) -> None:
        """A bad invitation stops init before anything is created.

        A bad invitation is one that is not an invitation, is damaged, has no
        usable signing key, or is for another release.
        """
        path = downloads / INVITATION
        valid = path.read_bytes()
        rewrite_header(path, release="0.0.1")
        other_release = path.read_bytes()
        path.write_bytes(valid)
        invitation = _pprl_file.read(path)
        # Its signing key, or its roles: none, one not in a list, one twice,
        # the coordinator's, which nobody is invited to, or an agent's with
        # the site's settings.
        unusable = []
        for signing in ("00", None):
            settings = invitation.members[Member.SETTINGS] | {"signing": signing}
            write_again(path, {Member.SETTINGS: settings}, invitation.header)
            unusable.append(path.read_bytes())
        for roles in ([], "site", ["site", "site"], ["coordinator", "site"], ["link"]):
            settings = invitation.members[Member.SETTINGS] | {"roles": roles}
            write_again(path, {Member.SETTINGS: settings}, invitation.header)
            unusable.append(path.read_bytes())
        for data, says in (
            (b"role: [\n", msg.BUNDLE_REASONS["not an invitation"]()),
            (valid[:-20], msg.BUNDLE_REASONS["not an invitation"]()),
            *((data, msg.BUNDLE_REASONS["not an invitation"]()) for data in unusable),
            (other_release, "it is for pprl-kit 0.0.1"),
        ):
            path.write_bytes(data)
            rc, output = _init(downloads)
            assert rc == 1, output
            assert shows(msg.INIT_INVITATION_UNUSABLE, output), output
            assert shows(says, output), output
            assert not style_problems(output, rejected=True), output
            self._nothing_created(downloads)

    def test_outbox_linked_outside(self, downloads: Path) -> None:
        """Init makes nothing if its outbox is a link out of the folder."""
        outside = downloads.parent / "elsewhere"
        outside.mkdir()
        try:
            (downloads / "outbox").symlink_to(outside, target_is_directory=True)
        except OSError:
            pytest.skip("This system does not allow symbolic links")
        rc, output = _init(downloads)
        assert not list(outside.iterdir()), output
        assert rc == 1, output
        assert shows(msg.OUTPUT_OUTSIDE, output), output
        assert files_in(downloads) == ["outbox", INVITATION], output

    def test_arguments(self, downloads: Path) -> None:
        """Init takes no arguments, because the workspace is the current folder."""
        rc, output = _init(downloads, ["../s"])
        assert rc == 1, output
        assert shows(msg.EXTRA_ARGUMENTS, output), output
        self._nothing_created(downloads)


class TestAfterwards:
    """A workspace after it has been made."""

    def test_again(self, downloads: Path) -> None:
        """Run again, init lists the same files, each marked as already there."""
        rc, output = _init(downloads)
        assert rc == 0, output
        rc, output = _init(downloads)
        assert rc == 0, output
        assert shows(msg.INIT_HERE, output), output
        for name in (INVITATION, "pprl-workspace.yml", "site_a.log"):
            assert _file_line(name, "already here").search(output), output

    def test_moved(self, downloads: Path) -> None:
        """A workspace moved or copied elsewhere works there as before."""
        rc, output = _init(downloads)
        assert rc == 0, output
        moved = downloads.parent / "moved"
        shutil.copytree(downloads, moved)
        rc, output = run_in(moved, ["inspect", INVITATION])
        assert rc == 0, output

    def test_before_the_bundle(self, downloads: Path) -> None:
        """Until its bundle arrives, a site's role commands stop and say so.

        pprl hash alone runs, to check the exports, and asks for those.
        """
        rc, output = _init(downloads)
        assert rc == 0, output
        rc, output = run_in(downloads, ["pack"])
        assert rc == 1, output
        assert shows(msg.BUNDLE_MISSING, output), output
        assert "site_a.bundle.pprl" in output, output
        rc, output = run_in(downloads, ["hash"])
        assert rc == 1, output
        assert not shows(msg.BUNDLE_MISSING, output), output
        assert "patients.csv" in output, output
