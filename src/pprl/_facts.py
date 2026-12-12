"""The data line that ends each run's record in the log.

Each run's record in the log ends with one [INFO] line of data: a JSON
object on a single line, after "facts: ". It holds who ran which command,
with which release, when it started, how long it took, how it ended, and
the counts the command knows. pprl destroy ends its record in the receipt
with one too, which also names the workspace it destroyed. A report reads
only these lines, never the prose of the other lines, whose wording may
change.

    [INFO] facts: {"role": "site_a", "command": "hash", "release": ...}

Every key the line can hold is defined once, in ``DEFINED``. How the counts
in every role's lines are related is declared once, in ``relations``, for
the report to mask its small counts (see _masking). The line holds
no identifier, no hash, and no text the user supplied. Names in it come from
pprl or the bundle: roles, sites, tables, columns, partitions, rules'
positions, and the keys of reasons and repairs.

A reader checks ``release`` first, and treats a line from another release
as one it cannot read, as every command does with a file.
"""

import json
import math
from collections.abc import Mapping
from typing import TYPE_CHECKING

from . import _messages as msg
from ._masking import Relation, adds_up, at_most

if TYPE_CHECKING:
    from collections.abc import Iterable

# The start of the data line, after its [INFO] tag.
LEAD = msg.INFO_FACTS.text[: msg.INFO_FACTS.text.index("{")]

# Every key of the data line, with what it holds. Counts are numbers of rows
# unless their definition says otherwise.
DEFINED = {
    # Every run
    "role": "whose workspace ran the command: the site, or else the role",
    "command": "the command that ran, or null if it was not one of pprl's",
    "release": "the release of pprl that ran",
    "started": "when the run started, in ISO 8601, with its offset from UTC",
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
    # pprl destroy, whose record is in the receipt, never in a log
    "project": "the project of the workspace destroyed, or null if unknown",
    "bundle_set": (
        "pprl bundles: the bundle set it wrote; pprl destroy: the bundle set "
        "of the workspace's bundle, or null for the coordinator's, for a "
        "workspace with no bundle, or if unknown"
    ),
    "key_fingerprint": (
        "the SHA-256 of the workspace's public key (see "
        "_locking.fingerprint), or null if it has none or it is unknown"
    ),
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

    Text that is not ASCII is written as it is, so that text marked as
    supplied is still withheld.
    """
    for key in facts:
        check(key)
    data = json.loads(json.dumps(facts, default=_plain))
    return msg.INFO_FACTS(
        data=json.dumps(_finite(data), ensure_ascii=False, allow_nan=False)
    )


def read(lines: Iterable[str]) -> dict | None:
    """Read the data line among a run's logged ``lines`` (see _ui.logged_runs).

    Return None if the run has no data line, or if it is not a JSON object.
    The dict may be from another release.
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


# The keys whose numbers are counts. Every whole number under them is one.
COUNTED = (
    "select",
    "cohort",
    "patients",
    "not_selected",
    "without_patient",
    "kept",
    "set_aside",
    "set_aside_by",
    "repaired",
    "records",
    "linkage",
    "packed",
    "merge",
    "people_by_sites",
    "tables",
)


def counts(facts: Mapping[str, Mapping]) -> dict[tuple, int]:
    """Name each count in every role's data lines.

    ``facts`` holds each role's data lines, merged into one dict. A count's
    name is the role, the key, and the path to it under the key: a dict's
    key, or a list's position.

    >>> counts({"site_a": {"records": 412, "seconds": 3.1}})
    {('site_a', 'records'): 412}
    """
    found = {}
    for role, known in facts.items():
        for key in COUNTED:
            if key in known:
                _walk((role, key), known[key], found)
    return found


def _walk(name: tuple, value: object, found: dict[tuple, int]) -> None:
    """Add each whole number in ``value`` to ``found``, named by its path."""
    if isinstance(value, bool):
        return
    if isinstance(value, int):
        found[name] = value
    elif isinstance(value, Mapping):
        for key, item in value.items():
            _walk((*name, key), item, found)
    elif isinstance(value, list):
        for position, item in enumerate(value):
            _walk((*name, position), item, found)


def relations(facts: Mapping[str, Mapping]) -> list[Relation]:
    """Declare how the counts in every role's data lines are related.

    The counts are named as ``counts`` names them. A relation can name a
    count that a role whose data lines are missing would have held.
    """
    found = []
    for role, known in facts.items():
        found += _site_relations(role, known)
        if "linkage" in known:
            found += _link_relations(role, known["linkage"])
        if "merge" in known:
            found += _merge_relations(role, known["merge"])
            for other, theirs in facts.items():
                if "tables" in theirs:
                    found += [
                        adds_up(
                            (other, "tables", table),
                            [
                                (role, "merge", table, n, "rows_out")
                                for n in range(len(parts))
                            ],
                        )
                        for table, parts in known["merge"].items()
                    ]
    return found


def _site_relations(role: str, known: Mapping) -> list[Relation]:
    """Relate the counts of a site's select, clean, hash and pack."""
    found = []
    for table, counted in known.get("select", {}).items():
        name = (role, "select", table)
        rules = [(*name, "left_out", n) for n in range(len(counted["left_out"]))]
        found += [
            adds_up((*name, "rows"), [(*name, "kept"), *rules]),
            at_most((*name, "ids_stripped"), (*name, "rows")),
        ]
    if "patients" in known:
        found.append(adds_up((role, "patients"), [(role, "kept"), (role, "set_aside")]))
        # A row set aside for several reasons counts under each.
        reasons = [(role, "set_aside_by", reason) for reason in known["set_aside_by"]]
        found += [at_most(reason, (role, "set_aside")) for reason in reasons]
        if reasons:
            found.append(at_most((role, "set_aside"), reasons))
    if "records" in known:
        found.append(adds_up((role, "records"), [(role, "kept")]))
    for table in known.get("packed", {}):
        name = (role, "packed", table)
        found.append(
            adds_up((role, "kept"), [(*name, "with_rows"), (*name, "without_rows")])
        )
    return found


def _link_relations(role: str, linkage: Mapping) -> list[Relation]:
    """Relate the counts of link's summary to each other and to the sites'."""
    found = []
    summary = (role, "linkage")
    sites, samples = [], []
    for n, pair in enumerate(linkage["pairs"]):
        name = (*summary, "pairs", n)
        found.append(at_most((*name, "weak"), (*name, "linked_pairs")))
        for site in pair["sites"]:
            records = (*name, "records", site)
            sample = (*name, "near", site, "sample")
            candidates = (*name, "candidates", site)
            found += [
                adds_up((site, "records"), [records]),
                at_most((*name, "linked"), records),
                at_most(candidates, records),
                at_most((*name, "ambiguous", site), candidates),
                at_most(sample, records),
                at_most((*name, "near", site, "in_sample"), sample),
            ]
            samples.append(sample)
            if site not in sites:
                sites.append(site)
    # Each sampled record's best score at each other site is in one bin.
    bins = [(*summary, "best", n) for n in range(len(linkage["best"]))]
    found.append(Relation(dict.fromkeys(bins, 1) | dict.fromkeys(samples, -1)))
    # A patient found at k sites holds k records.
    by_sites = {
        (*summary, "groups_by_sites", count): int(count)
        for count in linkage["groups_by_sites"]
    }
    found.append(Relation(by_sites | {(site, "records"): -1 for site in sites}))
    rare = (*summary, "rare_combinations")
    several = [name for name, count in by_sites.items() if count > 1]
    found += [
        at_most((*rare, "combinations"), (*rare, "groups")),
        at_most((*rare, "groups"), several),
    ]
    return found


def _merge_relations(role: str, merged: Mapping) -> list[Relation]:
    """Relate the counts of merge to each other and to pack's."""
    found = []
    for table, parts in merged.items():
        for n, part in enumerate(parts):
            name = (role, "merge", table, n)
            rows_in, rows_out = (*name, "rows_in"), (*name, "rows_out")
            people = (*name, "people")
            sites = list(part["rows_by_site"])
            by_site = [
                (*name, "people_by_site", site) for site in part["people_by_site"]
            ]
            found += [
                adds_up(rows_in, [(*name, "rows_by_site", site) for site in sites]),
                at_most(rows_out, rows_in),
                at_most(people, rows_out),
                at_most((*name, "several_sites"), people),
                *[at_most(at_site, people) for at_site in by_site],
            ]
            if by_site:
                found.append(at_most(people, by_site))
            for site in part["people_by_site"]:
                found.append(
                    at_most(
                        (*name, "people_by_site", site), (*name, "rows_by_site", site)
                    )
                )
                if part["partition"] is None:
                    # A table merged whole has the people that pack gave rows.
                    found.append(
                        adds_up(
                            (*name, "people_by_site", site),
                            [(site, "packed", table, "with_rows")],
                        )
                    )
            for column, counted in part["columns"].items():
                at = (*name, "columns", column)
                found += [
                    at_most((*at, "conflicts"), rows_out),
                    at_most((*at, "empty"), rows_out),
                ]
                if counted["decided"]:
                    # Each conflict in a column that ranks its rows is decided once.
                    decided = [
                        (*at, "decided", k, 2) for k in range(len(counted["decided"]))
                    ]
                    found.append(adds_up((*at, "conflicts"), decided))
    return found
