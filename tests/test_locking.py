"""Test locking the secret to public keys, and how commands use the keys.

These tests cover what pprl init, bundles and hash do with the keys. The
secret never sits unencrypted in a file, the coordinator keeps no copy, and
the secret in a site's bundle unlocks only with that site's private key. They also
cover the hash files, which open only with the link agent's private key,
the tables files, which open only with the merge agent's, and the merged
dataset file, which opens only with the recipient's private key, each only
as it was written. The merged dataset file also unpacks only with the merge
agent's signature, and a bundle opens only with the coordinator's.
"""

import base64
import hashlib
import json
import os
import shutil
import struct
import sys
import tracemalloc
import uuid
import zlib
from typing import TYPE_CHECKING, Any

import pandas as pd
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.mlkem import MLKEM768PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.hpke import (
    AEAD,
    KDF,
    KEM,
    MLKEM768X25519PrivateKey,
    Suite,
)
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from pprl_kit import _bundle, _io, _locking, _pprl_file, _working, _workspace
from pprl_kit import _messages as msg
from pprl_kit._inputs import SECRET_LENGTH
from pprl_kit._io import read_strings_csv, read_text, write_text
from pprl_kit._pprl_file import PprlFile, PprlFileError, file_name
from pprl_kit._shared import GROUP_ID, PERSON_KEY, STUDY_ID, Member, Role, present
from tests.commands import DESTROY_YES, run_text
from tests.helpers import (
    PROJECT_SETTINGS,
    SITE_TABLES,
    SITES,
    SYNTH_SECRET,
    TEST_PROJECT,
    TEST_SET,
    Written,
    agent_keys,
    agent_private_key,
    coordinator_key_file,
    coordinator_signing_key,
    files_in,
    hash_both_sites,
    hash_rows,
    invitations_workspace,
    invited_folder,
    key_provenance,
    link_key,
    linkage_rows,
    locked_copy,
    log_facts,
    log_of,
    make_workspace,
    members,
    merge_key,
    open_test_bundle,
    other_public_key,
    owner_key_files,
    owner_public_key,
    owner_role,
    packed_tables,
    provenance,
    recipient_bundle,
    recipient_key_pair,
    rewrite_header,
    role_settings,
    run_in,
    save_public_keys,
    sent_hashes,
    shows,
    site_key,
    synthesize_exports,
    synthesize_sites,
    two_site_scenario,
    unusable_public_key,
    write_again,
    write_bundle_file,
    write_combined_bundle,
    write_linkage,
    write_locked_linkage,
    write_locked_tables,
    write_yaml,
    written,
)
from tests.test_usability import style_problems

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pprl_kit._wording import Message

pytestmark = pytest.mark.security

# The id of a different project, or of a different bundle set.
OTHER_ID = "11111111-1111-4111-8111-111111111111"
# The name of the merge agent's bundle, which holds the recipient's public key.
MERGE_BUNDLE = _bundle.bundle_name("merge")


def _key_pair(folder: Path, site: str = "site_a") -> tuple[PprlFile, PprlFile]:
    """Make a new key pair for ``site`` in ``folder``, as PprlFiles.

    Return (private, public).
    """
    private, public = (
        folder / f"{site}.private_key.pprl",
        folder / f"{site}.public_key.pprl",
    )
    _locking.write_key_pairs(
        {Role.SITE: private},
        public,
        key_provenance(site),
        coordinator=coordinator_signing_key(),
    )
    return (
        _pprl_file.read(private),
        _locking.role_key(_pprl_file.read(public), Role.SITE),
    )


def _bundle_file(
    folder: Path, public: PprlFile, secret: str = SYNTH_SECRET, site: str = "site_a"
) -> PprlFile:
    """Make the bundle of ``site`` in ``folder``, with ``secret``, locked to ``public``.

    Return it as a PprlFile, as read, still locked.
    """
    path = folder / f"{site}.bundle.pprl"
    write_bundle_file(path, "site", site_key(secret), site=site, owner_key=public)
    return _pprl_file.read(path)


def _signed_parts(header: dict, parts: dict[str, str]) -> dict:
    """Return a bundle's ``key`` member with ``parts``, signed by the test coordinator.

    ``parts`` gives each role's seal, in hexadecimal, and the bundle has
    ``header``.
    """
    signer = _locking._signer(coordinator_key_file())
    signed = _locking._signed(
        _locking._bundle_info(header), _locking._parts_data(parts)
    )
    return {"locked": parts, "signature": signer.sign(signed).hex()}


class TestLocking:
    """Locking each part of a bundle to its role's public key."""

    def test_opens(self, tmp_path: Path) -> None:
        """A bundle locked to a public key opens with its private key.

        Opened, it holds the settings, and the secret with both agents' keys.
        """
        private, public = _key_pair(tmp_path)
        opened = _locking.open_bundle(_bundle_file(tmp_path, public), private, "site")
        assert _locking.secret_of(opened) == SYNTH_SECRET
        key = opened.members[Member.KEY]
        assert {role: key[role] for role in ("link", "merge")} == agent_keys()
        assert opened.members[Member.SETTINGS]["role"] == "site"

    def test_never_in_the_clear(self, tmp_path: Path) -> None:
        """No bundle shows its secret or settings, and each locking differs.

        This way two sites' bundles reveal nothing about each other.
        """
        _, public = _key_pair(tmp_path)
        contents = {"settings": {"name": "x"}, "key": site_key()}
        first, second = (
            _locking.lock_bundle(
                {"site": (contents, public)},
                provenance("site_a"),
                coordinator_key_file(),
            )
            for _ in range(2)
        )
        assert set(first) == {"locked", "signature"}
        assert set(first["locked"]) == {"site"}
        for hidden in (SYNTH_SECRET, *agent_keys().values()):
            assert hidden not in first["locked"]["site"]
            assert hidden.encode().hex() not in first["locked"]["site"]
        assert first["locked"] != second["locked"], "A new key each time"

    def test_private_key_only_in_its_file(self, tmp_path: Path) -> None:
        """The public key file holds no private key."""
        private, public = _key_pair(tmp_path)
        assert set(public.members[Member.KEY]) == {"public"}
        assert set(private.members[Member.KEY]) == {"private", "coordinator"}
        value = private.members[Member.KEY]["private"]
        assert value not in (tmp_path / "site_a.public_key.pprl").read_bytes().hex()

    def test_other_key(self, tmp_path: Path) -> None:
        """A different key pair's private key does not open the bundle."""
        _, public = _key_pair(tmp_path)
        locked = _bundle_file(tmp_path, public)
        other, _ = _key_pair(tmp_path, "site_b")
        with pytest.raises(PprlFileError) as problem:
            _locking.open_bundle(locked, other, "site")
        text = str(problem.value)
        assert shows(msg.BUNDLE_OTHER_KEY, text), text
        assert "site_a.bundle.pprl" in text, "It names the file"
        assert "outbox/coordinator/site_a.public_key.pprl" in text, "And the key"

    @pytest.mark.parametrize(
        "changes",
        [{"site": "site_b"}, {"project": OTHER_ID}, {"bundle_set": OTHER_ID}],
        ids=["site", "project", "bundle_set"],
    )
    def test_header_authenticated(self, tmp_path: Path, changes: dict) -> None:
        """A bundle passed off as someone else's does not open.

        This covers passing it off as another site's, project's or bundle set's.
        """
        private, public = _key_pair(tmp_path)
        path = _bundle_file(tmp_path, public).path
        rewrite_header(path, **changes)
        with pytest.raises(PprlFileError) as problem:
            _locking.open_bundle(_pprl_file.read(path), private, "site")
        assert shows(msg.BUNDLE_NOT_SIGNED, str(problem.value))

    @pytest.mark.parametrize(
        "position", [0, -1], ids=["the sender's key", "the encrypted contents"]
    )
    def test_changed(self, tmp_path: Path, position: int) -> None:
        """A bundle with any part of its seal changed does not open.

        So no setting or key in it can be changed, the agents' keys included:
        a site never hashes or packs for a key that the coordinator did not
        send it.
        """
        private, public = _key_pair(tmp_path)
        bundle = _bundle_file(tmp_path, public)
        locked = bytearray.fromhex(bundle.members[Member.KEY]["locked"]["site"])
        locked[position] ^= 1
        key = bundle.members[Member.KEY] | {"locked": {"site": locked.hex()}}
        write_again(bundle.path, {Member.KEY: key}, bundle.header)
        with pytest.raises(PprlFileError) as problem:
            _locking.open_bundle(_pprl_file.read(bundle.path), private, "site")
        assert shows(msg.BUNDLE_NOT_SIGNED, str(problem.value))

    @pytest.mark.parametrize(
        "signature",
        ["dropped", "not hexadecimal", "another key's", "another bundle's"],
    )
    def test_not_signed(self, tmp_path: Path, signature: str) -> None:
        """A bundle without the coordinator's own signature of it does not open."""
        private, public = _key_pair(tmp_path)
        bundle = _bundle_file(tmp_path, public)
        key = bundle.members[Member.KEY]
        settings = {"settings": {}}
        if signature == "dropped":
            del key["signature"]
        elif signature == "not hexadecimal":
            key["signature"] = "signed"
        else:
            signer = coordinator_key_file(
                *([bytes([9]) * 32] if signature == "another key's" else [])
            )
            other = _locking.lock_bundle(
                {"site": (settings, public)}, bundle.header, signer
            )
            if signature == "another key's":
                key = other
            else:
                key["signature"] = other["signature"]
        write_again(bundle.path, {Member.KEY: key}, bundle.header)
        with pytest.raises(PprlFileError) as problem:
            _bundle.read(bundle.path, private, "site")
        assert shows(msg.BUNDLE_NOT_SIGNED, str(problem.value))

    @pytest.mark.parametrize("value", ["not hexadecimal", "00", None], ids=str)
    def test_unusable_coordinators_key(self, tmp_path: Path, value: object) -> None:
        """A private key file without the coordinator's key counts as damaged."""
        private, public = _key_pair(tmp_path)
        bundle = _bundle_file(tmp_path, public)
        private.members[Member.KEY]["coordinator"] = value
        with pytest.raises(PprlFileError) as problem:
            _locking.open_bundle(bundle, private, "site")
        text = str(problem.value)
        assert shows(msg.FILE_DAMAGED, text), text
        assert "site_a.private_key.pprl" in text, text

    def test_cut_short(self, tmp_path: Path) -> None:
        """A seal too short to hold a key does not open."""
        private, public = _key_pair(tmp_path)
        bundle = _bundle_file(tmp_path, public)
        bundle.members[Member.KEY] = _signed_parts(bundle.header, {"site": "00"})
        with pytest.raises(PprlFileError) as problem:
            _locking.open_bundle(bundle, private, "site")
        assert shows(msg.BUNDLE_OTHER_KEY, str(problem.value))

    @pytest.mark.parametrize(
        "contents",
        [
            b"not JSON",
            b"\xff",
            b"[]",
            b'{"settings": []}',
            b'{"settings": {}, "other": {}}',
            b'{"settings": {}, "key": "a secret"}',
        ],
        ids=[
            "text",
            "not UTF-8",
            "a list",
            "settings not a mapping",
            "another member",
            "key not a mapping",
        ],
    )
    def test_damaged_contents(self, tmp_path: Path, contents: bytes) -> None:
        """A bundle that opens, but holds no bundle's members, counts as damaged.

        Its contents must be JSON: a mapping of the settings and any key, each
        a mapping, with nothing else.
        """
        private, public = _key_pair(tmp_path)
        bundle = _bundle_file(tmp_path, public)
        info = _locking._part_info(bundle.header, "site")
        locked = _locking._sealed(public, contents, info).hex()
        bundle.members[Member.KEY] = _signed_parts(bundle.header, {"site": locked})
        with pytest.raises(PprlFileError) as problem:
            _locking.open_bundle(bundle, private, "site")
        assert shows(msg.FILE_DAMAGED, str(problem.value))

    @pytest.mark.parametrize(
        "secret", [None, 7, "é" * 64], ids=["missing", "number", "not ASCII"]
    )
    def test_unusable_secret(self, tmp_path: Path, secret: object) -> None:
        """A site's bundle whose secret is missing, not text or not ASCII is damaged."""
        private, public = _key_pair(tmp_path)
        opened = _locking.open_bundle(_bundle_file(tmp_path, public), private, "site")
        key = {k: v for k, v in opened.members[Member.KEY].items() if k != "secret"}
        if secret is not None:
            key["secret"] = secret
        opened.members[Member.KEY] = key
        with pytest.raises(PprlFileError) as problem:
            _locking.secret_of(opened)
        assert shows(msg.FILE_DAMAGED, str(problem.value))

    def test_standard_hpke(self, tmp_path: Path) -> None:
        """A bundle's seal is standard HPKE, which any implementation can open.

        It uses HPKE with the hybrid KEM ML-KEM-768 + X25519 (X-Wing),
        HKDF-SHA256 and AES-256-GCM, given the bundle's ``info``. The private
        key is an ML-KEM-768 seed, then an X25519 private key. The seal holds
        the bundle's members as JSON.
        """
        private, public = _key_pair(tmp_path)
        bundle = _bundle_file(tmp_path, public)
        raw = bytes.fromhex(private.members[Member.KEY]["private"])
        key = MLKEM768X25519PrivateKey(
            MLKEM768PrivateKey.from_seed_bytes(raw[:64]),
            X25519PrivateKey.from_private_bytes(raw[64:]),
        )
        suite = Suite(KEM.MLKEM768_X25519, KDF.HKDF_SHA256, AEAD.AES_256_GCM)
        opened = suite.decrypt(
            bytes.fromhex(bundle.members[Member.KEY]["locked"]["site"]),
            key,
            info=_locking._part_info(bundle.header, "site"),
        )
        assert json.loads(opened)["key"]["secret"] == SYNTH_SECRET

    @pytest.mark.parametrize(
        "value",
        ["not hexadecimal", "00", "00" * 32, unusable_public_key(), None, 7],
        ids=["text", "byte", "classical", "unusable", "none", "number"],
    )
    def test_unusable_public_key(self, tmp_path: Path, value: bytes) -> None:
        """A public key file that holds no usable key counts as damaged.

        The key may be too short, a classical X25519 key alone, not a key at
        all, or hold a point that every key exchange would agree on.
        """
        _, public = _key_pair(tmp_path)
        public.members[Member.KEY] = {"public": value}
        with pytest.raises(PprlFileError) as problem:
            _locking.lock_bundle(
                {"site": ({"settings": {}}, public)},
                provenance("site_a"),
                coordinator_key_file(),
            )
        assert shows(msg.FILE_DAMAGED, str(problem.value))

    @pytest.mark.parametrize("agent", ["link", "merge"])
    def test_agents_key_missing(self, tmp_path: Path, agent: str) -> None:
        """A site's bundle without an agent's key is not a bundle.

        pprl bundles never writes one, so it is refused before any command
        uses it.
        """
        private, public = _key_pair(tmp_path)
        path = tmp_path / "site_a.bundle.pprl"
        key = {k: v for k, v in site_key().items() if k != agent}
        settings = role_settings("site", "site_a")
        stored = {k: v for k, v in settings.items() if k != "site"}
        members = {
            "settings": {"name": PROJECT_SETTINGS["name"], "role": "site", **stored},
            "key": key,
        }
        sealed = _locking.lock_bundle(
            {"site": (members, public)}, provenance("site_a"), coordinator_key_file()
        )
        _pprl_file.write(
            path, "bundle", {Member.KEY: sealed}, provenance=provenance("site_a")
        )
        with pytest.raises(_bundle.BundleError) as problem:
            _bundle.read(path, private, "site")
        assert str(problem.value) == msg.BUNDLE_REASONS["not a bundle"]()

    def test_signing_key_pair(self, tmp_path: Path) -> None:
        """A key pair with a signing key keeps its private half in the private key.

        The public key file holds the public half, which pairs with it.
        """
        private_path, public_path = (
            tmp_path / "merge.private_key.pprl",
            tmp_path / "merge.public_key.pprl",
        )
        _locking.write_key_pairs(
            {Role.MERGE: private_path},
            public_path,
            key_provenance(),
            coordinator=coordinator_signing_key(),
        )
        private = _pprl_file.read(private_path).members[Member.KEY]
        public = _locking.role_key(_pprl_file.read(public_path), Role.MERGE)
        assert set(private) == {"private", "coordinator", "signing"}
        assert set(public.members[Member.KEY]) == {"public", "signing"}
        assert private["signing"] not in public_path.read_bytes().hex()
        signing = Ed25519PrivateKey.from_private_bytes(
            bytes.fromhex(private["signing"])
        )
        expected = signing.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        assert _locking.signing_key(public) == expected.hex()

    @pytest.mark.parametrize("value", ["not hexadecimal", "00", None, 7], ids=str)
    def test_unusable_signing_key(self, tmp_path: Path, value: object) -> None:
        """A public signing key that is not a key counts as damaged."""
        _, public = _key_pair(tmp_path)
        public.members[Member.KEY]["signing"] = value
        with pytest.raises(PprlFileError) as problem:
            _locking.signing_key(public)
        assert shows(msg.FILE_DAMAGED, str(problem.value))

    def test_no_signing_key(self, tmp_path: Path) -> None:
        """A public key without a signing key is not the merge agent's."""
        _, public = _key_pair(tmp_path)
        with pytest.raises(PprlFileError) as problem:
            _locking.signing_key(public)
        assert shows(msg.KEY_NOT_SIGNING, str(problem.value))

    @pytest.mark.parametrize("value", ["not hexadecimal", "00", None], ids=str)
    def test_unusable_private_key(self, tmp_path: Path, value: bytes) -> None:
        """A private key file that holds no usable key counts as damaged."""
        private, public = _key_pair(tmp_path)
        locked = _bundle_file(tmp_path, public)
        private.members[Member.KEY] = {"private": value}
        with pytest.raises(PprlFileError) as problem:
            _locking.open_bundle(locked, private, "site")
        assert shows(msg.FILE_DAMAGED, str(problem.value))

    def test_fingerprint(self, tmp_path: Path) -> None:
        """A key pair's files share a fingerprint: the SHA-256 of the public key."""
        private, public = _key_pair(tmp_path)
        key = bytes.fromhex(public.members[Member.KEY]["public"])
        expected = hashlib.sha256(key).hexdigest()
        assert _locking.fingerprint(private) == _locking.fingerprint(public) == expected

    @pytest.mark.parametrize("value", ["not hexadecimal", "00", None], ids=str)
    def test_fingerprint_of_unusable_key(self, tmp_path: Path, value: object) -> None:
        """A private key file that holds no usable key has no fingerprint."""
        private, _ = _key_pair(tmp_path)
        private.members[Member.KEY] = {"private": value}
        with pytest.raises(PprlFileError) as problem:
            _locking.fingerprint(private)
        assert shows(msg.FILE_DAMAGED, str(problem.value))

    @pytest.mark.parametrize("value", ["not hexadecimal", "00", None], ids=str)
    def test_unusable_signing_pair(self, value: object) -> None:
        """Neither half of a signing key that is not a key can be used.

        The merge agent's private key file signs, and the recipient's bundle
        checks the signature.
        """
        private = agent_private_key("merge")
        private.members[Member.KEY]["signing"] = value
        key_file = recipient_bundle()
        key_file.members[Member.KEY]["signing"] = value
        for check, damaged in (
            (_locking.check_signer, private),
            (_locking.check_verifier, key_file),
        ):
            with pytest.raises(PprlFileError) as problem:
                check(damaged)
            assert shows(msg.FILE_DAMAGED, str(problem.value)), check


# A header, for the bytes that keys are bound to.
FIXED_HEADER = {
    "project": "00000000-0000-4000-8000-000000000000",
    "bundle_set": "00000000-0000-4000-8000-000000000001",
    "site": "site_a",
}


@pytest.mark.parametrize("failing", ["private_key", "public_key"])
def test_key_pair_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    """A key pair is written whole or not at all, whichever of its files fails."""
    real = _pprl_file.write

    def write(path: Path, kind: str, members: dict, *, provenance: dict) -> dict:
        if kind == failing:
            raise OSError(28, "No space left on device")
        return real(path, kind, members, provenance=provenance)

    monkeypatch.setattr(_pprl_file, "write", write)
    private, public = tmp_path / "a.private_key.pprl", tmp_path / "a.public_key.pprl"
    with pytest.raises(OSError, match="No space"):
        _locking.write_key_pairs(
            {Role.SITE: private},
            public,
            key_provenance("site_a"),
            coordinator="00" * 32,
        )
    assert not list(tmp_path.iterdir()), list(tmp_path.iterdir())


def test_key_pair_placed_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A key pair is left out whole if its private key cannot be put in place.

    Both files are written first, and only then moved into place.
    """
    real = _io.rename_new

    def rename_new(path: Path, new: Path) -> None:
        if new.name.endswith(".private_key.pprl"):
            raise OSError(28, "No space left on device")
        real(path, new)

    monkeypatch.setattr(_io, "rename_new", rename_new)
    private, public = tmp_path / "a.private_key.pprl", tmp_path / "a.public_key.pprl"
    with pytest.raises(OSError, match="No space"):
        _locking.write_key_pairs(
            {Role.SITE: private},
            public,
            key_provenance("site_a"),
            coordinator="00" * 32,
        )
    assert not list(tmp_path.iterdir()), list(tmp_path.iterdir())


class TestFormat:
    """The bytes that keys are bound to and derived from, which every release keeps.

    A file locked by one release unlocks with the next only if these stay
    as they are.
    """

    def test_bundle_bound(self) -> None:
        """A bundle's signature is bound to its project, set and site.

        Each part's seal is bound to them too, and to the part's role.
        """
        assert _locking._bundle_info(FIXED_HEADER) == (
            b'pprl bundle 2 {"bundle_set": "00000000-0000-4000-8000-000000000001", '
            b'"project": "00000000-0000-4000-8000-000000000000", "site": "site_a"}'
        )
        assert _locking._part_info(FIXED_HEADER, "site") == (
            b'pprl bundle part 1 {"bundle_set": '
            b'"00000000-0000-4000-8000-000000000001", '
            b'"project": "00000000-0000-4000-8000-000000000000", '
            b'"role": "site", "site": "site_a"}'
        )

    def test_locked_file_bound(self) -> None:
        """A locked file's key is bound to its header and its tables' names."""
        header = FIXED_HEADER | {"inputs": [{"kind": "clean", "id": "1"}]}
        assert _locking._locked_info("hashes", header, ["hashes"]) == (
            b'pprl hashes 1 {"bundle_set":"00000000-0000-4000-8000-000000000001",'
            b'"inputs":[{"id":"1","kind":"clean"}],'
            b'"project":"00000000-0000-4000-8000-000000000000",'
            b'"site":"site_a","tables":["hashes"]}'
        )

    def test_signed(self) -> None:
        """A signature covers a label, the info's length, the info, and the seal."""
        assert _locking._signed(b"info", b"seal") == (
            b"pprl signature 1 \x00\x00\x00\x00\x00\x00\x00\x04infoseal"
        )

    def test_person_keys(self) -> None:
        """Person keys come from the secret, the project and the set, as before."""
        key = _locking.rekeying_key(SYNTH_SECRET, FIXED_HEADER)
        assert key.hex() == (
            "c33316f5706df47b59dfe408f213abc084ad2b1f9f1c5f975d9d20985dc90079"
        )
        assert _locking.person_key(key, "00" * 16) == (
            "4e7c1009f911cf14dae0852b5802cb63b3a997a415e9e0484850d000902384f8"
        )


def _coordinator(root: Path) -> Path:
    """Make the coordinator's workspace under ``root``, with every invitation."""
    return invitations_workspace(root / "coordinator")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Start a project, and return the coordinator's folder.

    The project has the coordinator's workspace with its invitations, and
    the workspace of each site, both agents and the recipient, made with
    pprl init. Each public key is saved in the coordinator's workspace. No
    bundle is written yet.
    """
    coordinator = _coordinator(tmp_path)
    for owner in (*SITES, *KEYED_ROLES):
        _site_workspace(tmp_path, owner)
        shutil.copy(
            tmp_path / owner / "outbox" / "coordinator" / f"{owner}.public_key.pprl",
            coordinator,
        )
    return coordinator


# The roles other than the sites that send the coordinator a public key.
KEYED_ROLES = ("link", "merge", "recipient")


def _site_workspace(root: Path, owner: str, name: str | None = None) -> Path:
    """Make the workspace of ``owner``, a site or role, in a new folder under ``root``.

    Make it as pprl init does, from the invitation in the coordinator's outbox.
    """
    folder = root / (name or owner)
    folder.mkdir()
    shutil.copy(
        root / "coordinator" / "outbox" / owner / f"{owner}.invitation.pprl", folder
    )
    rc, output = run_in(folder, ["init"])
    assert rc == 0, output
    return folder


def _received(coordinator: Path, owner: str) -> Path:
    """Copy ``owner``'s bundle from the coordinator's outbox into its workspace.

    Any bundle already there is replaced. Return the workspace.
    """
    folder = coordinator.parent / owner
    (folder / f"{owner}.bundle.pprl").unlink(missing_ok=True)
    shutil.copy(coordinator / "outbox" / owner / f"{owner}.bundle.pprl", folder)
    return folder


def _unlocked(folder: Path, site: str) -> str:
    """Open the bundle in ``site``'s workspace ``folder``, and return its secret."""
    opened = _locking.open_bundle(
        _pprl_file.read(folder / f"{site}.bundle.pprl"),
        _pprl_file.read(folder / f"{site}.private_key.pprl"),
        "site",
    )
    return _locking.secret_of(opened)


def _opened(coordinator: Path, owner: str) -> PprlFile:
    """Open ``owner``'s bundle in the coordinator's outbox, with its private key.

    The private key is the one in the owner's workspace beside the
    coordinator's.
    """
    return _locking.open_bundle(
        _pprl_file.read(coordinator / "outbox" / owner / f"{owner}.bundle.pprl"),
        _pprl_file.read(coordinator.parent / owner / f"{owner}.private_key.pprl"),
        owner_role(owner),
    )


def _ready_to_hash(folder: Path, site: str = "site_a") -> None:
    """Make ``site``'s workspace ``folder`` ready to hash, with synthetic exports.

    Tests of hash use this.
    """
    assert synthesize_exports(folder, n=5, site=site) == 0


class TestInit:
    """The key pair pprl init makes, from an invitation."""

    def test_key_pair(self, tmp_path: Path) -> None:
        """A site's pprl init keeps the private key and sends the public key.

        It keeps the private key in the workspace and puts the public key in
        the outbox. Both belong to the project and the site, and to no
        bundle set. It neither shows nor logs either key.
        """
        _coordinator(tmp_path)
        folder = _site_workspace(tmp_path, "site_a")
        private = _pprl_file.read(folder / "site_a.private_key.pprl", "private_key")
        public = _pprl_file.read(
            folder / "outbox" / "coordinator" / "site_a.public_key.pprl", "public_key"
        )
        marker = _workspace.read(folder)
        for pprl_file in (private, public):
            assert pprl_file.header["site"] == "site_a"
            assert pprl_file.header["project"] == marker.project
            assert pprl_file.header["bundle_set"] is None
        assert [p.name for p in (folder / "outbox").iterdir()] == ["coordinator"]
        assert [p.name for p in (folder / "outbox" / "coordinator").iterdir()] == [
            "site_a.public_key.pprl"
        ]
        log = read_text(log_of(folder))
        assert private.members[Member.KEY]["private"] not in log
        assert public.members[Member.KEY]["site"]["public"] not in log

    def test_new_pair_each_workspace(self, tmp_path: Path) -> None:
        """Each workspace has its own key pair, even for the same site."""
        _coordinator(tmp_path)
        first = _site_workspace(tmp_path, "site_a")
        second = _site_workspace(tmp_path, "site_a", "again")
        keys = [
            _pprl_file.read(
                f / "outbox" / "coordinator" / "site_a.public_key.pprl"
            ).members[Member.KEY]
            for f in (first, second)
        ]
        assert keys[0] != keys[1]

    def test_recipient_key_pair(self, tmp_path: Path) -> None:
        """The recipient's pprl init keeps its private key and sends its public key.

        Both files belong to the project, and to no site or bundle set.
        """
        _coordinator(tmp_path)
        folder = _site_workspace(tmp_path, "recipient")
        private = _pprl_file.read(folder / "recipient.private_key.pprl", "private_key")
        public = _pprl_file.read(
            folder / "outbox" / "coordinator" / "recipient.public_key.pprl",
            "public_key",
        )
        marker = _workspace.read(folder)
        for pprl_file in (private, public):
            assert pprl_file.header["site"] is None
            assert pprl_file.header["project"] == marker.project
            assert pprl_file.header["bundle_set"] is None
        assert [p.name for p in (folder / "outbox" / "coordinator").iterdir()] == [
            "recipient.public_key.pprl"
        ]
        log = read_text(log_of(folder))
        assert private.members[Member.KEY]["private"] not in log

    @pytest.mark.parametrize("agent", ["link", "merge"])
    def test_agent_key_pairs(self, tmp_path: Path, agent: str) -> None:
        """Each agent's pprl init keeps its private key and sends its public key.

        Only the merge agent's key pair holds a signing key. Neither key is
        logged.
        """
        _coordinator(tmp_path)
        folder = _site_workspace(tmp_path, agent)
        private = _pprl_file.read(folder / f"{agent}.private_key.pprl", "private_key")
        public = _pprl_file.read(
            folder / "outbox" / "coordinator" / f"{agent}.public_key.pprl",
            "public_key",
        )
        for pprl_file in (private, public):
            assert pprl_file.header["site"] is None
            assert pprl_file.header["bundle_set"] is None
        signing = {"signing"} if agent == "merge" else set()
        assert set(private.members[Member.KEY]) == {
            "private",
            "coordinator",
            *signing,
        }
        assert set(public.members[Member.KEY]) == {agent}
        assert set(public.members[Member.KEY][agent]) == {"public", *signing}
        log = read_text(log_of(folder))
        for value in private.members[Member.KEY].values():
            assert value not in log

    def test_inspect_shows_no_key(self, tmp_path: Path) -> None:
        """Pprl inspect names what a key file holds, but never shows it."""
        _coordinator(tmp_path)
        folder = _site_workspace(tmp_path, "site_a")
        private = _pprl_file.read(folder / "site_a.private_key.pprl")
        rc, output = run_in(folder, ["inspect", "site_a.private_key.pprl"])
        assert rc == 0, output
        assert msg.FILE_KINDS["private_key"] in output, output
        assert private.members[Member.KEY]["private"] not in output
        assert msg.INSPECT_LABELS["bundle_set"] not in output, "It has none"

    def test_coordinators_key(self, tmp_path: Path) -> None:
        """The coordinator's pprl invite makes the key that signs every bundle.

        The private key stays in the coordinator's workspace, and no key is
        sent on its own. Every invitation holds the public half, and each
        role keeps it with its private key.
        """
        coordinator = tmp_path / "study"
        coordinator.mkdir()
        write_yaml(coordinator / "project.yml", PROJECT_SETTINGS)
        rc, output = run_in(coordinator, ["invite"])
        assert rc == 0, output
        assert "coordinator.private_key.pprl" in output, output
        assert not list((coordinator / "outbox").rglob("*.public_key.pprl"))
        key_file = _pprl_file.read(
            coordinator / "coordinator.private_key.pprl", "private_key"
        )
        signing = key_file.members[Member.KEY]["signing"]
        assert signing not in read_text(log_of(coordinator))
        public = _locking.public_signing_key(key_file)
        for owner in (*SITES, *KEYED_ROLES):
            folder = tmp_path / owner
            folder.mkdir()
            name = f"{owner}.invitation.pprl"
            shutil.copy(coordinator / "outbox" / owner / name, folder)
            assert signing not in str(_pprl_file.read(folder / name).members)
            rc, output = run_in(folder, ["init"])
            assert rc == 0, output
            private = _pprl_file.read(folder / f"{owner}.private_key.pprl")
            assert private.members[Member.KEY]["coordinator"] == public

    def test_lost_coordinators_key(self, tmp_path: Path) -> None:
        """Without the coordinator's signing key, nothing is written to send."""
        coordinator = _coordinator(tmp_path)
        save_public_keys(coordinator)
        shutil.rmtree(coordinator / "outbox")
        (coordinator / "coordinator.private_key.pprl").unlink()
        rc, output = run_in(coordinator, ["bundles"])
        assert rc == 1, output
        assert shows(msg.FILE_NOT_FOUND, output), output
        assert "coordinator.private_key.pprl" in output, output
        assert not (coordinator / "outbox").exists()

    def test_key_there_already(self, tmp_path: Path) -> None:
        """Init stops in a folder that already holds a public key.

        It makes no workspace.
        """
        coordinator = _coordinator(tmp_path)
        folder = tmp_path / "site_a"
        (folder / "outbox").mkdir(parents=True)
        write_text(
            folder / "outbox" / "coordinator" / "site_a.public_key.pprl", "left here"
        )
        shutil.copy(coordinator / "outbox/site_a/site_a.invitation.pprl", folder)
        rc, output = run_in(folder, ["init"])
        assert rc == 1, output
        assert shows(msg.OUTPUT_EXISTS, output), output
        assert not _workspace.is_workspace(folder)
        assert not (folder / "site_a.private_key.pprl").exists()


def _bundles_refused(project: Path, says: Message | None = None) -> str:
    """Run pprl bundles in ``project``, and check that it is refused.

    The output shows ``says``, if given, and follows the rules for messages.
    No bundle is written. Return the output.
    """
    before = _written_by_bundles(project)
    rc, output = run_in(project, ["bundles"])
    assert rc == 1, output
    if says is not None:
        assert shows(says, output), output
    assert not style_problems(output, rejected=True), output
    assert _written_by_bundles(project) == before, "A refused run writes no bundle"
    return output


def _written_by_bundles(project: Path) -> list[Path]:
    """List the bundles in the outbox of ``project``."""
    return sorted((project / "outbox").glob("*/*.bundle.pprl"))


class TestBundleKeys:
    """The keys in the bundles pprl bundles writes, and the secret it locks."""

    def test_one_secret_for_every_site(self, project: Path) -> None:
        """Pprl bundles puts one new secret in each site's bundle, locked to its key.

        Each site unlocks the same secret from its bundle, in pprl's own
        format. No other site's key opens a site's bundle.
        """
        rc, output = run_in(project, ["bundles"])
        assert rc == 0, output
        assert shows(msg.WROTE_BUNDLES, output), output
        secrets = {_unlocked(_received(project, site), site) for site in SITES}
        assert len(secrets) == 1
        [secret] = secrets
        assert len(secret) == SECRET_LENGTH
        assert int(secret, 16) >= 0
        with pytest.raises(PprlFileError):
            _locking.open_bundle(
                _pprl_file.read(project.parent / "site_a" / "site_a.bundle.pprl"),
                _pprl_file.read(project.parent / "site_b" / "site_b.private_key.pprl"),
                "site_a",
            )

    def test_agents_keys(self, project: Path) -> None:
        """Each site's bundle holds both agents' public keys, as they sent them.

        Each bundle records the public keys it was made from: its owner's,
        which it is locked to, first.
        """
        rc, output = run_in(project, ["bundles"])
        assert rc == 0, output
        sent = {
            agent: _pprl_file.read(project / f"{agent}.public_key.pprl")
            for agent in ("link", "merge")
        }
        for site in SITES:
            bundle = _opened(project, site)
            for agent, key in sent.items():
                assert (
                    bundle.members[Member.KEY][agent]
                    == key.members[Member.KEY][agent]["public"]
                )
            inputs = [found["id"] for found in bundle.header["inputs"]]
            own = _pprl_file.read(project / f"{site}.public_key.pprl")
            assert inputs == [
                own.header["id"],
                *(k.header["id"] for k in sent.values()),
            ]

    def test_role_keys(self, project: Path) -> None:
        """The other roles' bundles hold the keys that each role works with.

        The merge agent's holds the recipient's public key, the recipient's
        the merge agent's public signing key, and the link agent's each
        site's public key, to lock its linkage file to. None holds a private
        key, and each records the public keys it was made from, its owner's
        first.
        """
        rc, output = run_in(project, ["bundles"])
        assert rc == 0, output
        sent = {
            owner: _pprl_file.read(project / f"{owner}.public_key.pprl")
            for owner in (*SITES, *KEYED_ROLES)
        }
        opened = {role: _opened(project, role) for role in KEYED_ROLES}
        assert opened["merge"].members[Member.KEY] == {
            "public": sent["recipient"].members[Member.KEY]["recipient"]["public"]
        }
        assert opened["recipient"].members[Member.KEY] == {
            "signing": sent["merge"].members[Member.KEY]["merge"]["signing"]
        }
        assert opened["link"].members[Member.KEY] == {
            site: sent[site].members[Member.KEY]["site"]["public"] for site in SITES
        }
        for role, made_from in (
            ("merge", ["merge", "recipient"]),
            ("recipient", ["recipient", "merge"]),
            ("link", ["link", *SITES]),
        ):
            assert [found["id"] for found in opened[role].header["inputs"]] == [
                sent[owner].header["id"] for owner in made_from
            ], role
        for name in KEYED_ROLES:
            private = _pprl_file.read(
                project.parent / name / f"{name}.private_key.pprl"
            )
            for value in private.members[Member.KEY].values():
                for bundle in opened.values():
                    assert value not in str(bundle.members), name

    @pytest.mark.parametrize("owner", KEYED_ROLES)
    def test_needs_every_roles_key(self, project: Path, owner: str) -> None:
        """A missing agent's or recipient's public key stops it, and writes nothing."""
        (project / f"{owner}.public_key.pprl").unlink()
        output = _bundles_refused(project, msg.FILE_NOT_FOUND)
        assert f"{owner}.public_key.pprl" in output

    def test_merge_key_without_signing_key(self, project: Path) -> None:
        """A merge agent's public key without a signing key is refused."""
        path = project / "merge.public_key.pprl"
        key = _pprl_file.read(path)
        member = {"merge": {"public": key.members[Member.KEY]["merge"]["public"]}}
        write_again(path, {Member.KEY: member}, key.header)
        output = _bundles_refused(project, msg.KEY_NOT_SIGNING)
        assert "merge.public_key.pprl" in output

    def test_key_of_another_role(self, project: Path) -> None:
        """The link agent's public key file saved as the merge agent's is refused.

        It holds no key for the merge agent.
        """
        path = project / "merge.public_key.pprl"
        path.unlink()
        shutil.copy(project / "link.public_key.pprl", path)
        output = _bundles_refused(project, msg.KEY_NO_ROLE)
        assert "merge.public_key.pprl" in output

    @pytest.mark.parametrize("owner", KEYED_ROLES)
    def test_unusable_role_key(self, project: Path, owner: str) -> None:
        """An agent's or recipient's key that can't be locked to is refused."""
        path = project / f"{owner}.public_key.pprl"
        key = _pprl_file.read(path)
        held = key.members[Member.KEY][owner]
        member = {owner: {**held, "public": unusable_public_key()}}
        write_again(path, {Member.KEY: member}, key.header)
        _bundles_refused(project, msg.FILE_DAMAGED)

    def test_keeps_no_copy(self, project: Path) -> None:
        """The coordinator's workspace keeps no copy of the secret.

        The secret is in none of its files, the bundles included. Nothing
        shown or logged contains it.
        """
        rc, output = run_in(project, ["bundles"])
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

    def test_new_set_same_keys(self, project: Path) -> None:
        """Bundles written again make a new set and a new secret, with the same keys.

        An earlier bundle stops pprl bundles, so no site is left with a
        secret that another site doesn't have. Once the bundles are deleted,
        a new set is written, and each site unlocks the new secret with the
        private key it already has.
        """
        rc, output = run_in(project, ["bundles"])
        assert rc == 0, output
        first = _unlocked(_received(project, "site_a"), "site_a")
        before = (project / "outbox" / "site_a" / "site_a.bundle.pprl").read_bytes()
        _bundles_refused(project, msg.BUNDLE_EXISTS)
        assert (
            project / "outbox" / "site_a" / "site_a.bundle.pprl"
        ).read_bytes() == before
        old_set = _pprl_file.read_header(
            project.parent / "site_a" / "site_a.bundle.pprl"
        )
        for path in _written_by_bundles(project):
            path.unlink()
        rc, output = run_in(project, ["bundles"])
        assert rc == 0, output
        folder = _received(project, "site_a")
        assert _unlocked(folder, "site_a") != first
        new_set = _pprl_file.read_header(folder / "site_a.bundle.pprl")
        assert new_set["bundle_set"] != old_set["bundle_set"]
        assert _unlocked(_received(project, "site_b"), "site_b") == _unlocked(
            folder, "site_a"
        )

    def test_needs_every_key(self, project: Path) -> None:
        """A missing public key stops it, names the file, and writes nothing."""
        (project / "site_b.public_key.pprl").unlink()
        output = _bundles_refused(project, msg.FILE_NOT_FOUND)
        assert "site_b.public_key.pprl" in output

    def test_other_project(self, project: Path) -> None:
        """A public key from another project is refused."""
        rewrite_header(project / "site_b.public_key.pprl", project=OTHER_ID)
        _bundles_refused(project, msg.FILE_OTHER_PROJECT)

    def test_other_site(self, project: Path) -> None:
        """One site's public key under another site's name is refused."""
        path = project / "site_b.public_key.pprl"
        path.unlink()
        shutil.copy(project / "site_a.public_key.pprl", path)
        _bundles_refused(project, msg.FILE_OF_OTHER_SITE)

    def test_private_key_is_not_a_public_key(self, project: Path) -> None:
        """A private key sent by mistake is refused as a private key, not used."""
        path = project / "site_b.public_key.pprl"
        path.unlink()
        shutil.copy(project.parent / "site_b" / "site_b.private_key.pprl", path)
        output = _bundles_refused(project, msg.FILE_OTHER_KIND)
        assert msg.FILE_KINDS["private_key"] in output, output

    def test_unusable_key(self, project: Path) -> None:
        """A public key file that holds no usable key is refused as damaged."""
        path = project / "site_b.public_key.pprl"
        key = _pprl_file.read(path)
        write_again(path, {Member.KEY: {"site": {"public": "00"}}}, key.header)
        _bundles_refused(project, msg.FILE_DAMAGED)


def _ready_to_pack(
    folder: Path, site: str = "site_a", tables: Callable[[Path], None] | None = None
) -> None:
    """Make ``site``'s workspace ``folder``, ready for pprl pack.

    Hash runs there, and the site's linkage file is written as if no other
    site's records were linked (see write_linkage). First, ``tables``, if
    given, replaces the table exports in the folder.
    """
    _exported(folder, site)
    if tables:
        tables(folder)
    rc, output = run_in(folder, ["hash"])
    assert rc == 0, output
    write_linkage(folder)


def _exported(folder: Path, site: str = "site_a") -> None:
    """Make ``site``'s workspace ``folder``, with the exports that hash reads.

    Patients 1 to 5 are in the patient file, each with a score.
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


def _pack_refused(folder: Path, says: Message) -> str:
    """Run pprl pack in ``folder``, and check that it is refused.

    The output shows ``says``, and no tables file is written. Return the
    output.
    """
    rc, output = run_in(folder, ["pack"])
    assert rc == 1, output
    assert shows(says, output), output
    assert not shows(msg.UNEXPECTED, output), output
    assert not (folder / "outbox" / "merge" / "site_a.tables.pprl").exists()
    return output


class TestPack:
    """The person keys pprl pack makes, and the private key that unlocks its secret."""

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
            study_ids = members(folder / f"{site}.prepared.pprl", Member.STUDY_IDS)
            of_person = dict(
                zip(study_ids["person_id"], study_ids["study_id"], strict=True)
            )
            (folder / f"{site}.linkage.pprl").unlink()  # Linked with the other site
            write_linkage(folder, {of_person["1"]: shared}, hashes)
            rc, output = run_in(folder, ["pack"])
            assert rc == 0, output
        keys = {}
        for site, folder in folders.items():
            packed = folder / "outbox" / "merge" / f"{site}.tables.pprl"
            scores = packed_tables(packed)["scores"]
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

    def test_locked(self, tmp_path: Path) -> None:
        """Pack locks the tables file to the merge agent's public key.

        The file holds no person key that can be read without the merge
        agent's private key, which unlocks it. The site's own private key
        does not.
        """
        _ready_to_pack(tmp_path)
        rc, output = run_in(tmp_path, ["pack"])
        assert rc == 0, output
        path = tmp_path / "outbox" / "merge" / "site_a.tables.pprl"
        tables_file = _pprl_file.read(path)
        assert tables_file.locked
        scores = packed_tables(path)["scores"]
        assert list(scores.columns) == [PERSON_KEY, "score"]
        assert len(scores) == 5
        stored = b"".join(_parts(path)[2])
        for key in scores[PERSON_KEY]:
            assert key.encode("ascii") not in stored
        site_private = _pprl_file.read(tmp_path / "site_a.private_key.pprl")
        with pytest.raises(PprlFileError) as problem:
            _locking.unlock_for_agent(tables_file, site_private)
        assert shows(msg.AGENT_OTHER_KEY, str(problem.value))

    def test_lost_private_key(self, tmp_path: Path) -> None:
        """Without the private key, pack stops and names the missing file."""
        _ready_to_pack(tmp_path)
        (tmp_path / "site_a.private_key.pprl").unlink()
        output = _pack_refused(tmp_path, msg.PRIVATE_KEY_MISSING)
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
_OF = {"project": TEST_PROJECT, "bundle_set": TEST_SET}


class TestLockedLinkage:
    """Linkage files, which pprl link locks to each site's public key."""

    def test_locked_to_its_site(self, tmp_path: Path) -> None:
        """Pprl link locks each site's linkage file to that site's public key.

        The link agent's bundle holds every site's key. Each site's private
        key opens its own linkage file, and no other site's does.
        """
        folder = tmp_path / "link"
        _ready_to_link(folder)
        rc, output = run_in(folder, ["link"])
        assert rc == 0, output
        for site, other in zip(SITES, reversed(SITES), strict=True):
            path = folder / "outbox" / site / file_name("linkage", site)
            linkage_file = _pprl_file.read(path)
            assert linkage_file.locked, site
            assert Member.LINKAGE not in linkage_file.members, "No row in the clear"
            rows = linkage_rows(linkage_file)
            assert list(rows.columns) == [STUDY_ID, GROUP_ID], site
            with pytest.raises(PprlFileError) as problem:
                _locking.unlock_linkage(linkage_file, owner_key_files(other)[0])
            assert shows(msg.LINKAGE_OTHER_KEY, str(problem.value)), site

    def test_other_sites_key(self, tmp_path: Path) -> None:
        """Pack refuses a linkage file locked to another site's key."""
        _ready_to_pack(tmp_path)
        path = tmp_path / file_name("linkage", "site_a")
        plain = _pprl_file.read(path)
        rows = linkage_rows(plain)
        path.unlink()
        write_locked_linkage(
            path,
            rows,
            provenance=provenance("site_a"),
            inputs=plain.header["inputs"],
            site_key=owner_public_key("site_b"),
        )
        output = _pack_refused(tmp_path, msg.LINKAGE_OTHER_KEY)
        assert "site_a.linkage.pprl" in output, output

    def test_not_locked(self, tmp_path: Path) -> None:
        """Pack refuses a linkage file that is not locked, as pprl link locks it."""
        _ready_to_pack(tmp_path)
        path = tmp_path / file_name("linkage", "site_a")
        locked = _pprl_file.read(path)
        rows = linkage_rows(locked)
        path.unlink()
        _pprl_file.write(
            path,
            "linkage",
            {Member.LINKAGE: rows},
            provenance=provenance("site_a"),
            inputs=locked.header["inputs"],
        )
        _pack_refused(tmp_path, msg.LINKAGE_NOT_LOCKED)


class TestPersonKeys:
    """Group ids, and the person keys made from them with the secret."""

    def test_same_key(self) -> None:
        """The same secret, project and bundle set give the same key."""
        first = _locking.rekeying_key(SYNTH_SECRET, _OF)
        assert first == _locking.rekeying_key(SYNTH_SECRET, dict(_OF))
        assert len(first) == 32

    @pytest.mark.parametrize(
        "changes",
        [{"secret": "f" * 64}, {"project": OTHER_ID}, {"bundle_set": OTHER_ID}],
        ids=["secret", "project", "bundle_set"],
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
        """Pprl hash unlocks the secret in the site's bundle and hashes with it.

        Two sites' hashes of one person agree, because they share one secret.
        """
        rc, output = run_in(project, ["bundles"])
        assert rc == 0, output
        link_private = _pprl_file.read(
            project.parent / "link" / file_name("private_key", "link")
        )
        hashes = []
        for site in SITES:
            folder = _received(project, site)
            _ready_to_hash(folder, site)
            rc, output = run_in(folder, ["hash"])
            assert rc == 0, output
            assert shows(msg.WROTE_HASHES, output), output
            path = folder / "outbox" / "link" / f"{site}.hashes.pprl"
            hash_file = _pprl_file.read(path)
            assert hash_file.locked, "The hashes are locked to the link agent"
            hashes.append(_locking.unlock_hashes(hash_file, link_private)["hash"])
            secret = _unlocked(folder, site)
            assert secret not in output
            assert secret not in read_text(log_of(folder))
        assert sorted(hashes[0]) == sorted(hashes[1]), "The same seed: the same people"

    def test_checks_before_the_bundle(self, project: Path) -> None:
        """Before its bundle arrives, a site's hash checks its exports alone.

        It takes the settings from the site's invitation, needs no secret, and
        writes no file. Its run's data line says that it only checked, and
        counts what it checked.
        """
        folder = project.parent / "site_a"
        _ready_to_hash(folder)
        before = sorted(set(files_in(folder)) - {log_of(folder).name})
        rc, output = run_in(folder, ["hash"])
        assert rc == 0, output
        assert shows(msg.HASH_CHECKED, output), output
        assert not shows(msg.BUNDLE_MISSING, output), output
        assert sorted(set(files_in(folder)) - {log_of(folder).name}) == before
        facts = log_facts(folder)[-1]
        assert facts is not None
        assert facts["checked"] is True, facts
        assert facts["kept"] == 5, facts
        assert "records" not in facts, "Nothing was hashed"

    def test_check_finds_problems(self, project: Path) -> None:
        """Before its bundle arrives, a site's hash reports problems in the exports.

        It asks for the exports to be fixed, not for the bundle.
        """
        folder = project.parent / "site_a"
        _ready_to_hash(folder)
        (folder / "patients.csv").unlink()
        rc, output = run_in(folder, ["hash"])
        assert rc == 1, output
        assert "patients.csv" in output, output
        assert not shows(msg.BUNDLE_MISSING, output), output
        assert not (folder / "outbox" / "link").exists()

    def test_invitations_hold_no_hashing_settings(self, project: Path) -> None:
        """A site's invitation holds what checks its exports, and nothing that hashes.

        No field has its share, and there are no hashing settings or keys.
        The other roles' invitations hold none of the site's settings.
        """
        outbox = project / "outbox"
        invitation = _pprl_file.read(outbox / "site_a" / "site_a.invitation.pprl")
        settings = invitation.members[Member.SETTINGS]
        assert set(settings) == {
            "name",
            "output",
            "roles",
            "signing",
            "patient_id",
            "fields",
            "tables",
        }, settings
        assert all(set(f) == {"type", "required"} for f in settings["fields"].values())
        link = _pprl_file.read(outbox / "link" / "link.invitation.pprl")
        assert set(link.members[Member.SETTINGS]) == {
            "name",
            "output",
            "roles",
            "signing",
        }

    def test_hash_after_the_check(self, project: Path) -> None:
        """Once the bundle is saved, hash hashes the exports it checked."""
        folder = project.parent / "site_a"
        _ready_to_hash(folder)
        rc, output = run_in(folder, ["hash"])
        assert rc == 0, output
        rc, output = run_in(project, ["bundles"])
        assert rc == 0, output
        folder = _received(project, "site_a")
        rc, output = run_in(folder, ["hash"])
        assert rc == 0, output
        assert shows(msg.WROTE_HASHES, output), output
        assert "checked" not in present(log_facts(folder)[-1])

    def test_wrong_sites_bundle(self, project: Path) -> None:
        """Another site's bundle, under this site's name, does not open.

        It is locked to the other site's key.
        """
        rc, output = run_in(project, ["bundles"])
        assert rc == 0, output
        folder = project.parent / "site_a"
        shutil.copy(
            project / "outbox" / "site_b" / "site_b.bundle.pprl",
            folder / "site_a.bundle.pprl",
        )
        rc, output = run_in(folder, ["hash"])
        assert rc == 1, output
        assert shows(msg.BUNDLE_OTHER_KEY, output), output
        assert not (folder / "outbox" / "link" / "site_a.hashes.pprl").exists()

    def test_forged_bundle(self, project: Path) -> None:
        """A bundle that the link agent makes for a site is refused.

        The link agent holds every site's public key. So it could lock a
        bundle to a site's, with a secret it knows and its own key as both
        agents', and then read the site's hashes and tables. The site's
        commands refuse the bundle before they use it, even after the site
        saves the link agent's own invitation in its workspace.
        """
        rc, output = run_in(project, ["bundles"])
        assert rc == 0, output
        folder = _received(project, "site_a")
        _ready_to_hash(folder)
        path = folder / "site_a.bundle.pprl"
        contents = _bundle.read(
            path, _pprl_file.read(folder / "site_a.private_key.pprl"), "site"
        )
        path.unlink()
        link_key = _pprl_file.read(project / "link.public_key.pprl")
        own = link_key.members[Member.KEY]["link"]["public"]
        forger = coordinator_key_file(os.urandom(32))
        _bundle.write(
            path,
            [
                _bundle.Part(
                    contents,
                    {"secret": "0" * SECRET_LENGTH, "link": own, "merge": own},
                    _locking.role_key(
                        _pprl_file.read(project / "site_a.public_key.pprl"), "site"
                    ),
                )
            ],
            signing_file=forger,
        )
        invitation = folder / "site_a.invitation.pprl"
        invitation.unlink()
        _bundle.write_invitation(
            invitation,
            contents
            | {"roles": ["site"], "signing": _locking.public_signing_key(forger)},
        )
        for command in ("hash", "pack"):
            rc, output = run_in(folder, [command])
            assert rc == 1, output
            assert shows(msg.BUNDLE_NOT_SIGNED, output), output
            assert not style_problems(output, rejected=True), output
        assert not (folder / "outbox" / "link" / "site_a.hashes.pprl").exists()

    def test_damaged_bundle(self, project: Path) -> None:
        """A bundle cut short is refused."""
        rc, output = run_in(project, ["bundles"])
        assert rc == 0, output
        folder = _received(project, "site_a")
        path = folder / "site_a.bundle.pprl"
        path.write_bytes(path.read_bytes()[:-8])
        rc, output = run_in(folder, ["hash"])
        assert rc == 1, output
        assert shows(msg.BUNDLE_UNUSABLE, output), output
        assert not (folder / "outbox" / "link" / "site_a.hashes.pprl").exists()

    def test_reissued_bundle(self, project: Path) -> None:
        """A reissued bundle works with the keys the site has.

        The coordinator writes the bundles again, as a new set. The exports,
        hashed anew, are hashed with the new secret.
        """
        rc, output = run_in(project, ["bundles"])
        assert rc == 0, output
        folder = _received(project, "site_a")
        _ready_to_hash(folder)
        rc, output = run_in(folder, ["hash"])
        assert rc == 0, output
        sent = folder / "outbox" / "link" / "site_a.hashes.pprl"
        link_private = _pprl_file.read(
            project.parent / "link" / file_name("private_key", "link")
        )
        before = _locking.unlock_hashes(_pprl_file.read(sent), link_private)["hash"]
        for path in _written_by_bundles(project):
            path.unlink()
        rc, output = run_in(project, ["bundles"])
        assert rc == 0, output
        _received(project, "site_a")
        sent.unlink()
        rc, output = run_in(folder, ["hash"])
        assert rc == 0, output
        after = _locking.unlock_hashes(_pprl_file.read(sent), link_private)["hash"]
        assert not set(before) & set(after), "The new secret"

    def test_lost_private_key(self, project: Path) -> None:
        """Without the private key, hash stops and names the missing file."""
        rc, output = run_in(project, ["bundles"])
        assert rc == 0, output
        folder = _received(project, "site_a")
        _ready_to_hash(folder)
        (folder / "site_a.private_key.pprl").unlink()
        rc, output = run_in(folder, ["hash"])
        assert rc == 1, output
        assert shows(msg.PRIVATE_KEY_MISSING, output), output
        assert "site_a.private_key.pprl" in output, output

    def test_destroyed_workspace(self, project: Path) -> None:
        """Destroying a workspace deletes its private key.

        The site's bundle, if kept elsewhere, does not unlock in a new
        workspace. pprl says what to do, and hashes nothing.
        """
        rc, output = run_in(project, ["bundles"])
        assert rc == 0, output
        folder = _received(project, "site_a")
        rc, output = run_in(folder, ["destroy"], DESTROY_YES)
        assert rc == 0, output
        assert not (folder / "site_a.private_key.pprl").exists()
        rc, output = run_in(folder, ["hash"])
        assert rc == 1, output
        new = _site_workspace(project.parent, "site_a", "new")
        shutil.copy(project / "outbox" / "site_a" / "site_a.bundle.pprl", new)
        _ready_to_hash(new)
        rc, output = run_in(new, ["hash"])
        assert rc == 1, output
        assert shows(msg.BUNDLE_OTHER_KEY, output), output
        assert not (new / "outbox" / "link" / "site_a.hashes.pprl").exists()


def _ready_to_link(folder: Path) -> Path:
    """Make the link agent's workspace ``folder``, with each site's hash file.

    Each hash file is locked to the link agent's public key, as pprl hash
    locks it. The plain hash files they were made from are in a staging
    folder beside the workspace. Return that folder.
    """
    staging = folder.parent / "staging"
    staging.mkdir()
    synthesize_sites(staging, two_site_scenario(shared=5, only_a=1, only_b=1))
    assert hash_both_sites(staging) == [0, 0]
    make_workspace(folder, role="link")
    for site in SITES:
        name = file_name("hashes", site)
        locked_copy(staging / name, folder / name)
    return staging


def _byte_changed(parts: list[bytes]) -> None:
    """Change one byte of a hash file's locked hashes, for ``_reframed``."""
    hashes = bytearray(parts[1])
    hashes[5] ^= 1
    parts[1] = bytes(hashes)


def _link_refused(folder: Path, says: Message) -> str:
    """Run pprl link in ``folder``, and check that it is refused.

    The output shows ``says``, no linkage file is written, and the hash
    files are kept. Return the output.
    """
    rc, output = run_in(folder, ["link"])
    assert rc == 1, output
    assert shows(says, output), output
    assert not shows(msg.UNEXPECTED, output), output
    assert not list(folder.glob("outbox/site_*/*.linkage.pprl"))
    assert not list(folder.glob(".tmp.*"))
    for site in SITES:
        assert (folder / file_name("hashes", site)).exists()
    return output


class TestLockedHashes:
    """Hash files, which pprl hash locks to the link agent's public key."""

    def test_links(self, tmp_path: Path) -> None:
        """Pprl link unlocks each site's hash file with the link agent's private key.

        It links them as it would the same hashes unlocked, and leaves no
        unlocked copy behind.
        """
        folder = tmp_path / "link"
        _ready_to_link(folder)
        rc, output = run_in(folder, ["link"])
        assert rc == 0, output
        for site in SITES:
            assert (folder / "outbox" / site / file_name("linkage", site)).exists()
        assert not list(folder.glob(".tmp.*"))

    def test_no_hash_in_the_clear(self, tmp_path: Path) -> None:
        """A hash file holds no hash that can be read without the link agent's key.

        The site's own private key does not unlock it either.
        """
        folder = tmp_path / "link"
        staging = _ready_to_link(folder)
        path = folder / file_name("hashes", "site_a")
        plain = members(staging / file_name("hashes", "site_a"), Member.HASHES)
        stored = b"".join(_parts(path)[2])
        for value in plain["hash"]:
            assert value.encode("ascii") not in stored
        site_private, _ = _key_pair(tmp_path)
        with pytest.raises(PprlFileError) as problem:
            _locking.unlock_hashes(_pprl_file.read(path), site_private)
        assert shows(msg.AGENT_OTHER_KEY, str(problem.value))

    def test_not_locked(self, tmp_path: Path) -> None:
        """Pprl link refuses a hash file that is not locked."""
        folder = tmp_path / "link"
        staging = _ready_to_link(folder)
        name = file_name("hashes", "site_b")
        (folder / name).unlink()
        shutil.copy(staging / name, folder / name)
        output = _link_refused(folder, msg.HASHES_NOT_LOCKED)
        assert name in output, output

    def test_other_key(self, tmp_path: Path) -> None:
        """Pprl link refuses a hash file locked to another public key."""
        folder = tmp_path / "link"
        staging = _ready_to_link(folder)
        name = file_name("hashes", "site_b")
        (folder / name).unlink()
        locked_copy(staging / name, folder / name, link_key=other_public_key())
        _link_refused(folder, msg.AGENT_OTHER_KEY)

    def test_site_bound(self, tmp_path: Path) -> None:
        """A hash file passed off as another site's does not unlock.

        Each site's hash file is renamed, and its header changed, to be the
        other site's.
        """
        folder = tmp_path / "link"
        _ready_to_link(folder)
        first, second = (folder / file_name("hashes", site) for site in SITES)
        _reframed(first, header=lambda h: h.update(site=SITES[1]))
        _reframed(second, header=lambda h: h.update(site=SITES[0]))
        staged = folder / "staged"
        first.rename(staged)
        second.rename(first)
        staged.rename(second)
        _link_refused(folder, msg.AGENT_OTHER_KEY)

    def test_changed(self, tmp_path: Path) -> None:
        """A hash file whose locked hashes were changed counts as damaged."""
        folder = tmp_path / "link"
        _ready_to_link(folder)
        _reframed(folder / file_name("hashes", "site_b"), parts=_byte_changed)
        _link_refused(folder, msg.FILE_DAMAGED)

    def test_without_private_key(self, tmp_path: Path) -> None:
        """Pprl link stops without the link agent's private key, and names it."""
        folder = tmp_path / "link"
        _ready_to_link(folder)
        (folder / "link.private_key.pprl").unlink()
        output = _link_refused(folder, msg.PRIVATE_KEY_MISSING)
        assert "link.private_key.pprl" in output, output
        assert not shows(msg.HASHES_NOT_LOCKED, output), output


# A hash file's table, as a CSV file.
HASHES_CSV = b"hash\nabc\n"


def _locked_hashes(
    folder: Path,
    payload: bytes | None = None,
    rows: object = 1,
    columns: object = None,
) -> PprlFile:
    """Write a hash file in ``folder``, locked as pprl hash locks it, and read it.

    ``payload`` stands for the hashes' compressed CSV, HASHES_CSV by
    default, and ``rows`` and ``columns`` for what the file seals that the
    table holds. Only a deliberate edit could make them differ.
    """
    table = zlib.compress(HASHES_CSV) if payload is None else payload
    path = folder / file_name("hashes", "site_a")
    secret_file = PprlFile({}, path, {Member.KEY: agent_keys()})
    columns = ["hash"] if columns is None else columns
    # The rows and columns may be of any type, as an edited file's may be.
    compressed = _locking.Compressed(table, rows, columns)  # ty: ignore[invalid-argument-type]
    _locking.write_for_agent(
        path,
        "hashes",
        {Member.HASHES: compressed},
        secret_file,
        provenance=provenance("site_a"),
        inputs=[],
    )
    return _pprl_file.read(path)


def _csv(locked: PprlFile) -> bytes:
    """Unlock the hash file ``locked``, and return its hashes' CSV."""
    unlocked = _locking.unlock_for_agent(locked, agent_private_key("link"))
    return b"".join(unlocked.blocks(Member.HASHES))


def _unlock_refused(locked: PprlFile, private: PprlFile | None = None) -> None:
    """Check that the hash file ``locked`` counts as damaged.

    It is unlocked with ``private``, by default the link agent's private key.
    """
    with pytest.raises(PprlFileError) as problem:
        _locking.unlock_hashes(locked, private or agent_private_key("link"))
    assert shows(msg.FILE_DAMAGED, str(problem.value)), str(problem.value)


def _resealed(monkeypatch: pytest.MonkeyPatch, change: Callable[[dict], bytes]) -> None:
    """Have pprl seal what ``change`` makes of a locked file's seal, instead of it.

    The seal holds the file key, and each table's name, rows and columns.
    """
    real = _locking._sealed

    def sealed(key_file: PprlFile, data: bytes, info: bytes, name: str) -> bytes:
        return real(key_file, change(json.loads(data)), info, name)

    monkeypatch.setattr(_locking, "_sealed", sealed)


class _ShortKeys:
    """AESGCM, drawing 128-bit file keys rather than pprl's 256-bit ones."""

    def __new__(cls, key: bytes) -> AESGCM:
        return AESGCM(key)

    @staticmethod
    def generate_key(bit_length: int) -> bytes:  # noqa: ARG004
        return os.urandom(16)


# Changes to what a hash file seals, each of which makes it damaged.
SEAL_CHANGES = {
    "not JSON": lambda _: b"not JSON",
    "without its key": lambda seal: json.dumps({"tables": seal["tables"]}).encode(),
    "without its tables": lambda seal: json.dumps(seal | {"tables": []}).encode(),
    "a table that is not described": (
        lambda seal: json.dumps(seal | {"tables": ["hashes"]}).encode()
    ),
}
# Tables that a hash file seals, as rows and columns, each of which makes it
# damaged.
SEALED_TABLES = {
    "negative rows": {"rows": -1},
    "rows not a whole number": {"rows": 1.5},
    "rows true": {"rows": True},
    "columns not a list": {"columns": "hash"},
    "a column not text": {"columns": ["hash", 7]},
    "more rows than it has": {"rows": 2},
    "fewer rows than it has": {"rows": 0},
    "other columns": {"columns": ["other"]},
}
# Compressed tables that a hash file holds, each of which makes it damaged.
PAYLOADS = {
    "without the stream's end": zlib.compress(HASHES_CSV)[:-4],
    "with data after the stream": zlib.compress(HASHES_CSV) + b"\0",
    "not compressed": HASHES_CSV,
    "an empty file": zlib.compress(b""),
    "nothing": b"",
    "not UTF-8": zlib.compress(b"hash\n\xff\xfe\n"),
    "not CSV": zlib.compress(b'hash\n"abc\n'),
}


class TestLockedContents:
    """A hash file whose locked contents are not as pprl seals and writes them.

    Only a deliberate edit, by someone who could lock to the link agent's
    key, could make one. Each counts as damaged, and unlocks nothing.
    """

    def test_unlocks(self, tmp_path: Path) -> None:
        """A hash file written as these tests write one unlocks."""
        locked = _locked_hashes(tmp_path)
        unlocked = _locking.unlock_for_agent(locked, agent_private_key("link"))
        assert unlocked.tables == {Member.HASHES: (1, ["hash"])}
        assert unlocked.frame(Member.HASHES)["hash"].tolist() == ["abc"]
        assert _csv(locked) == HASHES_CSV

    @pytest.mark.parametrize("change", SEAL_CHANGES.values(), ids=SEAL_CHANGES)
    def test_seal_changed(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        change: Callable[[dict], bytes],
    ) -> None:
        """A hash file that seals anything but its key and its tables is damaged."""
        _resealed(monkeypatch, change)
        _unlock_refused(_locked_hashes(tmp_path))

    def test_short_key(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """A hash file locked with a shorter key than pprl's is damaged.

        It is damaged even though it was locked with that key throughout.
        """
        monkeypatch.setattr(_locking, "AESGCM", _ShortKeys)
        _unlock_refused(_locked_hashes(tmp_path))

    @pytest.mark.parametrize("sealed", SEALED_TABLES.values(), ids=SEALED_TABLES)
    def test_table_not_as_sealed(self, tmp_path: Path, sealed: dict) -> None:
        """A hash file whose table is not as its seal describes it is damaged."""
        _unlock_refused(_locked_hashes(tmp_path, **sealed))

    @pytest.mark.parametrize("names", [["scores"], ["../up"], ["con"], ["a", "A"]])
    def test_names_unsafe_in_paths(self, tmp_path: Path, names: list[str]) -> None:
        """Sealed tables whose names are unsafe in a path make the file damaged."""
        tables = [{"name": name, "rows": 1, "columns": ["a"]} for name in names]
        seal = json.dumps({"key": "00" * 32, "tables": tables}).encode()
        locked = _locked_hashes(tmp_path)
        if names == ["scores"]:
            assert _locking._opened(seal, names, locked)[1] == {"scores": (1, ["a"])}
            return
        with pytest.raises(PprlFileError) as problem:
            _locking._opened(seal, names, locked)
        assert shows(msg.FILE_DAMAGED, str(problem.value)), str(problem.value)

    @pytest.mark.parametrize("payload", PAYLOADS.values(), ids=PAYLOADS)
    def test_table_not_whole(self, tmp_path: Path, payload: bytes) -> None:
        """A hash file whose table is not one whole compressed CSV is damaged."""
        _unlock_refused(_locked_hashes(tmp_path, payload))

    @pytest.mark.parametrize("value", ["00", "not hexadecimal"])
    def test_unusable_private_key(self, tmp_path: Path, value: str) -> None:
        """A private key file that holds no usable key unlocks nothing."""
        private = agent_private_key("link")
        private.members[Member.KEY]["private"] = value
        _unlock_refused(_locked_hashes(tmp_path), private)

    def test_other_key(self, tmp_path: Path) -> None:
        """Another agent's private key does not unlock a hash file.

        The message names the file, its site and its kind, so the coordinator
        knows which file to ask for again.
        """
        with pytest.raises(PprlFileError) as problem:
            _locking.unlock_for_agent(
                _locked_hashes(tmp_path), agent_private_key("merge")
            )
        text = str(problem.value)
        assert shows(msg.AGENT_OTHER_KEY, text), text
        kind = msg.FILE_KINDS["hashes"]
        for named in ("site_a.hashes.pprl", "the site_a participant", kind):
            assert named in text, named

    def test_rows_counted_in_chunks(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A table's rows are counted over every chunk of rows read.

        So a table of more rows than one chunk unlocks only with all of them.
        """
        monkeypatch.setattr(_locking, "CHUNK_ROWS", 2)
        table = b"hash\n" + b"".join(b"%d\n" % i for i in range(5))
        hashes = _locking.unlock_hashes(
            _locked_hashes(tmp_path, zlib.compress(table), rows=5),
            agent_private_key("link"),
        )
        assert hashes["hash"].tolist() == [str(i) for i in range(5)]
        assert hashes.index.tolist() == list(range(5))
        fewer = tmp_path / "fewer"
        fewer.mkdir()
        _unlock_refused(_locked_hashes(fewer, zlib.compress(table), rows=4))

    @pytest.mark.parametrize("over", [0, 1], ids=["at the limit", "past it"])
    def test_expansion_limit(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, over: int
    ) -> None:
        """A table may grow to _MAX_RATIO times its encrypted bytes, plus _HEADROOM.

        Both are counted over every chunk, and a table that grows
        past the limit is refused as soon as it does. The table may come
        closest to the limit before its last chunk, which may hold little but
        the end of the compressed stream. Where the chunks fall depends on the
        platform's zlib.
        """
        monkeypatch.setattr(_locking, "CHUNK", SMALL_CHUNK)
        monkeypatch.setattr(_locking, "_MAX_RATIO", 1)
        rows = 20_000
        table = b"hash\n" + b"abcdefgh\n" * rows
        compressed = zlib.compress(table)
        locked = _locked_hashes(tmp_path, compressed, rows=rows)
        decompressor = zlib.decompressobj()
        encrypted, grown, needed = 0, 0, 0
        for start in range(0, len(compressed), SMALL_CHUNK):
            chunk = compressed[start : start + SMALL_CHUNK]
            encrypted += len(chunk) + SEALED_CHUNK - SMALL_CHUNK
            grown += len(decompressor.decompress(chunk))
            needed = max(needed, grown - encrypted)
        assert encrypted > 4 * SEALED_CHUNK, "The table takes several chunks"
        assert encrypted == sum(len(b) for b in locked.blocks(Member.HASHES))
        monkeypatch.setattr(_locking, "_HEADROOM", needed - over)
        if not over:
            assert _csv(locked) == table
            return
        with pytest.raises(PprlFileError) as problem:
            _locking.unlock_hashes(locked, agent_private_key("link"))
        assert shows(msg.FILE_TOO_LARGE, str(problem.value)), str(problem.value)
        assert locked.path.name in str(problem.value), "The message names the file"

    def test_decompressed_a_block_at_a_time(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A chunk that decompresses to several blocks unlocks whole."""
        monkeypatch.setattr(_locking, "BLOCK", 16)
        rows = 50
        table = b"hash\n" + b"abcdefgh\n" * rows
        locked = _locked_hashes(tmp_path, zlib.compress(table), rows=rows)
        assert _csv(locked) == table

    def test_expansion_stopped_early(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A table that grows past the limit is refused within a block of it.

        Its chunk is never decompressed whole, so refusing it takes little
        memory, however far the chunk would grow.
        """
        expanded = 32 << 20
        locked = _locked_hashes(tmp_path, zlib.compress(bytes(expanded)), rows=1)
        monkeypatch.setattr(_locking, "_HEADROOM", 0)
        unlocked = _locking.unlock_for_agent(locked, agent_private_key("link"))
        tracemalloc.start()
        try:
            with pytest.raises(PprlFileError) as problem:
                for _block in unlocked.blocks(Member.HASHES):
                    pass
            _current, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        assert shows(msg.FILE_TOO_LARGE, str(problem.value)), str(problem.value)
        assert peak < expanded / 8, peak


# A clinical value for each of the five patients of a test's site, long
# enough that it would not turn up in encrypted bytes by chance.
CLINICAL = [f"73105529140{i}" for i in range(1, 6)]


def _clinical_tables(folder: Path) -> None:
    """Make the CLINICAL values the scores in a site's workspace ``folder``."""
    rows = "".join(f"{i},{value}\n" for i, value in enumerate(CLINICAL, start=1))
    path = folder / "tables" / "scores.csv"
    write_text(path, f"person_id,score\n{rows}", replace=True)


def _ready_to_hash_tables(folder: Path) -> None:
    """Make a site's workspace ``folder``, ready for pprl hash.

    The CLINICAL values are the scores.
    """
    _exported(folder)
    _clinical_tables(folder)


def _ready_to_merge(folder: Path) -> None:
    """Make the merge agent's workspace ``folder``, ready for pprl merge.

    Each site's tables file has the CLINICAL values as its scores.
    """
    make_workspace(folder, role="merge", site=None)
    _write_tables(folder)


def _write_tables(folder: Path, merge_key: str | None = None) -> None:
    """Put each site's tables file in ``folder``, with the CLINICAL values as scores.

    Each is locked to ``merge_key``, or else to the test merge agent's key,
    and packed with linkage files from one run of pprl link.
    """
    hashes = [
        {"kind": "hashes", "id": str(uuid.uuid4()), "site": site, "inputs": []}
        for site in SITES
    ]
    for site in SITES:
        keys = [hashlib.sha256(f"{site} {i}".encode()).hexdigest() for i in range(5)]
        linkage = {
            "kind": "linkage",
            "id": str(uuid.uuid4()),
            "site": site,
            "inputs": hashes,
        }
        write_locked_tables(
            folder / file_name("tables", site),
            {"scores": pd.DataFrame({PERSON_KEY: sorted(keys), "score": CLINICAL})},
            provenance=provenance(site),
            inputs=[linkage],
            merge_key=merge_key,
        )


# Each command that has working files: what makes a folder ready for it, and
# the module and name of the function that writes its output.
WITH_WORKING_FILES = {
    "hash": (_ready_to_hash_tables, _pprl_file, "write"),
    "pack": (
        lambda folder: _ready_to_pack(folder, tables=_clinical_tables),
        _locking,
        "write_for_agent",
    ),
    "merge": (_ready_to_merge, _locking, "write_merged"),
}
# When a command is killed, and the code that has it stop there, as if killed.
KILLED = {
    "after its first write": (
        "real = _working.WorkingFile.write; "
        "_working.WorkingFile.write = "
        "lambda *given: (real(*given), os._exit(9) if given[1] else None)"
    ),
    "before it tidies up": (
        "tempfile.TemporaryDirectory.cleanup = lambda _: os._exit(9)"
    ),
}


class _Recorder:
    """A stand-in for AESGCM that adds each key it draws to ``drawn``."""

    def __init__(self) -> None:
        self.drawn = []

    def __call__(self, key: bytes) -> AESGCM:
        return AESGCM(key)

    def generate_key(self, bit_length: int) -> bytes:
        self.drawn.append(AESGCM.generate_key(bit_length))
        return self.drawn[-1]


class TestNeverReadable:
    """No command writes what it locks or unlocks where it can be read.

    This holds for its working files too, even those it deletes again.
    """

    def test_hash(self, tmp_path: Path) -> None:
        """Pprl hash writes no hash that can be read.

        Its working files have no clinical value that can be read either.
        The prepared file itself holds the rows it kept.
        """
        _ready_to_hash_tables(tmp_path)
        with written() as found:
            rc, output = run_in(tmp_path, ["hash"])
        assert rc == 0, output
        assert not found.holding(hash_rows(sent_hashes(tmp_path))["hash"])
        assert found.holding(CLINICAL), "The prepared file"
        assert found.working().contents, "It has working files"
        assert not found.working().holding(CLINICAL)

    def test_link(self, tmp_path: Path) -> None:
        """Pprl link writes no hash, nor any group id, that can be read."""
        staging = _ready_to_link(tmp_path / "link")
        hash_files = [_pprl_file.read(staging / file_name("hashes", s)) for s in SITES]
        with written() as found:
            rc, output = run_in(tmp_path / "link", ["link"])
        assert rc == 0, output
        for site, hash_file in zip(SITES, hash_files, strict=True):
            path = tmp_path / "link" / "outbox" / site / file_name("linkage", site)
            assert not found.holding(hash_rows(hash_file)["hash"]), site
            assert not found.holding(linkage_rows(_pprl_file.read(path))[GROUP_ID])

    def test_pack(self, tmp_path: Path) -> None:
        """Pprl pack writes no id, person key or clinical value that can be read."""
        _ready_to_pack(tmp_path, tables=_clinical_tables)
        linkage_file = _pprl_file.read(tmp_path / file_name("linkage", "site_a"))
        groups = linkage_rows(linkage_file)[GROUP_ID]
        with written() as found:
            rc, output = run_in(tmp_path, ["pack"])
        assert rc == 0, output
        packed = packed_tables(tmp_path / "outbox" / "merge" / "site_a.tables.pprl")
        assert sorted(packed["scores"]["score"]) == CLINICAL
        assert found.working().contents, "It has working files"
        for secret in (
            groups,
            packed["scores"][PERSON_KEY],
            CLINICAL,
        ):
            assert not found.holding(secret)

    @pytest.mark.parametrize("command", WITH_WORKING_FILES)
    def test_key(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str
    ) -> None:
        """The key of a command's working files is not in any file, or shown."""
        WITH_WORKING_FILES[command][0](tmp_path)
        recorder = _Recorder()
        monkeypatch.setattr(_working, "AESGCM", recorder)
        with written() as found:
            rc, output = run_in(tmp_path, [command])
        assert rc == 0, output
        [key] = recorder.drawn
        texts = [key.hex(), base64.b64encode(key).decode("ascii")]
        assert not found.holding([key, *texts])
        assert not any(text in output for text in texts)

    @pytest.mark.parametrize("command", WITH_WORKING_FILES)
    @pytest.mark.parametrize("when", KILLED)
    def test_killed(self, tmp_path: Path, command: str, when: str) -> None:
        """A run that is killed leaves working files that can't be read."""
        WITH_WORKING_FILES[command][0](tmp_path)
        script = (
            "import os, tempfile; from pprl_kit import _working; "
            f"from pprl_kit.cli import main; {KILLED[when]}; main(['{command}'])"
        )
        done = run_text(
            [sys.executable, "-c", script], cwd=tmp_path, capture_output=True
        )
        assert done.returncode == 9, done.stderr
        [folder] = [path for path in tmp_path.glob(".tmp.*") if path.is_dir()]
        left = Written(contents=[(p, p.read_bytes()) for p in folder.iterdir()])
        assert left.contents
        assert not left.holding(CLINICAL)

    @pytest.mark.parametrize("command", WITH_WORKING_FILES)
    @pytest.mark.parametrize("when", ["as it works", "as it writes its output"])
    def test_changed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str, when: str
    ) -> None:
        """A command whose working files change under it stops, and writes nothing.

        It shows and logs no clinical value. Run again, it succeeds.
        """
        ready, module, writer = WITH_WORKING_FILES[command]
        ready(tmp_path)
        before = {p for p in tmp_path.rglob("*") if p.is_file()}
        owner, name = (
            (_working.WorkingFile, "blocks")
            if when == "as it works"
            else (module, writer)
        )
        real, changed = getattr(owner, name), []

        def after_change(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 (passed on)
            if not changed:
                for path in tmp_path.glob(".tmp.*/*"):
                    held = path.read_bytes()
                    path.write_bytes(held[:-1] + bytes([held[-1] ^ 1]))
                    changed.append(path)
            return real(*args, **kwargs)

        with monkeypatch.context() as patched:
            patched.setattr(owner, name, after_change)
            rc, output = run_in(tmp_path, [command])
        assert changed, "It has working files"
        assert rc == 1, output
        assert shows(msg.UNEXPECTED, output), output
        [log] = tmp_path.glob("*.log")
        assert not any(value in output + read_text(log) for value in CLINICAL)
        assert {p for p in tmp_path.rglob("*") if p.is_file()} == before | {log}
        rc, output = run_in(tmp_path, [command])
        assert rc == 0, output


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


def _recipient_private(folder: Path) -> PprlFile:
    """Make the recipient's key pair in ``folder``, once. Return its private key."""
    recipient_key_pair(folder)
    return _pprl_file.read(folder / file_name("private_key", "recipient"))


def _key_file(folder: Path, public: Path) -> PprlFile:
    """Write the merge agent's bundle in ``folder``, holding the key in ``public``.

    Return it opened, as merge opens it to read the recipient's public key.
    """
    path = folder / MERGE_BUNDLE
    write_bundle_file(path, "merge", merge_key(public))
    return open_test_bundle(path, "merge")


def _merged(folder: Path, miscount: int = 0, signer: PprlFile | None = None) -> Path:
    """Write a merged dataset file of MERGED_TABLES in ``folder``.

    Lock it to the recipient's public key, as the merge agent's bundle
    holds it, from the recipient's key pair in ``folder``, and sign it with
    the signing key of the private key file ``signer``: by default the test
    merge agent's. ``miscount`` is added to the rows that the file seals
    for its first table. Return the file's path.
    """
    key_path = folder / MERGE_BUNDLE
    if key_path.exists():
        key_file = open_test_bundle(key_path, "merge")
    else:
        key_file = _key_file(folder, recipient_key_pair(folder))
    compressed = {}
    for place, (name, frame) in enumerate(MERGED_TABLES.items()):
        compressed[name] = _locking.compress_frame(frame)
        compressed[name].rows += miscount if place == 0 else 0
    path = folder / file_name("merged")
    _locking.write_merged(
        path,
        compressed,
        key_file,
        signer or agent_private_key("merge"),
        provenance=provenance(),
        inputs=[TABLES_INPUT],
    )
    return path


def _rendered(frame: pd.DataFrame) -> bytes:
    """Return the CSV file that pprl writes for ``frame``."""
    return frame.to_csv(index=False, lineterminator="\n").encode("utf-8")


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
    "site": lambda h: h.update(site="site_a"),
    "project": lambda h: h.update(project=OTHER_ID),
    "bundle_set": lambda h: h.update(bundle_set=OTHER_ID),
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
    """Locking a merged dataset file to the recipient's public key, and unlocking it."""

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
            _locking.unlock_merged(
                _pprl_file.read(merged), private, recipient_bundle(), output
            )
        assert shows(says, str(problem.value)), str(problem.value)
        assert merged.name in str(problem.value), "The message names the file"
        assert not output.exists()
        assert not list(merged.parent.glob(".tmp.*"))

    def test_unlocks(self, tmp_path: Path) -> None:
        """A merged dataset file unlocks with the recipient's private key.

        Each table is written as a CSV file, as it was before it was locked.
        """
        private = _recipient_private(tmp_path)
        merged = _merged(tmp_path)
        output = tmp_path / "merged"
        rows = _locking.unlock_merged(
            _pprl_file.read(merged), private, recipient_bundle(), output
        )
        assert rows == {name: len(frame) for name, frame in MERGED_TABLES.items()}
        assert sorted(p.name for p in output.iterdir()) == sorted(
            f"{name}.csv" for name in MERGED_TABLES
        )
        for name, frame in MERGED_TABLES.items():
            table = output / f"{name}.csv"
            assert table.read_bytes() == _rendered(frame)
            assert read_strings_csv(table).equals(frame), name

    def test_header_names_no_counts(self, tmp_path: Path) -> None:
        """The header names each table, and gives none of its rows or columns."""
        header = _pprl_file.read_header(_merged(tmp_path))
        assert header["kind"] == "merged"
        assert header["site"] is None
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
        first = _merged(tmp_path).read_bytes()
        _first_line, _header, parts = _parts(tmp_path / "merged.pprl")
        for frame in MERGED_TABLES.values():
            text = _rendered(frame)
            assert text[:40] not in first
            assert text[:40] not in b"".join(parts)
            packed = zlib.compress(text)
            assert packed[:40] not in b"".join(parts)
        (tmp_path / "merged.pprl").unlink()
        _merged(tmp_path)
        assert _parts(tmp_path / "merged.pprl")[2] != parts

    def test_other_key(self, tmp_path: Path) -> None:
        """A site's private key does not unlock the file."""
        merged = _merged(tmp_path)
        other, _ = _key_pair(tmp_path, "site_b")
        self._refused(merged, other, msg.MERGED_OTHER_KEY)

    @pytest.mark.parametrize("change", BOUND_CHANGES.values(), ids=BOUND_CHANGES.keys())
    def test_header_authenticated(
        self, tmp_path: Path, change: Callable[[dict], None]
    ) -> None:
        """A file whose header was changed does not unlock.

        This covers a file passed off as a site's, or another project's or
        bundle set's, or as made from other files, or with other tables. The
        signature covers what the key is bound to, so it fails first.
        """
        private = _recipient_private(tmp_path)
        merged = _merged(tmp_path)
        _reframed(merged, header=change)
        self._refused(merged, private, msg.MERGED_NOT_SIGNED)

    @pytest.mark.parametrize(
        "change", MEMBER_CHANGES.values(), ids=MEMBER_CHANGES.keys()
    )
    def test_members_authenticated(
        self, tmp_path: Path, change: Callable[[list[bytes]], object]
    ) -> None:
        """A file whose tables were changed in any way counts as damaged."""
        private = _recipient_private(tmp_path)
        merged = _merged(tmp_path)
        _reframed(merged, parts=change)
        self._refused(merged, private)

    def test_unchanged_reframing_unlocks(self, tmp_path: Path) -> None:
        """A file framed again with no change still unlocks.

        This way each changed file fails only because of what was changed.
        """
        private = _recipient_private(tmp_path)
        merged = _merged(tmp_path)
        _reframed(merged)
        _locking.unlock_merged(
            _pprl_file.read(merged), private, recipient_bundle(), tmp_path / "out"
        )
        assert len(_chunks(_parts(merged)[2][1])) > 2, "Several chunks to change"

    def test_cut_short(self, tmp_path: Path) -> None:
        """A merged dataset file cut short counts as damaged when it is read."""
        merged = _merged(tmp_path)
        merged.write_bytes(merged.read_bytes()[:-20])
        with pytest.raises(PprlFileError) as problem:
            _pprl_file.read(merged)
        assert shows(msg.FILE_DAMAGED, str(problem.value))

    def test_rows_not_as_sealed(self, tmp_path: Path) -> None:
        """A table with other rows than the file seals counts as damaged.

        No table is written, even those that were whole.
        """
        private = _recipient_private(tmp_path)
        self._refused(_merged(tmp_path, miscount=1), private)

    def test_signed_by_another_key(self, tmp_path: Path) -> None:
        """A file signed with any key but the merge agent's is refused."""
        private = _recipient_private(tmp_path)
        other = PprlFile(
            {},
            tmp_path / file_name("private_key", "merge"),
            {
                Member.KEY: {
                    "signing": Ed25519PrivateKey.generate().private_bytes_raw().hex()
                }
            },
        )
        self._refused(_merged(tmp_path, signer=other), private, msg.MERGED_NOT_SIGNED)

    @pytest.mark.parametrize("signature", ["dropped", "changed", "of another file"])
    def test_signature_altered(self, tmp_path: Path, signature: str) -> None:
        """A file whose signature was dropped, changed or swapped is refused.

        A file of another seal, locked to the recipient's public key, which
        anyone could make, does not unpack with the signature of the first.
        """
        private = _recipient_private(tmp_path)
        merged = _merged(tmp_path)
        (tmp_path / "other").mkdir()
        shutil.copy(tmp_path / MERGE_BUNDLE, tmp_path / "other")
        other = _merged(tmp_path / "other")
        first = json.loads(_parts(other)[2][0])["signature"]

        def change(parts: list[bytes]) -> None:
            key = json.loads(parts[0])
            if signature == "dropped":
                del key["signature"]
            elif signature == "changed":
                text = key["signature"]
                key["signature"] = ("1" if text[0] == "0" else "0") + text[1:]
            else:
                key["signature"] = first
            parts[0] = json.dumps(key).encode("utf-8")

        _reframed(merged, parts=change)
        self._refused(merged, private, msg.MERGED_NOT_SIGNED)

    def test_signature_checked_first(self, tmp_path: Path) -> None:
        """The signature is checked before anything is unlocked.

        A changed file is refused for its signature, even with a private key
        that would not unlock it.
        """
        merged = _merged(tmp_path)
        other, _ = _key_pair(tmp_path, "site_b")
        _reframed(merged, header=lambda h: h.update(site="site_a"))
        self._refused(merged, other, msg.MERGED_NOT_SIGNED)

    def test_unusable_signing_key(self, tmp_path: Path) -> None:
        """A merge agent's private key with no signing key writes nothing."""
        _recipient_private(tmp_path)
        unsigned = PprlFile(
            {},
            tmp_path / file_name("private_key", "merge"),
            {Member.KEY: {"private": "00" * 32}},
        )
        with pytest.raises(PprlFileError) as problem:
            _merged(tmp_path, signer=unsigned)
        assert shows(msg.FILE_DAMAGED, str(problem.value))
        assert not (tmp_path / "merged.pprl").exists()

    def test_unusable_public_key(self, tmp_path: Path) -> None:
        """A merge agent's bundle whose public key is not usable counts as damaged."""
        key_file = _key_file(tmp_path, recipient_key_pair(tmp_path))
        key_file.members[Member.KEY] = {"public": unusable_public_key()}
        compressed = _locking.compress_frame(pd.DataFrame({"a": []}))
        with pytest.raises(PprlFileError) as problem:
            _locking.write_merged(
                tmp_path / "merged.pprl",
                {"t": compressed},
                key_file,
                agent_private_key("merge"),
                provenance=provenance(),
                inputs=[],
            )
        assert shows(msg.FILE_DAMAGED, str(problem.value))
        assert not (tmp_path / "merged.pprl").exists()

    def test_too_large(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """A table that decompresses past the ceiling does not unlock."""
        monkeypatch.setattr(_locking, "_MAX_RATIO", 2)
        monkeypatch.setattr(_locking, "_HEADROOM", 0)
        private = _recipient_private(tmp_path)
        key_file = _key_file(tmp_path, recipient_key_pair(tmp_path))
        compressed = _locking.compress_frame(pd.DataFrame({"a": ["x"] * 10_000}))
        merged = tmp_path / file_name("merged")
        _locking.write_merged(
            merged,
            {"t": compressed},
            key_file,
            agent_private_key("merge"),
            provenance=provenance(),
            inputs=[TABLES_INPUT],
        )
        self._refused(merged, private, msg.FILE_TOO_LARGE)

    def test_inspect_shows_no_counts(self, tmp_path: Path) -> None:
        """Pprl inspect names each encrypted table, and shows no rows or columns."""
        make_workspace(tmp_path, role="merge")
        _merged(tmp_path)
        rc, output = run_in(tmp_path, ["inspect", "merged.pprl"])
        assert rc == 0, output
        assert msg.FILE_KINDS["merged"] in output, output
        for name in MERGED_TABLES:
            assert shows(msg.INSPECT_LOCKED(name=name), output), output
        assert "row" not in output, output
        assert "visit_date" not in output, output


def _combined(root: Path, roles: tuple[str, ...]) -> Path:
    """Make, with pprl init, the workspace of one participant who holds ``roles``.

    It is named for the merge agent, which every combination here holds.
    Its bundle has a part for each role, with the keys that pprl bundles
    would put there, given the participant's own public keys. Return it.
    """
    folder = invited_folder(root / "merge", roles, "merge")
    rc, output = run_in(folder, ["init"])
    assert rc == 0, output
    public = _pprl_file.read(
        folder / "outbox" / "coordinator" / "merge.public_key.pprl"
    )
    own = {role: _locking.role_key(public, role) for role in roles}
    keys = {
        "link": link_key(list(SITES)),
        "merge": {"public": _locking.public_key(own.get("recipient", own["merge"]))},
        "recipient": {"signing": _locking.signing_key(own["merge"])},
    }
    write_combined_bundle(folder, {role: keys[role] for role in roles})
    _write_tables(folder, _locking.public_key(own["merge"]))
    return folder


class TestCombinedBundle:
    """A bundle with a part for each role of one participant."""

    def test_merge_and_unpack(self, tmp_path: Path) -> None:
        """A merge agent who is also the recipient merges, then unpacks.

        The merged dataset file stays in the workspace, where pprl unpack
        reads it, and nothing is put in the outbox for the recipient.
        """
        folder = _combined(tmp_path, ("merge", "recipient"))
        rc, output = run_in(folder, ["merge"])
        assert rc == 0, output
        assert (folder / "merged.pprl").is_file()
        assert not (folder / "outbox" / "recipient").exists()
        rc, output = run_in(folder, ["unpack"])
        assert rc == 0, output
        assert (folder / "merged" / "scores.csv").is_file()
        assert not (folder / "merged.pprl").exists()

    def test_destroyed(self, tmp_path: Path) -> None:
        """Pprl destroy deletes every role's key and files in the workspace."""
        folder = _combined(tmp_path, ("merge", "recipient"))
        rc, output = run_in(folder, ["merge"])
        assert rc == 0, output
        rc, output = run_in(folder, ["destroy"], DESTROY_YES)
        assert rc == 0, output
        for name in ("merge.private_key.pprl", "recipient.private_key.pprl"):
            assert not (folder / name).exists(), name
        assert not list(folder.glob("*.tables.pprl"))
        assert not (folder / "merged.pprl").exists()

    @pytest.mark.parametrize("left", ["link.private_key.pprl", "site_b.hashes.pprl"])
    def test_link_files_refused(self, tmp_path: Path, left: str) -> None:
        """A link agent who is also the merge agent merges nothing beside link's files.

        pprl link deletes the hash files and the link agent's private key.
        While either is in the workspace, pprl merge names it and stops.
        """
        folder = _combined(tmp_path, ("link", "merge"))
        if left != "link.private_key.pprl":
            (folder / "link.private_key.pprl").unlink()
            write_text(folder / left, "a hash file\n")
        rc, output = run_in(folder, ["merge"])
        assert rc == 1, output
        assert shows(msg.MERGE_LINK_FILES_LEFT, output), output
        assert left in output, output
        assert not (folder / "outbox" / "recipient").exists()

    def test_part_without_other_key(self, tmp_path: Path) -> None:
        """Each part opens with its own role's key alone.

        A link agent who is also the merge agent still merges once the link
        agent's private key is gone.
        """
        folder = _combined(tmp_path, ("link", "merge"))
        (folder / "link.private_key.pprl").unlink()
        rc, output = run_in(folder, ["merge"])
        assert rc == 0, output
        assert (folder / "outbox" / "recipient" / "merged.pprl").is_file()

    def test_part_bound_to_role(self, tmp_path: Path) -> None:
        """A part moved to another role's place does not open, though signed.

        Each part's seal is bound to its role, so even the coordinator could
        not pass one role's settings off as another's.
        """
        folder = _combined(tmp_path, ("link", "merge"))
        path = folder / "merge.bundle.pprl"
        bundle = _pprl_file.read(path)
        locked = bundle.members[Member.KEY]["locked"]
        swapped = {"link": locked["merge"], "merge": locked["link"]}
        bundle.members[Member.KEY] = _signed_parts(bundle.header, swapped)
        merge_private = _pprl_file.read(folder / "merge.private_key.pprl")
        with pytest.raises(PprlFileError) as problem:
            _locking.open_bundle(bundle, merge_private, "merge")
        assert shows(msg.BUNDLE_OTHER_KEY, str(problem.value))

    @pytest.mark.parametrize("role", ["link", "merge"])
    def test_signature_covers_every_part(self, tmp_path: Path, role: str) -> None:
        """A bundle with any part dropped does not open, whichever part is read."""
        folder = _combined(tmp_path, ("link", "merge"))
        path = folder / "merge.bundle.pprl"
        bundle = _pprl_file.read(path)
        key = bundle.members[Member.KEY]
        dropped = "link" if role == "merge" else "merge"
        key["locked"] = {r: v for r, v in key["locked"].items() if r != dropped}
        private = _pprl_file.read(folder / f"{role}.private_key.pprl")
        with pytest.raises(PprlFileError) as problem:
            _locking.open_bundle(bundle, private, role)
        assert shows(msg.BUNDLE_NOT_SIGNED, str(problem.value))

    def test_no_part_for_role(self, tmp_path: Path) -> None:
        """A bundle with no part for a role is refused for that role."""
        folder = _combined(tmp_path, ("merge", "recipient"))
        path = folder / "merge.bundle.pprl"
        with pytest.raises(_bundle.BundleError) as problem:
            _bundle.read(
                path, _pprl_file.read(folder / "merge.private_key.pprl"), "link"
            )
        assert str(problem.value) == msg.BUNDLE_REASONS["other workspace"]()


def _ready_to_unpack(folder: Path) -> Path:
    """Make the recipient's workspace ``folder``, with the keys pprl init writes.

    Return the path of its public key file, in outbox/coordinator/.
    """
    make_workspace(folder, role="recipient")
    return folder / "outbox" / "coordinator" / "recipient.public_key.pprl"


def _sent(folder: Path, public: Path, **header: object) -> Path:
    """Write the merged dataset file of MERGED_TABLES that the recipient receives.

    It is locked to the key in the public key file ``public``, as the merge
    agent's bundle holds it. ``header`` replaces any of the project, set
    and site it is written for. It is saved in the workspace ``folder``, as
    the recipient saves it. Return its path.
    """
    staging = folder.parent / "staging"
    staging.mkdir()
    compressed = {
        name: _locking.compress_frame(frame) for name, frame in MERGED_TABLES.items()
    }
    path = folder / "merged.pprl"
    _locking.write_merged(
        path,
        compressed,
        _key_file(staging, public),
        agent_private_key("merge"),
        provenance=provenance() | header,
        inputs=[TABLES_INPUT],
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
    """pprl unpack, which unlocks the merged dataset in the recipient's workspace."""

    def test_unpacks(self, tmp_path: Path) -> None:
        """The recipient unpacks the merged dataset file into merged/.

        Each table is a CSV file, as merge wrote it. The locked file is then
        deleted, and the log says so.
        """
        folder = tmp_path / "recipient"
        _sent(folder, _ready_to_unpack(folder))
        rc, output = run_in(folder, ["unpack"])
        assert rc == 0, output
        assert shows(
            msg.UNPACKED(name="merged.pprl", output="merged/"),
            output,
        ), output
        merged = folder / "merged"
        assert sorted(p.name for p in merged.iterdir()) == sorted(
            f"{name}.csv" for name in MERGED_TABLES
        )
        for name, frame in MERGED_TABLES.items():
            assert read_strings_csv(merged / f"{name}.csv").equals(frame), name
        assert not (folder / "merged.pprl").exists()
        assert shows(msg.DELETED_SPENT, read_text(log_of(folder))), "Logged"

    @pytest.mark.parametrize("role", ["site", "link", "merge"])
    def test_not_recipient(self, tmp_path: Path, role: str) -> None:
        """No workspace but the recipient's unpacks, even with the merged file."""
        folder = tmp_path / role
        make_workspace(folder, role=role)
        _sent(folder, recipient_key_pair(tmp_path / "keys"))
        _unpack_refused(folder, msg.UNPACK_NOT_RECIPIENT)

    @pytest.mark.parametrize(
        ("header", "says"),
        [
            ({"project": OTHER_ID}, msg.FILE_OTHER_PROJECT),
            ({"bundle_set": OTHER_ID}, msg.FILE_OTHER_SET),
        ],
        ids=["project", "bundle_set"],
    )
    def test_other_file(self, tmp_path: Path, header: dict, says: Message) -> None:
        """A merged dataset file for another project or bundle set is refused."""
        folder = tmp_path / "recipient"
        _sent(folder, _ready_to_unpack(folder), **header)
        _unpack_refused(folder, says)

    def test_other_key(self, tmp_path: Path) -> None:
        """A merged dataset file locked to another key is refused."""
        folder = tmp_path / "recipient"
        _ready_to_unpack(folder)
        _key_pair(tmp_path, "site_b")
        _sent(folder, tmp_path / "site_b.public_key.pprl")
        _unpack_refused(folder, msg.MERGED_OTHER_KEY)

    def test_no_private_key(self, tmp_path: Path) -> None:
        """The recipient's private key is needed to unlock the merged file."""
        folder = tmp_path / "recipient"
        _sent(folder, _ready_to_unpack(folder))
        (folder / "recipient.private_key.pprl").unlink()
        output = _unpack_refused(folder, msg.PRIVATE_KEY_MISSING)
        assert "recipient.private_key.pprl" in output, output

    def test_damaged(self, tmp_path: Path) -> None:
        """A merged dataset file that was cut short writes nothing."""
        folder = tmp_path / "recipient"
        merged = _sent(folder, _ready_to_unpack(folder))
        _reframed(merged, parts=lambda parts: parts.__setitem__(1, parts[1][:-5]))
        _unpack_refused(folder, msg.FILE_DAMAGED)

    def test_merged_there_already(self, tmp_path: Path) -> None:
        """A merged/ folder already there is never replaced, nor anything in it."""
        folder = tmp_path / "recipient"
        _sent(folder, _ready_to_unpack(folder))
        earlier = folder / "merged" / "person.csv"
        write_text(earlier, "kept\n")
        rc, output = run_in(folder, ["unpack"])
        assert rc == 1, output
        assert shows(msg.OUTPUT_EXISTS, output), output
        assert read_text(earlier) == "kept\n"
        assert sorted(p.name for p in (folder / "merged").iterdir()) == ["person.csv"]
