"""Check the form of a block of settings: that it holds the settings it should.

Every setting is written, even one that a project does not use, so a block
that leaves one out is refused, and so is one with a setting that pprl does
not read. The settings' values are checked where they are used.
"""

from typing import TYPE_CHECKING

from . import _messages as msg
from . import _wording

if TYPE_CHECKING:
    from collections.abc import Sequence


def form_problems(
    place: str,
    block: object,
    needed: Sequence[str],
    allowed: Sequence[str] | None = None,
) -> list[str]:
    """List what is wrong with the form of ``block``, as messages.

    ``place`` says which block it is, at the start of a message. The block
    must have each of the settings ``needed``, and no setting outside
    ``allowed``, which by default is the same. The log withholds the values
    and the names that pprl does not read.

    >>> form_problems("`linkage`", {"threshold": 0.9}, ["threshold"])
    []
    >>> for problem in form_problems("`linkage`", {"b": 1}, ["a", "c"]):
    ...     print(_wording.shown_text(problem.splitlines()[0]))
    `linkage` leaves out the settings a, c.
    `linkage` has the setting b, which pprl does not read. It may have: a, c.
    """
    allowed = needed if allowed is None else allowed
    if not isinstance(block, dict):
        return [
            msg.BLOCK_INVALID(
                place=place,
                allowed=_wording.listed(allowed),
                value=_wording.supplied(_wording.shown(block)),
            )
        ]
    problems = []
    missing = [key for key in needed if key not in block]
    if missing:
        problems.append(msg.SETTINGS_MISSING(place=place, keys=missing))
    unknown = sorted(str(key) for key in block if key not in allowed)
    if unknown:
        problems.append(
            msg.SETTINGS_UNKNOWN(
                place=place,
                keys=[_wording.supplied(key) for key in unknown],
                allowed=_wording.listed(allowed),
            )
        )
    return problems
