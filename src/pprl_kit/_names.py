"""Check the names that become part of a path: the sites' and the tables'.

A site's name is in the names of its files and of its folder in an outbox,
and a table's name is that of its CSV file. So each must be safe in a path on
Windows, macOS and Linux alike, whichever system chose it.
"""

import ntpath
import re
from typing import TYPE_CHECKING

from . import _messages as msg
from . import _wording
from ._shared import Role, repeated

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from ._ui import ValidationContext
    from ._wording import Message

# The pattern of the characters allowed in a name, to build other patterns from.
PATTERN = "[A-Za-z0-9_]+"
# The most characters in a name. File systems allow a file name of about 255,
# and Windows a whole path of about 260.
LONGEST = 64

# What a name is of.
SITE, TABLE = "site", "table"
# The names already taken, by what the name is of. A site's files and folders
# are named for it, and every other role's for the role.
_TAKEN = {SITE: tuple(str(role) for role in Role if role != Role.SITE), TABLE: ()}
# A good name of each, for messages.
_EXAMPLES = {SITE: "site_a", TABLE: "person, for person.csv"}


def _fault(name: object, what: str) -> Message | None:
    """Return the message for the rule that ``name`` breaks, or None.

    Only the first rule that it breaks counts.
    """
    if not isinstance(name, str):
        return msg.NAMES_NOT_TEXT
    if not re.fullmatch(PATTERN, name):
        return msg.NAMES_BAD_CHARACTERS
    if len(name) > LONGEST:
        return msg.NAMES_TOO_LONG
    if ntpath.isreserved(name):
        return msg.NAMES_OF_DEVICES
    if name.lower() in _TAKEN[what]:
        return msg.NAMES_OF_ROLES
    return None


def is_name(name: object, what: str) -> bool:
    """Tell whether ``name`` can name a site or a table, whichever ``what`` is.

    >>> [is_name(name, SITE) for name in ("site_a", "Hospital1", "site a", "con")]
    [True, True, False, False]
    >>> is_name("merge", SITE), is_name("merge", TABLE)
    (False, True)
    """
    return _fault(name, what) is None


def problems(names: Iterable[object], what: str) -> Iterator[str]:
    """Return a message for each rule that any of ``names`` breaks.

    Each message lists every name that breaks its rule. Names that differ
    only by upper and lower case count as repeated, since Windows and macOS
    would give them the same file.

    >>> for problem in problems(["site_a", "SITE_A", "site_b"], SITE):
    ...     print(problem.splitlines()[0])
    More than one site has the same name, ignoring upper and lower case: site_a, SITE_A.
    """
    names = list(names)
    broken: dict[Message, list[object]] = {}
    for name in names:
        if fault := _fault(name, what):
            broken.setdefault(fault, []).append(name)
    texts = [name for name in names if isinstance(name, str)]
    twice = repeated(name.lower() for name in texts)
    if twice:
        broken[msg.NAMES_REPEATED] = [n for n in texts if n.lower() in twice]
    values = {
        "what": what,
        "example": _EXAMPLES[what],
        "longest": LONGEST,
        "taken": _wording.listed(_TAKEN[what]),
    }
    for message, found in broken.items():
        yield message(names=_wording.listed(map(_shortened, found)), **values)


def _shortened(name: object) -> str:
    """Write a name for a message, with only the start of one that is too long."""
    text = _wording.shown(name)
    return text if len(text) <= LONGEST else f"{text[:LONGEST]}..."


def check_names(
    ctx: ValidationContext, label: str, names: Iterable[object], what: str
) -> bool:
    """Record each problem with ``names`` under ``label``.

    Return whether every name is good.
    """
    found = list(problems(names, what))
    for problem in found:
        ctx.fail(label, problem)
    return not found
