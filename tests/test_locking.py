"""Test locking the secret to public keys, and how commands use the keys.

These tests cover what pprl init, secrets and hash do with the keys. The
secret never sits unencrypted in a file, the coordinator keeps no copy, and
a site's secret file unlocks only with that site's private key. They also
cover the merged dataset file, which opens only with the private key of the
site it is for, and only as it was written.
"""

import json
import shutil
import struct
import zlib
from typing import TYPE_CHECKING

import pandas as pd
import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.hpke import AEAD, KDF, KEM, Suite
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from pprl import _locking, _pprl_file, _workspace
from pprl import _messages as msg
from pprl._inputs import SECRET_LENGTH
from pprl._io import read_strings_csv, read_text, write_csv_frame, write_text
from pprl._pprl_file import PprlFileError, Spooled
from pprl._shared import PERSON_KEY, Member
from tests.commands import DESTROY_YES
from tests.helpers import (
    SITE_TABLES,
    SITES,
    SYNTH_SECRET,
    TEST_PROJECT,
    TEST_SET,
    coordinator_workspace,
    log_of,
    make_workspace,
    members,
    provenance,
    rewrite_header,
    run_in,
    sent_hashes,
    shows,
    synthesize_patients,
    write_again,
    write_linkage,
)
from tests.test_usability import style_problems

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pprl._pprl_file import PprlFile
    from pprl._wording import Message

pytestmark = pytest.mark.security

# The id of a different project, or of a different bundle set.
OTHER_ID = "11111111-1111-4111-8111-111111111111"


def _key_pair(folder: Path, site: str = "site_a") -> tuple[PprlFile, PprlFile]:
    """Make a new key pair for ``site`` in ``folder``, as PprlFiles.

    Return (private, public).
    """
    private, public = (
        folder / f"{site}.private_key.pprl",
        folder / f"{site}.public_key.pprl",
    )
    _locking.write_key_pair(private, public, provenance(site))
    return _pprl_file.read(private), _pprl_file.read(public)


def _secret_file(
    folder: Path, public: PprlFile, secret: str = SYNTH_SECRET, site: str = "site_a"
) -> PprlFile:
    """Make a secret file for ``site`` in ``folder``, locked to ``public``.

    Return it as a PprlFile.
    """
    path = folder / f"{site}.secret.pprl"
    _pprl_file.write(
        path,
        "secret",
        {Member.KEY: _locking.lock(secret, public)},
        provenance=provenance(site),
    )
    return _pprl_file.read(path)


class TestLocking:
    """Locking the secret to a public key."""

    def test_unlocks(self, tmp_path: Path) -> None:
        """A secret locked to a public key unlocks with its private key."""
        private, public = _key_pair(tmp_path)
        locked = _secret_file(tmp_path, public)
        assert _locking.unlock(locked, private) == SYNTH_SECRET

    def test_never_in_the_clear(self, tmp_path: Path) -> None:
        """No key file holds the secret, and the locked secret differs each time.

        This way two sites' files reveal nothing about each other.
        """
        _, public = _key_pair(tmp_path)
        first, second = (_locking.lock(SYNTH_SECRET, public) for _ in range(2))
        assert SYNTH_SECRET not in str(first)
        assert SYNTH_SECRET.encode().hex() not in str(first)
        assert first["locked"] != second["locked"], "A new key each time"

    def test_private_key_only_in_its_file(self, tmp_path: Path) -> None:
        """The public key file holds no private key."""
        private, public = _key_pair(tmp_path)
        assert set(public.members[Member.KEY]) == {"public"}
        assert set(private.members[Member.KEY]) == {"private"}
        value = private.members[Member.KEY]["private"]
        assert value not in (tmp_path / "site_a.public_key.pprl").read_bytes().hex()

    def test_other_key(self, tmp_path: Path) -> None:
        """A different key pair's private key does not unlock the secret."""
        _, public = _key_pair(tmp_path)
        locked = _secret_file(tmp_path, public)
        other, _ = _key_pair(tmp_path, "site_b")
        with pytest.raises(PprlFileError) as problem:
            _locking.unlock(locked, other)
        assert shows(msg.SECRET_OTHER_KEY, str(problem.value))

    @pytest.mark.parametrize(
        "changes",
        [{"site": "site_b"}, {"project": OTHER_ID}, {"set": OTHER_ID}],
        ids=["site", "project", "set"],
    )
    def test_header_authenticated(self, tmp_path: Path, changes: dict) -> None:
        """A locked secret passed off as someone else's does not unlock.

        This covers passing it off as another site's, project's or bundle set's.
        """
        private, public = _key_pair(tmp_path)
        path = _secret_file(tmp_path, public).path
        rewrite_header(path, **changes)
        with pytest.raises(PprlFileError) as problem:
            _locking.unlock(_pprl_file.read(path), private)
        assert shows(msg.SECRET_OTHER_KEY, str(problem.value))

    @pytest.mark.parametrize(
        "position", [0, -1], ids=["the sender's key", "the encrypted secret"]
    )
    def test_changed(self, tmp_path: Path, position: int) -> None:
        """A locked secret with any part changed does not unlock."""
        private, public = _key_pair(tmp_path)
        secret_file = _secret_file(tmp_path, public)
        locked = bytearray.fromhex(secret_file.members[Member.KEY]["locked"])
        locked[position] ^= 1
        member = {"locked": locked.hex()}
        write_again(secret_file.path, {Member.KEY: member}, secret_file.header)
        with pytest.raises(PprlFileError) as problem:
            _locking.unlock(_pprl_file.read(secret_file.path), private)
        assert shows(msg.SECRET_OTHER_KEY, str(problem.value))

    def test_cut_short(self, tmp_path: Path) -> None:
        """A locked secret too short to hold a key does not unlock."""
        private, public = _key_pair(tmp_path)
        secret_file = _secret_file(tmp_path, public)
        secret_file.members[Member.KEY] = {"locked": "00"}
        with pytest.raises(PprlFileError) as problem:
            _locking.unlock(secret_file, private)
        assert shows(msg.SECRET_OTHER_KEY, str(problem.value))

    def test_standard_hpke(self, tmp_path: Path) -> None:
        """A locked secret is standard HPKE, which any implementation can open.

        It uses HPKE with X25519, HKDF-SHA256 and AES-256-GCM, given the file's
        ``info``.
        """
        private, public = _key_pair(tmp_path)
        secret_file = _secret_file(tmp_path, public)
        key = X25519PrivateKey.from_private_bytes(
            bytes.fromhex(private.members[Member.KEY]["private"])
        )
        opened = Suite(KEM.X25519, KDF.HKDF_SHA256, AEAD.AES_256_GCM).decrypt(
            bytes.fromhex(secret_file.members[Member.KEY]["locked"]),
            key,
            info=_locking._info(secret_file.header),
        )
        assert opened.decode("ascii") == SYNTH_SECRET

    @pytest.mark.parametrize(
        "value", ["not hexadecimal", "00", "00" * 32, None, 7], ids=str
    )
    def test_unusable_public_key(self, tmp_path: Path, value: bytes) -> None:
        """A public key file that holds no usable key counts as damaged.

        The key may be too short, not a key at all, or a point that every key
        exchange would agree on.
        """
        _, public = _key_pair(tmp_path)
        public.members[Member.KEY] = {"public": value}
        with pytest.raises(PprlFileError) as problem:
            _locking.lock(SYNTH_SECRET, public)
        assert shows(msg.FILE_DAMAGED, str(problem.value))

    @pytest.mark.parametrize("value", ["not hexadecimal", "00", None], ids=str)
    def test_unusable_private_key(self, tmp_path: Path, value: bytes) -> None:
        """A private key file that holds no usable key counts as damaged."""
        private, public = _key_pair(tmp_path)
        locked = _secret_file(tmp_path, public)
        private.members[Member.KEY] = {"private": value}
        with pytest.raises(PprlFileError) as problem:
            _locking.unlock(locked, private)
        assert shows(msg.FILE_DAMAGED, str(problem.value))


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Start a project, and return the coordinator's folder.

    The project has the coordinator's workspace with its bundles, and each
    site's workspace, made with pprl init. Each site's public key is saved
    in the coordinator's workspace.
    """
    coordinator = tmp_path / "coordinator"
    coordinator_workspace(coordinator)
    for site in SITES:
        _site_workspace(tmp_path, site)
        shutil.copy(
            tmp_path / site / "outbox" / "coordinator" / f"{site}.public_key.pprl",
            coordinator,
        )
    return coordinator


def _site_workspace(root: Path, site: str, name: str | None = None) -> Path:
    """Make the workspace for ``site`` in a new folder under ``root``.

    Make it as pprl init does, from the bundle in the coordinator's outbox.
    """
    folder = root / (name or site)
    folder.mkdir()
    shutil.copy(root / "coordinator" / "outbox" / site / f"{site}.pprl", folder)
    rc, output = run_in(folder, ["init"])
    assert rc == 0, output
    return folder


def _received(coordinator: Path, site: str) -> Path:
    """Copy ``site``'s secret file from the coordinator's outbox into its workspace.

    Return the site's workspace.
    """
    folder = coordinator.parent / site
    shutil.copy(coordinator / "outbox" / site / f"{site}.secret.pprl", folder)
    return folder


def _unlocked(folder: Path, site: str) -> str:
    """Unlock the secret in ``site``'s workspace ``folder``."""
    return _locking.unlock(
        _pprl_file.read(folder / f"{site}.secret.pprl"),
        _pprl_file.read(folder / f"{site}.private_key.pprl"),
    )


def _ready_to_hash(folder: Path, site: str = "site_a") -> None:
    """Make ``site``'s workspace ``folder`` ready to hash, as if clean had run.

    The files belong to the bundle set named in the workspace's own marker.
    Tests of hash use this.
    """
    marker = _workspace.read(folder)
    assert (
        synthesize_patients(folder, n=5, site=site, output="clean.staged.pprl", seed=1)
        == 0
    )
    staged = folder / "clean.staged.pprl"
    rewrite_header(staged, project=marker.project, set=marker.bundle_set)
    staged.rename(folder / f"{site}.clean.pprl")


class TestInit:
    """The key pair pprl init makes for a site."""

    def test_key_pair(self, tmp_path: Path) -> None:
        """A site's pprl init keeps the private key and sends the public key.

        It keeps the private key in the workspace and puts the public key in
        the outbox. It neither shows nor logs either key.
        """
        coordinator = tmp_path / "coordinator"
        coordinator_workspace(coordinator)
        folder = _site_workspace(tmp_path, "site_a")
        private = _pprl_file.read(folder / "site_a.private_key.pprl", "private_key")
        public = _pprl_file.read(
            folder / "outbox" / "coordinator" / "site_a.public_key.pprl", "public_key"
        )
        marker = _workspace.read(folder)
        for pprl_file in (private, public):
            assert pprl_file.header["site"] == "site_a"
            assert pprl_file.header["project"] == marker.project
            assert pprl_file.header["set"] == marker.bundle_set
        assert [p.name for p in (folder / "outbox").iterdir()] == ["coordinator"]
        assert [p.name for p in (folder / "outbox" / "coordinator").iterdir()] == [
            "site_a.public_key.pprl"
        ]
        log = read_text(log_of(folder))
        assert private.members[Member.KEY]["private"] not in log
        assert public.members[Member.KEY]["public"] not in log

    def test_new_pair_each_workspace(self, tmp_path: Path) -> None:
        """Each workspace has its own key pair, even for the same site."""
        coordinator_workspace(tmp_path / "coordinator")
        first = _site_workspace(tmp_path, "site_a")
        second = _site_workspace(tmp_path, "site_a", "again")
        keys = [
            _pprl_file.read(
                f / "outbox" / "coordinator" / "site_a.public_key.pprl"
            ).members[Member.KEY]
            for f in (first, second)
        ]
        assert keys[0] != keys[1]

    def test_agents_have_no_keys(self, tmp_path: Path) -> None:
        """Only a site has a key pair."""
        coordinator_workspace(tmp_path / "coordinator")
        folder = tmp_path / "integration"
        folder.mkdir()
        shutil.copy(
            tmp_path / "coordinator/outbox/integration/integration.pprl", folder
        )
        rc, output = run_in(folder, ["init"])
        assert rc == 0, output
        assert not (folder / "outbox").exists()
        assert [p.name for p in folder.glob("*.pprl")] == ["integration.pprl"]

    def test_inspect_shows_no_key(self, tmp_path: Path) -> None:
        """Pprl inspect names what a key file holds, but never shows it."""
        coordinator_workspace(tmp_path / "coordinator")
        folder = _site_workspace(tmp_path, "site_a")
        private = _pprl_file.read(folder / "site_a.private_key.pprl")
        rc, output = run_in(folder, ["inspect", "site_a.private_key.pprl"])
        assert rc == 0, output
        assert msg.FILE_KINDS["private_key"] in output, output
        assert private.members[Member.KEY]["private"] not in output

    def test_key_there_already(self, tmp_path: Path) -> None:
        """Init stops in a folder that already holds a public key.

        It makes no workspace.
        """
        coordinator_workspace(tmp_path / "coordinator")
        folder = tmp_path / "site_a"
        (folder / "outbox").mkdir(parents=True)
        write_text(
            folder / "outbox" / "coordinator" / "site_a.public_key.pprl", "left here"
        )
        shutil.copy(tmp_path / "coordinator/outbox/site_a/site_a.pprl", folder)
        rc, output = run_in(folder, ["init"])
        assert rc == 1, output
        assert shows(msg.OUTPUT_EXISTS, output), output
        assert not _workspace.is_workspace(folder)
        assert not (folder / "site_a.private_key.pprl").exists()


def _secrets_refused(project: Path, says: Message | None = None) -> str:
    """Run pprl secrets in ``project``, and check that it is refused.

    The output shows ``says``, if given, and follows the rules for messages.
    No secret file is written. Return the output.
    """
    before = sorted((project / "outbox").glob("*/*.secret.pprl"))
    rc, output = run_in(project, ["secrets"])
    assert rc == 1, output
    if says is not None:
        assert shows(says, output), output
    assert not style_problems(output, rejected=True), output
    assert sorted((project / "outbox").glob("*/*.secret.pprl")) == before, (
        "A refused run writes no secret file"
    )
    return output


class TestSecrets:
    """The secret files pprl secrets writes."""

    def test_one_secret_for_every_site(self, project: Path) -> None:
        """Pprl secrets locks one new secret to each site's key.

        Each site unlocks the same secret, in pprl's own format. No other
        site's key opens a site's file.
        """
        rc, output = run_in(project, ["secrets"])
        assert rc == 0, output
        assert shows(msg.WROTE_SECRETS, output), output
        secrets = {_unlocked(_received(project, site), site) for site in SITES}
        assert len(secrets) == 1
        [secret] = secrets
        assert len(secret) == SECRET_LENGTH
        assert int(secret, 16) >= 0
        with pytest.raises(PprlFileError):
            _locking.unlock(
                _pprl_file.read(project.parent / "site_a" / "site_a.secret.pprl"),
                _pprl_file.read(project.parent / "site_b" / "site_b.private_key.pprl"),
            )

    def test_keeps_no_copy(self, project: Path) -> None:
        """The coordinator's workspace keeps no copy of the secret.

        The secret is in none of its files and no bundle. Nothing shown or
        logged contains it.
        """
        rc, output = run_in(project, ["secrets"])
        assert rc == 0, output
        secret = _unlocked(_received(project, "site_a"), "site_a")
        assert secret not in output
        for path in project.rglob("*"):
            if not path.is_file():
                continue
            assert secret.encode() not in path.read_bytes(), path
            if path.suffix == ".pprl":
                pprl_file = _pprl_file.read(path)
                assert secret not in str(pprl_file.header), path
                assert secret not in str(pprl_file.members), path
        for bundle in (project / "outbox").glob("site_?/site_?.pprl"):
            settings = _pprl_file.read(bundle).members["settings"]
            assert "secret" not in settings, bundle

    def test_never_replaces(self, project: Path) -> None:
        """An existing secret file stops pprl secrets.

        This prevents a site from being left with a secret that another site
        doesn't have. Once the file is deleted, a new secret is made.
        """
        rc, output = run_in(project, ["secrets"])
        assert rc == 0, output
        first = _unlocked(_received(project, "site_a"), "site_a")
        before = (project / "outbox" / "site_a" / "site_a.secret.pprl").read_bytes()
        _secrets_refused(project, msg.SECRET_EXISTS)
        assert (
            project / "outbox" / "site_a" / "site_a.secret.pprl"
        ).read_bytes() == before
        for path in (project / "outbox").glob("*/*.secret.pprl"):
            path.unlink()
        rc, output = run_in(project, ["secrets"])
        assert rc == 0, output
        (project.parent / "site_a" / "site_a.secret.pprl").unlink()
        assert _unlocked(_received(project, "site_a"), "site_a") != first

    def test_needs_every_key(self, project: Path) -> None:
        """A missing public key stops it, names the file, and writes nothing."""
        (project / "site_b.public_key.pprl").unlink()
        output = _secrets_refused(project, msg.FILE_NOT_FOUND)
        assert "site_b.public_key.pprl" in output

    def test_other_project(self, project: Path) -> None:
        """A public key from another project is refused."""
        rewrite_header(project / "site_b.public_key.pprl", project=OTHER_ID)
        _secrets_refused(project, msg.FILE_OTHER_PROJECT)

    def test_other_site(self, project: Path) -> None:
        """One site's public key under another site's name is refused."""
        path = project / "site_b.public_key.pprl"
        path.unlink()
        shutil.copy(project / "site_a.public_key.pprl", path)
        _secrets_refused(project, msg.FILE_OF_OTHER_SITE)

    def test_private_key_is_not_a_public_key(self, project: Path) -> None:
        """A private key sent by mistake is refused as a private key, not used."""
        path = project / "site_b.public_key.pprl"
        path.unlink()
        shutil.copy(project.parent / "site_b" / "site_b.private_key.pprl", path)
        output = _secrets_refused(project, msg.FILE_OTHER_KIND)
        assert msg.FILE_KINDS["private_key"] in output, output

    def test_several_bundle_sets(self, project: Path) -> None:
        """Keys from different bundle sets are refused."""
        rewrite_header(project / "site_b.public_key.pprl", set=OTHER_ID)
        _secrets_refused(project, msg.KEYS_OF_SEVERAL_SETS)

    def test_unusable_key(self, project: Path) -> None:
        """A public key file that holds no usable key is refused as damaged."""
        path = project / "site_b.public_key.pprl"
        key = _pprl_file.read(path)
        write_again(path, {Member.KEY: {"public": "00"}}, key.header)
        _secrets_refused(project, msg.FILE_DAMAGED)

    def test_no_project_settings(self, tmp_path: Path) -> None:
        """Without project.yml it stops, because it can't know the sites."""
        make_workspace(tmp_path, role="coordinator")
        _secrets_refused(tmp_path)


def _ready_to_pack(folder: Path, site: str = "site_a") -> None:
    """Make ``site``'s workspace ``folder``, ready for pprl pack.

    Select, clean and hash run there, and the site's linkage file is written
    as if no other site's records were linked (see write_linkage).
    """
    make_workspace(folder, site=site, tables=SITE_TABLES)
    write_text(
        folder / "patients.csv",
        "person_id,name,city,state,zip,dob\n"
        + "".join(f"{i},Pat {i},Boston,MA,02101,1990-01-0{i}\n" for i in range(1, 6)),
    )
    write_text(
        folder / "tables" / "scores.csv",
        "person_id,score\n" + "".join(f"{i},{i}\n" for i in range(1, 6)),
    )
    for command in ("select", "clean", "hash"):
        rc, output = run_in(folder, [command])
        assert rc == 0, output
    write_linkage(folder)


def _pack_refused(folder: Path, says: Message) -> str:
    """Run pprl pack in ``folder``, and check that it is refused.

    The output shows ``says``, and no tables file is written. Return the
    output.
    """
    rc, output = run_in(folder, ["pack"])
    assert rc == 1, output
    assert shows(says, output), output
    assert not shows(msg.UNEXPECTED, output), output
    assert not (folder / "outbox" / "integration" / "site_a.tables.pprl").exists()
    return output


class TestPack:
    """The site's public key, which pprl pack writes into its tables file."""

    def test_public_key_in_tables(self, tmp_path: Path) -> None:
        """The tables file holds the site's public key, and not its private key.

        The key is the one in the public key file that init wrote.
        """
        _ready_to_pack(tmp_path)
        rc, output = run_in(tmp_path, ["pack"])
        assert rc == 0, output
        packed = tmp_path / "outbox" / "integration" / "site_a.tables.pprl"
        tables = _pprl_file.read(packed)
        public = tmp_path / "outbox" / "coordinator" / "site_a.public_key.pprl"
        assert (
            tables.members[Member.PUBLIC_KEY]
            == _pprl_file.read(public).members[Member.KEY]
        )
        private = _pprl_file.read(tmp_path / "site_a.private_key.pprl")
        assert private.members[Member.KEY]["private"] not in str(tables.members)
        assert set(tables.members) == {Member.PUBLIC_KEY, "scores"}

    def test_person_keys(self, tmp_path: Path) -> None:
        """A linked person's rows get the same person key at each site.

        Every other person's rows get a key of their own, which matches no
        other person's, at either site. No row keeps its study_id.
        """
        folders = {site: tmp_path / site for site in SITES}
        for site, folder in folders.items():
            _ready_to_pack(folder, site)
        hashes = [sent_hashes(folder) for folder in folders.values()]
        shared = _locking.group_ids(1)[0]
        for folder in folders.values():
            site = folder.name
            study_ids = members(folder / f"{site}.clean.pprl", "study_ids")
            of_person = dict(
                zip(study_ids["person_id"], study_ids["study_id"], strict=True)
            )
            (folder / f"{site}.linkage.pprl").unlink()  # Linked with the other site
            write_linkage(folder, {of_person["1"]: shared}, hashes)
            rc, output = run_in(folder, ["pack"])
            assert rc == 0, output
        keys = {}
        for site, folder in folders.items():
            scores = members(
                folder / "outbox" / "integration" / f"{site}.tables.pprl", "scores"
            )
            assert list(scores.columns) == [PERSON_KEY, "score"]
            assert list(scores[PERSON_KEY]) == sorted(scores[PERSON_KEY]), (
                "In key order"
            )
            keys[site] = dict(zip(scores["score"], scores[PERSON_KEY], strict=True))
        assert keys["site_a"]["1"] == keys["site_b"]["1"], "The linked person"
        others = [
            k for found in keys.values() for score, k in found.items() if score != "1"
        ]
        assert len(set(others)) == len(others) == 8, "Everyone else apart"
        assert keys["site_a"]["1"] not in others

    def test_key_without_public_key_file(self, tmp_path: Path) -> None:
        """Pack derives the key from the private key, so the public key file may go."""
        _ready_to_pack(tmp_path)
        public = tmp_path / "outbox" / "coordinator" / "site_a.public_key.pprl"
        expected = _pprl_file.read(public).members[Member.KEY]
        public.unlink()
        rc, output = run_in(tmp_path, ["pack"])
        assert rc == 0, output
        packed = tmp_path / "outbox" / "integration" / "site_a.tables.pprl"
        assert _pprl_file.read(packed).members[Member.PUBLIC_KEY] == expected

    def test_lost_private_key(self, tmp_path: Path) -> None:
        """Without the private key, pack stops and names the missing file."""
        _ready_to_pack(tmp_path)
        (tmp_path / "site_a.private_key.pprl").unlink()
        output = _pack_refused(tmp_path, msg.FILE_NOT_FOUND)
        assert "site_a.private_key.pprl" in output, output

    def test_unusable_private_key(self, tmp_path: Path) -> None:
        """A private key file that holds no usable key is refused as damaged."""
        _ready_to_pack(tmp_path)
        path = tmp_path / "site_a.private_key.pprl"
        write_again(path, {Member.KEY: {"private": "00"}}, _pprl_file.read(path).header)
        output = _pack_refused(tmp_path, msg.FILE_DAMAGED)
        assert "site_a.private_key.pprl" in output, output

    def test_damaged_private_key(self, tmp_path: Path) -> None:
        """A private key file cut short is refused as damaged."""
        _ready_to_pack(tmp_path)
        path = tmp_path / "site_a.private_key.pprl"
        path.write_bytes(path.read_bytes()[:-8])
        _pack_refused(tmp_path, msg.FILE_DAMAGED)


# The project and bundle set that a person key's key is bound to.
_OF = {"project": TEST_PROJECT, "set": TEST_SET}


class TestPersonKeys:
    """Group ids, and the person keys made from them with the secret."""

    def test_same_key(self) -> None:
        """The same secret, project and bundle set give the same key."""
        first = _locking.rekeying_key(SYNTH_SECRET, _OF)
        assert first == _locking.rekeying_key(SYNTH_SECRET, dict(_OF))
        assert len(first) == 32

    @pytest.mark.parametrize(
        "changes",
        [{"secret": "f" * 64}, {"project": OTHER_ID}, {"set": OTHER_ID}],
        ids=["secret", "project", "set"],
    )
    def test_other_key(self, changes: dict) -> None:
        """Another secret, project or bundle set gives another key."""
        of = _OF | {k: v for k, v in changes.items() if k != "secret"}
        secret = changes.get("secret", SYNTH_SECRET)
        assert _locking.rekeying_key(secret, of) != _locking.rekeying_key(
            SYNTH_SECRET, _OF
        )

    def test_own_label(self) -> None:
        """The key's label keeps it apart from any other key made from the secret.

        The same derivation without the label, or with the label of the
        locked secret, gives another key.
        """
        key = _locking.rekeying_key(SYNTH_SECRET, _OF)
        fields = json.dumps(_OF, sort_keys=True).encode("utf-8")
        for label in (b"", b"pprl secret 1 ", b"pprl merged 1 "):
            other = HKDF(
                algorithm=SHA256(), length=32, salt=None, info=label + fields
            ).derive(SYNTH_SECRET.encode("ascii"))
            assert other != key, label
        assert key.hex() not in SYNTH_SECRET
        assert SYNTH_SECRET not in key.hex()

    def test_person_key(self) -> None:
        """A group id has one person key under a key, and other ids have others."""
        key = _locking.rekeying_key(SYNTH_SECRET, _OF)
        other = _locking.rekeying_key("f" * 64, _OF)
        ids = _locking.group_ids(3)
        keys = [_locking.person_key(key, group) for group in ids]
        assert keys == [_locking.person_key(key, group) for group in ids]
        assert len(set(keys)) == 3
        assert _locking.person_key(other, ids[0]) != keys[0]
        assert all(group not in found for group, found in zip(ids, keys, strict=True))

    def test_group_ids_distinct(self) -> None:
        """Group ids are distinct, 128 random bits each, and differ on every draw."""
        ids = _locking.group_ids(10_000)
        assert len(set(ids)) == len(ids)
        assert all(len(bytes.fromhex(group)) == 16 for group in ids)
        assert set(ids).isdisjoint(_locking.group_ids(10_000))


class TestHash:
    """Pprl hash, with the secret it unlocks."""

    def test_hashes_with_the_secret(self, project: Path) -> None:
        """Pprl hash unlocks the secret and hashes with it.

        Two sites' hashes of one person agree, because they share one secret.
        """
        rc, output = run_in(project, ["secrets"])
        assert rc == 0, output
        hashes = []
        for site in SITES:
            folder = _received(project, site)
            _ready_to_hash(folder, site)
            rc, output = run_in(folder, ["hash"])
            assert rc == 0, output
            assert shows(msg.WROTE_HASHES, output), output
            path = folder / "outbox" / "integration" / f"{site}.hashes.pprl"
            hashes.append(_pprl_file.read(path).members[Member.HASHES])
            secret = _unlocked(folder, site)
            assert secret not in output
            assert secret not in read_text(log_of(folder))
        assert hashes[0].equals(hashes[1]), "The same seed: the same people"

    def test_no_secret_file(self, project: Path) -> None:
        """Hash stops without the secret file and writes nothing."""
        folder = project.parent / "site_a"
        _ready_to_hash(folder)
        rc, output = run_in(folder, ["hash"])
        assert rc == 1, output
        assert shows(msg.FILE_NOT_FOUND, output), output
        assert "site_a.secret.pprl" in output, output
        assert not (folder / "outbox" / "integration" / "site_a.hashes.pprl").exists()

    def test_wrong_sites_file(self, project: Path) -> None:
        """Another site's secret file, under this site's name, is refused."""
        rc, output = run_in(project, ["secrets"])
        assert rc == 0, output
        folder = project.parent / "site_a"
        _ready_to_hash(folder)
        shutil.copy(
            project / "outbox" / "site_b" / "site_b.secret.pprl",
            folder / "site_a.secret.pprl",
        )
        rc, output = run_in(folder, ["hash"])
        assert rc == 1, output
        assert shows(msg.FILE_OF_OTHER_SITE, output), output
        assert not (folder / "outbox" / "integration" / "site_a.hashes.pprl").exists()

    def test_damaged_file(self, project: Path) -> None:
        """A secret file cut short is refused as damaged."""
        rc, output = run_in(project, ["secrets"])
        assert rc == 0, output
        folder = _received(project, "site_a")
        _ready_to_hash(folder)
        path = folder / "site_a.secret.pprl"
        path.write_bytes(path.read_bytes()[:-8])
        rc, output = run_in(folder, ["hash"])
        assert rc == 1, output
        assert shows(msg.FILE_DAMAGED, output), output
        assert not (folder / "outbox" / "integration" / "site_a.hashes.pprl").exists()

    def test_lost_private_key(self, project: Path) -> None:
        """Without the private key, hash stops and names the missing file."""
        rc, output = run_in(project, ["secrets"])
        assert rc == 0, output
        folder = _received(project, "site_a")
        _ready_to_hash(folder)
        (folder / "site_a.private_key.pprl").unlink()
        rc, output = run_in(folder, ["hash"])
        assert rc == 1, output
        assert shows(msg.FILE_NOT_FOUND, output), output
        assert "site_a.private_key.pprl" in output, output

    def test_destroyed_workspace(self, project: Path) -> None:
        """Destroying a workspace deletes its private key.

        The site's secret file, if kept elsewhere, does not unlock in a new
        workspace. pprl says what to do, and hashes nothing.
        """
        rc, output = run_in(project, ["secrets"])
        assert rc == 0, output
        folder = project.parent / "site_a"
        rc, output = run_in(folder, ["destroy"], DESTROY_YES)
        assert rc == 0, output
        assert not (folder / "site_a.private_key.pprl").exists()
        rc, output = run_in(folder, ["hash"])
        assert rc == 1, output
        new = _site_workspace(project.parent, "site_a", "new")
        _ready_to_hash(new)
        shutil.copy(project / "outbox" / "site_a" / "site_a.secret.pprl", new)
        rc, output = run_in(new, ["hash"])
        assert rc == 1, output
        assert shows(msg.SECRET_OTHER_KEY, output), output
        assert not (new / "outbox" / "integration" / "site_a.hashes.pprl").exists()


# The tables of a test's merged dataset file, in order. Each is long enough to
# take several chunks once chunks are small (see TestMerged).
MERGED_TABLES = {
    "person": pd.DataFrame(
        {
            "person_id": [str(i) for i in range(37)],
            "note": [f"{i * 2654435761 % 2**32:08x}, b\nc" for i in range(37)],
        }
    ),
    "visit": pd.DataFrame(
        {
            "person_id": [str(i % 37) for i in range(53)],
            "visit_date": [f"2026-01-{1 + i % 28:02}" for i in range(53)],
        }
    ),
    "empty": pd.DataFrame({"person_id": []}, dtype=str),
}
# What the merged dataset file is made from, as its header records it.
TABLES_INPUT = {"kind": "tables", "id": OTHER_ID, "site": "site_b", "inputs": []}
_LENGTH = struct.Struct(">Q")
# How long each chunk is, in the tests of a merged dataset file, before and
# after it is encrypted.
SMALL_CHUNK = 64
SEALED_CHUNK = SMALL_CHUNK + 16


def _tables_file(folder: Path, public: PprlFile, site: str = "site_a") -> PprlFile:
    """Write ``site``'s tables file in ``folder``, holding only the key in ``public``.

    Return it as a PprlFile. Merge reads a site's public key from there.
    """
    path = folder / f"{site}.tables.pprl"
    _pprl_file.write(
        path,
        "tables",
        {Member.PUBLIC_KEY: public.members[Member.KEY]},
        provenance=provenance(site),
    )
    return _pprl_file.read(path)


def _merged(folder: Path, site: str = "site_a", miscount: int = 0) -> Path:
    """Write a merged dataset file of MERGED_TABLES for ``site`` in ``folder``.

    Lock it to ``site``'s public key, as its tables file holds it, from the
    key pair already in ``folder``. ``miscount`` is added to the rows that
    the file seals for its first table. Return the file's path.
    """
    tables_path = folder / f"{site}.tables.pprl"
    if tables_path.exists():
        tables_file = _pprl_file.read(tables_path)
    else:
        public = _pprl_file.read(folder / f"{site}.public_key.pprl")
        tables_file = _tables_file(folder, public, site)
    compressed = {}
    for place, (name, frame) in enumerate(MERGED_TABLES.items()):
        table = folder / f"{name}.csv"
        write_csv_frame(frame, table)
        rows = len(frame) + (miscount if place == 0 else 0)
        compressed[name] = _locking.compress(
            Spooled(table, rows, list(frame.columns)), folder / f"{name}.csv.z"
        )
    path = folder / f"{site}.merged.pprl"
    _locking.write_merged(
        path,
        compressed,
        tables_file,
        provenance=provenance(site),
        inputs=[TABLES_INPUT],
    )
    return path


def _parts(path: Path) -> tuple[bytes, dict, list[bytes]]:
    """Split the pprl file at ``path`` into its first line, header and members."""
    first, _newline, compressed = path.read_bytes().partition(b"\n")
    data = zlib.decompress(compressed)
    parts = []
    while data:
        (length,) = _LENGTH.unpack(data[: _LENGTH.size])
        parts.append(data[_LENGTH.size : _LENGTH.size + length])
        data = data[_LENGTH.size + length :]
    return first + b"\n", json.loads(parts[0]), parts[1:]


def _reframed(
    path: Path,
    header: Callable[[dict], None] | None = None,
    parts: Callable[[list[bytes]], object] | None = None,
) -> None:
    """Rewrite the pprl file at ``path``, changing its header or its members' bytes.

    ``header`` changes the header, and ``parts`` the list of each member's
    bytes, in place. Only a deliberate edit could do this.
    """
    first, described, members = _parts(path)
    if header is not None:
        header(described)
    if parts is not None:
        parts(members)
    data = json.dumps(described).encode("utf-8")
    body = b"".join(_LENGTH.pack(len(part)) + part for part in (data, *members))
    path.write_bytes(first + zlib.compress(body))


def _chunks(part: bytes) -> list[bytes]:
    """Split a locked member's bytes into its encrypted chunks."""
    return [part[i : i + SEALED_CHUNK] for i in range(0, len(part), SEALED_CHUNK)]


def _in_chunks(
    change: Callable[[list[bytes]], object],
) -> Callable[[list[bytes]], None]:
    """Make a change to the chunks of the first table, for ``_reframed``.

    The members are the key, then each table, so the first table is the
    second member.
    """

    def changed(parts: list[bytes]) -> None:
        chunks = _chunks(parts[1])
        change(chunks)
        parts[1] = b"".join(chunks)

    return changed


def _swapped(first: int, second: int) -> Callable[[list], None]:
    def change(items: list) -> None:
        items[first], items[second] = items[second], items[first]

    return change


def _one_byte_changed(chunks: list[bytes]) -> None:
    chunk = bytearray(chunks[1])
    chunk[5] ^= 1
    chunks[1] = bytes(chunk)


def _locked_names(header: dict) -> list[dict]:
    """Return the header's descriptions of a merged dataset file's tables."""
    return [m for m in header["members"] if m["type"] == "locked"]


def _renamed(header: dict) -> None:
    _locked_names(header)[0]["name"] = "people"


def _tables_swapped(header: dict) -> None:
    _swapped(1, 2)(header["members"])


def _input_dropped(header: dict) -> None:
    header["inputs"] = []


def _input_added(header: dict) -> None:
    header["inputs"].append(TABLES_INPUT | {"site": "site_a"})


# Changes to a merged dataset file's header, which its key is bound to.
BOUND_CHANGES = {
    "site": lambda h: h.update(site="site_b"),
    "project": lambda h: h.update(project=OTHER_ID),
    "set": lambda h: h.update(set=OTHER_ID),
    "an input dropped": _input_dropped,
    "an input added": _input_added,
    "a table renamed": _renamed,
    "two tables swapped": _tables_swapped,
}
# Changes to a merged dataset file's members, each of which the encryption
# catches.
MEMBER_CHANGES = {
    "chunks reordered": _in_chunks(_swapped(0, 1)),
    "the last chunk dropped": _in_chunks(lambda c: c.pop()),
    "a chunk dropped in the middle": _in_chunks(lambda c: c.pop(1)),
    "a chunk added after the last": _in_chunks(lambda c: c.append(c[-1])),
    "a table cut short": lambda parts: parts.__setitem__(1, parts[1][:-5]),
    "a table emptied": lambda parts: parts.__setitem__(1, b""),
    "one byte changed": _in_chunks(_one_byte_changed),
    "two tables' bytes swapped": _swapped(1, 2),
}


class TestMerged:
    """Locking a merged dataset file to a site's public key, and unlocking it."""

    @pytest.fixture(autouse=True)
    def small_chunks(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Encrypt in small chunks, so that every test table takes several."""
        monkeypatch.setattr(_locking, "CHUNK", SMALL_CHUNK)

    def _refused(
        self, merged: Path, private: PprlFile, says: Message = msg.FILE_DAMAGED
    ) -> None:
        """Check that the merged dataset file ``merged`` does not unlock.

        It fails with ``says``, and leaves nothing in its output folder's
        place, not even a staging folder.
        """
        output = merged.parent / "merged"
        with pytest.raises(PprlFileError) as problem:
            _locking.unlock_merged(_pprl_file.read(merged), private, output)
        assert shows(says, str(problem.value)), str(problem.value)
        assert not output.exists()
        assert not list(merged.parent.glob(".tmp.*"))

    def test_unlocks(self, tmp_path: Path) -> None:
        """A merged dataset file unlocks with its site's private key.

        Each table is written as a CSV file, as it was before it was locked.
        """
        private, _ = _key_pair(tmp_path)
        merged = _merged(tmp_path)
        output = tmp_path / "merged"
        rows = _locking.unlock_merged(_pprl_file.read(merged), private, output)
        assert rows == {name: len(frame) for name, frame in MERGED_TABLES.items()}
        assert sorted(p.name for p in output.iterdir()) == sorted(
            f"{name}.csv" for name in MERGED_TABLES
        )
        for name, frame in MERGED_TABLES.items():
            table = output / f"{name}.csv"
            assert table.read_bytes() == (tmp_path / f"{name}.csv").read_bytes()
            assert read_strings_csv(table).equals(frame), name

    def test_header_names_no_counts(self, tmp_path: Path) -> None:
        """The header names each table, and gives none of its rows or columns."""
        _key_pair(tmp_path)
        header = _pprl_file.read_header(_merged(tmp_path))
        assert header["kind"] == "merged"
        assert header["site"] == "site_a"
        assert header["inputs"] == [TABLES_INPUT]
        assert header["members"] == [
            {"name": Member.KEY, "type": "json"},
            *({"name": name, "type": "locked"} for name in MERGED_TABLES),
        ]

    def test_never_in_the_clear(self, tmp_path: Path) -> None:
        """No table's values, compressed or not, appear in the file.

        Two files of the same tables differ, since each has a file key of
        its own.
        """
        _key_pair(tmp_path)
        first = _merged(tmp_path).read_bytes()
        _first_line, _header, parts = _parts(tmp_path / "site_a.merged.pprl")
        for name in MERGED_TABLES:
            text = (tmp_path / f"{name}.csv").read_bytes()
            assert text[:40] not in first
            assert text[:40] not in b"".join(parts)
            packed = (tmp_path / f"{name}.csv.z").read_bytes()
            assert packed[:40] not in b"".join(parts)
        for name in MERGED_TABLES:
            (tmp_path / f"{name}.csv").unlink()
            (tmp_path / f"{name}.csv.z").unlink()
        (tmp_path / "site_a.merged.pprl").unlink()
        _merged(tmp_path)
        assert _parts(tmp_path / "site_a.merged.pprl")[2] != parts

    def test_other_key(self, tmp_path: Path) -> None:
        """Another site's private key does not unlock the file."""
        _key_pair(tmp_path)
        merged = _merged(tmp_path)
        other, _ = _key_pair(tmp_path, "site_b")
        self._refused(merged, other, msg.MERGED_OTHER_KEY)

    @pytest.mark.parametrize("change", BOUND_CHANGES.values(), ids=BOUND_CHANGES.keys())
    def test_header_authenticated(
        self, tmp_path: Path, change: Callable[[dict], None]
    ) -> None:
        """A file whose header was changed does not unlock.

        This covers a file passed off as another site's, project's or bundle
        set's, or as made from other files, or with other tables.
        """
        private, _ = _key_pair(tmp_path)
        merged = _merged(tmp_path)
        _reframed(merged, header=change)
        self._refused(merged, private, msg.MERGED_OTHER_KEY)

    @pytest.mark.parametrize(
        "change", MEMBER_CHANGES.values(), ids=MEMBER_CHANGES.keys()
    )
    def test_members_authenticated(
        self, tmp_path: Path, change: Callable[[list[bytes]], object]
    ) -> None:
        """A file whose tables were changed in any way counts as damaged."""
        private, _ = _key_pair(tmp_path)
        merged = _merged(tmp_path)
        _reframed(merged, parts=change)
        self._refused(merged, private)

    def test_unchanged_reframing_unlocks(self, tmp_path: Path) -> None:
        """A file framed again with no change still unlocks.

        This way each changed file fails only because of what was changed.
        """
        private, _ = _key_pair(tmp_path)
        merged = _merged(tmp_path)
        _reframed(merged)
        _locking.unlock_merged(_pprl_file.read(merged), private, tmp_path / "out")
        assert len(_chunks(_parts(merged)[2][1])) > 2, "Several chunks to change"

    def test_cut_short(self, tmp_path: Path) -> None:
        """A merged dataset file cut short counts as damaged when it is read."""
        _key_pair(tmp_path)
        merged = _merged(tmp_path)
        merged.write_bytes(merged.read_bytes()[:-20])
        with pytest.raises(PprlFileError) as problem:
            _pprl_file.read(merged)
        assert shows(msg.FILE_DAMAGED, str(problem.value))

    def test_rows_not_as_sealed(self, tmp_path: Path) -> None:
        """A table with other rows than the file seals counts as damaged.

        No table is written, even those that were whole.
        """
        private, _ = _key_pair(tmp_path)
        self._refused(_merged(tmp_path, miscount=1), private)

    def test_unusable_public_key(self, tmp_path: Path) -> None:
        """A tables file whose public key is not usable counts as damaged."""
        _, public = _key_pair(tmp_path)
        tables_file = _tables_file(tmp_path, public)
        tables_file.members[Member.PUBLIC_KEY] = {"public": "00" * 32}
        table = tmp_path / "t.csv"
        write_text(table, "a\n")
        compressed = _locking.compress(Spooled(table, 0, ["a"]), tmp_path / "t.z")
        with pytest.raises(PprlFileError) as problem:
            _locking.write_merged(
                tmp_path / "site_a.merged.pprl",
                {"t": compressed},
                tables_file,
                provenance=provenance("site_a"),
                inputs=[],
            )
        assert shows(msg.FILE_DAMAGED, str(problem.value))
        assert not (tmp_path / "site_a.merged.pprl").exists()

    def test_inspect_shows_no_counts(self, tmp_path: Path) -> None:
        """Pprl inspect names each encrypted table, and shows no rows or columns."""
        make_workspace(tmp_path, role="integration")
        _key_pair(tmp_path)
        _merged(tmp_path)
        rc, output = run_in(tmp_path, ["inspect", "site_a.merged.pprl"])
        assert rc == 0, output
        assert msg.FILE_KINDS["merged"] in output, output
        for name in MERGED_TABLES:
            assert shows(msg.INSPECT_LOCKED(name=name), output), output
        assert "row" not in output, output
        assert "visit_date" not in output, output


def _ready_to_unpack(folder: Path, *, recipient: bool = True) -> PprlFile:
    """Make site_a's workspace ``folder``, as it is once its tables are sent.

    Its bundle makes it a ``recipient`` site, or not. The workspace holds its
    tables file, in outbox/integration/, with its public key. Return the tables
    file.
    """
    make_workspace(folder, recipient=recipient)
    public = _pprl_file.read(
        folder / "outbox" / "coordinator" / "site_a.public_key.pprl"
    )
    path = folder / "outbox" / "integration" / "site_a.tables.pprl"
    _pprl_file.write(
        path,
        "tables",
        {Member.PUBLIC_KEY: public.members[Member.KEY]},
        provenance=provenance("site_a"),
    )
    return _pprl_file.read(path)


def _sent(
    folder: Path,
    tables_file: PprlFile,
    locked_to: PprlFile | None = None,
    **header: object,
) -> Path:
    """Write the merged dataset file of MERGED_TABLES that site_a receives.

    It is made from ``tables_file`` and another site's, and locked to the
    key in ``locked_to`` (``tables_file`` by default). ``header`` replaces
    any of the project, set and site it is written for. It is saved in the
    workspace ``folder``, as the site saves it. Return its path.
    """
    staging = folder.parent / "staging"
    staging.mkdir()
    compressed = {}
    for name, frame in MERGED_TABLES.items():
        table = staging / f"{name}.csv"
        write_csv_frame(frame, table)
        compressed[name] = _locking.compress(
            Spooled(table, len(frame), list(frame.columns)), staging / f"{name}.z"
        )
    path = folder / "site_a.merged.pprl"
    _locking.write_merged(
        path,
        compressed,
        locked_to or tables_file,
        provenance=provenance("site_a") | header,
        inputs=[tables_file, TABLES_INPUT],
    )
    return path


def _unpack_refused(folder: Path, says: Message) -> str:
    """Run pprl unpack in ``folder``, and check that it is refused.

    The output shows ``says``, and nothing is written: no folder of merged
    tables, and no staging folder. Return the output.
    """
    rc, output = run_in(folder, ["unpack"])
    assert rc == 1, output
    assert shows(says, output), output
    assert not shows(msg.UNEXPECTED, output), output
    assert not (folder / "merged").exists()
    assert not list(folder.glob(".tmp.*"))
    return output


class TestUnpack:
    """pprl unpack, which unlocks the merged dataset at a recipient site."""

    def test_unpacks(self, tmp_path: Path) -> None:
        """A recipient site unpacks its merged dataset file into merged/.

        Each table is a CSV file, as merge wrote it. The locked file stays
        in the workspace, for pprl destroy.
        """
        folder = tmp_path / "site_a"
        _sent(folder, _ready_to_unpack(folder))
        rc, output = run_in(folder, ["unpack"])
        assert rc == 0, output
        assert shows(
            msg.UNPACKED(
                name="site_a.merged.pprl", count=len(MERGED_TABLES), output="merged/"
            ),
            output,
        ), output
        merged = folder / "merged"
        assert sorted(p.name for p in merged.iterdir()) == sorted(
            f"{name}.csv" for name in MERGED_TABLES
        )
        for name, frame in MERGED_TABLES.items():
            assert read_strings_csv(merged / f"{name}.csv").equals(frame), name
        assert (folder / "site_a.merged.pprl").is_file()

    def test_not_recipient(self, tmp_path: Path) -> None:
        """A site that its bundle does not make a recipient has nothing to unpack."""
        folder = tmp_path / "site_a"
        _sent(folder, _ready_to_unpack(folder, recipient=False))
        _unpack_refused(folder, msg.UNPACK_NOT_RECIPIENT)

    @pytest.mark.parametrize(
        ("header", "says"),
        [
            ({"site": "site_b"}, msg.FILE_OF_OTHER_SITE),
            ({"project": OTHER_ID}, msg.FILE_OTHER_PROJECT),
            ({"set": OTHER_ID}, msg.FILE_OTHER_SET),
        ],
        ids=["site", "project", "set"],
    )
    def test_other_file(self, tmp_path: Path, header: dict, says: Message) -> None:
        """A merged dataset file for another site, project or bundle set is refused."""
        folder = tmp_path / "site_a"
        _sent(folder, _ready_to_unpack(folder), **header)
        _unpack_refused(folder, says)

    def test_other_tables(self, tmp_path: Path) -> None:
        """A merged dataset file made from another tables file is refused.

        Here pprl pack ran again after the tables were sent, so the tables
        file in the outbox is not the one the integration agent merged.
        """
        folder = tmp_path / "site_a"
        _sent(folder, _ready_to_unpack(folder))
        tables = folder / "outbox" / "integration" / "site_a.tables.pprl"
        sent = _pprl_file.read(tables)
        tables.unlink()
        _pprl_file.write(
            tables, "tables", dict(sent.members), provenance=provenance("site_a")
        )
        _unpack_refused(folder, msg.UNPACK_OTHER_TABLES)

    def test_no_tables_file(self, tmp_path: Path) -> None:
        """The tables file the site sent is needed, to check the merged file."""
        folder = tmp_path / "site_a"
        _sent(folder, _ready_to_unpack(folder))
        (folder / "outbox" / "integration" / "site_a.tables.pprl").unlink()
        output = _unpack_refused(folder, msg.FILE_NOT_FOUND)
        assert "outbox/integration/site_a.tables.pprl" in output, output

    def test_other_key(self, tmp_path: Path) -> None:
        """A merged dataset file locked to another key is refused."""
        folder = tmp_path / "site_a"
        tables_file = _ready_to_unpack(folder)
        _, other = _key_pair(tmp_path, "site_b")
        _sent(folder, tables_file, _tables_file(tmp_path, other, "site_b"))
        _unpack_refused(folder, msg.MERGED_OTHER_KEY)

    def test_damaged(self, tmp_path: Path) -> None:
        """A merged dataset file that was cut short writes nothing."""
        folder = tmp_path / "site_a"
        merged = _sent(folder, _ready_to_unpack(folder))
        _reframed(merged, parts=lambda parts: parts.__setitem__(1, parts[1][:-5]))
        _unpack_refused(folder, msg.FILE_DAMAGED)

    def test_merged_there_already(self, tmp_path: Path) -> None:
        """A merged/ folder already there is never replaced, nor anything in it."""
        folder = tmp_path / "site_a"
        _sent(folder, _ready_to_unpack(folder))
        earlier = folder / "merged" / "person.csv"
        write_text(earlier, "kept\n")
        rc, output = run_in(folder, ["unpack"])
        assert rc == 1, output
        assert shows(msg.OUTPUT_EXISTS, output), output
        assert read_text(earlier) == "kept\n"
        assert sorted(p.name for p in (folder / "merged").iterdir()) == ["person.csv"]
