"""The data line that ends each run's record in the log.

Each run's record in the log ends with one [INFO] line of data: a JSON
object on a single line, after "facts: ". It holds the format's version,
who ran which command, how long it took, and the counts the command knows.
A report reads these lines rather than the prose of the other lines, whose
wording may change.

    [INFO] facts: {"format": 1, "role": "site_a", "command": "hash", ...}

Every key the line can hold is defined once, in ``DEFINED``. The line holds
no identifier, no hash, and no text the user supplied. Names in it come from
pprl or the bundle: roles, sites, tables, columns, partitions, rules'
positions, and the keys of reasons and repairs.

A reader checks ``format`` first, and treats a line of another format as
one it cannot read.
"""

import json
import math
from typing import TYPE_CHECKING

from . import _messages as msg

if TYPE_CHECKING:
    from collections.abc import Iterable

# The version of the data line's format. It changes whenever a key is added,
# removed or changes its meaning.
FORMAT = 1

# The start of the data line, after its [INFO] tag.
LEAD = msg.INFO_FACTS.text[: msg.INFO_FACTS.text.index("{")]

# Every key of the data line, with what it holds. Counts are numbers of rows
# unless their definition says otherwise.
DEFINED = {
    # Every run
    "format": "the version of this line's format (see FORMAT)",
    "role": "whose workspace ran the command: the site, or else the role",
    "command": "the command that ran, or null if it was not one of pprl's",
    "release": "the release of pprl that ran",
    "install": (
        "how pprl was installed (see _system.install_method), or null if it is unknown"
    ),
    "code": (
        "the SHA-256 of pprl's own files as installed, the same for the same "
        "code however it was installed (see _system.code_fingerprint), or null"
    ),
    "packages": (
        "the version of each package that affects what pprl computes, null "
        "for one not installed, or null if they are unknown"
    ),
    "exit_code": "the run's exit code: 0 for success",
    "seconds": "the seconds the whole run took",
    "peak_memory": "the most memory the run used at one time, in bytes, or null",
    "steps": "the seconds each step of the progress bar took, by its words",
    # pprl select
    "select": (
        "for each table: its rows in the export (rows), the rows kept (kept), "
        "the rows each keep rule left out, by the rule's position (left_out), "
        "and the rows whose id had spaces around it (ids_stripped)"
    ),
    "cohort": "the patients in the selected tables",
    # pprl clean
    "patients": (
        "the rows of the patient file whose id is in a selected table, or "
        "every row without a selected tables file"
    ),
    "not_selected": "the rows of the patient file whose id is in no selected table",
    "without_patient": "the selected patients with no row in the patient file",
    "kept": "the rows of the patient file kept, each with a new study_id",
    "set_aside": "the rows of the patient file set aside, for any reason",
    "set_aside_by": (
        "the rows set aside for each reason, by the reason's key; a row set "
        "aside for several reasons counts under each"
    ),
    "repaired": "the values repaired, by the kind of repair",
    # pprl hash
    "records": "the records hashed",
    # pprl link
    "linkage": (
        "the linkage summary's figures, without its wording, and the "
        "patients at each number of sites (groups_by_sites: each group, and "
        "each record in no group, is one patient)"
    ),
    # pprl pack
    "packed": (
        "for each table, the site's patients with rows (with_rows) and with "
        "none (without_rows); together they are clean's kept rows"
    ),
    # pprl merge
    "merge": (
        "for each table, each partition (null for the whole table): its rows "
        "from the sites (rows_in), each site's rows (rows_by_site), its "
        "merged rows (rows_out), the people with rows (people), each site's "
        "people with rows (people_by_site), the people with rows from two "
        "or more sites (several_sites), and for each "
        "column, the merged rows whose sites differed (conflicts), the sites' "
        "values not kept (changed), the merged rows with no value (empty), "
        "and what decided the conflicts (decided: each strategy, the column "
        "it ranks by or null, and its count; the strategy 'sites' is the "
        "order of the sites)"
    ),
    "people_by_sites": (
        "the people in the merged dataset with rows from each number of "
        "sites, in any table; a patient that link found at several sites "
        "counts at fewer if a site has no rows for them"
    ),
    # pprl unpack
    "tables": "the rows of each table that pprl unpack wrote",
}


class FactsError(KeyError):
    """Raised when a command records a key that DEFINED leaves out."""


def check(key: str) -> None:
    """Refuse a key that is not defined (see DEFINED)."""
    if key not in DEFINED:
        raise FactsError(key)


def _plain(value: object) -> object:
    """Turn a value json cannot write, such as a numpy number, into a plain one."""
    if hasattr(value, "tolist"):  # numpy's numbers and arrays
        return value.tolist()  # ty: ignore[call-non-callable]
    if isinstance(value, set | frozenset):
        return sorted(value)
    raise TypeError(type(value).__name__)


def _finite(value: object) -> object:
    """Replace each NaN or infinity in ``value`` with None, which JSON allows."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: _finite(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_finite(item) for item in value]
    return value


def line(facts: dict) -> str:
    """Write the data line for ``facts``, after its lead but without its tag.

    The line starts with the format's version. Text that is not ASCII is
    written as it is, so that text marked as supplied is still withheld.
    """
    for key in facts:
        check(key)
    data = json.loads(json.dumps({"format": FORMAT, **facts}, default=_plain))
    return msg.INFO_FACTS(
        data=json.dumps(_finite(data), ensure_ascii=False, allow_nan=False)
    )


def read(lines: Iterable[str]) -> dict | None:
    """Read the data line among a run's logged ``lines`` (see _ui.logged_runs).

    Return None if the run has no data line, or if it is not a JSON object.
    The dict may be of another format.
    """
    lead = f"{msg.INFO_TAG} {LEAD}"
    found = None
    for logged in lines:
        if logged.startswith(lead):
            try:
                found = json.loads(logged[len(lead) :])
            except ValueError:
                found = None
    return found if isinstance(found, dict) else None
