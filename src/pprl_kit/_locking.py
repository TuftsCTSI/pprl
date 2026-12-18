"""Lock the bundles, hashes, linkage files, tables and merged dataset to their readers.

The coordinator's ``pprl invite`` makes an Ed25519 signing key, and puts its
public half in every invitation. Every other participant's ``pprl init``
makes a key pair for each of their roles, from their invitation, before any
bundle is written, and keeps the coordinator's public signing key beside
each private key. The merge agent's key pair also holds a signing key of
its own.
``pprl bundles`` locks each whole bundle, settings and keys alike, to its
owner's public key, and signs it with the coordinator's signing key (see
``lock_bundle``). It keeps no copy of the secret that the sites' bundles
hold. Every role's command checks the signature of its own bundle, and only
then opens it with its private key (see ``open_bundle``). ``pprl hash``
locks the hash file to the link agent's public key from the site's bundle,
and ``pprl pack`` the tables file to the merge agent's. ``pprl link``
unlocks the hash files with the link agent's private key, and locks each
site's linkage file to that site's public key, from the link agent's bundle.
``pprl pack`` unlocks the linkage file with the site's private key. ``pprl
merge`` unlocks the tables files with the merge agent's private key, locks
the merged dataset file to the recipient's public key, from the merge
agent's bundle, and signs it with the merge agent's signing key. ``pprl
unpack`` checks the signature with the merge agent's public signing key,
from the recipient's bundle, and only then unlocks the file with the
recipient's private key. So every file that anyone sends after the
invitations opens only for the one role it is meant for.

Locking uses HPKE (RFC 9180) in its base mode, with the hybrid KEM
ML-KEM-768 + X25519 (X-Wing), HKDF-SHA256 and AES-256-GCM. A file locked
today stays locked against a quantum computer later, so long as ML-KEM-768
holds, and against any computer, so long as X25519 holds. A public key is
the ML-KEM-768 public key (1184 bytes) followed by the X25519 public key (32
bytes), as X-Wing lays them out. A private key is the ML-KEM-768 seed (64
bytes) followed by the X25519 private key (32 bytes).

Each of these files is a pprl file with a JSON member, ``key``, which holds
bytes written in hexadecimal. A key pair belongs to no bundle set, so a
later set of bundles can use the same keys. Each role has a private key file
of its own, named for the role. A participant's public key file is named
for the participant, and holds the public key of each of their roles, by
role:

    private_key   coordinator.private_key.pprl
                                            {"signing": "..."}
                  site_a.private_key.pprl   {"private": "...",
                                             "coordinator": "..."}
                  merge.private_key.pprl    {"private": "...",
                                             "coordinator": "...",
                                             "signing": "..."}
    public_key    site_a.public_key.pprl    {"site": {"public": "..."}}
                  merge.public_key.pprl     {"merge": {"public": "...",
                                                       "signing": "..."},
                                             "recipient": {"public": "..."}}
    bundle        site_a.bundle.pprl        {"locked": {"site": "..."},
                                             "signature": "..."}
                  merge.bundle.pprl         {"locked": {"merge": "...",
                                                        "recipient": "..."},
                                             "signature": "..."}

``coordinator`` is the coordinator's public signing key, as the
participant's invitation gave it. The last public key file is that of a
merge agent who is also the recipient. ``role_key`` takes one role's key
from a public key file, as a file of its own.

A bundle has a part for each role of its participant. Its ``locked`` holds
each part's HPKE seal, by role, locked to that role's public key. Each part
is sealed as if a different person held the role, so one role's private key
opens its own part and no other. A part's seal holds its contents, as JSON:
the ``settings`` (see _bundle) and, once opened, a ``key`` member of its
own:

    site_a        {"secret": "...", "link": "...", "merge": "..."}
    link          {"site_a": "...", "site_b": "..."}
    merge         {"public": "..."}
    recipient     {"signing": "..."}

A site's holds the project's secret and both agents' public keys. The link
agent's holds each site's public key, the merge agent's the recipient's
public key, and the recipient's the merge agent's public signing key. Each
seal's ``info`` binds it to its role, and to the project, bundle set and
site in the bundle's header, so it cannot be passed off as another role's
part, or another project's, bundle set's or site's bundle. Anyone with a
role's public key could lock a bundle to it, with a secret and agents' keys
of their own, and the link agent holds every site's. The ``signature``,
described below, shows that the coordinator made the bundle.

A hash file that ``pprl hash`` writes, ``site_a.hashes.pprl``, is locked to
the link agent's public key, a linkage file, ``site_a.linkage.pprl``, to its
site's, a tables file, ``site_a.tables.pprl``, to the merge agent's, and the
merged dataset file, ``merged.pprl``, to the recipient's. They are too large
to lock the same way as a bundle. Each one's ``key`` member, {"locked":
"..."}, holds an HPKE seal, with the same suite, of a random file key and
each table's rows and columns. The ``info`` binds the seal to the kind of
file, and to the project, bundle set, site, inputs and table names in the
file's header. So no locked file can be passed off as one of another kind. A
hash file's one table is its hashes, and a linkage file's its linkage. Each
table follows as a locked member: its CSV, compressed with zlib, then
encrypted with AES-256-GCM under the file key, CHUNK bytes at a time. Each
chunk's nonce is the member's place in the file (4 bytes), the chunk's place
in the member (7 bytes) and whether it is the last chunk (1 byte). So a
chunk that is changed, moved, dropped or added, or a member that is cut
short or moved, does not decrypt. Anyone with a public key can lock a file
to it, so a table that decompresses to far more than its encrypted size
could fill the disk. Unlocking stops once a table grows past a ceiling (see
``_MAX_RATIO``).

The ``key`` member of a bundle or a merged dataset file also holds a
``signature``: an Ed25519 signature of pprl's own label, the seal's ``info``
and the seal (see ``_signed``). A bundle's covers every part's seal at once,
with the bundle's header in place of a seal's ``info``, so no part can be
dropped, added or swapped. The coordinator signs the bundles, and the
merge agent the merged dataset file. For that file, the lock shows that only
the recipient can open it, but anyone with the recipient's public key could
lock a file to it. The signature shows that the merge agent made the file.
Since the seal holds the file key, under which every chunk is encrypted, no
table can be changed without making a new seal, which the signature does not
cover.

``pprl link`` gives each group of linked records a random group id, and
each record it leaves unlinked one of its own (see ``group_ids``).
``pprl pack`` turns each group id into a person key (see ``person_key``):
an HMAC-SHA256 of the group id, under a key derived from the secret with
HKDF-SHA256 (see ``rekeying_key``). The key's label is pprl's own, distinct
from every other use of the secret, and the key is bound to the project and
bundle set. Linked records at different sites share a group id, so they get
the same person key. A patient who was not hashed gets a random group id
from ``pprl hash``, which never leaves the site.

So separate link and merge agents hold no key that joins their data, even
if they work together. The link agent knows the group id of every hash, and
the merge agent the person key of every row, but only the secret turns one
into the other, and only the sites hold it. The same is true of the patients
who were not hashed: from a site's numbers of hashes and person keys, the
two agents could count them, but the keys don't show which they are. What
the agents could still compare is the sites where each group and each
person key has records. A combination of sites that few people share
narrows the match, and one that a single person has gives it away. The
values in the tables could narrow it further.

One person who is both agents holds no such key either, but would hold the
hashes and the tables together if both were in the workspace at once. They
never are: ``pprl link`` deletes the hash files and the link
agent's private key once it has linked, a site can't pack its tables until
its linkage file arrives, and ``pprl merge`` refuses to run while a hash
file or that key is in the workspace. pprl can't tell whether a copy was
kept elsewhere.
"""

import contextlib
import hashlib
import hmac
import io
import json
import secrets
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.asymmetric.mlkem import (
    MLKEM768PrivateKey,
    MLKEM768PublicKey,
)
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey,
    X25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.hpke import (
    AEAD,
    KDF,
    KEM,
    MLKEM768X25519PrivateKey,
    MLKEM768X25519PublicKey,
    Suite,
)
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from . import _messages as msg
from . import _pprl_file
from ._io import (
    BLOCK,
    CHUNK_ROWS,
    as_file,
    display_name,
    for_writing,
    for_writing_folder,
    for_writing_together,
    make_folder,
    read_strings_csv,
)
from ._names import TABLE, problems
from ._pprl_file import PprlFileError, Streamed
from ._shared import SIGNING_ROLE, Member, Role
from ._ui import add_work, advance

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable, Iterator, Mapping
    from typing import BinaryIO

    import pandas as pd

    from ._pprl_file import PprlFile
    from ._working import WorkingFile

_SUITE = Suite(KEM.MLKEM768_X25519, KDF.HKDF_SHA256, AEAD.AES_256_GCM)
# The lengths, in bytes, of the ML-KEM-768 public key and seed that come
# first in a public key and a private key.
_MLKEM_PUBLIC = 1184
_MLKEM_SEED = 64
# The label of what a bundle's signature is bound to, and of each of its
# parts' seal's ``info``.
_BUNDLE_INFO = b"pprl bundle 2 "
_PART_INFO = b"pprl bundle part 1 "
# The agent that each kind of file a site locks is for.
AGENT_OF = {"hashes": Role.LINK, "tables": Role.MERGE}
# The labels of locked files' ``info``, by kind.
_LOCKED_INFO = {
    "hashes": b"pprl hashes 1 ",
    "linkage": b"pprl linkage 1 ",
    "tables": b"pprl tables 1 ",
    "merged": b"pprl merged 1 ",
}
# The label of what is signed. The seal's ``info`` that follows it begins with
# the label of the kind of file.
_SIGNED_INFO = b"pprl signature 1 "
_REKEY_INFO = b"pprl rekey 1 "
# The length of a group id, in bytes: 128 random bits.
_GROUP_ID_BYTES = 16
# How many bytes of a compressed table each chunk encrypts. Every chunk but
# a member's last is this long.
CHUNK = BLOCK
# The bytes that AES-256-GCM adds to each chunk.
_TAG = 16
# The length of an AES-256 key, in bytes.
_KEY_LENGTH = 32
# How far a locked table may grow when it is decompressed: at most this many
# times the encrypted bytes read so far, plus the headroom. Every table pprl
# locks has a column of random ids, so its CSV never compresses this well.
_MAX_RATIO = 100
_HEADROOM = 1 << 30


def write_signing_key(path: Path | str, provenance: dict) -> str:
    """Write the coordinator's new private key file at ``path``.

    It holds an Ed25519 signing key, and no key to unlock with: nothing is
    locked to the coordinator. ``provenance`` is as ``write_key_pair`` takes
    it. Return the key's public half, in hexadecimal, for the invitations.
    """
    key = Ed25519PrivateKey.generate()
    signing = key.private_bytes_raw().hex()
    _pprl_file.write(
        path, "private_key", {Member.KEY: {"signing": signing}}, provenance=provenance
    )
    return _raw(key.public_key()).hex()


def write_key_pairs(
    private_paths: Mapping[Role, Path | str],
    public_path: Path | str,
    provenance: dict,
    *,
    coordinator: str,
) -> None:
    """Write a new key pair for each role. Either every file is written, or none.

    ``private_paths`` gives where each role's private key goes, by role, and
    ``public_path`` where the one public key file goes, which holds every
    role's public key. ``provenance`` gives the project, bundle set and
    site, under the keys project, bundle_set and site. ``coordinator`` is
    the coordinator's public signing key, in hexadecimal, from the
    invitation. Each private key file keeps it, to check the bundle's
    signature with. The merge agent's pair also holds an Ed25519 signing
    key.
    """
    privates, publics = {}, {}
    for role in private_paths:
        mlkem_key, x25519_key = (
            MLKEM768PrivateKey.generate(),
            X25519PrivateKey.generate(),
        )
        raw = mlkem_key.private_bytes_raw() + x25519_key.private_bytes_raw()
        private = {"private": raw.hex(), "coordinator": coordinator}
        public = {"public": _public_bytes(mlkem_key, x25519_key).hex()}
        if role == SIGNING_ROLE:
            signing_key = Ed25519PrivateKey.generate()
            private["signing"] = signing_key.private_bytes_raw().hex()
            public["signing"] = _raw(signing_key.public_key()).hex()
        privates[role], publics[str(role)] = private, public
    with for_writing_together(*private_paths.values(), public_path):
        for role, path in private_paths.items():
            _pprl_file.write(
                path, "private_key", {Member.KEY: privates[role]}, provenance=provenance
            )
        _pprl_file.write(
            public_path, "public_key", {Member.KEY: publics}, provenance=provenance
        )


def role_key(public_file: PprlFile, role: str) -> PprlFile:
    """Return ``role``'s public key, from a participant's ``public_file``.

    The key is returned as a public key file of its own, which every other
    function here takes. Raise PprlFileError if the file holds no key for
    the role.
    """
    keys = public_file.members.get(Member.KEY)
    if not isinstance(keys, dict) or not isinstance(keys.get(str(role)), dict):
        raise PprlFileError(
            msg.KEY_NO_ROLE(
                name=display_name(public_file.path),
                who=msg.owner(role, public_file.header.get("site")),
            )
        )
    return _pprl_file.PprlFile(
        public_file.header, public_file.path, {Member.KEY: keys[str(role)]}
    )


def _raw(public_key: X25519PublicKey | Ed25519PublicKey) -> bytes:
    """Return the raw bytes of ``public_key``."""
    return public_key.public_bytes(Encoding.Raw, PublicFormat.Raw)


def _public_bytes(mlkem_key: MLKEM768PrivateKey, x25519_key: X25519PrivateKey) -> bytes:
    """Return the public key of the private key's two parts, as a key file holds it."""
    return mlkem_key.public_key().public_bytes_raw() + _raw(x25519_key.public_key())


def _private_parts(data: bytes) -> tuple[MLKEM768PrivateKey, X25519PrivateKey]:
    """Return the two parts of the private key ``data``, as a key file holds it.

    Raise ValueError if it is not a private key.
    """
    return (
        MLKEM768PrivateKey.from_seed_bytes(data[:_MLKEM_SEED]),
        X25519PrivateKey.from_private_bytes(data[_MLKEM_SEED:]),
    )


def _private_key(data: bytes) -> MLKEM768X25519PrivateKey:
    """Return the private key ``data``, as a key file holds it, to unlock with.

    Raise ValueError if it is not a private key.
    """
    return MLKEM768X25519PrivateKey(*_private_parts(data))


def _public_key(data: bytes) -> MLKEM768X25519PublicKey:
    """Return the public key ``data``, as a key file holds it, to lock to.

    Raise ValueError if it is not a public key.
    """
    return MLKEM768X25519PublicKey(
        MLKEM768PublicKey.from_public_bytes(data[:_MLKEM_PUBLIC]),
        X25519PublicKey.from_public_bytes(data[_MLKEM_PUBLIC:]),
    )


def _value(pprl_file: PprlFile, name: str, member: str = Member.KEY) -> bytes:
    """Return the bytes stored under ``name`` in the ``member`` of ``pprl_file``.

    The member is the ``key`` member by default. Raise PprlFileError if there
    are none.
    """
    try:
        return bytes.fromhex(pprl_file.members[member][name])
    except KeyError, TypeError, ValueError, AttributeError:
        raise _damaged(pprl_file) from None


def _damaged(pprl_file: PprlFile) -> PprlFileError:
    return PprlFileError(msg.FILE_DAMAGED(name=display_name(pprl_file.path)))


def _bundle_info(header: dict) -> bytes:
    """Return the bytes that a bundle's signature is bound to, besides its seals.

    They hold pprl's own label, and the project, bundle set and site from
    the bundle's header.
    """
    fields = {key: header[key] for key in ("project", "bundle_set", "site")}
    return _BUNDLE_INFO + json.dumps(fields, sort_keys=True).encode("utf-8")


def _part_info(header: dict, role: str) -> bytes:
    """Return the HPKE ``info`` bytes that the seal of ``role``'s part is bound to.

    They hold pprl's own label, the role, and the project, bundle set and
    site from the bundle's header.
    """
    fields = {key: header[key] for key in ("project", "bundle_set", "site")}
    fields["role"] = str(role)
    return _PART_INFO + json.dumps(fields, sort_keys=True).encode("utf-8")


def _parts_data(parts: object) -> bytes:
    """Return the bytes of a bundle's seals that its signature covers.

    ``parts`` gives each role's seal, in hexadecimal, as the bundle holds
    them. They are written as JSON, with the roles in order.

    >>> _parts_data({"recipient": "02", "merge": "01"})
    b'{"merge": "01", "recipient": "02"}'
    """
    return json.dumps(parts, sort_keys=True).encode("utf-8")


def public_key(public_file: PprlFile) -> str:
    """Return the public key in ``public_file``, in hexadecimal.

    Raise PprlFileError if the file holds no key that can be locked to.
    """
    check_public_key(public_file)
    return _value(public_file, "public").hex()


def fingerprint(key_file: PprlFile) -> str:
    """Return the SHA-256 of a role's public key, in hexadecimal.

    ``key_file`` is the role's private key file or its public key file. The
    fingerprint names the workspace whose ``pprl init`` made the key pair,
    and reveals nothing about the private key. Raise PprlFileError if the
    file holds no key.
    """
    if key_file.header["kind"] == "private_key":
        try:
            public = _public_bytes(*_private_parts(_value(key_file, "private")))
        except ValueError:
            raise _damaged(key_file) from None
    else:
        public = _value(key_file, "public")
    return hashlib.sha256(public).hexdigest()


def signing_key(public_file: PprlFile) -> str:
    """Return the signing key in the merge agent's ``public_file``, in hexadecimal.

    Raise PprlFileError if the file holds no public signing key.
    """
    try:
        value = bytes.fromhex(public_file.members[Member.KEY]["signing"])
    except KeyError:
        raise PprlFileError(
            msg.KEY_NOT_SIGNING(name=display_name(public_file.path))
        ) from None
    except TypeError, ValueError, AttributeError:
        raise _damaged(public_file) from None
    if not is_signing_key(value.hex()):
        raise _damaged(public_file)
    return value.hex()


def is_signing_key(value: object) -> bool:
    """Tell whether ``value`` is a public signing key, in hexadecimal."""
    if not isinstance(value, str):
        return False
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(value))
    except ValueError:
        return False
    return True


def public_signing_key(private_file: PprlFile) -> str:
    """Return the public half of the signing key in ``private_file``, in hexadecimal.

    Raise PprlFileError if the file holds no usable signing key.
    """
    return _raw(_signer(private_file).public_key()).hex()


def lock_bundle(
    parts: Mapping[str, tuple[dict, PprlFile]],
    provenance: dict,
    signing_file: PprlFile,
) -> dict:
    """Lock each part of a bundle to its role's public key, and sign them all.

    ``parts`` gives, by role, the part's contents and the public key file to
    lock it to. The contents are the part's members, as ``open_bundle``
    gives them: its ``settings``, and any ``key``. ``provenance`` is the
    project, bundle set and site of the bundle. ``signing_file`` is the
    coordinator's private key file, whose signing key signs the bundle as a
    whole. Return the bundle's ``key`` member, as it is written. Raise
    PprlFileError if a key file holds no usable public key, or
    ``signing_file`` no usable signing key.
    """
    signer = _signer(signing_file)
    locked = {}
    for role, (contents, key_file) in parts.items():
        # The members keep their order: a project's fields are listed in order.
        data = json.dumps(contents).encode("utf-8")
        info = _part_info(provenance, role)
        locked[str(role)] = _sealed(key_file, data, info).hex()
    signed = _signed(_bundle_info(provenance), _parts_data(locked))
    return {"locked": locked, "signature": signer.sign(signed).hex()}


def bundle_roles(bundle_file: PprlFile) -> list[str]:
    """List the roles that ``bundle_file`` has a part for, as it is on disk.

    Raise PprlFileError if the file holds no parts.
    """
    key = bundle_file.members.get(Member.KEY)
    locked = key.get("locked") if isinstance(key, dict) else None
    if not (
        isinstance(locked, dict)
        and locked
        and all(isinstance(v, str) for v in locked.values())
    ):
        raise _damaged(bundle_file)
    return list(locked)


def _is_signed_bundle(bundle_file: PprlFile, verifier: Ed25519PublicKey) -> bool:
    """Tell whether ``verifier`` verifies the signature of every part of a bundle.

    A bundle with no signature is not signed. Raise PprlFileError if the
    bundle holds no parts.
    """
    bundle_roles(bundle_file)
    locked = bundle_file.members[Member.KEY]["locked"]
    try:
        signature = bytes.fromhex(bundle_file.members[Member.KEY]["signature"])
    except KeyError, TypeError, ValueError, AttributeError:
        return False
    signed = _signed(_bundle_info(bundle_file.header), _parts_data(locked))
    try:
        verifier.verify(signature, signed)
    except InvalidSignature:
        return False
    return True


def open_bundle(bundle_file: PprlFile, private_file: PprlFile, role: str) -> PprlFile:
    """Open ``role``'s part of ``bundle_file`` with that role's ``private_file``.

    First check the coordinator's signature of the whole bundle, with the
    public signing key that the private key file keeps. Return the part as
    it was locked: its ``settings`` and any ``key``, as the bundle's
    members. Raise PprlFileError if either file is unusable, if the bundle
    has no part for the role, or if it was not signed by the coordinator,
    or was changed, or the part was locked to a different key.
    """
    try:
        private_key = _private_key(_value(private_file, "private"))
    except ValueError:
        raise _damaged(private_file) from None
    roles = bundle_roles(bundle_file)
    if not _is_signed_bundle(bundle_file, _verifier(private_file, "coordinator")):
        raise PprlFileError(msg.BUNDLE_NOT_SIGNED(name=display_name(bundle_file.path)))
    if str(role) not in roles:
        raise _damaged(bundle_file)
    info = _part_info(bundle_file.header, role)
    try:
        locked = bytes.fromhex(bundle_file.members[Member.KEY]["locked"][str(role)])
        opened = _SUITE.decrypt(locked, private_key, info=info)
    except InvalidTag, ValueError:
        owner = bundle_file.path.name.partition(".")[0]
        raise PprlFileError(
            msg.BUNDLE_OTHER_KEY(name=display_name(bundle_file.path), owner=owner)
        ) from None
    try:
        members = json.loads(opened.decode("utf-8"))
    except ValueError:
        raise _damaged(bundle_file) from None
    if not (
        isinstance(members, dict)
        and isinstance(members.get(Member.SETTINGS), dict)
        and set(members) <= {Member.SETTINGS, Member.KEY}
        and isinstance(members.get(Member.KEY, {}), dict)
    ):
        raise _damaged(bundle_file)
    return _pprl_file.PprlFile(bundle_file.header, bundle_file.path, members)


def secret_of(site_bundle: PprlFile) -> str:
    """Return the secret in the site's opened bundle ``site_bundle``.

    Raise PprlFileError if it holds none.
    """
    secret = site_bundle.members.get(Member.KEY, {}).get("secret")
    if not isinstance(secret, str) or not secret.isascii():
        raise _damaged(site_bundle)
    return secret


# ---------------------------------------------------------------------------
# Group ids and person keys
# ---------------------------------------------------------------------------


def group_ids(count: int) -> list[str]:
    """Draw ``count`` distinct group ids, each 128 random bits in hexadecimal.

    Each is drawn anew from the operating system's randomness, so the ids
    reveal nothing about the groups or their order.

    >>> ids = group_ids(3)
    >>> len(set(ids)), len(ids[0])
    (3, 32)
    """
    drawn: dict[str, None] = {}
    while len(drawn) < count:
        drawn[secrets.token_hex(_GROUP_ID_BYTES)] = None
    return list(drawn)


def rekeying_key(secret: str, provenance: dict) -> bytes:
    """Derive the key that turns group ids into person keys, from ``secret``.

    ``provenance`` gives the project and bundle set, under the keys project
    and bundle_set, which the key is bound to.
    """
    fields = {key: provenance[key] for key in ("project", "bundle_set")}
    info = _REKEY_INFO + json.dumps(fields, sort_keys=True).encode("utf-8")
    return HKDF(algorithm=SHA256(), length=_KEY_LENGTH, salt=None, info=info).derive(
        secret.encode("ascii")
    )


def person_key(key: bytes, group_id: str) -> str:
    """Return the person key of ``group_id`` under ``key``, in hexadecimal.

    ``key`` is from ``rekeying_key``.

    >>> len(person_key(bytes(32), "00" * 16))
    64
    """
    return hmac.digest(key, group_id.encode("ascii"), "sha256").hex()


# ---------------------------------------------------------------------------
# Locked files: hash files, tables files and merged dataset files
# ---------------------------------------------------------------------------


@dataclass
class Compressed:
    """A table's CSV, compressed with zlib into a working file or in memory.

    It records the file or the bytes, and the table's rows and columns. One
    compressed table can be encrypted for any number of sites.
    """

    source: WorkingFile | bytes
    rows: int
    columns: list

    @property
    def size(self) -> int:
        """Return how many bytes the compressed table takes."""
        if isinstance(self.source, bytes):
            return len(self.source)
        return self.source.size

    def reader(self) -> BinaryIO:
        """Open the compressed table to read its bytes."""
        if isinstance(self.source, bytes):
            return io.BytesIO(self.source)
        return as_file(self.source.blocks())


@contextlib.contextmanager
def compressing(file: WorkingFile) -> Generator[Callable[[bytes], object]]:
    """Compress what is written in the block into the working file ``file``.

    Yield the function to write with, which takes a table's CSV, as bytes, a
    part at a time. The file is whole once the block ends.
    """
    compressor = zlib.compressobj(6)
    yield lambda data: file.write(compressor.compress(data))
    file.write(compressor.flush())


def compress_frame(frame: pd.DataFrame) -> Compressed:
    """Compress ``frame``'s CSV in memory, so that it is never on disk unlocked.

    The CSV is made a chunk of rows at a time.
    """
    compressor = zlib.compressobj(6)
    parts = []
    for start in range(0, max(1, len(frame)), CHUNK_ROWS):
        rows = frame.iloc[start : start + CHUNK_ROWS]
        text = rows.to_csv(index=False, header=start == 0, lineterminator="\n")
        parts.append(compressor.compress(text.encode("utf-8")))
    parts.append(compressor.flush())
    return Compressed(b"".join(parts), len(frame), list(frame.columns))


def write_merged(
    path: Path | str,
    tables: dict[str, Compressed],
    key_file: PprlFile,
    private_file: PprlFile,
    *,
    provenance: dict,
    inputs: Iterable[PprlFile | dict],
) -> dict:
    """Write a merged dataset file at ``path``, locked to the recipient's public key.

    ``tables`` are the compressed tables, by name, in order. ``key_file`` is
    the merge agent's bundle, which holds the recipient's public key, and
    ``private_file`` the merge agent's private key file, whose signing key
    signs the file. ``provenance`` is the project and bundle set the file
    is for, as ``_pprl_file.write`` takes it, and ``inputs`` are the files
    it was made from. Each table is encrypted from its compressed CSV a
    chunk at a time. Return the file's header. Raise PprlFileError if
    ``key_file`` holds no usable public key, or ``private_file`` no usable
    signing key.
    """
    return _write_locked(
        path,
        "merged",
        tables,
        (key_file, "public"),
        provenance=provenance,
        inputs=inputs,
        signer=_signer(private_file),
    )


def write_for_agent(
    path: Path | str,
    kind: str,
    tables: dict[str, Compressed],
    secret_file: PprlFile,
    *,
    provenance: dict,
    inputs: Iterable[PprlFile | dict],
) -> dict:
    """Write a site's file of ``kind`` at ``path``, locked to its agent's public key.

    The agent is the one in AGENT_OF: a hash file is the link agent's, and a
    tables file the merge agent's. ``tables`` are the compressed tables, by
    name, in order: a hash file's one table is its hashes. ``secret_file``
    is the site's bundle, opened (see ``open_bundle``), which holds each
    agent's public key beside the secret. ``provenance`` and ``inputs`` are
    as ``write_merged`` takes them. Return the file's header. Raise
    PprlFileError if the bundle holds no usable public key.
    """
    return _write_locked(
        path,
        kind,
        tables,
        (secret_file, AGENT_OF[kind]),
        provenance=provenance,
        inputs=inputs,
    )


def write_linkage(
    path: Path | str,
    linkage: Compressed,
    link_bundle: PprlFile,
    *,
    provenance: dict,
    inputs: Iterable[PprlFile | dict],
) -> dict:
    """Write a site's linkage file at ``path``, locked to the site's public key.

    ``linkage`` is the compressed linkage table. ``link_bundle`` is the link
    agent's bundle, opened (see ``open_bundle``), which holds each site's
    public key under its name. The site is ``provenance``'s, and
    ``provenance`` and ``inputs`` are as ``write_merged`` takes them. Return
    the file's header. Raise PprlFileError if the bundle holds no usable
    public key for the site.
    """
    return _write_locked(
        path,
        "linkage",
        {Member.LINKAGE: linkage},
        (link_bundle, provenance["site"]),
        provenance=provenance,
        inputs=inputs,
    )


def _write_locked(
    path: Path | str,
    kind: str,
    tables: dict[str, Compressed],
    key: tuple[PprlFile, str],
    *,
    provenance: dict,
    inputs: Iterable[PprlFile | dict],
    signer: Ed25519PrivateKey | None = None,
) -> dict:
    """Write a locked file of ``kind`` at ``path``, and return its header.

    ``key`` is the file that holds the public key to lock it to, and the
    name of the key in its ``key`` member. With ``signer``, the ``key``
    member also holds a signature of the seal (see ``_signed``). The other
    arguments are as ``write_merged`` takes them.
    """
    lineage = [f.lineage if isinstance(f, _pprl_file.PprlFile) else f for f in inputs]
    bound = {
        "project": provenance["project"],
        "bundle_set": provenance["bundle_set"],
        "site": provenance.get("site"),
        "inputs": lineage,
    }
    file_key = AESGCM.generate_key(bit_length=8 * _KEY_LENGTH)
    sealed = {
        "key": file_key.hex(),
        "tables": [
            {"name": name, "rows": table.rows, "columns": list(table.columns)}
            for name, table in tables.items()
        ],
    }
    key_file, key_name = key
    info = _locked_info(kind, bound, list(tables))
    locked = _sealed(key_file, json.dumps(sealed).encode("utf-8"), info, key_name)
    aead = AESGCM(file_key)
    members: dict = {Member.KEY: _with_signature(signer, info, locked)}
    # The key member comes first, so the tables' places count from 1.
    for place, (name, table) in enumerate(tables.items(), start=1):
        size = table.size
        chunks = max(1, -(-size // CHUNK))
        members[name] = Streamed(
            size + _TAG * chunks, _encrypted(aead, table, place), table.rows
        )
    return _pprl_file.write(path, kind, members, provenance=provenance, inputs=lineage)


def check_public_key(key_file: PprlFile, name: str = "public") -> None:
    """Check that the pprl file ``key_file`` holds a usable public key.

    The key is the one under ``name`` in the file's ``key`` member: a site's
    bundle holds the agents' public keys under their roles. Some keys read as
    keys but cannot be locked to, so this locks nothing to the key. Raise
    PprlFileError if it fails.
    """
    _sealed(key_file, b"", b"", name)


def _sealed(
    key_file: PprlFile, data: bytes, info: bytes, name: str = "public"
) -> bytes:
    """Seal ``data`` with HPKE, bound to ``info``, to a key in ``key_file``.

    The key is the one under ``name`` in the file's ``key`` member. Raise
    PprlFileError if it is not a usable public key.
    """
    try:
        public_key = _public_key(_value(key_file, name))
        return _SUITE.encrypt(data, public_key, info=info)
    except ValueError:
        raise _damaged(key_file) from None


def unlock_merged(
    merged_file: PprlFile,
    private_file: PprlFile,
    key_file: PprlFile,
    folder: Path | str,
) -> dict[str, int]:
    """Decrypt ``merged_file`` with the private key in ``private_file``.

    First check the merge agent's signature, with the public signing key in
    the recipient's ``key_file``. Then write each table as a CSV file in the
    new folder ``folder``, named after the table. The folder appears only
    once every chunk has decrypted and every table's rows and columns match
    those sealed in the file, so a failure leaves nothing. The progress
    bar's current step counts the tables' rows as they are checked. Return
    each table's rows, by name.

    Raise PprlFileError if the file was not signed with the merge agent's
    signing key, or was locked to another key, or was changed, or if any of
    the files is unusable.
    """
    _check_signature(merged_file, key_file)
    other_key = msg.MERGED_OTHER_KEY(name=display_name(merged_file.path))
    unlocked = _unlocked(merged_file, private_file, other_key)
    tables = unlocked.tables
    add_work(sum(rows for rows, _columns in tables.values()))
    with for_writing_folder(Path(folder)) as staged:
        make_folder(staged)
        for name in tables:
            path = staged / f"{name}.csv"
            with for_writing(path, binary=True) as out:
                out.writelines(unlocked.blocks(name))
            for frame in unlocked.checked(name, path, CHUNK_ROWS):
                advance(len(frame))
    return {name: rows for name, (rows, _columns) in tables.items()}


def check_signer(private_file: PprlFile) -> None:
    """Check that ``private_file`` holds a usable signing key.

    It is the private key file of the coordinator or the merge agent.

    Raise PprlFileError if it does not.
    """
    _signer(private_file)


def check_verifier(key_file: PprlFile) -> None:
    """Check that the recipient's ``key_file`` holds a usable public signing key.

    Raise PprlFileError if it does not.
    """
    _verifier(key_file)


def _signer(private_file: PprlFile) -> Ed25519PrivateKey:
    """Return the signing key in ``private_file``.

    Raise PprlFileError if there is none, or it is unusable.
    """
    try:
        return Ed25519PrivateKey.from_private_bytes(_value(private_file, "signing"))
    except ValueError:
        raise _damaged(private_file) from None


def _verifier(key_file: PprlFile, name: str = "signing") -> Ed25519PublicKey:
    """Return the public signing key under ``name`` in ``key_file``'s ``key`` member.

    The recipient's bundle holds the merge agent's under ``signing``, and
    every role's private key file the coordinator's under ``coordinator``.
    Raise PprlFileError if there is none, or it is unusable.
    """
    try:
        return Ed25519PublicKey.from_public_bytes(_value(key_file, name))
    except ValueError:
        raise _damaged(key_file) from None


def _signed(info: bytes, locked: bytes) -> bytes:
    """Return what is signed: pprl's label, then ``info`` and the seal.

    ``info`` is the seal's HPKE ``info``, and ``locked`` the seal. The
    length of ``info`` comes before it, so that no two pairs sign the same.

    >>> _signed(b"ab", b"c")[-11:].hex()
    '0000000000000002616263'
    """
    return _SIGNED_INFO + len(info).to_bytes(8, "big") + info + locked


def _with_signature(
    signer: Ed25519PrivateKey | None, info: bytes, locked: bytes
) -> dict:
    """Return the ``key`` member that holds the seal ``locked``.

    With ``signer``, it also holds a signature of the seal and its ``info``
    (see ``_signed``).
    """
    member = {"locked": locked.hex()}
    if signer is not None:
        member["signature"] = signer.sign(_signed(info, locked)).hex()
    return member


def _is_signed(pprl_file: PprlFile, info: bytes, verifier: Ed25519PublicKey) -> bool:
    """Tell whether ``verifier`` verifies the signature of ``pprl_file``'s seal.

    ``info`` is the seal's HPKE ``info``. A file with no signature is not
    signed. Raise PprlFileError if the file is signed but holds no seal.
    """
    try:
        signature = bytes.fromhex(pprl_file.members[Member.KEY]["signature"])
    except KeyError, TypeError, ValueError, AttributeError:
        return False
    try:
        verifier.verify(signature, _signed(info, _value(pprl_file, "locked")))
    except InvalidSignature:
        return False
    return True


def _check_signature(merged_file: PprlFile, key_file: PprlFile) -> None:
    """Check the merge agent's signature of ``merged_file``.

    The public signing key is in the recipient's bundle, ``key_file``. Raise
    PprlFileError if the file has no signature, or one that the key does not
    verify, or if the bundle is unusable.
    """
    verifier = _verifier(key_file)
    header = merged_file.header
    names = [m["name"] for m in header["members"] if m["type"] == "locked"]
    info = _locked_info(header["kind"], header, names)
    if not _is_signed(merged_file, info, verifier):
        raise PprlFileError(msg.MERGED_NOT_SIGNED(name=display_name(merged_file.path)))


@dataclass(frozen=True)
class Unlocked:
    """A locked file's tables, decrypted in memory each time they are read.

    ``tables`` gives each table's rows and columns, by name, in order, as
    the file sealed them: its header does not give them. ``places`` gives
    each table's place in the file, and ``aead`` decrypts them.
    """

    file: PprlFile
    aead: AESGCM
    places: dict[str, int]
    tables: dict[str, tuple[int, list]]

    def blocks(self, name: str) -> Generator[bytes]:
        """Decrypt and decompress the table ``name``, a block of its CSV at a time.

        A chunk is known to be the last only once the member ends after it.
        Raise PprlFileError if any chunk fails, or the compressed table is
        not whole, or if the table grows past _MAX_RATIO times the encrypted
        bytes read, plus _HEADROOM. So the table is whole only once every
        block has been read.
        """
        damaged = _damaged(self.file)
        decompressor = zlib.decompressobj()
        read, grown = 0, 0

        def checked(block: bytes) -> bytes:
            nonlocal grown
            grown += len(block)
            if grown > _MAX_RATIO * read + _HEADROOM:
                name = display_name(self.file.path)
                raise PprlFileError(msg.FILE_TOO_LARGE(name=name))
            return block

        with contextlib.closing(self.file.blocks(name, CHUNK + _TAG)) as pieces:
            piece, counter = next(pieces, None), 0
            if piece is None:
                raise damaged
            try:
                while piece is not None:
                    following = next(pieces, None)
                    nonce = _nonce(self.places[name], counter, last=following is None)
                    data = self.aead.decrypt(nonce, piece, None)
                    read += len(piece)
                    while data:
                        yield checked(decompressor.decompress(data, BLOCK))
                        data = decompressor.unconsumed_tail
                    piece, counter = following, counter + 1
                yield checked(decompressor.flush())
            except InvalidTag, zlib.error:
                raise damaged from None
        if not decompressor.eof or decompressor.unused_data:
            raise damaged

    def chunks(self, name: str, chunk_rows: int) -> Generator[pd.DataFrame]:
        """Read the table ``name``, up to ``chunk_rows`` rows at a time, as strings.

        A table with no rows yields one empty DataFrame. The table is whole,
        and as it was sealed, only once every chunk has been read. Raise
        PprlFileError if it is not (see ``blocks`` and ``checked``).
        """
        with contextlib.closing(self.blocks(name)) as blocks:
            yield from self.checked(name, as_file(blocks), chunk_rows)

    def checked(
        self, name: str, source: Path | BinaryIO, chunk_rows: int
    ) -> Generator[pd.DataFrame]:
        """Read the table ``name`` from its CSV, ``source``, as ``chunks`` does.

        Raise PprlFileError if its rows or columns are not those sealed.
        """
        damaged = _damaged(self.file)
        rows, columns = self.tables[name]
        found = 0
        try:
            # A table with only a header row still reads as one empty chunk,
            # and an empty one fails to read.
            for frame in read_strings_csv(source, chunksize=chunk_rows):
                if list(frame.columns) != columns:
                    raise damaged
                found += len(frame)
                yield frame
        except ValueError, UnicodeDecodeError:  # pandas' ParserError is a ValueError
            raise damaged from None
        if found != rows:
            raise damaged

    def frame(self, name: str) -> pd.DataFrame:
        """Read the whole table ``name``, as a DataFrame of strings.

        The progress bar's current step counts its rows as they are read.
        Raise PprlFileError as ``chunks`` does.
        """
        import pandas as pd  # noqa: PLC0415 (slow to load)

        add_work(self.tables[name][0])
        frames = []
        for frame in self.chunks(name, CHUNK_ROWS):
            frames.append(frame)
            advance(len(frame))
        return pd.concat(frames, ignore_index=True)


def unlock_for_agent(locked_file: PprlFile, private_file: PprlFile) -> Unlocked:
    """Open a site's ``locked_file`` with its agent's ``private_file``.

    The file is a hash file or a tables file (see AGENT_OF). Its tables are
    decrypted only as they are read, and never written to disk.

    Raise PprlFileError if the file was locked to another key, or its seal
    was changed, or if either file is unusable.
    """
    header = locked_file.header
    other_key = msg.AGENT_OTHER_KEY(
        name=display_name(locked_file.path),
        site=header["site"],
        file=msg.FILE_KINDS[header["kind"]],
    )
    return _unlocked(locked_file, private_file, other_key)


def unlock_hashes(hash_file: PprlFile, private_file: PprlFile) -> pd.DataFrame:
    """Decrypt the locked ``hash_file`` with the link agent's ``private_file``.

    Return its hashes, as a DataFrame of strings. Raise PprlFileError if the
    file was locked to another key, or was changed, or if either file is
    unusable.
    """
    return unlock_for_agent(hash_file, private_file).frame(Member.HASHES)


def unlock_linkage(linkage_file: PprlFile, private_file: PprlFile) -> pd.DataFrame:
    """Decrypt the locked ``linkage_file`` with its site's ``private_file``.

    Return its linkage rows, as a DataFrame of strings. Raise PprlFileError
    if the file was locked to another key, or was changed, or if either file
    is unusable.
    """
    other_key = msg.LINKAGE_OTHER_KEY(
        name=display_name(linkage_file.path), site=linkage_file.header["site"]
    )
    return _unlocked(linkage_file, private_file, other_key).frame(Member.LINKAGE)


def _unlocked(
    locked_file: PprlFile, private_file: PprlFile, other_key: str
) -> Unlocked:
    """Open the seal of ``locked_file`` with the private key in ``private_file``.

    ``other_key`` is the message for a file locked to another key.
    """
    try:
        private_key = _private_key(_value(private_file, "private"))
    except ValueError:
        raise _damaged(private_file) from None
    header = locked_file.header
    places = {
        described["name"]: place
        for place, described in enumerate(header["members"])
        if described["type"] == "locked"
    }
    locked = _value(locked_file, "locked")
    try:
        opened = _SUITE.decrypt(
            locked,
            private_key,
            info=_locked_info(header["kind"], header, list(places)),
        )
    except InvalidTag, ValueError:
        raise PprlFileError(other_key) from None
    file_key, tables = _opened(opened, list(places), locked_file)
    return Unlocked(locked_file, AESGCM(file_key), places, tables)


def _locked_info(kind: str, header: dict, tables: list[str]) -> bytes:
    """Return the HPKE ``info`` bytes that a locked file's key is bound to.

    They hold pprl's own label for the ``kind`` of file, and the project,
    bundle set, site (none, for the recipient's file) and inputs from the
    file's header with the names of its ``tables``, in order.
    """
    fields = {key: header[key] for key in ("project", "bundle_set", "site", "inputs")}
    fields["tables"] = tables
    text = json.dumps(fields, sort_keys=True, separators=(",", ":"))
    return _LOCKED_INFO[kind] + text.encode("utf-8")


def _nonce(place: int, counter: int, *, last: bool) -> bytes:
    """Return the nonce of a chunk of the member at ``place`` in its file.

    >>> _nonce(1, 2, last=True).hex()
    '000000010000000000000201'
    """
    return place.to_bytes(4, "big") + counter.to_bytes(7, "big") + bytes([last])


def _encrypted(aead: AESGCM, table: Compressed, place: int) -> Iterator[bytes]:
    """Encrypt ``table`` as the member at ``place``, a chunk at a time.

    An empty table is one empty chunk, so every member has a last chunk.
    """
    with table.reader() as fh:
        block, counter = fh.read(CHUNK), 0
        while True:
            following = fh.read(CHUNK)
            last = not following
            yield aead.encrypt(_nonce(place, counter, last=last), block, None)
            if last:
                return
            block, counter = following, counter + 1


def _opened(
    opened: bytes, names: list[str], locked_file: PprlFile
) -> tuple[bytes, dict[str, tuple[int, list]]]:
    """Read the file key, and each table's rows and columns, from the opened seal.

    The tables must be those the header names, in its order, with names that
    can be their files'. Raise PprlFileError if they are not.
    """
    damaged = _damaged(locked_file)
    try:
        sealed = json.loads(opened.decode("utf-8"))
        file_key = bytes.fromhex(sealed["key"])
        tables = {
            entry["name"]: (entry["rows"], entry["columns"])
            for entry in sealed["tables"]
        }
        listed = [entry["name"] for entry in sealed["tables"]]
    except KeyError, TypeError, ValueError, AttributeError:
        raise damaged from None
    if len(file_key) != _KEY_LENGTH or listed != names or any(problems(names, TABLE)):
        raise damaged
    for rows, columns in tables.values():
        if not (
            type(rows) is int
            and rows >= 0
            and isinstance(columns, list)
            and all(isinstance(column, str) for column in columns)
        ):
            raise damaged
    return file_key, tables
