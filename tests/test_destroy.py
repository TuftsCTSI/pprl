"""Test destroying a workspace with pprl destroy.

pprl destroy runs only in a workspace. It deletes every file in the
workspace that it can. It leaves the folder, holding the receipt and
anything it could not delete, which the receipt lists. It first lists what
is there, and deletes nothing unless the user types "yes". Any folder with
a marker can be destroyed, even one whose marker or bundle is damaged, or
one from another release.
"""

import contextlib
import os
import re
from pathlib import Path
from typing import Never

import pytest
import yaml

from pprl_kit import _destroy, _facts, _locking, _pprl_file, _wording
from pprl_kit import _messages as msg
from pprl_kit._io import read_text, write_text
from tests.commands import DESTROY_YES
from tests.helpers import (
    Logged,
    files_in,
    invited_folder,
    log_of,
    log_sections,
    make_junction,
    make_workspace,
    rewrite_marker,
    run_in,
    shows,
)
from tests.test_usability import style_problems

pytestmark = pytest.mark.security


@pytest.fixture
def deleted(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Instead of deleting, record the workspaces that would be deleted."""
    calls = []

    def record(
        folder: Path, *_: object, **__: object
    ) -> int:  # Replaces _destroy._delete
        calls.append(folder.name)
        return 0

    monkeypatch.setattr(_destroy, "_delete", record)
    return calls


def _destroy_in(folder: Path, answers: str) -> tuple[int, str]:
    """Run pprl destroy in ``folder``, typing ``answers``."""
    return run_in(folder, ["destroy"], answers)


def _receipt(folder: Path) -> Path:
    """Find the one receipt in ``folder``."""
    [receipt] = folder.glob("outbox/coordinator/*.receipt*.txt")
    return receipt


def _receipts(folder: Path) -> list[Path]:
    """List every receipt in ``folder``, in order."""
    return sorted(folder.glob("outbox/coordinator/*.receipt*.txt"))


def _relative(receipt: Path, folder: Path) -> str:
    """Return the receipt's path in ``folder``, as files_in lists it."""
    return receipt.relative_to(folder).as_posix()


def _study(tmp_path: Path, role: str = "site") -> Path:
    """Make a workspace with files in it, as a project would leave it."""
    study = tmp_path / "study"
    make_workspace(study, role=role)
    write_text(study / "patients.csv", "person_id,name\n1,A\n")
    (study / "tables").mkdir()
    write_text(study / "tables" / "scores.csv", "person_id,score\n1,7\n")
    run_in(study, ["inspect", "patients.csv"])  # Creates a log, as any workspace has
    return study


class TestFinalReport:
    """What pprl destroy does with a file named as the final report."""

    @pytest.mark.parametrize("role", ["coordinator", "site"])
    def test_kept_for_coordinator_only(self, tmp_path: Path, role: str) -> None:
        """The coordinator's report is kept. A site's file is listed and deleted."""
        study = _study(tmp_path, role)
        write_text(study / _destroy.REPORT, "a report\n")
        rc, output = _destroy_in(study, DESTROY_YES)
        assert rc == 0, output
        kept = role == "coordinator"
        assert (study / _destroy.REPORT).exists() == kept
        assert shows(msg.DESTROY_KEPT_REPORT, output) == kept, output
        listing = output.partition(msg.DESTROY_PROMPT)[0]
        assert (_destroy.REPORT in listing) != kept, output


class TestRefusing:
    """When pprl destroy refuses to run."""

    def test_not_a_workspace(self, tmp_path: Path, deleted: list[str]) -> None:
        """A folder that is not a workspace is left untouched, before any prompt."""
        (tmp_path / "photos").mkdir()
        (tmp_path / "photos" / "cat.jpg").write_bytes(b"cat")
        rc, output = _destroy_in(tmp_path / "photos", DESTROY_YES)
        assert rc == 1, output
        assert shows(msg.DESTROY_NOT_A_WORKSPACE, output), output
        assert msg.DESTROY_PROMPT not in output
        assert not style_problems(output, rejected=True), output
        assert files_in(tmp_path / "photos") == ["cat.jpg"]
        assert deleted == []

    def test_inside(self, tmp_path: Path, deleted: list[str]) -> None:
        """Pprl destroy is refused in a folder inside a workspace.

        The workspace must be the folder it runs in.
        """
        study = _study(tmp_path)
        rc, output = _destroy_in(study / "tables", DESTROY_YES)
        assert rc == 1, output
        assert shows(msg.DESTROY_NOT_A_WORKSPACE, output), output
        assert deleted == []

    def test_arguments(self, tmp_path: Path, deleted: list[str]) -> None:
        """Pprl destroy takes no arguments: the workspace is the current folder."""
        _study(tmp_path)
        rc, output = run_in(tmp_path, ["destroy", "study"])
        assert rc == 1, output
        assert shows(msg.EXTRA_ARGUMENTS, output), output
        assert deleted == []

    @pytest.mark.parametrize("typed", ["no", "", "y", "study"])
    def test_declined(self, tmp_path: Path, typed: str, deleted: list[str]) -> None:
        """Any answer other than "yes" (in any case) deletes nothing."""
        _study(tmp_path)
        rc, output = _destroy_in(tmp_path / "study", f"{typed}\n")
        assert rc == 1, output
        assert shows(msg.DESTROY_DECLINED, output), output
        assert output.count(msg.DESTROY_PROMPT) == 1, "It asks once"
        assert not style_problems(output, rejected=True), output
        assert deleted == []

    def test_yes(self, tmp_path: Path, deleted: list[str]) -> None:
        """Typing "yes" in any mix of upper and lower case deletes the workspace."""
        _study(tmp_path)
        rc, output = _destroy_in(tmp_path / "study", "YES\n")
        assert rc == 0, output
        assert deleted == ["study"], output

    def test_no_answer(self, tmp_path: Path, deleted: list[str]) -> None:
        """No answer at all (the input ends) does not count as yes."""
        _study(tmp_path)
        rc, output = _destroy_in(tmp_path / "study", "")
        assert rc == 1, output
        assert shows(msg.DESTROY_DECLINED, output), output
        assert deleted == []

    @pytest.mark.usefixtures("deleted")
    def test_not_logged(self, tmp_path: Path) -> None:
        """Pprl destroy adds nothing to the workspace's log.

        Its receipt is its record.
        """
        study = _study(tmp_path)
        before = log_sections(study)
        _destroy_in(tmp_path / "study", DESTROY_YES)
        assert log_sections(study) == before


class TestListing:
    """What pprl destroy lists before it deletes."""

    def test_files(self, tmp_path: Path, deleted: list[str]) -> None:
        """Every file is listed with its size, including files in subfolders.

        The names are lined up on the left, and the numbers on the right.
        """
        study = _study(tmp_path)
        (study / "big.csv").write_bytes(b"x" * 3_000)
        rc, output = _destroy_in(tmp_path / "study", DESTROY_YES)
        assert rc == 0, output
        assert deleted == ["study"], output
        names = files_in(study)
        files = [n for n in names if (study / n).is_file()]
        assert f"holds {_wording.counted(len(files), 'file(s)')}" in output, output
        listed = [
            line
            for line in output.splitlines()
            if re.fullmatch(r" {7}\S+ +\d[\d.]* \w+", line)
        ]
        assert sorted(line.split()[0] for line in listed) == sorted(files), output
        assert len({line.rindex(" ") for line in listed}) == 1, output
        widest = max(len(name) for name in files)
        assert all(line[7 + widest : 9 + widest] == "  " for line in listed), output
        assert any(re.fullmatch(r" {7}big\.csv +2\.9 KB", line) for line in listed), (
            output
        )

    @pytest.mark.usefixtures("deleted")
    def test_link_not_followed(self, tmp_path: Path) -> None:
        """A link to a folder outside the workspace is listed as a link.

        What it points to is neither listed nor counted.
        """
        study = _study(tmp_path)
        outside = tmp_path / "elsewhere"
        outside.mkdir()
        write_text(outside / "keep.csv", "keep\n")
        try:
            (study / "link").symlink_to(outside, target_is_directory=True)
        except OSError:
            pytest.skip("This system does not allow symbolic links")
        listed = dict(_destroy.contents(study, None))
        assert "link" in listed
        assert listed["link"] == 0
        assert not any(name.startswith("link/") for name in listed)

    def test_any_workspace(self, tmp_path: Path, deleted: list[str]) -> None:
        """Any workspace can be destroyed, even one with a bad bundle or old release.

        A workspace from another release, or whose bundle is missing or
        changed, can still be destroyed. pprl says when the release differs,
        so the receipt records it.
        """
        study = _study(tmp_path)
        rewrite_marker(study, release="0.0.1")
        write_text(study / "site_a.bundle.pprl", "changed\n", replace=True)
        rc, output = _destroy_in(study, DESTROY_YES)
        assert rc == 0, output
        assert deleted == ["study"], output
        assert "This workspace was created with pprl-kit 0.0.1" in output, output
        (study / "site_a.bundle.pprl").unlink()
        rc, output = _destroy_in(study, DESTROY_YES)
        assert rc == 0, output
        assert deleted == ["study", "study"], output
        assert log_of(study).exists(), "Nothing was deleted yet"

    def test_damaged_marker(self, tmp_path: Path, deleted: list[str]) -> None:
        """A folder whose marker cannot be read can be destroyed too.

        Its files are listed, and pprl says it doesn't know whose workspace it is.
        """
        study = _study(tmp_path)
        write_text(study / "pprl-workspace.yml", "workspace: [\n", replace=True)
        rc, output = _destroy_in(study, DESTROY_YES)
        assert rc == 0, output
        assert deleted == ["study"], output
        assert msg.DESTROY_NOTE_MARKER in output, output
        assert msg.DESTROY_UNKNOWN_OWNER in output, output

    def test_damaged_project(self, tmp_path: Path, deleted: list[str]) -> None:
        """A coordinator's workspace with an unreadable project.yml can be destroyed."""
        study = _study(tmp_path, role="coordinator")
        write_text(study / "project.yml", "people: [\n", replace=True)
        rc, output = _destroy_in(study, DESTROY_YES)
        assert rc == 0, output
        assert deleted == ["study"], output
        assert "project.yml" in output, output


class TestDeleting:
    """What pprl destroy deletes, and its receipt."""

    SECRET_VALUE = "PATIENT_NAME_SHOULD_NOT_APPEAR"  # noqa: S105 (a canary value)

    def _full(self, tmp_path: Path) -> tuple[Path, Path]:
        """Make a workspace with patient data, folders, and a link to outside.

        The link is a symbolic link to a folder outside the workspace.
        """
        study = _study(tmp_path)
        write_text(
            study / "patients.csv",
            f"person_id,name\n1,{self.SECRET_VALUE}\n",
            replace=True,
        )
        (study / "merged" / "deep").mkdir(parents=True)
        write_text(study / "merged" / "deep" / "table.csv", "a\n1\n")
        write_text(study / ".DS_Store", "system\n")
        write_text(study / "my notes.txt", "notes\n")
        outside = tmp_path / "elsewhere"
        outside.mkdir()
        write_text(outside / "keep.csv", "keep\n")
        # If symbolic links aren't allowed here, the rest of the test still applies.
        with contextlib.suppress(OSError):
            (study / "link").symlink_to(outside, target_is_directory=True)
        return study, outside

    def test_junction_not_followed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A junction, as Windows has, is deleted, and nothing it leads to is."""
        study = _study(tmp_path)
        outside = tmp_path / "elsewhere"
        (outside / "deep").mkdir(parents=True)
        write_text(outside / "keep.csv", "keep\n")
        make_junction(study / "link", outside, monkeypatch)
        rc, output = _destroy_in(study, DESTROY_YES)
        assert files_in(outside) == ["deep", "keep.csv"], output
        assert rc == 0, output
        assert "keep.csv" not in output, output
        assert not (study / "link").exists(), output

    def test_receipt_withholds_user_text(self, tmp_path: Path) -> None:
        """The receipt, which is sent to others, withholds what the user supplied.

        It withholds the workspace folder's name and the names of files the
        user put in the workspace. The terminal shows them. pprl's own files
        are named in both.
        """
        canary = "Canary_Q7"
        study = _study(tmp_path)
        study = study.rename(tmp_path / canary)
        write_text(study / f"{canary}.txt", "notes\n")
        rc, output = _destroy_in(tmp_path / canary, DESTROY_YES)
        assert rc == 0, output
        assert canary in output, "The terminal shows the names"
        text = read_text(_receipt(study))
        assert canary not in text, text
        assert _wording.WITHHELD in text, text
        assert "patients.csv" in text, text

    def test_coordinator_guides_named(self, tmp_path: Path) -> None:
        """The receipt names the guides in the coordinator's workspace.

        pprl invite named them: one for each participant in project.yml,
        named as their files are.
        """
        study = tmp_path / "study"
        make_workspace(study, role="coordinator")
        write_text(
            study / "project.yml",
            "people: [{role: coordinator}, {site: north}, {site: south},"
            " {role: [link, merge]}]\n",
            replace=True,
        )
        guides = [
            "coordinator.guide.pdf",
            *(f"outbox/{who}/{who}.guide.pdf" for who in ("north", "south", "merge")),
        ]
        for name in guides:
            write_text(study / name, "a guide\n")
        rc, output = _destroy_in(study, DESTROY_YES)
        assert rc == 0, output
        text = read_text(_receipt(study))
        for name in guides:
            assert name in text, name

    @pytest.mark.parametrize(
        ("role", "sent"),
        [
            (
                "link",
                [
                    "outbox/site_a/site_a.linkage.pprl",
                    "outbox/site_b/site_b.linkage.pprl",
                ],
            ),
            ("merge", ["outbox/recipient/merged.pprl"]),
            (
                "site",
                ["outbox/link/site_a.hashes.pprl", "outbox/merge/site_a.tables.pprl"],
            ),
        ],
    )
    def test_sent_files_named(self, tmp_path: Path, role: str, sent: list[str]) -> None:
        """The receipt names the files a role wrote to send, which pprl named.

        The link agent keeps a linkage file for each site, in that site's
        outbox folder, the merge agent one merged dataset file, and a site
        its own hash and tables files, named for it.
        """
        study = tmp_path / "study"
        make_workspace(study, role=role)
        for name in sent:
            write_text(study / name, "sent\n")
        rc, output = _destroy_in(study, DESTROY_YES)
        assert rc == 0, output
        text = read_text(_receipt(study))
        for name in sent:
            assert name in text, name

    def test_recipient_files_named(self, tmp_path: Path) -> None:
        """The receipt names the recipient's own files, which pprl named."""
        study = tmp_path / "study"
        make_workspace(study, role="recipient")
        write_text(study / "merged.pprl", "the merged dataset\n")
        rc, output = _destroy_in(study, DESTROY_YES)
        assert rc == 0, output
        text = read_text(_receipt(study))
        for name in (
            "recipient.private_key.pprl",
            "outbox/coordinator/recipient.public_key.pprl",
            "merged.pprl",
        ):
            assert name in text, name

    def test_deletes(self, tmp_path: Path) -> None:
        """Every file in the workspace is deleted, but not what a link points to.

        Hidden files and files the user made are deleted too. What a symbolic
        link points to is not. The folder is left with the receipt in it. The
        receipt records the run, ending with its data line, which names the
        workspace's participant, project, bundle set and public key. Then it holds the
        workspace's log. It contains no patient data.
        """
        study, outside = self._full(tmp_path)
        marker = yaml.safe_load(read_text(study / "pprl-workspace.yml"))
        bundle_set = _pprl_file.read_header(study / "site_a.bundle.pprl")["bundle_set"]
        log = read_text(log_of(study))
        public = study / "outbox" / "coordinator" / "site_a.public_key.pprl"
        key = _locking.fingerprint(_locking.role_key(_pprl_file.read(public), "site"))
        rc, output = _destroy_in(tmp_path / "study", DESTROY_YES)
        assert rc == 0, output
        assert shows(msg.DESTROYED, output), output
        assert not style_problems(output, rejected=False), output
        receipt = _receipt(study)
        assert files_in(study) == [
            "outbox",
            "outbox/coordinator",
            _relative(receipt, study),
        ], "Only the receipt is left"
        assert files_in(outside) == ["keep.csv"], "A link's target is left alone"
        text = read_text(receipt)
        run, appendix = text.split("----- exit code 0 -----\n", 1)
        lines = run.splitlines()
        assert lines[0].startswith("===== ")
        assert lines[0].endswith(" · site_a · pprl destroy =====")
        shown = [line for line in lines[2:] if not line.startswith(msg.INFO_TAG)]
        body = Logged("\n".join(shown) + "\n")
        assert body == output, "The receipt is the run, with folder names withheld"
        assert appendix == f"\n{msg.DESTROY_RECEIPT_LOG}\n{log}", "Then the log"
        facts = _facts.read(lines)
        assert facts is not None, run
        assert facts["command"] == "destroy", facts
        assert facts["exit_code"] == 0, facts
        assert facts["project"] == marker["project"], facts
        assert facts["bundle_set"] == bundle_set, facts
        assert facts["participant"] == "site_a", facts
        assert facts["key_fingerprints"] == {"site": key}, facts
        assert self.SECRET_VALUE not in text, "No patient data"

    def test_participant_with_roles(self, tmp_path: Path) -> None:
        """A participant with several roles leaves one receipt, named for them.

        Its data line gives the fingerprint of each role's key, which is the
        key of that role in the public key file sent to the coordinator.
        """
        folder = invited_folder(tmp_path / "w", ("merge", "recipient"), "merge")
        rc, output = run_in(folder, ["init"])
        assert rc == 0, output
        public = _pprl_file.read(folder / "outbox/coordinator/merge.public_key.pprl")
        keys = {
            role: _locking.fingerprint(_locking.role_key(public, role))
            for role in ("merge", "recipient")
        }
        rc, output = _destroy_in(folder, DESTROY_YES)
        assert rc == 0, output
        assert _receipt(folder).name == "merge.receipt.txt", files_in(folder)
        run = read_text(_receipt(folder)).split(msg.DESTROY_RECEIPT_LOG, 1)[0]
        facts = _facts.read(run.splitlines())
        assert facts is not None, output
        assert facts["participant"] == "merge", facts
        assert facts["key_fingerprints"] == keys, facts

    def test_unknown_owner(self, tmp_path: Path) -> None:
        """If the marker cannot be read, the receipt's record knows no owner.

        Its data line still names the command, and the facts that the marker
        would have given are null.
        """
        study = _study(tmp_path)
        write_text(study / "pprl-workspace.yml", "workspace: [\n", replace=True)
        rc, output = _destroy_in(study, DESTROY_YES)
        assert rc == 0, output
        facts = _facts.read(read_text(_receipt(study)).splitlines())
        assert facts is not None, output
        assert facts["command"] == "destroy", facts
        for fact in ("participant", "project", "bundle_set", "key_fingerprints"):
            assert facts[fact] is None, (fact, facts)

    def test_log_not_utf8(self, tmp_path: Path) -> None:
        """A log saved in another encoding still lets the workspace be destroyed.

        Each byte that isn't UTF-8 shows in the receipt's copy of the log as
        U+FFFD, and the rest of the log is kept.
        """
        study = _study(tmp_path)
        log = log_of(study)
        before = read_text(log)
        edited = "café notes\n"
        with log.open("ab") as fh:
            fh.write(edited.encode("cp1252"))
        rc, output = _destroy_in(study, DESTROY_YES)
        assert rc == 0, output
        receipt = _receipt(study)
        assert files_in(study) == [
            "outbox",
            "outbox/coordinator",
            _relative(receipt, study),
        ], "Only the receipt is left"
        _, appendix = read_text(receipt).split("----- exit code 0 -----\n", 1)
        replaced = edited.replace("é", "�")
        expected = f"\n{msg.DESTROY_RECEIPT_LOG}\n{before}{replaced}"
        assert appendix == expected, appendix

    @pytest.mark.parametrize("damaged", [False, True])
    def test_order(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, damaged: bool
    ) -> None:
        """The private key is the first file deleted, and the marker the last.

        This holds even if the marker, which names the key's owner, is damaged.
        """
        study, _ = self._full(tmp_path)
        if damaged:
            write_text(study / "pprl-workspace.yml", "workspace: [\n", replace=True)
        order = []
        real = Path.unlink

        def unlink(path: Path, *, missing_ok: bool = False) -> None:
            if not path.name.startswith(".tmp."):  # The receipt, being written
                order.append(path.name)
            return real(path, missing_ok=missing_ok)

        monkeypatch.setattr(Path, "unlink", unlink)
        rc, output = _destroy_in(tmp_path / "study", DESTROY_YES)
        assert rc == 0, output
        assert order[0] == "site_a.private_key.pprl", order
        assert order[-1] == "pprl-workspace.yml", order
        assert order.count(order[-1]) == 1

    def test_partly(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """A file that can't be deleted is left and listed, and so is the marker.

        Everything else is deleted, and the receipt says so. Running pprl
        destroy again deletes the rest and keeps the first receipt.
        """
        study, _ = self._full(tmp_path)
        real = _destroy.remove

        def in_use(path: Path) -> None:
            if path.name == "patients.csv":
                raise PermissionError(13, "in use")
            real(path)

        monkeypatch.setattr(_destroy, "remove", in_use)
        rc, output = _destroy_in(tmp_path / "study", DESTROY_YES)
        assert rc == 1, output
        assert shows(msg.DESTROY_INCOMPLETE, output), output
        assert re.search(r"^ {7}patients\.csv +\d", output, re.MULTILINE), output
        assert not style_problems(output, rejected=True), output
        first = _receipt(study)
        left = [name for name in files_in(study) if (study / name).is_file()]
        assert left == [
            _relative(first, study),
            "patients.csv",
            "pprl-workspace.yml",
        ], left
        text = read_text(first)
        assert "exit code 1" in text, text
        assert "patients.csv" in text, text
        assert msg.DESTROY_RECEIPT_LOG in text, "The receipt holds the log"
        monkeypatch.setattr(_destroy, "remove", real)
        rc, output = _destroy_in(tmp_path / "study", DESTROY_YES)
        assert rc == 0, output
        assert first.name not in output, "The first receipt is not listed"
        second = first.with_name(first.name.replace(".txt", "_2.txt"))
        assert _receipts(study) == sorted([first, second]), files_in(study)

    def test_appeared(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """A file that appears after the listing is left and listed, with the marker.

        Running pprl destroy again deletes it, and then the marker.
        """
        study = _study(tmp_path)
        real = _destroy.remove

        def appear(path: Path) -> None:
            real(path)
            if path.name == "patients.csv":
                write_text(study / "late.csv", "person_id\n2\n")

        monkeypatch.setattr(_destroy, "remove", appear)
        rc, output = _destroy_in(study, DESTROY_YES)
        assert rc == 1, output
        assert shows(msg.DESTROY_INCOMPLETE, output), output
        assert "late.csv" in output, output
        first = _relative(_receipt(study), study)
        left = [name for name in files_in(study) if (study / name).is_file()]
        assert left == ["late.csv", first, "pprl-workspace.yml"], left
        monkeypatch.setattr(_destroy, "remove", real)
        rc, output = _destroy_in(study, DESTROY_YES)
        assert rc == 0, output
        assert not (study / "pprl-workspace.yml").exists(), files_in(study)

    def test_marker_in_use(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A marker that can't be deleted is left and listed, once all else is gone."""
        study = _study(tmp_path)
        real = Path.unlink

        def unlink(path: Path, *, missing_ok: bool = False) -> None:
            if path.name == "pprl-workspace.yml":
                raise PermissionError(13, "in use")
            real(path, missing_ok=missing_ok)

        monkeypatch.setattr(Path, "unlink", unlink)
        rc, output = _destroy_in(study, DESTROY_YES)
        assert rc == 1, output
        assert shows(msg.DESTROY_INCOMPLETE, output), output
        assert "pprl-workspace.yml" in output, output
        left = [name for name in files_in(study) if (study / name).is_file()]
        assert left == [_relative(_receipt(study), study), "pprl-workspace.yml"], left

    def test_receipt_names(self, tmp_path: Path) -> None:
        """A receipt already in the folder is never overwritten or deleted.

        The new receipt gets a number.
        """
        study = _study(tmp_path)
        rc, output = _destroy_in(study, DESTROY_YES)
        assert rc == 0, output
        earlier = _receipt(study)
        make_workspace(study)
        rc, output = _destroy_in(study, DESTROY_YES)
        assert rc == 0, output
        second = earlier.with_name(earlier.name.replace(".txt", "_2.txt"))
        assert _receipts(study) == sorted([earlier, second]), files_in(study)
        assert earlier.name == "site_a.receipt.txt", earlier.name


def _unchanged(study: Path, before: list[str]) -> bool:
    """Tell whether nothing was deleted: the files are unchanged, with no receipt."""
    return files_in(study) == before


_POSIX_USER = os.name == "posix" and os.geteuid() != 0  # Permissions apply (not root)


class TestWhatItCan:
    """When pprl destroy can delete only some files."""

    @pytest.mark.skipif(not _POSIX_USER, reason="needs POSIX permissions")
    def test_blocked(self, tmp_path: Path) -> None:
        """Files in a folder the user may not change are left in place and listed.

        Everything else is deleted.
        """
        study = _study(tmp_path)
        (study / "tables").chmod(0o555)
        try:
            rc, output = _destroy_in(tmp_path / "study", DESTROY_YES)
        finally:
            (study / "tables").chmod(0o755)
        assert rc == 1, output
        assert shows(msg.DESTROY_INCOMPLETE, output), output
        assert "tables/scores.csv" in output, output
        left = [name for name in files_in(study) if (study / name).is_file()]
        receipt = _relative(_receipt(study), study)
        assert left == [receipt, "pprl-workspace.yml", "tables/scores.csv"], left

    @pytest.mark.parametrize("role", ["site", "coordinator"])
    def test_receipt_unwritable(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, role: str
    ) -> None:
        """If the receipt cannot be written, nothing is deleted.

        Nor is anything left behind: a coordinator's workspace has no outbox
        until pprl destroy makes one for the receipt, and removes it again.
        """
        study = _study(tmp_path, role)
        before = files_in(study)

        def full(*_: object, **__: object) -> Never:
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(_destroy, "write_text", full)
        rc, output = _destroy_in(study, DESTROY_YES)
        assert rc == 1, output
        assert shows(msg.DESTROY_RECEIPT_FAILED, output), output
        assert _unchanged(study, before), files_in(study)

    def test_read_only_file(self, tmp_path: Path) -> None:
        """A read-only file is deleted like any other."""
        study = _study(tmp_path)
        (study / "patients.csv").chmod(0o444)
        rc, output = _destroy_in(tmp_path / "study", DESTROY_YES)
        assert rc == 0, output
        assert files_in(study) == [
            "outbox",
            "outbox/coordinator",
            _relative(_receipt(study), study),
        ]
