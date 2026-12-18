"""Define the constants and small checks that every part of pprl shares.

This module holds:

- the roles
- the members and columns of each kind of file
- the config keys that only pprl may set
- this release and the current time
- what counts as a number or as text in a config
- the base class for errors whose text is a message for the user
- a helper that tells whether an error is a full drive

This module imports nothing from pprl, so any module can use it.
"""

import errno
import sys
from collections import Counter
from datetime import datetime
from enum import StrEnum
from importlib.metadata import version
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable
    from typing import TypeGuard


class Role(StrEnum):
    """The roles that work in a workspace.

    Sites contribute data. Only a site's workspace names its site. The
    coordinator writes the bundles. The coordinator is often at a site too,
    taking part from a separate workspace, but nothing here assumes that.
    The link agent links the sites' hashes, and the merge agent merges
    their tables. Each is kept apart from the sites for security, and never
    has the secret. The recipient unpacks the merged dataset and hosts it.
    """

    COORDINATOR = "coordinator"
    SITE = "site"
    LINK = "link"
    MERGE = "merge"
    RECIPIENT = "recipient"


# The keys of each field in a site's invitation, which only checks the
# exports. A bundle's fields also give each field's share.
CHECKED_FIELD_KEYS = ("type", "required")

# The settings that each role's bundle holds, beyond those every bundle holds.
ROLE_KEYS = {
    Role.SITE: (
        "site",
        "patient_id",
        "fields",
        "hashing",
        "tables",
    ),
    Role.LINK: ("sites", "linkage"),
    Role.MERGE: ("patient_id", "sites", "tables"),
    Role.RECIPIENT: (),
}

# The agents, who link and merge the sites' data.
AGENTS = (Role.LINK, Role.MERGE)
# The roles whose ``pprl init`` makes a key pair: every role but the
# coordinator, whose private key only signs.
KEY_ROLES = (Role.SITE, *AGENTS, Role.RECIPIENT)
# The role whose key pair also holds a signing key.
SIGNING_ROLE = Role.MERGE


class Member(StrEnum):
    """The fixed member names used in each kind of pprl file.

    In a tables file or a prepared file, every other member is a table.
    """

    # The only member of an invitation, and a member of an opened bundle:
    # the project's name, the role and its settings.
    SETTINGS = "settings"
    # The only member of a key file or a bundle, and the member of an opened
    # bundle that holds the keys its role needs.
    KEY = "key"
    # The members of a prepared file, which pprl hash writes for pprl pack:
    # each hashed patient's site id with their study_id, and each other
    # patient of the study, by site id, with a random group id. The names
    # contain a space, so they can never clash with a table's name.
    STUDY_IDS = "study ids"
    NOT_HASHED = "not hashed"
    # The hashes in a hash file.
    HASHES = "hashes"
    # A site's linkage file's rows: each of its study_ids, with its group id.
    LINKAGE = "linkage"


# The id that pprl hash gives each patient in place of the site's own id. It
# is a random shuffle of 1 to N, used only for the study. The project names
# the site's id column (`patient_id`), and that column never leaves the site.
STUDY_ID = "study_id"
# The columns that identify a record to hash. The site comes from the
# workspace's bundle, never from a file.
RECORD_COLUMNS = (STUDY_ID,)
# The columns of a hash file, written by pprl hash: each record's study_id and
# its hash. The file's header says which site the hashes belong to.
HASH_COLUMNS = (STUDY_ID, "hash")
# The random id that pprl link gives each group of linked records, and each
# record that links to no other.
GROUP_ID = "group_id"
# The columns of a site's linkage file, written by pprl link. The file's
# header says which site it is for.
LINKAGE_COLUMNS = (STUDY_ID, GROUP_ID)
# The column that pprl pack puts in place of a site's id in each table: the
# person key it makes from the row's group id (see _locking.person_key).
PERSON_KEY = "person_key"
# The character that joins the parts of a compound key, such as a record's
# site and study_id. It is ASCII's unit separator, which never appears in a
# name, id or seed.
SEPARATOR = "\x1f"

# The workspace folder for files the role sends to another role, with one
# folder inside for each role it sends to. Nothing else goes there; every
# other file stays in the workspace folder itself.
OUTBOX = "outbox"


def outbox(role: str, name: str = "") -> str:
    """Return the workspace path where a file to be sent to ``role`` is written.

    The role is the coordinator, the link agent, the merge agent, the
    recipient or a site. Without ``name``, return the role's folder.

    >>> outbox("merge", "site_a.tables.pprl"), outbox("site_a")
    ('outbox/merge/site_a.tables.pprl', 'outbox/site_a')
    """
    return "/".join(filter(None, (OUTBOX, role, name)))


# The project's settings, which the coordinator writes in its workspace.
PROJECT_FILE = "project.yml"


# Config keys that only pprl itself may set. A config's keys are passed to a
# command function as arguments, so a user must not be able to set these.
RESERVED_KEYS = frozenset({"data_folder", "output_folder"})

# The name pprl is published under, on PyPI and in its wheels. The command,
# the Python package and pprl's own files are all called pprl, but an
# unrelated project holds that name on PyPI. A release is always named with
# it, as in "pprl-kit 4.0.0", since that is what a user installs.
DISTRIBUTION = "pprl-kit"
# The Python package that holds pprl's code: the folder its files are in,
# wherever it is installed. It is named for the distribution, so that it can
# never share a folder with the unrelated pprl on PyPI.
PACKAGE = "pprl_kit"

# The release of pprl that is running. Every workspace, bundle and file
# records the release that made it.
RELEASE = version(DISTRIBUTION)


def is_other_release(release: str) -> bool:
    """Tell whether ``release`` differs from the running release.

    ``release`` is the release that made a workspace, bundle or file.

    >>> is_other_release(RELEASE), is_other_release("0.0.1")
    (False, True)
    """
    return release != RELEASE


def now() -> datetime:
    """Return the current time, with the computer's offset from UTC."""
    return datetime.now().astimezone()


def is_number(value: object) -> TypeGuard[float]:
    """Tell whether a config value is a number that can be computed with.

    YAML's true, false, .nan and .inf are not, nor is a number too large for
    a float.

    >>> [is_number(v) for v in (1, 0.5, True, "1")]
    [True, True, False, False]
    >>> [is_number(v) for v in (float("nan"), float("inf"), 10**400)]
    [False, False, False]
    """
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and abs(value) <= sys.float_info.max
    )


def is_whole_number(value: object) -> TypeGuard[int]:
    """Tell whether a config value is a whole number. YAML's true and false are not.

    >>> [is_whole_number(v) for v in (1, 0.5, True)]
    [True, False, False]
    """
    return isinstance(value, int) and not isinstance(value, bool)


def is_text(value: object) -> TypeGuard[str]:
    """Tell whether a value is a string that is not empty or only whitespace.

    >>> [is_text(v) for v in ("a", "", "  ", 1, None)]
    [True, False, False, False, False]
    """
    return isinstance(value, str) and bool(value.strip())


def present[T](value: T | None) -> T:
    """Return ``value``, which a command's checks have passed.

    A command calls this, after its checks, for a value that is None only
    if a check failed and stopped the command. Raise AssertionError if it is
    None, since then pprl itself is at fault. The error carries no data.

    >>> present("site_a")
    'site_a'
    """
    if value is None:
        raise AssertionError
    return value


def repeated(values: Iterable) -> list:
    """List the values that appear more than once, sorted.

    >>> repeated(["b", "a", "b", "c", "a", "b"])
    ['a', 'b']
    """
    return sorted(value for value, count in Counter(values).items() if count > 1)


class UserFacingError(Exception):
    """Base class for errors whose str() is the message to show the user.

    The text is either a message from the message catalog, or the plain
    phrase that a message takes.
    """


def is_disk_full(error: OSError) -> bool:
    """Tell whether an OSError means the drive is full or a quota is used up."""
    full = (errno.ENOSPC, getattr(errno, "EDQUOT", None))
    return error.errno in full or getattr(error, "winerror", None) in (39, 112)


def owner_name(role: str, site: str | None = None) -> str:
    """Name a workspace's owner, for file names: the site, or else the role.

    >>> owner_name("site", "site_a"), owner_name("link")
    ('site_a', 'link')
    """
    return site if role == Role.SITE and site else str(role)


# The order in which a participant's own files take the name of one of their
# roles: the first of these that they hold.
NAMING_ORDER = (Role.SITE, Role.MERGE, Role.LINK, Role.RECIPIENT, Role.COORDINATOR)


def ordered_roles(roles: Iterable[str]) -> tuple[Role, ...]:
    """Return ``roles`` once each, in Role's order.

    >>> [str(role) for role in ordered_roles(["recipient", "merge", "merge"])]
    ['merge', 'recipient']
    """
    named = set(roles)
    return tuple(role for role in Role if role in named)


def naming_role(roles: Iterable[str]) -> Role:
    """Return the role whose name a participant's own files take.

    This is the first role in NAMING_ORDER of the participant's ``roles``.

    >>> str(naming_role(["coordinator", "site"])), str(naming_role(["recipient"]))
    ('site', 'recipient')
    """
    held = set(roles)
    return next(role for role in NAMING_ORDER if role in held)


def participant_name(roles: Iterable[str], site: str | None = None) -> str:
    """Name a participant who holds ``roles``, for their files.

    The name is their site's, or else that of their naming role (see
    ``naming_role``).

    >>> participant_name(["coordinator", "site"], "site_a")
    'site_a'
    >>> participant_name(["link", "merge"]), participant_name(["recipient"])
    ('merge', 'recipient')
    """
    return owner_name(naming_role(roles), site)


def guide_name(role: str, site: str | None = None) -> str:
    """Return the file name of a role's guide.

    >>> guide_name(Role.SITE, "site_a"), guide_name(Role.LINK)
    ('site_a.guide.pdf', 'link.guide.pdf')
    """
    return f"{owner_name(role, site)}.guide.pdf"


def log_name(role: str, site: str | None = None) -> str:
    """Return the name of a workspace's log, such as site_a.log or link.log."""
    return f"{owner_name(role, site)}.log"
