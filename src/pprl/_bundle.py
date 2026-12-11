"""Read and write bundles, which hold one role's settings for one project.

The coordinator writes all of a project's bundles with ``pprl bundles``.
Each bundle gives one person exactly the settings their role needs, and
nothing that belongs to another role.

A bundle is a pprl file of kind ``bundle``, named for its owner like
every other pprl file: site_a.bundle.pprl, link.bundle.pprl,
merge.bundle.pprl, recipient.bundle.pprl. Its header gives the project,
the bundle set (a new id each time ``pprl bundles`` writes the bundles),
the pprl release it is for, and for a site's bundle, the site.

Its one member, ``settings``, holds the project's name, the role, and the
role's settings:

    {"name": "Study 2026", "role": "site", "id": "person_id",
     "fields": {"name": 0.5, "dob": {"weight": 0.3, "type": "date"}},
     "tables": {"scores": ["person_id", "score"]}}

No bundle holds the secret, which reaches each site separately. zlib's own
checksum catches a damaged bundle. The bundle set catches a bundle that was
replaced by one from a later set.
"""

from typing import TYPE_CHECKING

from . import _messages as msg
from . import _pprl_file
from ._shared import (
    RELEASE,
    ROLE_KEYS,
    Member,
    Role,
    UserFacingError,
    is_other_release,
    is_text,
    owner_name,
)

if TYPE_CHECKING:
    from pathlib import Path

# The settings in a site's bundle that control hashing. No log may hold them.
HASHING_KEYS = (
    "fields",
    "hash_length",
    "fill_ratio",
    "xor_folds",
    "project_salt",
    "record_salt",
)


class BundleError(UserFacingError):
    """Raised for a bundle that pprl cannot use. str() gives the reason."""


# Names that no site may use. A site is named in its bundle, its guide and
# its outbox folder, so it cannot share a name with another role
# (coordinator, link, merge, recipient).
RESERVED_SITES = (Role.COORDINATOR, Role.LINK, Role.MERGE, Role.RECIPIENT)


def bundle_name(role: str, site: str | None = None) -> str:
    """Return the file name of a role's bundle.

    >>> bundle_name(Role.SITE, "site_a"), bundle_name(Role.LINK)
    ('site_a.bundle.pprl', 'link.bundle.pprl')
    """
    return _pprl_file.file_name("bundle", owner_name(role, site))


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


def write(path: Path, contents: dict) -> None:
    """Write a bundle to ``path``. ``contents`` has the form ``read`` returns."""
    role = contents["role"]
    settings = {key: contents[key] for key in _STORED[role]}
    _pprl_file.write(
        path,
        "bundle",
        {
            Member.SETTINGS: {
                "name": contents["project"]["name"],
                "role": str(role),
                **settings,
            }
        },
        provenance={
            "project": contents["project"]["id"],
            "bundle_set": contents["bundle_set"],
            "site": contents.get("site"),
        },
    )


def _contents(header: dict, settings: object) -> dict | None:
    """Build a bundle's contents from its header and settings.

    Return None if they do not form a valid bundle for the role. A site's
    bundle must name a site in its header, and any other bundle no site.
    """
    if not isinstance(settings, dict) or settings.get("role") not in ROLE_KEYS:
        return None
    role = Role(settings["role"])
    stored = {"name", "role", *_STORED[role]}
    if (
        set(settings) != stored
        or not is_text(settings["name"])
        or (header["site"] is None) != (role != Role.SITE)
    ):
        return None
    return {
        "project": {"id": header["project"], "name": settings["name"]},
        "bundle_set": header["bundle_set"],
        "release": header["release"],
        "role": role,
        **({"site": header["site"]} if role == Role.SITE else {}),
        **{key: settings[key] for key in _STORED[role]},
    }


def read(path: Path) -> dict:
    """Read and check the bundle at ``path``.

    The file must be a complete bundle for this release of pprl. Return the
    project (its id and name), the bundle set, the release, the role and the
    role's settings.

    Raise BundleError if the bundle is not valid, and FileNotFoundError if
    there is no file. The commands that use the settings check the settings
    themselves.
    """
    try:
        pprl_file = _pprl_file.read(path, check_release=False)
    except FileNotFoundError:
        raise
    except OSError, _pprl_file.PprlFileError:
        raise BundleError(msg.BUNDLE_REASONS["not a bundle"]()) from None
    header = pprl_file.header
    contents = None
    if header["kind"] == "bundle":
        contents = _contents(header, pprl_file.members.get(Member.SETTINGS))
    if contents is None:
        raise BundleError(msg.BUNDLE_REASONS["not a bundle"]())
    if is_other_release(header["release"]):
        raise BundleError(
            msg.BUNDLE_REASONS["release"](release=header["release"], version=RELEASE)
        )
    return contents
