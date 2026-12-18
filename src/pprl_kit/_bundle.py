"""Read and write invitations and bundles, which the coordinator sends each participant.

The coordinator sends each participant two files, one after the other.
First an invitation, which ``pprl invite`` writes: it says whose it is and,
for a site's participant, holds the settings that check the site's exports
(``CHECK_KEYS``). Each participant's ``pprl init`` makes a workspace from
it, with a key pair for each of their roles, and the participant sends the
public keys back, in one file. Once every key is in, ``pprl bundles`` writes
the bundles. Each bundle gives one role exactly the settings it needs, and
the keys it needs, and nothing that belongs to another role.

An invitation is a pprl file of kind ``invitation``, named for its
participant (see ``_shared.participant_name``): site_a.invitation.pprl,
link.invitation.pprl and so on. Its header gives the project and, for a
site's participant, the site, and no bundle set. Its one member,
``settings``, holds the project's name and output, every role of the
participant, in Role's order, and the coordinator's public signing key,
which ``pprl init`` keeps to check the bundle with:

    {"name": "Study 2026", "output": "merged_dataset",
     "roles": ["merge", "recipient"], "signing": "..."}

A site participant's also holds the site's checking settings, as its bundle
holds them, but with only each field's type and whether it is required. It
holds no share and no hashing setting, so it says nothing of how the site
hashes. A linkage report project has no tables:

    {"name": "Study 2026", "output": "merged_dataset", "roles": ["site"],
     "signing": "...", "patient_id": "person_id",
     "fields": {"dob": {"type": "date", "required": false}, ...},
     "tables": {...}}

A bundle is a pprl file of kind ``bundle``, named for its participant like
the invitation: site_a.bundle.pprl, link.bundle.pprl, merge.bundle.pprl,
recipient.bundle.pprl. Its header gives the project, the bundle set (a new
id each time ``pprl bundles`` writes the bundles), the pprl release it is
for, and for a site participant's bundle, the site.

A bundle has a part for each role of its participant. Each part is locked
to its role's public key, so only that role's private key opens it, and the
coordinator signs the bundle as a whole, so nobody else can make one, or
drop or add a part (see _locking). Its one member on disk, ``key``, holds
the parts' seals and the signature. Each part, opened, holds two members.
``settings`` holds the project's name and output, the role, and the role's
settings, which in a linkage report project leave out the tables:

    {"name": "Study 2026", "output": "merged_dataset", "role": "site",
     "patient_id": "person_id",
     "fields": {"dob": {"type": "date", "share": 0.3, "required": false}, ...},
     "hashing": {...}, "tables": {...}}

``key`` holds the keys the role needs (see ``key_members``): a site's, the
project's secret and both agents' public keys; the link agent's, each
site's public key; the merge agent's, the recipient's public key; the
recipient's, the merge agent's public signing key. In a linkage report
project, with no merge agent and no linkage files, a site's holds the secret
and the link agent's key alone, and the link agent's holds none.

zlib's own checksum catches a damaged bundle or invitation, and the signature
a bundle that was changed. Every file a
command writes belongs to the bundle set of the bundle it ran with, so a
file from an earlier set is refused once a later bundle replaces it.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import _locking, _pprl_file
from . import _messages as msg
from ._process import MERGED_DATASET, OUTPUTS
from ._shared import (
    CHECKED_FIELD_KEYS,
    RELEASE,
    ROLE_KEYS,
    Member,
    Role,
    UserFacingError,
    is_other_release,
    is_text,
    ordered_roles,
)

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from ._pprl_file import PprlFile

# The settings in a site's bundle that control hashing. No log may hold them.
HASHING_KEYS = ("fields", "hashing")
# The settings in a site's invitation that check its exports. Its fields
# keep only CHECKED_FIELD_KEYS. A linkage report project has no tables.
CHECK_KEYS = ("patient_id", "fields", "tables")
# The settings of a merged dataset project that a linkage report project lacks
_MERGE_ONLY = ("tables",)


class BundleError(UserFacingError):
    """Raised for a bundle or invitation that pprl cannot use.

    str() gives the reason.
    """


def bundle_name(name: str) -> str:
    """Return the file name of the bundle of the participant called ``name``.

    >>> bundle_name("site_a"), bundle_name("link")
    ('site_a.bundle.pprl', 'link.bundle.pprl')
    """
    return _pprl_file.file_name("bundle", name)


def invitation_name(name: str) -> str:
    """Return the file name of the invitation of the participant called ``name``.

    >>> invitation_name("site_a"), invitation_name("merge")
    ('site_a.invitation.pprl', 'merge.invitation.pprl')
    """
    return _pprl_file.file_name("invitation", name)


def is_bundle_name(name: str) -> bool:
    """Tell whether ``name`` is the name of a bundle for some site or agent.

    >>> [is_bundle_name(n) for n in ("site_b.bundle.pprl", "site_b.hashes.pprl")]
    [True, False]
    """
    owner, _dot, rest = name.partition(".")
    return bool(owner) and rest == _pprl_file.file_name("bundle")


# The settings each role's bundle stores. A site's name is in the header.
_STORED = {
    role: tuple(key for key in keys if key != "site")
    for role, keys in ROLE_KEYS.items()
}
# What the ``key`` member of each role's opened bundle holds in a merged
# dataset project (see _locking). The link agent's holds each site's public
# key, under the site's name.
KEY_MEMBERS = {
    Role.SITE: ("secret", Role.LINK, Role.MERGE),
    Role.MERGE: ("public",),
    Role.RECIPIENT: ("signing",),
}


def stored_keys(role: str, output: str) -> tuple[str, ...]:
    """Return the settings that ``role``'s bundle stores in a project with ``output``.

    >>> stored_keys("site", "linkage_report")
    ('patient_id', 'fields', 'hashing')
    """
    stored = _STORED[Role(role)]
    if output == MERGED_DATASET:
        return stored
    return tuple(key for key in stored if key not in _MERGE_ONLY)


def check_keys(output: str) -> tuple[str, ...]:
    """Return the settings in a site's invitation, in a project with ``output``.

    >>> check_keys("linkage_report")
    ('patient_id', 'fields')
    """
    if output == MERGED_DATASET:
        return CHECK_KEYS
    return tuple(key for key in CHECK_KEYS if key not in _MERGE_ONLY)


def key_members(role: str, output: str, sites: Iterable[str]) -> set[str]:
    """Return what the ``key`` member of ``role``'s opened bundle holds.

    ``sites`` are the project's. In a linkage report project, nothing is
    locked for the merge agent or for a site.

    >>> sorted(key_members("site", "linkage_report", ["site_a"]))
    ['link', 'secret']
    """
    if output != MERGED_DATASET:
        return {"secret", str(Role.LINK)} if role == Role.SITE else set()
    if role == Role.LINK:
        return set(map(str, sites))
    return set(map(str, KEY_MEMBERS[Role(role)]))


# What the ``key`` member of a bundle holds on disk. A bundle without its
# signature still counts as a bundle, so that it is refused as not signed.
_SEAL_MEMBERS = {"locked", "signature"}


def write_invitation(path: Path, contents: dict) -> None:
    """Write an invitation to ``path``.

    ``contents`` has the form ``read_invitation`` returns. A site
    participant's may give each field's share too, as a bundle does, which
    is left out.
    """
    checks = {}
    output = contents["project"]["output"]
    if Role.SITE in contents["roles"]:
        checks = {key: contents[key] for key in check_keys(output)}
        checks["fields"] = {
            name: {key: field[key] for key in CHECKED_FIELD_KEYS}
            for name, field in checks["fields"].items()
        }
    _pprl_file.write(
        path,
        "invitation",
        {
            Member.SETTINGS: {
                "name": contents["project"]["name"],
                "output": output,
                "roles": [str(role) for role in ordered_roles(contents["roles"])],
                "signing": contents["signing"],
                **checks,
            }
        },
        provenance={
            "project": contents["project"]["id"],
            "bundle_set": None,
            "site": contents.get("site"),
        },
    )


@dataclass(frozen=True)
class Part:
    """One role's part of a bundle, as ``write`` takes it.

    ``contents`` has the form ``read`` returns, ``key`` is the opened part's
    ``key`` member (see KEY_MEMBERS), and ``owner_key`` the public key file
    of the role, which the part is locked to.
    """

    contents: dict
    key: dict
    owner_key: PprlFile


def write(
    path: Path,
    parts: Iterable[Part],
    *,
    signing_file: PprlFile,
    inputs: Iterable[PprlFile] = (),
) -> None:
    """Write a signed bundle to ``path``, with each of ``parts``.

    Every part is for the same project and bundle set, and each for a role
    of its own. Each part is locked to its role's public key. A part for a
    site names it, and the bundle's header names it too. ``signing_file`` is
    the coordinator's private key file, which signs the whole bundle, and
    ``inputs`` are the public key files it was made from, besides those it is
    locked to. Raise PprlFileError if an owner's key file holds no usable
    public key, or ``signing_file`` no usable signing key.
    """
    parts = list(parts)
    locked = {}
    sites = {part.contents.get("site") for part in parts} - {None}
    for part in parts:
        role = part.contents["role"]
        output = part.contents["project"]["output"]
        settings = {name: part.contents[name] for name in stored_keys(role, output)}
        members = {
            Member.SETTINGS: {
                "name": part.contents["project"]["name"],
                "output": output,
                "role": str(role),
                **settings,
            },
            Member.KEY: part.key,
        }
        if not _has_key_member(role, members) or role in locked:
            raise ValueError(role)
        locked[role] = (members, part.owner_key)
    first = parts[0].contents
    provenance = {
        "project": first["project"]["id"],
        "bundle_set": first["bundle_set"],
        "site": next(iter(sites), None),
    }
    keys = {f.header["id"]: f for f in (*(p.owner_key for p in parts), *inputs)}
    _pprl_file.write(
        path,
        "bundle",
        {Member.KEY: _locking.lock_bundle(locked, provenance, signing_file)},
        provenance=provenance,
        inputs=list(keys.values()),
    )


def _role(header: dict, settings: object) -> Role | None:
    """Return the role that a bundle's ``settings``, with ``header``, are for.

    Return None if the settings are not those of a valid bundle for the role:
    its name and output, the role, and what the role's bundle stores in a
    project with that output. A site's bundle must name a site in its header.
    """
    if not (
        isinstance(settings, dict)
        and settings.get("role") in ROLE_KEYS
        and settings.get("output") in OUTPUTS
    ):
        return None
    role = Role(settings["role"])
    stored = stored_keys(role, settings["output"])
    if (
        set(settings) != {"name", "output", "role", *stored}
        or not is_text(settings["name"])
        or (role == Role.SITE and header["site"] is None)
    ):
        return None
    return role


def _has_key_member(role: Role, members: dict) -> bool:
    """Tell whether an opened bundle's ``members`` hold the ``key`` its role needs.

    Each value is text. The link agent's holds a key for each of its sites,
    if the project's output needs any (see ``key_members``).
    """
    key = members.get(Member.KEY)
    if not isinstance(key, dict) or not all(is_text(v) for v in key.values()):
        return False
    settings = members[Member.SETTINGS]
    sites = settings.get("sites", [])
    if not isinstance(sites, list):
        return False
    return set(key) == key_members(role, settings["output"], sites)


def _contents(header: dict, members: dict) -> dict | None:
    """Build a bundle's contents from its header and members.

    Return None if they do not form a valid bundle for the role.
    """
    settings = members.get(Member.SETTINGS)
    role = _role(header, settings)
    if role is None or not _has_key_member(role, members):
        return None
    if not isinstance(settings, dict):  # Never: _role has checked it.
        raise TypeError(settings)
    output = settings["output"]
    return {
        "project": {
            "id": header["project"],
            "name": settings["name"],
            "output": output,
        },
        "bundle_set": header["bundle_set"],
        "release": header["release"],
        "role": role,
        **({"site": header["site"]} if role == Role.SITE else {}),
        **{key: settings[key] for key in stored_keys(role, output)},
    }


# Why a file read as a bundle or an invitation is not one, by its kind.
_NOT_OF_KIND = {"bundle": "not a bundle", "invitation": "not an invitation"}


def _read_kind(path: Path, kind: str) -> tuple[dict, dict]:
    """Read the pprl file of ``kind`` at ``path``, from any release.

    Return its header and its members. Raise BundleError if it is not a
    complete pprl file of ``kind``, and FileNotFoundError if there is none.
    """
    reason = msg.BUNDLE_REASONS[_NOT_OF_KIND[kind]]
    try:
        pprl_file = _pprl_file.read(path, check_release=False)
    except FileNotFoundError:
        raise
    except OSError, _pprl_file.PprlFileError:
        raise BundleError(reason()) from None
    if pprl_file.header["kind"] != kind:
        raise BundleError(reason())
    return pprl_file.header, pprl_file.members


def _check_release(header: dict) -> None:
    """Raise BundleError if the file with ``header`` is for another release."""
    if is_other_release(header["release"]):
        raise BundleError(
            msg.BUNDLE_REASONS["release"](release=header["release"], version=RELEASE)
        )


def read(path: Path, private_key: PprlFile, role: str) -> dict:
    """Read the bundle at ``path``, and open and check its part for ``role``.

    The file must be a complete bundle for this release of pprl, signed by
    the coordinator whose key ``private_key``, the role's private key file,
    keeps, with a part for the role locked to that file's public key. Return
    the project (its id, name and output), the bundle set, the release, the role
    and the role's settings.

    Raise BundleError if the bundle is not valid, PprlFileError if it was
    not signed by the coordinator or the part was locked to another key, or
    if ``private_key`` is unusable, and FileNotFoundError if there is no
    file. The commands that use the settings check the settings themselves,
    and those that use the keys open the part again (see
    _locking.open_bundle).
    """
    header, members = _read_kind(path, "bundle")
    sealed = members.get(Member.KEY)
    if set(members) != {Member.KEY} or not (
        isinstance(sealed, dict)
        and {"locked"} <= set(sealed) <= _SEAL_MEMBERS
        and isinstance(sealed["locked"], dict)
        and sealed["locked"]
    ):
        raise BundleError(msg.BUNDLE_REASONS["not a bundle"]())
    _check_release(header)
    if str(role) not in sealed["locked"]:
        raise BundleError(msg.BUNDLE_REASONS["other workspace"]())
    opened = _locking.open_bundle(
        _pprl_file.PprlFile(header, path, members), private_key, role
    )
    contents = _contents(header, opened.members)
    if contents is None or contents["role"] != role:
        raise BundleError(msg.BUNDLE_REASONS["not a bundle"]())
    return contents


def _invited_roles(header: dict, settings: dict) -> tuple[Role, ...] | None:
    """Return the roles that an invitation's ``settings`` are for.

    Return None if they are not a list of roles, each once, in Role's order,
    with a site in the ``header`` if and only if a site's role is among
    them.
    """
    roles = settings.get("roles")
    if not (
        isinstance(roles, list)
        and roles
        and all(isinstance(role, str) and role in ROLE_KEYS for role in roles)
        and tuple(roles) == ordered_roles(roles)
    ):
        return None
    if (header["site"] is None) == (Role.SITE in roles):
        return None
    return tuple(Role(role) for role in roles)


def read_invitation(path: Path) -> dict:
    """Read and check the invitation at ``path``.

    The file must be a complete invitation for this release of pprl. Return
    the project (its id, name and output), the release, the participant's roles, the
    coordinator's public signing key and, for a site's participant, the site
    and its checking settings (see ``check_keys``). The commands that use those
    check them.

    Raise BundleError if the invitation is not valid, and FileNotFoundError
    if there is no file.
    """
    header, members = _read_kind(path, "invitation")
    settings = members.get(Member.SETTINGS)
    not_one = BundleError(msg.BUNDLE_REASONS["not an invitation"]())
    if not isinstance(settings, dict):
        raise not_one
    roles = _invited_roles(header, settings)
    output = settings.get("output")
    if roles is None or output not in OUTPUTS:
        raise not_one
    checks = check_keys(output) if Role.SITE in roles else ()
    if (
        set(settings) != {"name", "output", "roles", "signing", *checks}
        or not is_text(settings["name"])
        or not _locking.is_signing_key(settings["signing"])
    ):
        raise not_one
    _check_release(header)
    return {
        "project": {
            "id": header["project"],
            "name": settings["name"],
            "output": output,
        },
        "release": header["release"],
        "roles": roles,
        "signing": settings["signing"],
        **(
            {"site": header["site"], **{key: settings[key] for key in checks}}
            if checks
            else {}
        ),
    }
