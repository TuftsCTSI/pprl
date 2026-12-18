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
``settings``, holds the project's name, every role of the participant, in
Role's order, and the coordinator's public signing key, which ``pprl init``
keeps to check the bundle with:

    {"name": "Study 2026", "roles": ["merge", "recipient"], "signing": "..."}

A site participant's also holds the site's checking settings, as its bundle
holds them, but with only each field's type and whether it is required. It
holds no share and no hashing setting, so it says nothing of how the site
hashes:

    {"name": "Study 2026", "roles": ["site"], "signing": "...",
     "patient_id": "person_id",
     "fields": {"dob": {"type": "date", "required": false}, ...},
     "tables": {...}}

A bundle is a pprl file of kind ``bundle``, named for its owner like
every other pprl file: site_a.bundle.pprl, link.bundle.pprl,
merge.bundle.pprl, recipient.bundle.pprl. Its header gives the project,
the bundle set (a new id each time ``pprl bundles`` writes the bundles),
the pprl release it is for, and for a site's bundle, the site.

A bundle is locked, whole, to its owner's public key, so only its owner
can open it, with their private key, and the coordinator signs it, so nobody
else can make one (see _locking). Its one member on disk, ``key``, holds the
seal and the signature. Opened, it holds two members. ``settings``
holds the project's name, the role, and the role's settings:

    {"name": "Study 2026", "role": "site", "patient_id": "person_id",
     "fields": {"dob": {"type": "date", "share": 0.3, "required": false}, ...},
     "hashing": {...}, "tables": {...}}

``key`` holds the keys the role needs (see KEY_MEMBERS): a site's, the
project's secret and both agents' public keys; the link agent's, each
site's public key; the merge agent's, the recipient's public key; the
recipient's, the merge agent's public signing key.

zlib's own checksum catches a damaged bundle or invitation, and the signature
a bundle that was changed. Every file a
command writes belongs to the bundle set of the bundle it ran with, so a
file from an earlier set is refused once a later bundle replaces it.
"""

from typing import TYPE_CHECKING

from . import _locking, _pprl_file
from . import _messages as msg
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
# keep only CHECKED_FIELD_KEYS.
CHECK_KEYS = ("patient_id", "fields", "tables")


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
# What the ``key`` member of each role's opened bundle holds (see _locking).
# The link agent's holds each site's public key, under the site's name.
KEY_MEMBERS = {
    Role.SITE: ("secret", Role.LINK, Role.MERGE),
    Role.MERGE: ("public",),
    Role.RECIPIENT: ("signing",),
}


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
    if Role.SITE in contents["roles"]:
        checks = {key: contents[key] for key in CHECK_KEYS}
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


def write(
    path: Path,
    contents: dict,
    key: dict,
    owner_key: PprlFile,
    *,
    signing_file: PprlFile,
    inputs: Iterable[PprlFile] = (),
) -> None:
    """Write a signed bundle to ``path``, locked to the public key in ``owner_key``.

    ``contents`` has the form ``read`` returns. ``key`` is the opened
    bundle's ``key`` member (see KEY_MEMBERS). ``signing_file`` is the
    coordinator's private key file, which signs the bundle, and ``inputs``
    are the public key files it was made from. Raise PprlFileError if
    ``owner_key`` holds no usable public key, or ``signing_file`` no usable
    signing key.
    """
    role = contents["role"]
    settings = {name: contents[name] for name in _STORED[role]}
    members = {
        Member.SETTINGS: {
            "name": contents["project"]["name"],
            "role": str(role),
            **settings,
        },
        Member.KEY: key,
    }
    if not _has_key_member(role, members):
        raise ValueError(role)
    provenance = {
        "project": contents["project"]["id"],
        "bundle_set": contents["bundle_set"],
        "site": contents.get("site"),
    }
    _pprl_file.write(
        path,
        "bundle",
        {
            Member.KEY: _locking.lock_bundle(
                members, owner_key, provenance, signing_file
            )
        },
        provenance=provenance,
        inputs=[owner_key, *inputs],
    )


def _role(header: dict, settings: object, stored: dict) -> Role | None:
    """Return the role that ``settings``, from a file with ``header``, is for.

    ``stored`` gives the settings that each role's file holds besides its
    name and role. Return None if the settings are not those of a valid file
    for the role. A site's file must name a site in its header, and any
    other role's no site.
    """
    if not isinstance(settings, dict) or settings.get("role") not in ROLE_KEYS:
        return None
    role = Role(settings["role"])
    if (
        set(settings) != {"name", "role", *stored[role]}
        or not is_text(settings["name"])
        or (header["site"] is None) != (role != Role.SITE)
    ):
        return None
    return role


def _has_key_member(role: Role, members: dict) -> bool:
    """Tell whether an opened bundle's ``members`` hold the ``key`` its role needs.

    Each value is text. The link agent's holds a key for each of its sites.
    """
    key = members.get(Member.KEY)
    if not isinstance(key, dict) or not all(is_text(v) for v in key.values()):
        return False
    if role == Role.LINK:
        sites = members[Member.SETTINGS].get("sites")
        return isinstance(sites, list) and set(key) == set(map(str, sites))
    return set(key) == set(map(str, KEY_MEMBERS[role]))


def _contents(header: dict, members: dict) -> dict | None:
    """Build a bundle's contents from its header and members.

    Return None if they do not form a valid bundle for the role.
    """
    settings = members.get(Member.SETTINGS)
    role = _role(header, settings, _STORED)
    if role is None or not _has_key_member(role, members):
        return None
    if not isinstance(settings, dict):  # Never: _role has checked it.
        raise TypeError(settings)
    return {
        "project": {"id": header["project"], "name": settings["name"]},
        "bundle_set": header["bundle_set"],
        "release": header["release"],
        "role": role,
        **({"site": header["site"]} if role == Role.SITE else {}),
        **{key: settings[key] for key in _STORED[role]},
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


def read(path: Path, private_key: PprlFile, owner: str) -> dict:
    """Read, open and check the bundle at ``path``, which is ``owner``'s.

    The file must be a complete bundle for this release of pprl, signed by
    the coordinator whose key ``private_key``, the owner's private key file,
    keeps, and locked to that file's public key. Return the project (its id
    and name), the bundle set, the release, the role and the role's settings.

    Raise BundleError if the bundle is not valid, PprlFileError if it was
    not signed by the coordinator or was locked to another key, or if
    ``private_key`` is unusable, and FileNotFoundError if there is no file.
    The commands that use the settings check the settings themselves, and
    those that use the keys open the bundle again (see _locking.open_bundle).
    """
    header, members = _read_kind(path, "bundle")
    sealed = members.get(Member.KEY)
    if set(members) != {Member.KEY} or not (
        isinstance(sealed, dict) and {"locked"} <= set(sealed) <= _SEAL_MEMBERS
    ):
        raise BundleError(msg.BUNDLE_REASONS["not a bundle"]())
    _check_release(header)
    opened = _locking.open_bundle(
        _pprl_file.PprlFile(header, path, members), private_key, owner
    )
    contents = _contents(header, opened.members)
    if contents is None:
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
    the project (its id and name), the release, the participant's roles, the
    coordinator's public signing key and, for a site's participant, the site
    and its checking settings (``CHECK_KEYS``). The commands that use those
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
    if roles is None:
        raise not_one
    checks = CHECK_KEYS if Role.SITE in roles else ()
    if (
        set(settings) != {"name", "roles", "signing", *checks}
        or not is_text(settings["name"])
        or not _locking.is_signing_key(settings["signing"])
    ):
        raise not_one
    _check_release(header)
    return {
        "project": {"id": header["project"], "name": settings["name"]},
        "release": header["release"],
        "roles": roles,
        "signing": settings["signing"],
        **(
            {"site": header["site"], **{key: settings[key] for key in checks}}
            if checks
            else {}
        ),
    }
