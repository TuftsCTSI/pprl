"""Provide shared constants and helpers for the test suite.

Most tests call the internal functions directly, with a pytest tmp_path as
their data and output folder. Usability cases run through the CLI instead,
in a workspace that ``cli_in`` makes in a tmp_path.
"""

import contextlib
import csv
import hashlib
import io
import json
import os
import re
import stat
import struct
import sys
import uuid
import zlib
from dataclasses import dataclass, field
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pandas as pd
import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.mlkem import MLKEM768PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from pprl_kit import (
    _bundle,
    _encoding,
    _facts,
    _hash,
    _link,
    _locking,
    _pprl_file,
    _project,
    _wording,
)
from pprl_kit import _messages as msg
from pprl_kit._config import fingerprint
from pprl_kit._inputs import check_input_csv, check_output, check_patients
from pprl_kit._io import (
    read_csv_frame,
    read_text,
    write_csv_frame,
    write_text,
)
from pprl_kit._messages import Kind, Label
from pprl_kit._pprl_file import PprlFile, file_name
from pprl_kit._shared import (
    DISTRIBUTION,
    GROUP_ID,
    OUTBOX,
    PERSON_KEY,
    RELEASE,
    STUDY_ID,
    Member,
)
from pprl_kit._ui import ANSI, ValidationContext, logged_runs
from pprl_kit._workspace import MARKER_NAME, WorkspaceError, is_workspace
from pprl_kit._workspace import create as create_workspace
from pprl_kit._workspace import read as _read_marker
from pprl_kit._workspace import read as read_workspace
from pprl_kit.cli import main
from tools import sweep
from tools.synth import __main__ as synth
from tools.synth import synthesize

# How a pprl file writes the length of each part.
_LENGTH = struct.Struct(">Q")

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable, Iterator, Sequence

    from pprl_kit._wording import Message
    from pprl_kit._workspace import Marker

TEST_DIR = Path(__file__).resolve().parent
SOURCE_ROOT = TEST_DIR.parent
# The folder with the example project.yml and scenarios.
EXAMPLES = SOURCE_ROOT / "examples"
EXAMPLES_DIR = EXAMPLES / "scenarios"
CONFIG_DIR = TEST_DIR / "configs"
EXPECTED_DIR = TEST_DIR / "expected"

# Where pprl destroy leaves a workspace's receipt, as a glob.
RECEIPT_GLOB = "outbox/coordinator/*.receipt*.txt"

# Set UPDATE_FIXTURES=1 to rewrite stored output instead of comparing with it.
UPDATE_FIXTURES = os.environ.get("UPDATE_FIXTURES", "").lower() in ("1", "true", "yes")

# The id column and fields of the patient files synth writes, and example
# hashing settings. (A real project's settings come from the coordinator.)
SYNTH_ID = "person_id"
SYNTH_FIELDS = {
    "name": {"type": "text", "share": 0.36, "required": False},
    "city": {"type": "text", "share": 0.14, "required": False},
    "state": {"type": "state", "share": 0.14, "required": False},
    "zip": {"type": "zip", "share": 0.14, "required": False},
    "dob": {"type": "date", "share": 0.22, "required": False},
}
SYNTH_SECRET = "0123456789abcdef" * 4  # 64 hex characters, like a real secret


# The test project's hashing settings. A real project chooses its own.
HASHING: dict[str, Any] = {
    "hash_length": 1024,
    "fill": 0.63,
    "xor_folds": 0,
    "record_salt": None,
}
# The merge agent's merge rules for the scores table that each site has in the
# usability grid's inputs.
MERGE_TABLES: dict[str, dict] = {
    "scores": {
        "primary_key": ["person_id"],
        "columns": {
            "score": {"prefer": [{"highest": "score"}]},
        },
    }
}

# The same table as a site's bundle gives it: its columns and primary key,
# with no rules, so that pprl hash keeps every row.
SITE_TABLES = {
    "scores": {
        "columns": ["person_id", "score"],
        "primary_key": ["person_id"],
        "keep": [],
        "partitions": {},
        "compared": [{"partition": None, "compare": {"highest": "score"}}],
    }
}


# The sites of a test project, and its link agent's threshold and expected
# overlap.
SITES = ("site_a", "site_b")
LINKAGE = {"threshold": 0.95}


def people(sites: Sequence[object] = SITES) -> list[dict]:
    """Return `people` for a test project with ``sites``, every role separate.

    Each site's participant has a name and an address of their own, whatever
    the site is called.
    """
    return [
        {"name": "Jo Example", "email": "jo@example.org", "role": "coordinator"},
        *(
            {"name": f"Site {n} Example", "email": f"site{n}@example.org", "site": s}
            for n, s in enumerate(sites, 1)
        ),
        {"name": "Lee Example", "email": "lee@example.org", "role": "link"},
        {"name": "Max Example", "email": "max@example.org", "role": "merge"},
        {"name": "Rae Example", "email": "rae@example.org", "role": "recipient"},
    ]


def with_sites(sites: Sequence[object]) -> dict:
    """Return the settings that name a test project's sites, in this order.

    They are `people` and `site_priority`, to update a project.yml with.
    """
    return {"people": people(sites), "site_priority": list(sites)}


def project_sites(settings: dict) -> list[str]:
    """List the sites in a test project's `people` that are text, in order."""
    entries = settings.get("people")
    return [
        entry["site"]
        for entry in (entries if isinstance(entries, list) else [])
        if isinstance(entry, dict) and isinstance(entry.get("site"), str)
    ]


# A test project's project.yml, as the coordinator writes it for pprl bundles
# (see ``coordinator_workspace``).
PROJECT_SETTINGS = {
    "name": "Test project",
    "pprl_version": RELEASE,
    "output": "merged_dataset",
    **with_sites(SITES),
    "waive_role_separation": False,
    "patient_id": SYNTH_ID,
    "fields": SYNTH_FIELDS,
    "hashing": HASHING,
    "linkage": LINKAGE,
    "tables": {name: rules | {"keep": []} for name, rules in MERGE_TABLES.items()},
}


def as_linkage_report(settings: dict) -> dict:
    """Return a merged dataset project's settings, as a linkage report project's.

    It has the same people and settings, but no merge agent, recipient,
    `site_priority` or `tables`.
    """
    people = [
        entry
        for entry in settings["people"]
        if entry.get("role") not in ("merge", "recipient")
    ]
    kept = {k: v for k, v in settings.items() if k not in ("site_priority", "tables")}
    return kept | {"output": "linkage_report", "people": people}


# A linkage report project's project.yml, with the same sites and settings.
REPORT_SETTINGS = as_linkage_report(PROJECT_SETTINGS)

# ---------------------------------------------------------------------------
# Running commands
# ---------------------------------------------------------------------------


def call_kwargs(tmp_path: Path, *, output_folder: Path | None = None) -> dict:
    """Return the data folder and output folder arguments for an internal function."""
    return {
        "data_folder": tmp_path,
        "output_folder": tmp_path if output_folder is None else output_folder,
    }


# The project that every test workspace belongs to, and its bundle set.
TEST_PROJECT = "00000000-0000-4000-8000-000000000000"
TEST_SET = "00000000-0000-4000-8000-000000000001"


def provenance(site: str | None = None) -> dict:
    """Return the project, bundle set and site of a test's pprl files.

    They have the form the commands take.
    """
    return {"project": TEST_PROJECT, "bundle_set": TEST_SET, "site": site}


def key_provenance(site: str | None = None) -> dict:
    """Return the project, bundle set and site of a test's key pair.

    A key pair belongs to no bundle set, as pprl init writes it.
    """
    return {"project": TEST_PROJECT, "bundle_set": None, "site": site}


def hashed_field(share: float, kind: str = "text", *, required: bool = False) -> dict:
    """Return the settings of one field to hash, as project.yml gives them."""
    return {"type": kind, "share": share, "required": required}


def role_settings(role: str, site: str | None = None) -> dict:
    """Return the test settings of ``role``'s bundle, for ``site`` if a site's."""
    return {
        "site": {
            "site": site,
            "patient_id": SYNTH_ID,
            "fields": SYNTH_FIELDS,
            "hashing": HASHING,
            "tables": SITE_TABLES,
        },
        "link": {
            "sites": list(SITES),
            "linkage": LINKAGE,
        },
        "merge": {
            "patient_id": SYNTH_ID,
            "sites": list(SITES),
            "tables": MERGE_TABLES,
        },
        "recipient": {},
    }[role]


def site_key(secret: str = SYNTH_SECRET) -> dict:
    """Return a site's opened bundle's ``key`` member, as pprl bundles makes it.

    It holds ``secret``, with the test agents' keys (see agent_keys).
    """
    return {"secret": secret, **agent_keys()}


def link_key(sites: Sequence[str] = SITES) -> dict:
    """Return the link agent's opened bundle's ``key`` member, as pprl bundles makes it.

    It holds each of ``sites``' test public keys (see owner_public_key).
    """
    return {site: owner_public_key(site) for site in sites}


def merge_key(public_key: Path) -> dict:
    """Return the merge agent's bundle's ``key`` member, as pprl bundles makes it.

    It holds the recipient's public key, from the public key file at
    ``public_key``, which holds one role's key: the recipient's, or another
    that stands in for it.
    """
    key_file = _pprl_file.read(public_key)
    [role] = key_file.members[Member.KEY]
    return {"public": _locking.public_key(_locking.role_key(key_file, role))}


def recipient_key(signing: str | None = None) -> dict:
    """Return the recipient's bundle's ``key`` member, as pprl bundles makes it.

    It holds the public signing key ``signing``, in hexadecimal: by default
    the test merge agent's (see merge_signing_key).
    """
    return {"signing": signing or merge_signing_key()}


def _default_key(role: str, sites: object) -> dict:
    """Return the test ``key`` member of ``role``'s opened bundle.

    It holds what _bundle.key_members says.

    The link agent's holds a key for each of ``sites``, and the merge agent's
    the test recipient's public key.
    """
    if role == "site":
        return site_key()
    if role == "link":
        return link_key(sites if isinstance(sites, list) else SITES)
    if role == "merge":
        return {"public": owner_public_key("recipient")}
    return recipient_key()


def bundle_contents(role: str, site: str | None = None, **settings: object) -> dict:
    """Return the opened settings of ``role``'s part of a test bundle.

    They are the role's test settings, for ``site`` if a site's, with
    ``settings`` replacing any of them, in the test project and bundle set
    unless ``settings`` give another.
    """
    return {
        "project": {
            "id": TEST_PROJECT,
            "name": PROJECT_SETTINGS["name"],
            "output": PROJECT_SETTINGS["output"],
        },
        "bundle_set": TEST_SET,
        "release": version(DISTRIBUTION),
        "role": role,
        **role_settings(role, site),
        **settings,
    }


def write_combined_bundle(folder: Path, keys: dict[str, dict]) -> Path:
    """Write the bundle of the combined workspace ``folder``, as pprl bundles would.

    It has a part for each role in ``keys``, holding the role's test
    settings and its ``key`` member from ``keys``, locked to the role's key
    in the workspace's public key file. It is signed with the coordinator's
    test key. Return its path.
    """
    marker = read_workspace(folder)
    assert marker.bundle_name is not None  # No coordinator holds other roles.
    public = _pprl_file.read(
        Path(folder) / OUTBOX / "coordinator" / file_name("public_key", marker.name)
    )
    path = Path(folder) / marker.bundle_name
    _bundle.write(
        path,
        [
            _bundle.Part(bundle_contents(role), key, _locking.role_key(public, role))
            for role, key in keys.items()
        ],
        signing_file=coordinator_key_file(),
    )
    return path


def invited_folder(folder: Path, roles: Sequence[str], name: str) -> Path:
    """Put in the new folder ``folder`` an invitation for one person with ``roles``.

    It is as pprl invite writes it, named ``name``, for the test project.
    Return the folder.
    """
    folder.mkdir(parents=True)
    _bundle.write_invitation(
        folder / _bundle.invitation_name(name),
        {
            "project": {
                "id": TEST_PROJECT,
                "name": PROJECT_SETTINGS["name"],
                "output": PROJECT_SETTINGS["output"],
            },
            "roles": list(roles),
            "signing": _locking.public_signing_key(coordinator_key_file()),
        },
    )
    return folder


def write_bundle_file(
    path: Path,
    role: str,
    key: dict | None = None,
    *,
    site: str | None = None,
    owner_key: PprlFile | None = None,
    **settings: object,
) -> dict:
    """Write ``role``'s bundle at ``path``, as pprl bundles would.

    The bundle holds the role's test settings, for ``site`` if a site's,
    with ``settings`` replacing any of them, and ``key`` as its ``key``
    member: by default, the role's test keys (see _default_key). It is
    signed with the coordinator's test key (see coordinator_key_file), and
    locked to the public key file ``owner_key``, by default the owner's test
    key (see owner_key_files). It belongs to the test project and
    bundle set, unless ``settings`` give another. Return its contents.
    """
    contents = bundle_contents(role, site, **settings)
    owner = site or role
    if owner_key is None:
        owner_key = owner_key_files(owner)[1]
    key = _default_key(role, contents.get("sites")) if key is None else key
    _bundle.write(
        Path(path),
        [_bundle.Part(contents, key, owner_key)],
        signing_file=coordinator_key_file(),
    )
    return contents


def write_bundle(
    folder: Path,
    key: dict | None = None,
    secret: str = SYNTH_SECRET,
    /,
    **settings: object,
) -> dict:
    """Write the bundle for the workspace ``folder``, as pprl bundles would.

    The bundle holds the role's test settings, with ``settings`` replacing
    any of them, in place of any bundle already there, locked to the
    workspace's public key in its outbox. Its ``key`` member is ``key``, or
    else what pprl bundles gives the role: for a site, ``secret`` with the
    test agents' keys; for the link agent, the test sites' public keys; for
    the merge agent, the public key of a recipient's key pair made in the
    folder's keys/ folder; for the recipient, the test merge agent's public
    signing key. Return its contents.
    """
    marker = read_workspace(folder)
    folder = Path(folder)
    assert marker.bundle_name is not None  # Every role here has a bundle.
    path = folder / marker.bundle_name
    [role] = marker.roles  # A test bundle is for one role.
    if key is None and role == "site":
        key = site_key(secret)
    elif key is None and role == "merge":
        key = merge_key(recipient_key_pair(folder / "keys"))
    public = folder / OUTBOX / "coordinator" / file_name("public_key", marker.name)
    path.unlink(missing_ok=True)
    return write_bundle_file(
        path,
        role,
        key,
        site=marker.site,
        owner_key=_locking.role_key(_pprl_file.read(public), role),
        **settings,
    )


def owner_role(owner: str) -> str:
    """Return the role of ``owner``, a site or a role, in a test: a site's is "site"."""
    return owner if owner in _ROLES else "site"


def open_test_bundle(path: Path, owner: str) -> PprlFile:
    """Open ``owner``'s part of the bundle at ``path`` with the owner's test key.

    Return it with its members as they were locked (see _locking.open_bundle).
    """
    return _locking.open_bundle(
        _pprl_file.read(path), owner_key_files(owner)[0], owner_role(owner)
    )


def read_test_bundle(path: Path, owner: str) -> dict:
    """Read ``owner``'s bundle at ``path``, opened with the owner's test private key.

    Return its contents, as _bundle.read gives them.
    """
    return _bundle.read(Path(path), owner_key_files(owner)[0], owner_role(owner))


def workspace_provenance(folder: Path) -> dict:
    """Return the provenance of the files a command writes in the workspace ``folder``.

    It is the workspace's project and site, and its bundle's set.
    """
    marker = read_workspace(folder)
    assert marker.bundle_name is not None  # Every role here has a bundle.
    header = _pprl_file.read_header(Path(folder) / marker.bundle_name)
    return {
        "project": marker.project,
        "bundle_set": header["bundle_set"],
        "site": marker.site,
    }


def write_site_keys(folder: Path) -> None:
    """Give a site's workspace the key pair that pprl init gives it.

    These are, in ``folder``: the private key, and the public key in
    outbox/coordinator/. They are the site's test keys (see
    owner_key_files), so the site opens what a test locks to it.
    """
    site = read_workspace(folder).site
    assert site is not None  # This is a site's workspace.
    write_owner_key_pair(folder, site)


# The bytes of each agent's private key in a test: an ML-KEM-768 seed of 64
# bytes, then an X25519 private key of 32.
_AGENT_PRIVATE = {"link": bytes([1]) * 96, "merge": bytes([2]) * 96}
# The roles whose key pairs belong to no site.
_ROLES = ("link", "merge", "recipient")
# The bytes of the merge agent's signing key in a test.
_MERGE_SIGNING = bytes([3]) * 32
# The bytes of the coordinator's signing key in a test.
_COORDINATOR_SIGNING = bytes([4]) * 32


def public_key_of(private: bytes) -> str:
    """Return the public key of the private key bytes ``private``, in hexadecimal.

    ``private`` is an ML-KEM-768 seed then an X25519 private key, and the
    public key is their public keys in the same order, as X-Wing lays them
    out.
    """
    mlkem = MLKEM768PrivateKey.from_seed_bytes(private[:64]).public_key()
    x25519 = X25519PrivateKey.from_private_bytes(private[64:]).public_key()
    raw = mlkem.public_bytes_raw() + x25519.public_bytes(Encoding.Raw, PublicFormat.Raw)
    return raw.hex()


def other_public_key() -> str:
    """Return a new public key, of no role in a test, in hexadecimal."""
    return public_key_of(os.urandom(96))


def unusable_public_key() -> str:
    """Return a public key, in hexadecimal, that reads as a key but can't be locked to.

    Its ML-KEM-768 part is a real key's, but its X25519 part is a point that
    every key exchange would agree on.
    """
    return other_public_key()[: -2 * 32] + "00" * 32


def agent_keys() -> dict[str, str]:
    """Return the agents' public keys, by role, in hexadecimal.

    These are the keys that a test's site bundles hold beside the secret.
    """
    return {role: public_key_of(private) for role, private in _AGENT_PRIVATE.items()}


def merge_signing_key() -> str:
    """Return the merge agent's public signing key in a test, in hexadecimal.

    It verifies what the merge agent's test private key signs (see
    agent_private_key).
    """
    return _public_signing(_MERGE_SIGNING)


def coordinator_signing_key() -> str:
    """Return the coordinator's public signing key in a test, in hexadecimal.

    It verifies every bundle a test writes (see coordinator_key_file).
    """
    return _public_signing(_COORDINATOR_SIGNING)


def _public_signing(private: bytes) -> str:
    """Return the public half of the signing key ``private``, in hexadecimal."""
    signing = Ed25519PrivateKey.from_private_bytes(private)
    return signing.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()


def coordinator_key_file(signing: bytes = _COORDINATOR_SIGNING) -> PprlFile:
    """Return the coordinator's private key file of a test, though unwritten.

    It holds the signing key ``signing``: by default, the one whose public
    half every test role's private key file keeps (see owner_key_files).
    """
    header = key_provenance() | {
        "kind": "private_key",
        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, "pprl:coordinator:private_key")),
        "inputs": [],
    }
    path = Path(file_name("private_key", "coordinator"))
    return PprlFile(header, path, {Member.KEY: {"signing": signing.hex()}})


def _owner_private(owner: str) -> bytes:
    """Return the bytes of ``owner``'s private key in a test.

    The agents' are fixed (see _AGENT_PRIVATE), and every other owner's is
    made from its name, so each test owner has a key of its own.
    """
    if owner in _AGENT_PRIVATE:
        return _AGENT_PRIVATE[owner]
    return hashlib.sha256(f"pprl test key {owner}".encode()).digest() * 3


def owner_public_key(owner: str) -> str:
    """Return the test public key of ``owner``, a site or role, in hexadecimal."""
    return public_key_of(_owner_private(owner))


def owner_key_files(owner: str) -> tuple[PprlFile, PprlFile]:
    """Return ``owner``'s test key pair, as read, though unwritten: (private, public).

    The private key keeps the test coordinator's public signing key. The
    merge agent's also holds the test signing key (see merge_signing_key).
    """
    site = None if owner in _ROLES else owner
    private = {
        "private": _owner_private(owner).hex(),
        "coordinator": coordinator_signing_key(),
    }
    public = {"public": owner_public_key(owner)}
    if owner == "merge":
        private["signing"] = _MERGE_SIGNING.hex()
        public["signing"] = merge_signing_key()
    files = []
    for kind, member in (("private_key", private), ("public_key", public)):
        header = key_provenance(site) | {
            "kind": kind,
            "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"pprl:{owner}:{kind}")),
            "inputs": [],
        }
        files.append(
            PprlFile(header, Path(file_name(kind, owner)), {Member.KEY: member})
        )
    return files[0], files[1]


def public_key_members(*owners: str) -> dict:
    """Return the members of a participant's public key file, as pprl init writes it.

    The participant holds the role of each of ``owners``, each a site or a
    role, and the file holds each one's test public key, by role (see
    owner_key_files).
    """
    return {
        Member.KEY: {
            ("site" if owner not in _ROLES else owner): owner_key_files(owner)[
                1
            ].members[Member.KEY]
            for owner in owners
        }
    }


def write_owner_key_pair(folder: Path, owner: str) -> None:
    """Write ``owner``'s test key pair in the workspace ``folder``, as init names it.

    The private key is in the folder and the public key file in
    outbox/coordinator/ (see owner_key_files).
    """
    folder = Path(folder)
    site = None if owner in _ROLES else owner
    public = folder / OUTBOX / "coordinator" / file_name("public_key", owner)
    public.parent.mkdir(parents=True, exist_ok=True)
    _pprl_file.write(
        folder / file_name("private_key", owner),
        "private_key",
        owner_key_files(owner)[0].members,
        provenance=key_provenance(site),
    )
    _pprl_file.write(
        public, "public_key", public_key_members(owner), provenance=key_provenance(site)
    )


def write_agent_key_pair(folder: Path, role: str) -> None:
    """Write an agent's key pair in its workspace ``folder``, as pprl init names it.

    Its private key is the one whose public key a test's site bundles hold
    (see agent_keys), so the agent unlocks what a test site locks to it.
    The merge agent's pair also holds a signing key.
    """
    write_owner_key_pair(folder, role)


def agent_private_key(role: str) -> PprlFile:
    """Return an agent's private key file of a test, as read, though unwritten.

    Its public key is the one a test's site bundles hold for the agent of
    ``role`` (see agent_keys). The merge agent's also holds its signing key
    (see merge_signing_key).
    """
    return owner_key_files(role)[0]


@dataclass
class Written:
    """The files that a ``written`` block has written, with what they held.

    ``opened`` holds the path of each file opened to write, and ``contents``
    each (path, contents), read just before the file was deleted or renamed,
    or else once the block ended.
    """

    opened: set[Path] = field(default_factory=set)
    contents: list[tuple[Path, bytes]] = field(default_factory=list)

    def keep(self, path: Path) -> None:
        """Read what the file at ``path`` holds, if the block wrote it."""
        if path in self.opened and path.is_file():
            self.contents.append((path, path.read_bytes()))

    def working(self) -> Written:
        """Return only the files that were in a command's working folder."""
        return Written(
            self.opened,
            [
                (path, held)
                for path, held in self.contents
                if path.parent.name.startswith(".tmp.")
            ],
        )

    def holding(self, values: Iterable[str | bytes]) -> dict[str, bytes]:
        """Find which of ``values`` can be read in each file, by its name.

        Compressed files are decompressed first, as are the insides of pprl
        files and working files. Only one value is given for each file.
        """
        sought = [v.encode("utf-8") if isinstance(v, str) else v for v in values]
        assert sought, "There is something to look for"
        return {
            path.name: value
            for path, held in self.contents
            for value in sought
            if any(value in form for form in _readable(held))
        }


def _readable(held: bytes) -> list[bytes]:
    """Return a file's bytes, and what they decompress to, if they do.

    The bytes of a working file are also returned without the length before
    each piece, with and without the tag that encryption adds to its end, so
    that data that was not encrypted is seen even if it runs across pieces.
    """
    pieces = _pieces(held)
    joined = [b"".join(pieces), b"".join(piece[:-16] for piece in pieces)]
    forms = [held, *joined]
    # A pprl file has a first line.
    for start in (held, held.partition(b"\n")[2], *joined):
        with contextlib.suppress(zlib.error):
            forms.append(zlib.decompressobj().decompress(start))
    return forms


def _pieces(held: bytes) -> list[bytes]:
    """Split a working file's bytes into its pieces. Any other file gives none."""
    pieces, start = [], 0
    while start < len(held):
        end = start + 4 + int.from_bytes(held[start : start + 4], "big")
        if end > len(held):
            return []
        pieces.append(held[start + 4 : end])
        start = end
    return pieces


# What the written() block in progress has written, if there is one.
_writing: list[Written] = []


def _note_written(event: str, args: tuple) -> None:
    """Note each file written, and what it holds before it goes, for ``written``."""
    if not _writing or not args or not isinstance(args[0], str | os.PathLike):
        return
    found, path = _writing[-1], Path(args[0]).absolute()
    if event == "open" and (args[2] or 0) & (os.O_WRONLY | os.O_RDWR):
        if path != Path(os.devnull).absolute():
            found.opened.add(path)
    elif event in ("os.remove", "os.rename", "os.link"):
        found.keep(path)
    elif event == "shutil.rmtree":  # It deletes the files by name alone.
        for inside in [p for p in found.opened if p.is_relative_to(path)]:
            found.keep(inside)


sys.addaudithook(_note_written)


@contextlib.contextmanager
def written() -> Generator[Written]:
    """Collect every file written inside the block, even one deleted again.

    Only this process's files are collected, and not its worker processes'.
    Fail if what a file held could not be read.
    """
    found = Written()
    _writing.append(found)
    try:
        yield found
    finally:
        _writing.pop()
    for path in found.opened:
        found.keep(path)
    missed = found.opened - {path for path, _held in found.contents}
    assert not missed, f"Written, but not read: {missed}"


def write_for_agent(
    path: Path,
    kind: str,
    tables: dict[str, pd.DataFrame],
    *,
    provenance: dict,
    inputs: Sequence[PprlFile | dict] = (),
    key: str | None = None,
) -> None:
    """Write a site's file of ``kind`` holding ``tables`` at ``path``, locked.

    It is locked as the site's command locks it, for its agent (see
    _locking.AGENT_OF): to ``key``, a public key in hexadecimal, or else to
    the agent's key in a test's site bundles (see agent_keys).
    ``provenance`` and ``inputs`` are as _pprl_file.write takes them.
    """
    path = Path(path)
    role = _locking.AGENT_OF[kind]
    secret_file = PprlFile({}, path, {Member.KEY: {role: key or agent_keys()[role]}})
    _locking.write_for_agent(
        path,
        kind,
        {name: _locking.compress_frame(rows) for name, rows in tables.items()},
        secret_file,
        provenance=provenance,
        inputs=list(inputs),
    )


def write_locked_hashes(
    path: Path,
    rows: pd.DataFrame,
    *,
    provenance: dict,
    inputs: Sequence[PprlFile | dict] = (),
    link_key: str | None = None,
) -> None:
    """Write a hash file holding ``rows`` at ``path``, locked as pprl hash locks it.

    It is locked to ``link_key``, or else to the link agent's key in a
    test's site bundles (see write_for_agent).
    """
    write_for_agent(
        path,
        "hashes",
        {Member.HASHES: rows},
        provenance=provenance,
        inputs=inputs,
        key=link_key,
    )


def locked_copy(source: Path, path: Path, link_key: str | None = None) -> None:
    """Write the hash file ``source``, which is not locked, again at ``path``, locked.

    It is locked as ``write_locked_hashes`` locks it, with the same
    provenance and inputs.
    """
    plain = _pprl_file.read(source)
    write_locked_hashes(
        path,
        plain.members[Member.HASHES],
        provenance=plain.header,
        inputs=plain.header["inputs"],
        link_key=link_key,
    )


def hash_rows(hash_file: PprlFile) -> pd.DataFrame:
    """Return the rows of ``hash_file``.

    A hash file that a test site's pprl hash locked is unlocked as the link
    agent unlocks it (see agent_private_key).
    """
    if hash_file.locked:
        return _locking.unlock_hashes(hash_file, agent_private_key("link"))
    return hash_file.members[Member.HASHES]


def write_locked_tables(
    path: Path,
    tables: dict[str, pd.DataFrame],
    *,
    provenance: dict,
    inputs: Sequence[PprlFile | dict] = (),
    merge_key: str | None = None,
) -> None:
    """Write a tables file holding ``tables`` at ``path``, locked as pprl pack locks it.

    It is locked to ``merge_key``, or else to the merge agent's key in a
    test's site bundles (see write_for_agent).
    """
    write_for_agent(
        path,
        "tables",
        tables,
        provenance=provenance,
        inputs=inputs,
        key=merge_key,
    )


def packed_tables(path: Path) -> dict[str, pd.DataFrame]:
    """Return the tables in the tables file at ``path``, by name.

    The file is unlocked as the merge agent of a test unlocks it (see
    agent_private_key).
    """
    unlocked = _locking.unlock_for_agent(
        _pprl_file.read(path), agent_private_key("merge")
    )
    return {name: unlocked.frame(name) for name in unlocked.tables}


def recipient_key_pair(folder: Path) -> Path:
    """Write the recipient's test key pair in ``folder``, once, as pprl init names it.

    It is the recipient's test key pair (see owner_key_files), so the
    recipient's workspace opens its bundle with it. Return the path of the
    public key file.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    public = folder / file_name("public_key", "recipient")
    if not public.exists():
        _pprl_file.write(
            folder / file_name("private_key", "recipient"),
            "private_key",
            owner_key_files("recipient")[0].members,
            provenance=key_provenance(),
        )
        _pprl_file.write(
            public,
            "public_key",
            public_key_members("recipient"),
            provenance=key_provenance(),
        )
    return public


def recipient_bundle(signing: str | None = None) -> PprlFile:
    """Return the recipient's opened bundle of a test, though unwritten.

    Its ``key`` member holds the public signing key ``signing``, in
    hexadecimal: by default the test merge agent's (see merge_signing_key).
    """
    return PprlFile(
        {},
        Path(_bundle.bundle_name("recipient")),
        {Member.KEY: recipient_key(signing)},
    )


def linkage_names(sites: Sequence[str] = SITES) -> list[str]:
    """Name each of ``sites``' linkage files, as pprl link names them."""
    return [file_name("linkage", site) for site in sites]


def linked_records(
    linkage_files: list[PprlFile], private_keys: dict[str, PprlFile] | None = None
) -> pd.DataFrame:
    """Join the sites' linkage files into the records that link, by group.

    Return one row for each record whose group holds records at two or more
    of the files' sites, with the columns group_id, site and study_id. A
    test judges a linkage by these rows. Each locked file is unlocked with
    its site's private key file in ``private_keys``, if given (see
    linkage_rows).
    """
    keys = private_keys or {}
    return _link._linked(
        [
            linkage_rows(linkage_file, keys.get(linkage_file.header["site"]))
            for linkage_file in linkage_files
        ],
        [linkage_file.header["site"] for linkage_file in linkage_files],
    )


def linkage_rows(
    linkage_file: PprlFile, private: PprlFile | None = None
) -> pd.DataFrame:
    """Return the rows of ``linkage_file``.

    A linkage file that pprl link locked to its site is unlocked with the
    private key file ``private``, or else as the site of a test unlocks it
    (see owner_key_files).
    """
    if linkage_file.locked:
        if private is None:
            private = owner_key_files(linkage_file.header["site"])[0]
        return _locking.unlock_linkage(linkage_file, private)
    return linkage_file.members[Member.LINKAGE]


def linked_groups(folder: Path, sites: Sequence[str] = SITES) -> pd.DataFrame:
    """Read the records that link, from each of ``sites``' linkage files in ``folder``.

    There is a row for each record whose group holds records at two or more
    sites, with the columns group_id, site and study_id (see
    linked_records).
    """
    files = [_pprl_file.read(Path(folder) / name) for name in linkage_names(sites)]
    return linked_records(files)


def groups_of(folder: Path, sites: Sequence[str] = SITES) -> list:
    """List the groups in ``sites``' linkage files in ``folder``, as (site, study_id).

    Each group is sorted, and so is the list, so that it doesn't depend on
    the random group ids.
    """
    linked = linked_groups(folder, sites)
    return sorted(
        sorted(zip(group["site"], group[STUDY_ID], strict=True))
        for _, group in linked.groupby(GROUP_ID)
    )


def sent_hashes(folder: Path) -> PprlFile:
    """Read the hash file in a site workspace's outbox, which the site sent."""
    site = read_workspace(folder).site
    return _pprl_file.read(Path(folder) / "outbox" / "link" / file_name("hashes", site))


def write_linkage(
    folder: Path,
    groups: dict[str, str] | None = None,
    inputs: Sequence[PprlFile] | None = None,
) -> PprlFile:
    """Write a site workspace's linkage file, as pprl link writes it.

    Each study_id in the hash file in the site's outbox gets its group id
    from ``groups``, or else a group id of its own. The file is locked to
    the site's test public key (see owner_key_files), and names ``inputs``
    as its hash files: by default the site's own alone, as if no other
    site's records were linked. Return the file, as read.
    """
    of_site = workspace_provenance(folder)
    site = of_site["site"]
    hashes = sent_hashes(folder)
    study_ids = sorted(hash_rows(hashes)[STUDY_ID], key=int)
    drawn = _locking.group_ids(len(study_ids))
    rows = pd.DataFrame(
        {
            STUDY_ID: study_ids,
            GROUP_ID: [
                (groups or {}).get(s, own)
                for s, own in zip(study_ids, drawn, strict=True)
            ],
        }
    )
    path = Path(folder) / file_name("linkage", site)
    write_locked_linkage(
        path, rows, provenance=of_site, inputs=list(inputs or [hashes])
    )
    return _pprl_file.read(path)


def write_locked_linkage(
    path: Path,
    rows: pd.DataFrame,
    *,
    provenance: dict,
    inputs: Sequence[PprlFile | dict] = (),
    site_key: str | None = None,
) -> None:
    """Write a linkage file holding ``rows`` at ``path``, locked as pprl link locks it.

    It is for the site of ``provenance``, and locked to ``site_key``, a
    public key in hexadecimal, or else to the site's test public key (see
    owner_public_key).
    """
    path = Path(path)
    site = provenance["site"]
    link_bundle = PprlFile(
        {}, path, {Member.KEY: {site: site_key or owner_public_key(site)}}
    )
    _locking.write_linkage(
        path,
        _locking.compress_frame(rows),
        link_bundle,
        provenance=provenance,
        inputs=list(inputs),
    )


def person_keyed(
    rows: pd.DataFrame, linkage_file: PprlFile, secret: str = SYNTH_SECRET
) -> pd.DataFrame:
    """Return ``rows``, keyed by study_id, with person keys as pprl pack makes them.

    The group ids come from the site's ``linkage_file``, and the key from
    ``secret``, for the file's project and bundle set.
    """
    group_of = linkage_rows(linkage_file).set_index(STUDY_ID)[GROUP_ID]
    key = _locking.rekeying_key(secret, linkage_file.header)
    keys = [_locking.person_key(key, group_of[s]) for s in rows[STUDY_ID]]
    return rows.assign(**{STUDY_ID: keys}).rename(columns={STUDY_ID: PERSON_KEY})


def write_packed(
    path: Path,
    tables: dict[str, pd.DataFrame],
    linkage_file: PprlFile,
    secret: str = SYNTH_SECRET,
) -> None:
    """Write ``tables``, keyed by study_id, as the tables file pprl pack writes.

    The file is for ``linkage_file``'s site, keyed by person keys (see
    ``person_keyed``), names the linkage file as its input, and is locked
    to the merge agent's key (see ``write_locked_tables``).
    """
    site = linkage_file.header["site"]
    write_locked_tables(
        path,
        {
            name: person_keyed(rows, linkage_file, secret)
            for name, rows in tables.items()
        },
        provenance=provenance(site),
        inputs=[linkage_file],
    )


def make_workspace(
    folder: Path,
    role: str = "site",
    site: str | None = "site_a",
    project: dict | None = None,
    **settings: object,
) -> Marker:
    """Make ``folder`` a workspace, as pprl init does, and return the marker.

    Create the folder and write its marker. Add the role's test keys, as
    pprl init names them (see ``write_owner_key_pair``), so it opens what a
    test locks to it. Then put the role's bundle there (see
    ``write_bundle``), with ``settings``.

    The coordinator's workspace is made as pprl invite makes it, but with
    the coordinator's test key, and no invitation or guide (see
    ``write_invitations``). Its project.yml holds the test project's
    settings, updated with ``project``, unless the folder holds one
    already. The marker records its fingerprint, as if pprl invite had
    checked it.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if role != "site":
        site = None
    fixed = None
    if role == "coordinator":
        if not (folder / "project.yml").exists():
            write_yaml(folder / "project.yml", PROJECT_SETTINGS | (project or {}))
        fixed = fingerprint(folder / "project.yml")
    create_workspace(
        folder, project=TEST_PROJECT, roles=[role], site=site, settings=fixed
    )
    if role == "site":
        write_site_keys(folder)
    if role in ("link", "merge"):
        write_agent_key_pair(folder, role)
    if role == "recipient":
        write_owner_key_pair(folder, role)
    if role == "coordinator":
        key_file = coordinator_key_file()
        _pprl_file.write(
            folder / key_file.path,
            "private_key",
            key_file.members,
            provenance=key_provenance(),
        )
    else:
        write_bundle(folder, **settings)
    return read_workspace(folder)


@contextlib.contextmanager
def cli_in(directory: Path | str) -> Generator[None]:
    """Run the block with ``directory`` as the CLI's workspace.

    The directory becomes the current folder, and is made a workspace first
    if it is not one already.
    """
    directory = Path(directory)
    if not is_workspace(directory):
        make_workspace(directory)
    with contextlib.chdir(directory):
        yield


def python_files(*folders: str) -> list[Path]:
    """List every Python module under the repository's ``folders``, in order."""
    return sorted(p for folder in folders for p in (SOURCE_ROOT / folder).rglob("*.py"))


def write_invitations(folder: Path, sites: Sequence[str] = SITES) -> None:
    """Write every role's invitation to the outbox of the coordinator's ``folder``.

    Each is as pprl invite writes it, for the test project, with the public
    half of the coordinator's test key.
    """
    signing = _locking.public_signing_key(coordinator_key_file())
    checks = {
        "patient_id": PROJECT_SETTINGS["patient_id"],
        "fields": PROJECT_SETTINGS["fields"],
        "tables": _project.site_tables(cast("dict", PROJECT_SETTINGS["tables"])),
    }
    for owner in (*sites, *_ROLES):
        role, site = (owner, None) if owner in _ROLES else ("site", owner)
        _bundle.write_invitation(
            Path(folder) / "outbox" / owner / _bundle.invitation_name(owner),
            {
                "project": {
                    "id": TEST_PROJECT,
                    "name": PROJECT_SETTINGS["name"],
                    "output": PROJECT_SETTINGS["output"],
                },
                "roles": [role],
                "site": site,
                "signing": signing,
                **(checks if site else {}),
            },
        )


def invitations_workspace(folder: Path) -> Path:
    """Make the coordinator's workspace at ``folder``, with every invitation.

    The workspace holds project.yml, with the test project's settings, and
    each role's invitation in its outbox (see ``write_invitations``).
    Return the folder.
    """
    folder = Path(folder)
    make_workspace(folder, role="coordinator")
    write_invitations(folder)
    return folder


def save_public_keys(folder: Path, sites: Sequence[str] = SITES) -> None:
    """Save every role's public key in the coordinator's workspace ``folder``.

    Each is saved as the coordinator saves the key the role sent: the
    owner's test key (see owner_key_files), so each bundle opens with the
    owner's test private key (see read_test_bundle).
    """
    for owner in (*sites, *_ROLES):
        site = None if owner in _ROLES else owner
        _pprl_file.write(
            Path(folder) / file_name("public_key", owner),
            "public_key",
            public_key_members(owner),
            provenance=key_provenance(site),
        )


def coordinator_workspace(folder: Path, **settings: object) -> Marker:
    """Make the coordinator's workspace at ``folder``, with every bundle.

    The workspace is as it is after pprl bundles has written every bundle
    into the outbox, from a project.yml with the test project's settings
    and every role's public key (see save_public_keys). ``settings``
    replaces any of those settings (see ``PROJECT_SETTINGS``). Return the
    marker.
    """
    make_workspace(folder, role="coordinator", project=settings)
    save_public_keys(folder, project_sites(PROJECT_SETTINGS | settings))
    rc, output = run_in(folder, ["bundles"])
    assert rc == 0, output
    return read_workspace(folder)


@contextlib.contextmanager
def _typing(answers: str | None) -> Generator[None]:
    """Run the block with ``answers`` as what the user types, if given."""
    if answers is None:
        yield
        return
    typed, sys.stdin = sys.stdin, io.StringIO(answers)
    try:
        yield
    finally:
        sys.stdin = typed


# The developer tools, which are not pprl commands, by name.
TOOLS = {"synth": synth.main, "sweep": sweep.main}


def run_line(argv: list[str]) -> int:
    """Run pprl with ``argv``, or the developer tool that ``argv`` starts with."""
    if argv and argv[0] in TOOLS:
        return TOOLS[argv[0]](argv[1:])
    return main(argv)


def run_in(
    folder: Path, argv: list[str], answers: str | None = None
) -> tuple[int, str]:
    """Run pprl, or a tool, with ``argv`` in ``folder``, as a user would there.

    Type ``answers`` if pprl asks. Return (exit code, everything shown,
    without color codes).
    """
    out = io.StringIO()
    with (
        contextlib.chdir(folder),
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(out),
        _typing(answers),
    ):
        rc = run_line(argv)
    return rc, strip_ansi(out.getvalue())


class _Junction:
    """A directory entry that looks like a junction to a folder, as on Windows."""

    def __init__(self, entry: os.DirEntry) -> None:
        self._entry = entry

    def __getattr__(self, name: str) -> object:
        return getattr(self._entry, name)

    def is_dir(self, *, follow_symlinks: bool = True) -> bool:  # noqa: ARG002 (as DirEntry has it)
        return True

    def is_symlink(self) -> bool:
        return False

    def is_junction(self) -> bool:
        return True


def make_junction(link: Path, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make ``link`` a junction to ``folder``: Windows' own link between folders.

    Python doesn't count a junction as a symbolic link. Only Windows has
    them, so elsewhere a symbolic link is made to look like one.
    """
    if sys.platform == "win32":
        import _winapi  # noqa: PLC0415 (only on Windows)

        _winapi.CreateJunction(str(folder), str(link))
        return
    link.symlink_to(folder, target_is_directory=True)
    scandir, islink = os.scandir, os.path.islink

    def is_it(path: object) -> bool:
        return os.fspath(cast("str", path)) == str(link)

    @contextlib.contextmanager
    def scanned(path: str = ".") -> Generator[Iterator]:
        with scandir(path) as entries:
            yield (_Junction(e) if is_it(e.path) else e for e in entries)

    monkeypatch.setattr(os, "scandir", scanned)
    monkeypatch.setattr(os.path, "islink", lambda p: not is_it(p) and islink(p))
    monkeypatch.setattr(os.path, "isjunction", is_it)


def files_in(folder: Path) -> list[str]:
    """List every file and folder under ``folder``, relative to it.

    Names use / on every platform, as pprl shows them.
    """
    folder = Path(folder)
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


def open_to_others(folder: Path, names: Iterable[str]) -> list[str]:
    """Return each of ``names`` in ``folder`` that other users have any access to.

    Each is given as its permissions and its name, such as "755 merged".
    Nothing is found on Windows, where a file's mode doesn't show this.
    """
    if os.name == "nt":
        return []
    modes = {name: stat.S_IMODE((folder / name).lstat().st_mode) for name in names}
    return [f"{mode:o} {name}" for name, mode in modes.items() if mode & 0o077]


class Logged(str):  # noqa: SLOT000 (it has attributes)
    """A log section's body, which compares equal to the output it logged.

    The text is the same, except that each <withheld> in the log stands for
    whatever the user supplied on that line of the output.
    """

    def _pattern(self) -> re.Pattern[str]:
        escaped = re.escape(str(self)).replace(re.escape(_wording.WITHHELD), "[^\\n]*?")
        return re.compile(escaped)

    def __eq__(self, other: object) -> bool:
        """Tell whether the output ``other`` is what this log section logged."""
        if not isinstance(other, str):
            return NotImplemented
        return self._pattern().fullmatch(other) is not None

    def __ne__(self, other: object) -> bool:
        """Tell whether the output ``other`` is not what this section logged."""
        equal = self.__eq__(other)
        return equal if equal is NotImplemented else not equal

    __hash__ = str.__hash__


def log_of(folder: Path) -> Path:
    """Return the path of the log of the workspace ``folder``, such as site_a.log."""
    return Path(folder) / _read_marker(Path(folder)).log_name


def has_log(folder: Path) -> bool:
    """Tell whether ``folder`` holds any log file."""
    return any(Path(folder).glob("*.log"))


def _sections(folder: Path) -> list[list]:
    """Read the runs logged in the log of the workspace ``folder``.

    Each run is [header, system line, body lines, footer, [INFO] lines].
    """
    try:
        path = log_of(folder)
    except WorkspaceError:
        return []
    if not path.exists():
        return []
    sections = []
    tag = msg.INFO_TAG + " "
    for run in logged_runs(read_text(path)):
        assert set(run.after) <= {""}, f"After a footer, a blank line: {run.after!r}"
        body = [line for line in run.lines if not line.startswith(tag)]
        info_lines = [line[len(tag) :] for line in run.lines if line.startswith(tag)]
        sections.append([run.header, run.system, body, run.footer, info_lines])
    return sections


def log_sections(folder: Path) -> list[tuple]:
    """Read the runs logged in the log of the workspace ``folder``, oldest first.

    Each run is (header, system line, body, footer). The body is the run's
    output as shown, one line after another, without the [INFO] lines
    (see ``log_info_lines``). It is a Logged string, in which <withheld>
    matches what the user supplied. A run that was killed has no footer
    (None).
    """
    return [
        (header, system, Logged("".join(f"{line}\n" for line in body)), footer)
        for header, system, body, footer, _ in _sections(folder)
    ]


def log_info_lines(folder: Path) -> list[list[str]]:
    """Return each logged run's [INFO] lines, oldest first, without their tag."""
    return [info_lines for *_, info_lines in _sections(folder)]


def log_facts(folder: Path) -> list[dict | None]:
    """Read each logged run's data line, oldest first (see _facts.read)."""
    return [_facts.read(run.lines) for run in logged_runs(read_text(log_of(folder)))]


def write_yaml(path: Path, contents: object, *, replace: bool = False) -> None:
    """Write ``contents`` to ``path`` as YAML, as a person would.

    Keys stay in their given order, as a person would write a config file.
    An existing file is never overwritten, unless ``replace`` is true.
    """
    write_text(path, yaml.safe_dump(contents, sort_keys=False), replace=replace)


def run_scenario(folder: Path, scenario: dict, name: str = "scenario") -> int:
    """Write a scenario dict to <folder>/<name>.yml and run synth on it.

    The dataset is written to <folder>/<name>/. Returns the exit code.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    write_yaml(folder / f"{name}.yml", scenario)
    return synthesize(scenario=f"{name}.yml", data_folder=folder, output_folder=folder)


def records_name(site: str) -> str:
    """Return the name of ``site``'s synthetic records file (see ``write_records``).

    It is <site>.records.csv.
    """
    return f"{site}.records.csv"


def synthesize_patients(
    tmp_path: Path,
    extra_columns: dict | None = None,
    *,
    n: int = 100,
    site: str = "site_a",
    seed: int | str = 42,
    output: str | None = None,
    pii: dict | None = None,
    records: bool = True,
) -> int:
    """Write one site's synthetic patients to tmp_path/output.

    Run a one-site scenario with n generated individuals. By default, the
    file is a records file (site_a.records.csv), ready for ``hash_records``
    (see ``write_records``). With ``records=False``, it is the patient file
    that synth writes, keyed by person_id (patients.csv by default). Return
    the exit code.
    """
    if output is None:
        output = records_name(site) if records else "patients.csv"
    scenario = {
        "seed": seed,
        "sites": [site],
        "outputs": ["patients"],
        "generated_individuals": [{"sites": [site], "count": n}],
    }
    if pii:
        scenario["pii"] = pii
    name = f"_synth_{Path(output).name.split('.')[0]}"
    rc = run_scenario(tmp_path, scenario, name)
    if rc != 0:
        return rc
    df = read_csv_frame(tmp_path / name / "patients.csv")
    for col_name, values in (extra_columns or {}).items():
        df[col_name] = [values[i % len(values)] for i in range(len(df))]
    if records:
        write_records(df, tmp_path / output)
    else:
        write_csv_frame(df, tmp_path / output)
    return 0


def synthesize_exports(
    folder: Path, *, n: int = 100, site: str = "site_a", pii: dict | None = None
) -> int:
    """Write a site workspace's exports that pprl hash reads, synthetic.

    patients.csv holds ``n`` of ``site``'s patients (see
    ``synthesize_patients``), and tables/scores.csv gives each of them a
    score of 1. Return the exit code.
    """
    rc = synthesize_patients(folder, n=n, site=site, pii=pii, records=False)
    if rc != 0:
        return rc
    patients = read_csv_frame(folder / "patients.csv")
    scores = patients[["person_id"]].assign(score="1")
    write_csv_frame(scores, folder / "tables" / "scores.csv")
    return 0


def as_records(df: pd.DataFrame) -> pd.DataFrame:
    """Return a synthetic patient file's rows keyed by study_id, ready to hash.

    This is for tests that hash the rows directly. The person_ids become the
    study_ids. pprl hash would draw study_ids at random, but keeping synth's
    person_ids keeps the ground truth, because the same individual has the
    same person_id at every site (``person_ids: shared``).
    """
    return df.rename(columns={SYNTH_ID: STUDY_ID})


def write_records(df: pd.DataFrame, path: Path) -> None:
    """Write the synthetic patient file ``df`` as a records file at ``path``.

    The records are ``df``'s rows keyed by study_id (see ``as_records``),
    as CSV. ``df`` has the form synth writes.
    """
    write_csv_frame(as_records(df), path)


def hash_records(
    patients: str | None = None,
    secret: str | None = None,
    fields: dict | None = None,
    output: str | None = None,
    *,
    provenance: dict,
    data_folder: Path | str,
    output_folder: Path | str,
    hashing: dict | None = None,
    link_key: PprlFile | None = None,
    inputs: Sequence[PprlFile] = (),
) -> int:
    """Hash the records file ``patients`` as pprl hash hashes a site's patients.

    The records file is in ``data_folder`` (see ``write_records``), and the
    hash file ``output`` is written to ``output_folder``, made from
    ``inputs``, such as a prepared file. With a ``link_key``, a site's opened
    bundle, the hash file is locked to the link agent's public key. Return
    the exit code: 1 if the records or settings are refused, as the table of
    problems shows.
    """
    ctx = ValidationContext()
    out_path = check_output(ctx, Label.OUTPUT_FILE, "output", output, output_folder)
    _path, df = check_input_csv(
        ctx,
        (Label.PATIENTS_FILE, Label.PATIENTS_CONTENT),
        "patients",
        Kind.PATIENTS,
        patients,
        folder=data_folder,
    )
    rows = check_patients(ctx, df, patients, fields)
    _encoding.check_settings(ctx, hashing, [fields])
    if ctx.conclude() or rows is None or out_path is None:
        return 1
    settled = _encoding.settle(cast("dict", fields), cast("dict", hashing))
    hashes = _hash.hashes_of(rows, cast("str", secret), settled)
    _hash.write_hashes(
        out_path, hashes, provenance=provenance, link_key=link_key, inputs=inputs
    )
    return 0


def write_prepared(
    path: Path,
    site: str,
    tables: dict[str, pd.DataFrame],
    id_column: str = SYNTH_ID,
    *,
    study_ids: pd.DataFrame | None = None,
    not_hashed: pd.DataFrame | None = None,
) -> PprlFile:
    """Write ``tables`` in the prepared file of ``site`` at ``path``.

    ``tables`` maps names to DataFrames keyed by the site's ids. They are
    written as pprl hash writes the rows it kept, with each patient's
    ``study_ids`` and the patients ``not_hashed``. By default, each patient of
    the tables has their site id as their study_id, and every patient is
    hashed. Return the file, as read.
    """
    ids = sorted({i for df in tables.values() for i in df[id_column] if i != ""})
    if study_ids is None:
        study_ids = pd.DataFrame({id_column: ids, STUDY_ID: ids}, dtype=str)
    if not_hashed is None:
        not_hashed = pd.DataFrame(columns=[id_column, GROUP_ID], dtype=str)
    _pprl_file.write(
        path,
        "prepared",
        {Member.STUDY_IDS: study_ids, Member.NOT_HASHED: not_hashed, **tables},
        provenance=provenance(site),
    )
    return _pprl_file.read(path)


def rewrite_header(path: Path, **changes: object) -> None:
    """Rewrite the pprl file at ``path`` with ``changes`` to its header.

    The members stay as they were. Only a deliberate edit could do this.
    Tests use it for a file from another release, project, set or site.
    """
    original = _pprl_file.read(path, check_release=False)
    header = original.header | changes
    write_again(path, original.members, header)


def write_again(path: Path, members: dict, header: dict) -> None:
    """Write ``members`` as the pprl file at ``path``, using ``header``'s keys.

    Any existing file is replaced. The header's kind, provenance, inputs and
    any other keys it gives (such as a release or an id) replace those that
    pprl would give a new file.
    """
    header = dict(header)
    header.pop("members", None)  # Recomputed as the members are written
    Path(path).unlink(missing_ok=True)
    written = _pprl_file.write(
        path,
        header["kind"],
        members,
        provenance=header,
        inputs=header.get("inputs", []),
    )
    if written | header != written:
        reheader(path, written | header)


def reheader(path: Path, header: dict) -> None:
    """Replace the header of the pprl file at ``path`` with ``header``.

    The members' bytes stay as they are, even locked ones. Only a deliberate
    edit could do this.
    """
    _first, _newline, compressed = Path(path).read_bytes().partition(b"\n")
    data = zlib.decompress(compressed)
    (length,) = _LENGTH.unpack(data[: _LENGTH.size])
    encoded = json.dumps(header).encode("utf-8")
    body = _LENGTH.pack(len(encoded)) + encoded + data[_LENGTH.size + length :]
    first = _pprl_file.FIRST_LINE.format(kind=header["kind"], release=header["release"])
    Path(path).write_bytes(first.encode("ascii") + zlib.compress(body))


def rewrite_marker(folder: Path, **changes: object) -> None:
    """Change values in a workspace's marker, as an editor would."""
    path = Path(folder) / MARKER_NAME
    contents = yaml.safe_load(read_text(path)) | changes
    write_yaml(path, contents, replace=True)


def members(path: Path, name: str) -> pd.DataFrame:
    """Read the member ``name`` of the pprl file at ``path`` as a DataFrame."""
    return _pprl_file.read(path).members[name]


def two_site_scenario(
    shared: int,
    only_a: int = 0,
    only_b: int = 0,
    seed: int | str = 2026,
    pii: dict | None = None,
) -> dict:
    """Make a scenario with ``shared`` individuals at both site_a and site_b.

    ``only_a`` and ``only_b`` add individuals with a record at only one site.
    """
    groups = [{"sites": ["site_a", "site_b"], "count": shared}]
    if only_a:
        groups.append({"sites": ["site_a"], "count": only_a})
    if only_b:
        groups.append({"sites": ["site_b"], "count": only_b})
    scenario = {
        "seed": seed,
        "sites": ["site_a", "site_b"],
        "outputs": ["patients"],
        "generated_individuals": groups,
    }
    if pii:
        scenario["pii"] = pii
    return scenario


def synthesize_sites(
    tmp_path: Path,
    scenario: dict,
    sites: Sequence[str] = ("site_a", "site_b"),
    name: str = "sites",
) -> None:
    """Run a multi-site scenario, and write each site's records file.

    Each site in ``sites`` gets its records file in tmp_path
    (site_a.records.csv and so on; see ``write_records``). Matching records
    share a study_id.
    """
    rc = run_scenario(tmp_path, scenario, name)
    assert rc == 0, f"synth failed with exit code {rc}"
    for site in sites:
        df = read_csv_frame(tmp_path / name / site / "patients.csv")
        write_records(df, tmp_path / records_name(site))


def hash_both_sites(
    tmp_path: Path, fields: dict | None = None, secret: str | None = None
) -> list[int]:
    """Hash site_a's and site_b's records files, and return the two exit codes.

    The inputs are site_a.records.csv and site_b.records.csv, and the outputs
    are site_a.hashes.pprl and site_b.hashes.pprl.
    """
    results = []
    for site in ("site_a", "site_b"):
        rc = hash_records(
            patients=records_name(site),
            secret=secret if secret is not None else SYNTH_SECRET,
            fields=fields if fields is not None else SYNTH_FIELDS,
            output=file_name("hashes", site),
            hashing=HASHING,
            provenance=provenance(site),
            **call_kwargs(tmp_path),
        )
        results.append(rc)
    return results


# ---------------------------------------------------------------------------
# Comparing with stored output
# ---------------------------------------------------------------------------

_TIMER_RE = re.compile(r"\(\d{2}:\d{2}:\d{2}\)")
_RELEASE_DATE_COLUMNS = ("source_release_date", "cdm_release_date")


def strip_ansi(text: str) -> str:
    """Remove ANSI escape sequences from terminal output."""
    return ANSI.sub("", text)


def shows(message: Message | str, output: str) -> bool:
    """Tell whether ``output`` shows ``message``, however its lines are laid out.

    ``message`` is a Message, with any details, or plain text. Its fix may
    come straight after its text, or, in a table, after the summary and the
    labels of its problems.
    """
    output = " ".join(strip_ansi(output).split())
    if not isinstance(message, _wording.Message):
        return " ".join(message.split()) in output

    def pattern(template: str) -> str:
        return _wording.template_pattern(" ".join(template.split()))

    # A problem with the settings shows the coordinator's fix in the commands
    # on the project, and the user's fix in the others (see Message).
    for fix in dict.fromkeys((message.user_fix, message.fix)):
        later = re.escape(_wording.FIX_PREFIX) + "(?:.*?: )?" + pattern(fix)
        if re.search(
            pattern(message.text) + (f"(?: .*?)? {later}" if fix else ""), output
        ):
            return True
    return False


def markdown_cell(text: str) -> str:
    """Format ``text`` as one Markdown table cell: on one line, with bars escaped."""
    return text.replace("|", "\\|").replace("\n", " ")


def markdown_page(title: str, source: str, generator: str, lines: list[str]) -> str:
    """Make a generated Markdown page.

    The page has ``title``, a note that ``generator`` made it from ``source``
    and that it should not be edited, and then ``lines``.
    """
    note = f"<!-- Generated from {source} by {generator}. Do not edit by hand. -->"
    return "\n".join([f"# {title}", "", note, "", *lines]) + "\n"


def _normalize_terminal(text: str) -> str:
    """Strip ANSI codes and normalize content that changes between runs."""
    text = strip_ansi(text)
    text = _TIMER_RE.sub("(ELAPSED)", text)
    lines = text.splitlines()
    lines = [line.rsplit("\r", 1)[-1] for line in lines]
    lines = [line for line in lines if line.strip()]
    return "\n".join(lines) + "\n" if lines else ""


def assert_text_matches(actual: str, expected_path: Path, what: str) -> None:
    """Compare text with a stored file, or rewrite it under UPDATE_FIXTURES."""
    if UPDATE_FIXTURES:
        expected_path.parent.mkdir(parents=True, exist_ok=True)
        write_text(expected_path, actual, replace=True)
        return
    if not expected_path.exists():
        pytest.fail(
            f"Expected {what} file does not exist: {expected_path}\n"
            f"Run with UPDATE_FIXTURES=1 to create it."
        )
    assert actual == read_text(expected_path), (
        f"{what.capitalize()} differs from {expected_path}.\n"
        f"Run with UPDATE_FIXTURES=1 to update."
    )


def assert_terminal_output_matches(captured_output: str, name: str) -> None:
    """Assert that terminal output matches the stored expected/<name>.txt.

    ANSI codes and the time on a [DONE] line are normalized before comparing.
    """
    assert_text_matches(
        _normalize_terminal(captured_output),
        EXPECTED_DIR / f"{name}.txt",
        "terminal output",
    )


def assert_output_matches(output_path: Path | str, expected_path: Path) -> None:
    """Assert that an output file matches its stored copy.

    For a CSV file, compare its text. For a pprl file, compare its one
    member as CSV, because its header has a new id and time on each run.
    """
    path = Path(output_path)
    if path.suffix == ".pprl":
        [member] = _pprl_file.read(path).members.values()
        text = member.to_csv(index=False, lineterminator="\n")
    else:
        text = read_text(path)
    assert_text_matches(text, expected_path, "output")


def _normalized_fixture_text(path: Path) -> str:
    """Return a file's text with cdm_source release dates (always today) replaced."""
    text = read_text(Path(path))
    if Path(path).name != "cdm_source.csv":
        return text
    rows = list(csv.reader(io.StringIO(text)))
    positions = [rows[0].index(column) for column in _RELEASE_DATE_COLUMNS]
    for row in rows[1:]:
        for i in positions:
            row[i] = "(release date)"
    normalized = io.StringIO()
    csv.writer(normalized, lineterminator="\n").writerows(rows)
    return normalized.getvalue()


def assert_folder_matches(actual_dir: Path | str, expected_dir: Path | str) -> None:
    """Assert that a dataset folder matches its stored copy, file by file.

    The release dates in cdm_source.csv are today's date, so they are
    normalized before comparing. With UPDATE_FIXTURES set, the stored copy
    is replaced by the actual folder.
    """
    actual_dir, expected_dir = Path(actual_dir), Path(expected_dir)
    actual = {p.relative_to(actual_dir) for p in actual_dir.rglob("*") if p.is_file()}

    if UPDATE_FIXTURES:
        if expected_dir.exists():
            for old in sorted(expected_dir.rglob("*"), reverse=True):
                old.unlink() if old.is_file() else old.rmdir()
        for relative in sorted(actual):
            target = expected_dir / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            write_text(
                target, _normalized_fixture_text(actual_dir / relative), replace=True
            )
        return

    if not expected_dir.exists():
        pytest.fail(
            f"Expected folder does not exist: {expected_dir}\n"
            f"Run with UPDATE_FIXTURES=1 to create it."
        )
    expected = {
        p.relative_to(expected_dir) for p in expected_dir.rglob("*") if p.is_file()
    }
    assert actual == expected, (
        f"Files differ from {expected_dir}: "
        f"missing {sorted(map(str, expected - actual))}, "
        f"unexpected {sorted(map(str, actual - expected))}"
    )
    for relative in sorted(actual):
        assert _normalized_fixture_text(actual_dir / relative) == read_text(
            expected_dir / relative
        ), (
            f"{relative} differs from {expected_dir / relative}. "
            f"Run with UPDATE_FIXTURES=1 to update."
        )
