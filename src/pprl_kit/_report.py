"""Write the final report with ``pprl report``, from the receipts the coordinator saved.

At the end of a project, every participant but the coordinator destroys
their workspace and sends their one receipt to the coordinator, whatever
roles they hold. The coordinator saves each in the coordinator's workspace,
under the name it came with (such as site_a.receipt.txt or
merge.receipt.txt). ``pprl report`` then reads the data line of each run in
those receipts and in the coordinator's own log (see _facts), and only those
lines, and writes the final report, report.pdf: a PDF/A file of counts and
times, for readers inside and outside the organization. It is sent to no
one: the coordinator moves it to the project's records. The coordinator's
``pprl destroy`` keeps it.

A participant's counts are those of every role they hold, so the report
finds each role's counts under the participant who holds it. For a
coordinator who is also a site's participant, those are in the coordinator's
own log, which is read as a receipt is. Its tables
list participants, labelled as the process diagram labels their lanes.

Every count is exact, however small, as in the logs and receipts it comes from.
The report says so, since the rules for some data limit who may see a small
count.

A receipt that was not received never stops the report. Each section that
needs it says so. Where another participant logged the same count (link logs
each site's records; merge logs the patients that each site packed rows for),
the report shows that count, marked ‡. A receipt is not used, and the report
lists it, if it is from another project, from another release, from a
workspace whose bundle is not of the set that the coordinator's last ``pprl
bundles`` wrote, or from a workspace in which any role's key is not the one
in the public key file that the coordinator saved for its participant.

The report holds no identifier, hash or supplied text: its names come from
pprl, project.yml and the data lines, which hold none.
"""

import contextlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from string import Template
from typing import TYPE_CHECKING

from . import _encoding, _facts, _names, _quality, _system
from . import _messages as msg
from ._commands import FILES
from ._destroy import REPORT
from ._diagram import lane_label
from ._guides import TEMPLATES, pdf
from ._histogram import histogram_svg
from ._io import display_name, for_writing, read_text
from ._messages import Label
from ._people import Person, invited, read_people, sites_of
from ._pprl_file import PprlFileError, read
from ._process import MERGED_DATASET
from ._project import fixed_project
from ._rules import rendered
from ._shared import KEY_ROLES, RELEASE, Role, now
from ._ui import (
    ValidationContext,
    add_work,
    advance,
    finish_progress,
    logged_runs,
    ok_user,
)
from ._wording import listed, listed_and, utc_offset

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from ._workspace import Marker

# A receipt as the coordinator saves it: its participant, then any _2.
_RECEIPT = re.compile(rf"({_names.PATTERN})\.receipt(?:_\d+)?\.txt")
# The name of a total that the report adds up itself.
_OWN = "report"
# The keys of pprl destroy's data line that name the workspace it destroyed.
_RECORD = ("project", "bundle_set", "key_fingerprints")


@dataclass
class _Runs:
    """What one participant's receipts, or the coordinator's log, hold.

    ``ran`` holds the data line of the last successful run of each command,
    by command, and ``finished`` when that run ended, on the participant's
    computer. ``owners`` holds the participant named in each data line.
    ``records`` holds what each data line of pprl destroy says of the
    workspace's project and bundle set, and ``fingerprints`` the fingerprint
    of each role's key, by role, as any data line gives it, leaving out what
    it could not tell. A key that a command deleted before pprl destroy is
    given by that command's data line.
    """

    ran: dict[str, dict] = field(default_factory=dict)
    finished: dict[str, datetime] = field(default_factory=dict)
    destroyed: datetime | None = None
    owners: set = field(default_factory=set)
    records: dict[str, set] = field(default_factory=dict)
    fingerprints: dict[str, set] = field(default_factory=dict)
    other_release: bool = False


def _moment(value: object) -> datetime | None:
    """Read when a run started, as its data line gives it, or return None."""
    try:
        moment = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
    return moment if moment and moment.utcoffset() is not None else None


def _read_runs(texts: Iterable[str]) -> _Runs:
    """Read what a participant's receipts, or the coordinator's log, hold."""
    runs = _Runs()
    for text in texts:
        for run in logged_runs(text):
            facts = _facts.read(run.lines)
            if facts is None:
                continue
            if facts.get("release") != RELEASE:
                runs.other_release = True
                continue
            _read_run(runs, facts)
    return runs


def _read_run(runs: _Runs, facts: dict) -> None:
    """Add what one run's data line ``facts`` says to ``runs``."""
    runs.owners.add(facts.get("participant"))
    started = _moment(facts.get("started"))
    command = facts.get("command")
    if command == "destroy":
        for key in ("project", "bundle_set"):
            if facts.get(key) is not None:
                runs.records.setdefault(key, set()).add(facts[key])
    keys = facts.get("key_fingerprints")
    for held, code in (keys if isinstance(keys, dict) else {}).items():
        if code is not None:
            runs.fingerprints.setdefault(held, set()).add(code)
    if facts.get("exit_code") != 0 or not command or facts.get("checked"):
        return  # A check of the exports, before the bundle, is not hashing.
    if command == "destroy":
        if started and (runs.destroyed is None or started > runs.destroyed):
            runs.destroyed = started
        return
    runs.ran[command] = facts
    if started is not None:
        runs.finished[command] = started + timedelta(
            seconds=float(facts.get("seconds") or 0)
        )


@dataclass
class _Received:
    """The participants whose receipts the report uses, and those it doesn't."""

    used: dict[str, _Runs]
    not_received: list[str]
    unused: list[str]


def _other_keys(runs: _Runs, saved: dict[str, str | None]) -> bool:
    """Tell whether a receipt's keys are not those saved for its participant.

    ``saved`` gives the fingerprint of each of the participant's roles' keys,
    by runs, or None for one that could not be read. A key of a runs that
    the participant doesn't hold is never theirs.
    """
    return any(
        held not in saved or (saved[held] is not None and found != {saved[held]})
        for held, found in runs.fingerprints.items()
    )


def _receipts(
    folder: Path, owners: list[str], saved: _Saved, project: str
) -> _Received:
    """Read the receipts saved in ``folder``, for the participants in ``owners``.

    A receipt is used if every data line in it is from this release and
    names its participant, and the workspace it records belongs to the
    project ``project``, has a bundle of the ``saved`` bundle set, and has
    the keys saved for the participant, as far as each is known.
    """
    texts: dict[str, list[str]] = {}
    for path in sorted(folder.iterdir()):
        found = _RECEIPT.fullmatch(path.name)
        if found and path.is_file():
            texts.setdefault(found.group(1), []).append(
                read_text(path, errors="replace")
            )
    used, unused = {}, []
    for owner, received in texts.items():
        runs = _read_runs(received)
        expected = {"project": project, "bundle_set": saved.bundle_set}
        differs = any(
            value is not None and runs.records.get(key, {value}) != {value}
            for key, value in expected.items()
        )
        if runs.other_release:
            unused.append(msg.REPORT_UNUSED["other release"](owner=owner))
        elif owner not in owners or runs.owners - {owner} or differs:
            unused.append(msg.REPORT_UNUSED["other project"](owner=owner))
        elif _other_keys(runs, saved.fingerprints.get(owner, {})):
            unused.append(msg.REPORT_UNUSED["other workspace"](owner=owner))
        else:
            used[owner] = runs
    not_received = [owner for owner in owners if owner not in texts]
    return _Received(used, not_received, unused)


def _known(participants: dict[str, _Runs]) -> dict[str, dict]:
    """Merge each participant's data lines into one dict, for _facts.counts."""
    return {
        owner: {
            key: value for facts in runs.ran.values() for key, value in facts.items()
        }
        for owner, runs in participants.items()
    }


def _filled(counts: dict, known: dict[str, dict], missing: list[str]) -> set:
    """Fill in the counts of the sites in ``missing`` that another participant logged.

    Return the names of the counts filled in.
    """
    via = set()
    for name, other in _facts.equal_counts(known):
        if name[0] in missing and other in counts:
            counts[name] = counts[other]
            via.add(name)
    return via


def _literal(text: str) -> str:
    """Write text as a Typst string."""
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _code(text: str) -> str:
    """Write text as code: a name from pprl or project.yml."""
    return f"code({_literal(text)})"


def _number(value: int) -> str:
    return _literal(f"{value:,}")


class _Cells:
    """Write each count as a table's cell."""

    def __init__(self, counts: dict, via: set) -> None:
        self._counts, self._via = counts, via

    def add(self, name: tuple, parts: list[tuple]) -> tuple:
        """Count the sum of ``parts``, if all are known, as ``name``."""
        if all(part in self._counts for part in parts):
            self._counts[name] = sum(self._counts[part] for part in parts)
            if self._via.intersection(parts):
                self._via.add(name)
        return name

    def value(self, name: tuple) -> int | None:
        """Return the count ``name``, or None if it was not received."""
        return self._counts.get(name)

    def count(self, name: tuple) -> str:
        """Write the count ``name``."""
        value = self.value(name)
        if value is None:
            return "missing"
        cell = _number(value)
        return f"via({cell})" if name in self._via else cell

    def _ratio(self, part: tuple, whole: tuple) -> float | None:
        """Return ``part`` as a share of ``whole``.

        Return None if either was not received, or if ``whole`` is 0.
        """
        value, total = self.value(part), self.value(whole)
        return value / total if value is not None and total else None

    def share(self, part: tuple, whole: tuple) -> str:
        """Write ``part`` as a share of ``whole``, or nothing if it has none."""
        ratio = self._ratio(part, whole)
        return '""' if ratio is None else _literal(f"{ratio:.1%}")

    def above(self, part: tuple, limit: float, whole: tuple) -> bool:
        """Whether ``part`` is above ``limit`` as a share of ``whole``."""
        ratio = self._ratio(part, whole)
        return ratio is not None and ratio > limit


def _table(columns: str, header: list[str], rows: list[list[str]], **extra: str) -> str:
    """Write a Typst table of cells, each already written as Typst code."""
    lines = ["#table(", f"  columns: {columns},"]
    lines += [f"  {key}: {value}," for key, value in extra.items()]
    lines.append(f"  table.header({', '.join(header)}),")
    lines += ["  " + ", ".join(row) + "," for row in rows]
    lines.append(")")
    return "\n".join(lines)


def _fine(body: str) -> str:
    return f"#fine[{body}]"


def _text(text: str) -> str:
    """Write text for markup, as a Typst string placed in it."""
    return f"#{_literal(text)}"


@dataclass
class _Data:
    """What the report is made from.

    ``people`` are the project's participants, and ``known`` and
    ``received`` are by participant, each named as their files are (see
    Person.owner). ``coordinator`` is what the coordinator's log holds.
    """

    project: dict
    people: list[Person]
    known: dict[str, dict]
    received: _Received
    coordinator: _Runs

    @property
    def sites(self) -> list[str]:
        """List the sites, in the order of `people`."""
        return sites_of(self.people)

    @property
    def merging(self) -> bool:
        """Tell whether the project merges the sites' tables."""
        return self.project["output"] == MERGED_DATASET

    def holder(self, role: str) -> str:
        """Name the participant who holds ``role``, which is not a site's."""
        [found] = [p.owner for p in self.people if role in p.roles]
        return found

    def of(self, role: str) -> dict:
        """Return the data lines of the participant who holds ``role``, merged."""
        return self.known.get(self.holder(role), {})

    def label(self, owner: str) -> str:
        """Label the participant ``owner``, as the diagram labels their lane."""
        [person] = [p for p in self.people if p.owner == owner]
        return lane_label(person.held, person.site)

    def others(self) -> list[str]:
        """Name every participant but the coordinator, in the order of the guides."""
        return [p.owner for p in invited(self.people)]

    def ran_by(self) -> dict[str, _Runs]:
        """Return what is known of each participant's runs, the coordinator's first."""
        return {self.holder(Role.COORDINATOR): self.coordinator, **self.received.used}


def _kept(data: _Data, cells: _Cells) -> str:
    tables = list(data.project.get("tables") or {})
    rules = {t: (data.project["tables"][t] or {}).get("keep") or [] for t in tables}
    most = max((len(r) for r in rules.values()), default=0)
    header = ["[Table]", "[Site]", "[Rows read]", "[Kept]"]
    header += [
        "[Left out by rule 1]" if n == 0 else f"[by rule {n + 1}]" for n in range(most)
    ]
    rows = []
    for table in tables:
        for i, site in enumerate(data.sites):
            name = (site, "select", table)
            row = [_literal(table) if i == 0 else "[]", _literal(site)]
            row += [cells.count((*name, "rows")), cells.count((*name, "kept"))]
            row += [
                cells.count((*name, "left_out", n)) if n < len(rules[table]) else "[]"
                for n in range(most)
            ]
            rows.append(row)
    described = [
        msg.REPORT_RULE(
            table=_text(table),
            n=n,
            rule=rendered(rule, _markup_code, ", ".join),
        )
        for table in tables
        for n, rule in enumerate(rules[table], 1)
    ]
    parts = [
        "Rows in each site's export, and the rows each of the table's rules left out.",
        _table(
            f"(auto, auto, {', '.join(['1fr'] * (2 + most))})",
            header,
            rows,
            align="(x, _) => if x <= 1 { left } else { right }",
        ),
    ]
    if described:
        parts.append(_fine("Rules: " + "; ".join(described) + "."))
    parts.append(
        _table(
            "(auto, 1fr)",
            ["[Site]", "[Patients in the kept rows]"],
            [[_literal(s), cells.count((s, "cohort"))] for s in data.sites],
        )
    )
    return "\n\n".join(parts)


def _markup_code(text: object) -> str:
    """Write a column, table or value for markup, as code."""
    return f"#{_code(str(text))}"


def _patients(data: _Data, cells: _Cells) -> str:
    reasons = msg.REPORT_NOT_HASHED
    rows = []
    for site in data.sites:
        names = [(site, "not_hashed", reason) for reason in reasons]
        not_hashed = cells.add((_OWN, "not_hashed", site), names)
        rows.append(
            [
                _literal(site),
                cells.count((site, "cohort")),
                cells.count((site, "kept")),
                cells.count(not_hashed),
                cells.share(not_hashed, (site, "cohort")),
                *(cells.count(name) for name in names),
            ]
        )
    header = ["[Site]", "[Patients]", "[To hash]", "[Not hashed]", "[Share]"]
    return _table(
        "(auto, 1fr, 1fr, 1fr, auto, 1fr, 1fr, 1fr)",
        [*header, *(f"[{reason}]" for reason in reasons.values())],
        rows,
    )


def _records(data: _Data, cells: _Cells) -> tuple:
    """Add up the records that every site hashed."""
    return cells.add((_OWN, "records"), [(s, "records") for s in data.sites])


def _hash(data: _Data, cells: _Cells) -> str:
    rows = [[_literal(s), cells.count((s, "records"))] for s in data.sites]
    rows.append(
        [
            _literal(msg.REPORT_TOTAL),
            cells.count(_records(data, cells)),
        ]
    )
    return _table("(auto, 1fr)", ["[Site]", "[Records hashed]"], rows)


def _same_secret(pair: dict) -> str:
    if pair["bit_correlation"] is None:
        return _literal(msg.REPORT_SECRET["unchecked"])
    if _encoding.same_secret(pair["bit_correlation"]):
        return _literal(msg.REPORT_SECRET["same"])
    return f"flag({_literal(msg.REPORT_SECRET['other'])})"


def _flagged(cell: str, *, outside: bool) -> str:
    return f"flag({cell})" if outside else cell


def _link(data: _Data, cells: _Cells) -> str:
    linkage = data.of(Role.LINK).get("linkage")
    if linkage is None:
        return _not_received(data, Role.LINK)
    summary = (data.holder(Role.LINK), "linkage")
    rows = []
    for n, pair in enumerate(linkage["pairs"]):
        name = (*summary, "pairs", n)
        sites = pair["sites"]
        smaller = min(sites, key=lambda s: pair["records"][s])
        linked = (*name, "linked")
        records = (*name, "records", smaller)
        share = cells.share(linked, records)
        most = cells.above(linked, _quality.MOST_LINKED, records) or bool(
            cells.value(linked) == 0 and cells.value(records)
        )
        weak, pairs = (*name, "weak"), (*name, "linked_pairs")
        mostly_weak = cells.above(weak, _quality.MOSTLY_WEAK, pairs)
        false = (*name, "false", "estimate")
        if pair["false"]["estimate"] is None:
            false_cell = f"flag({_literal(msg.REPORT_MOSTLY_FALSE_PAIRS)})"
        else:
            false_cell = _flagged(
                cells.count(false),
                outside=cells.above(false, _quality.MANY_FALSE, pairs),
            )
        rows.append(
            [
                _literal(", ".join(sites)),
                _flagged(cells.count(linked), outside=most),
                _flagged(share, outside=most),
                _flagged(cells.count(weak), outside=mostly_weak),
                _flagged(cells.share(weak, pairs), outside=mostly_weak),
                cells.count(
                    cells.add(
                        (_OWN, "near", n),
                        [(*name, "near", site, "estimate") for site in sites],
                    )
                ),
                false_cell,
                _same_secret(pair),
            ]
        )
    threshold = float(linkage["threshold"])
    low, high = (float(edge) for edge in linkage["review_band"])
    parts = [
        (
            "Records linked between each pair of sites, at a threshold of "
            f"{threshold:.2f}."
        ),
        _table(
            "(auto, 1fr, 1fr, 1fr, 1fr, 1fr, 1fr, auto)",
            [
                "[Sites]",
                "[Linked]",
                "[Share of smaller site]",
                "[Weak pairs]",
                "[Share]",
                "[Near misses (est.)]",
                "[False pairs (est.)]",
                "[Same secret]",
            ],
            rows,
        ),
        _fine(
            "Share of smaller site: "
            f"limit, none or above {_quality.MOST_LINKED:.0%}. "
            f"Weak pairs: linked pairs scoring {threshold:.2f} to {high:.2f}, "
            "and their share of linked pairs; limit, above "
            f"{_quality.MOSTLY_WEAK:.0%}. Near misses: records not linked that "
            f"scored {low:.2f} to {threshold:.2f}, estimated from a sample. "
            f"False pairs: limit, above {_quality.MANY_FALSE:.0%} of linked pairs. "
            "Same secret: limit, a bit correlation below "
            f"{_encoding.SAME_SECRET:.2f}, which salted or folded hashes can also "
            "cause."
        ),
    ]
    by_sites = list(linkage["groups_by_sites"])
    groups = [(*summary, "groups_by_sites", k) for k in by_sites]
    found = cells.add((_OWN, "found"), groups)
    rows = [
        [
            _literal(msg.REPORT_AT_SITES(count=int(k))),
            cells.count(group),
            cells.share(group, found),
        ]
        for k, group in zip(by_sites, groups, strict=True)
    ]
    rows.append([_literal(msg.REPORT_TOTAL), cells.count(found), "[]"])
    parts.append(
        _table("(auto, 1fr, 1fr)", ["[Found at]", "[Patients]", "[Share]"], rows)
    )
    rare = (*summary, "rare_combinations")
    parts.append(
        _fine(
            msg.REPORT_RARE_COMBINATIONS(
                limit=_quality.SMALL,
                combinations=f"#{cells.count((*rare, 'combinations'))}",
                groups=f"#{cells.count((*rare, 'groups'))}",
            )
        )
    )
    parts.append(
        "#block(breakable: false)[\n"
        "*Best scores.* Each sampled record's best score at each other site. "
        f"Line: threshold {threshold:.2f}. Band: {low:.2f} to {high:.2f}.\n\n"
        f"#histogram({_literal(histogram_svg(linkage))})\n]"
    )
    return "\n\n".join(parts)


def _pack(data: _Data, cells: _Cells) -> str:
    tables = list(data.project.get("tables") or {})
    rows = []
    for table in tables:
        for i, site in enumerate(data.sites):
            name = (site, "packed", table)
            rows.append(
                [
                    _literal(table) if i == 0 else "[]",
                    _literal(site),
                    cells.count((*name, "with_rows")),
                    cells.count((*name, "without_rows")),
                ]
            )
    return "\n\n".join(
        [
            "Each site's patients, hashed or not, with and without rows in each table.",
            _table(
                "(auto, auto, 1fr, 1fr)",
                [
                    "[Table]",
                    "[Site]",
                    "[Patients with rows]",
                    "[Patients without rows]",
                ],
                rows,
                align="(x, _) => if x <= 1 { left } else { right }",
            ),
        ]
    )


def _decided(decided: list) -> str:
    """Write what decided a column's conflicts, as code."""
    return ", ".join(
        f"{strategy}: {column}" if column else str(strategy)
        for strategy, column, _ in decided
    )


def _merge(data: _Data, cells: _Cells) -> str:
    merged = data.of(Role.MERGE).get("merge")
    if merged is None:
        return _not_received(data, Role.MERGE)
    rows, conflicts = [], []
    for table, parts in merged.items():
        for n, part in enumerate(parts):
            name = (data.holder(Role.MERGE), "merge", table, n)
            partition = part["partition"]
            rows.append(
                [
                    _literal(table) if n == 0 else "[]",
                    _literal(
                        msg.REPORT_WHOLE_TABLE if partition is None else partition
                    ),
                    *(cells.count((*name, "rows_by_site", s)) for s in data.sites),
                    cells.count((*name, "rows_out")),
                    cells.count((*name, "people")),
                ]
            )
            for column, counted in part["columns"].items():
                if counted["conflicts"]:
                    conflicts.append(
                        [
                            _literal(table),
                            _literal(
                                msg.REPORT_WHOLE_TABLE
                                if partition is None
                                else partition
                            ),
                            _code(column),
                            cells.count((*name, "columns", column, "conflicts")),
                            _code(_decided(counted["decided"]))
                            if counted["decided"]
                            else "[]",
                        ]
                    )
    found = [
        _table(
            f"(auto, auto, {', '.join(['1fr'] * (len(data.sites) + 2))})",
            [
                "[Table]",
                "[Part]",
                *(f"[Rows from {_text(s)}]" for s in data.sites),
                "[Rows merged]",
                "[Patients]",
            ],
            rows,
            align="(x, _) => if x <= 1 { left } else { right }",
        )
    ]
    if conflicts:
        found.append(
            _table(
                "(auto, auto, auto, 1fr, auto)",
                [
                    "[Table]",
                    "[Part]",
                    "[Column]",
                    "[Rows where sites differed]",
                    "[Decided by]",
                ],
                conflicts,
                align="(x, _) => if x == 3 { right } else { left }",
            )
        )
    else:
        found.append("No merged row had values that differed between sites.")
    return "\n\n".join(found)


def _merged(data: _Data, cells: _Cells) -> str:
    merge = data.of(Role.MERGE)
    parts = []
    if "people_by_sites" in merge:
        holder = data.holder(Role.MERGE)
        names = [(holder, "people_by_sites", k) for k in merge["people_by_sites"]]
        people = cells.add((_OWN, "people"), names)
        rows = [
            [
                _literal(msg.REPORT_AT_SITES(count=int(name[-1]))),
                cells.count(name),
                cells.share(name, people),
            ]
            for name in names
        ]
        rows.append([_literal(msg.REPORT_TOTAL), cells.count(people), "[]"])
        parts.append(
            _table("(auto, 1fr, 1fr)", ["[Rows from]", "[Patients]", "[Share]"], rows)
        )
        parts.append(
            _fine(
                "Each patient who was not hashed counts as a patient of their own at "
                "one site, so there can be more patients here than linking found."
            )
        )
    else:
        parts.append(_not_received(data, Role.MERGE))
    tables = data.of(Role.RECIPIENT).get("tables")
    if tables is None:
        parts.append(_not_received(data, Role.RECIPIENT))
    else:
        parts.append(
            _table(
                "(auto, 1fr)",
                ["[Table]", "[Rows unpacked]"],
                [
                    [
                        _literal(t),
                        cells.count((data.holder(Role.RECIPIENT), "tables", t)),
                    ]
                    for t in tables
                ],
            )
        )
    return "\n\n".join(parts)


def _not_received(data: _Data, role: str) -> str:
    """Say that the receipt of the participant who holds ``role`` was not received."""
    return f"#missing: the receipt of {_text(data.label(data.holder(role)))}."


def _took(seconds: object) -> str:
    if not isinstance(seconds, int | float):
        return ""
    whole = round(seconds)
    if whole < 60:  # noqa: PLR2004 (a minute)
        return msg.REPORT_SECONDS(seconds=whole)
    return msg.REPORT_MINUTES(minutes=whole // 60, seconds=whole % 60)


def _at(moment: datetime | None) -> str:
    """Write ``moment`` in the coordinator's computer's local time, if known."""
    return moment.astimezone().strftime("%Y-%m-%d %H:%M") if moment else ""


def _zone(data: _Data, generated: datetime) -> str:
    """List the offsets from UTC of the timeline's times, in local time.

    Each time has the offset in force when it happened, so a timeline that
    spans a change of daylight saving time lists both. A timeline with no
    times lists the offset of ``generated``.
    """
    participants = list(data.ran_by().values())
    moments = [m for runs in participants for m in runs.finished.values()]
    moments += [runs.destroyed for runs in participants if runs.destroyed]
    local = [m.astimezone() for m in moments] or [generated]
    return listed_and(sorted({utc_offset(m) for m in local}))


def _timeline(data: _Data) -> str:
    participants = data.ran_by()
    coordinator = [data.holder(Role.COORDINATOR)]
    sites = [p.owner for p in data.people if p.site]
    steps = [
        ("invite", coordinator),
        ("bundles", coordinator),
        ("hash", sites),
        ("link", [data.holder(Role.LINK)]),
    ]
    if data.merging:
        steps += [
            ("pack", sites),
            ("merge", [data.holder(Role.MERGE)]),
            ("unpack", [data.holder(Role.RECIPIENT)]),
        ]
    rows = []
    for command, owners in steps:
        for i, owner in enumerate(owners):
            runs = participants.get(owner)
            label = msg.REPORT_TIMES[command] if i == 0 else ""
            if runs is None:
                finished, took = "missing", "missing"
            else:
                ran = runs.ran.get(command, {})
                finished = _literal(_at(runs.finished.get(command)))
                took = _literal(_took(ran.get("seconds")))
            rows.append([_literal(label), _literal(data.label(owner)), finished, took])
    for i, owner in enumerate(data.others()):
        runs = participants.get(owner)
        rows.append(
            [
                _literal(msg.REPORT_TIMES["destroy"] if i == 0 else ""),
                _literal(data.label(owner)),
                "missing" if runs is None else _literal(_at(runs.destroyed)),
                "[]",
            ]
        )
    return _table(
        "(auto, auto, auto, 1fr)",
        ["[Step]", "[Participant]", "[Finished]", "[Took]"],
        rows,
        align="(x, _) => if x == 3 { right } else { left }",
    )


def _fingerprint(code: object) -> str:
    if not isinstance(code, str) or len(code) < 12:  # noqa: PLR2004 (3 groups of 4)
        return msg.REPORT_UNKNOWN
    return f"{code[:4]} {code[4:8]} … {code[-4:]}"


def _ended(runs: _Runs, command: str) -> float:
    """Return when the last run of ``command`` in ``runs`` ended, as a timestamp."""
    ended = runs.finished.get(command)
    return ended.timestamp() if ended else float("-inf")


def _code_ran(data: _Data) -> str:
    participants = data.ran_by()
    latest = {}
    for owner, runs in participants.items():
        if runs.ran:
            last = max(runs.ran, key=lambda c, r=runs: _ended(r, c))
            latest[owner] = runs.ran[last]
    coordinator = data.holder(Role.COORDINATOR)
    reference = latest.get(coordinator, {})
    rows, differ = [], []
    for owner in (coordinator, *data.others()):
        label = data.label(owner)
        facts = latest.get(owner)
        if facts is None:
            rows.append([_literal(label), "missing", "missing", "missing"])
            continue
        method = facts.get("install") or {}
        source = method.get("source") if isinstance(method, dict) else None
        installed = msg.REPORT_SOURCES.get(source, msg.REPORT_UNKNOWN)
        same = facts.get("code") == reference.get("code") and facts.get("code")
        rows.append(
            [
                _literal(label),
                _literal(facts.get("release") or msg.REPORT_UNKNOWN),
                _flagged(_literal(installed), outside=source not in _system.RELEASED),
                _flagged(_code(_fingerprint(facts.get("code"))), outside=not same),
            ]
        )
        if facts.get("packages") != reference.get("packages"):
            differ.append(label)
    packages = (
        msg.REPORT_PACKAGES_DIFFER(participants=listed(differ))
        if differ
        else msg.REPORT_PACKAGES_SAME
    )
    return "\n\n".join(
        [
            _table(
                "(auto, auto, auto, 1fr)",
                ["[Participant]", "[pprl]", "[Installed from]", "[Code fingerprint]"],
                rows,
                align="left",
            ),
            _fine(
                "The fingerprint is the same for the same code, however it was "
                "installed. Limit: an install other than the released package, or a "
                "fingerprint other than the coordinator's. Package versions that "
                f"affect what pprl computes: {_text(packages)}"
            ),
        ]
    )


# The report's sections that hold counts, in order, each with its title, the
# command that counts what it shows, and how it is written from its data and
# cells. A linkage report project has only those of LINKAGE_SECTIONS.
_SECTIONS = {
    "kept": ("Choosing rows", "pprl hash", _kept),
    "patients": ("Preparing identifiers", "pprl hash", _patients),
    "hash": ("Hashing", "pprl hash", _hash),
    "link": ("Linking", "pprl link", _link),
    "pack": ("Packing", "pprl pack", _pack),
    "merge": ("Merging", "pprl merge", _merge),
    "merged": ("Merged dataset", "pprl unpack", _merged),
}
LINKAGE_SECTIONS = ("patients", "hash", "link")


def _overview(data: _Data, cells: _Cells) -> str:
    link = data.of(Role.LINK).get("linkage") or {}
    groups = [
        (data.holder(Role.LINK), "linkage", "groups_by_sites", k)
        for k in link.get("groups_by_sites", {})
    ]
    several = [name for name in groups if int(name[-1]) > 1]
    rows = [
        [
            "[Records hashed]",
            cells.count(_records(data, cells)),
        ],
        [
            "[Patients not hashed, so not linked]",
            cells.count(
                cells.add(
                    (_OWN, "not_hashed"),
                    [
                        (s, "not_hashed", reason)
                        for s in data.sites
                        for reason in msg.REPORT_NOT_HASHED
                    ],
                )
            ),
        ],
        [
            "[Patients found by linking]",
            cells.count(cells.add((_OWN, "found"), groups)) if groups else "missing",
        ],
        [
            "[Patients found at two or more sites]",
            cells.count(cells.add((_OWN, "several"), several)) if groups else "missing",
        ],
    ]
    if data.merging:
        rows += _merged_overview(data, cells)
    return _table("(auto, 1fr)", ["[Overview]", "[]"], rows)


def _merged_overview(data: _Data, cells: _Cells) -> list[list[str]]:
    """Write the overview's rows on the merged dataset."""
    merge = data.of(Role.MERGE)
    people = [
        (data.holder(Role.MERGE), "people_by_sites", k)
        for k in merge.get("people_by_sites", {})
    ]
    tables = data.of(Role.RECIPIENT).get("tables") or merge.get("merge")
    return [
        [
            "[Patients in the merged dataset]",
            cells.count(cells.add((_OWN, "people"), people)) if people else "missing",
        ],
        [
            "[Tables in the merged dataset]",
            _number(len(tables)) if tables is not None else "missing",
        ],
    ]


def _write_sections(data: _Data, cells: _Cells) -> dict[str, str]:
    """Write the overview, and each of the project's other sections that hold counts.

    Each is Typst markup, by its key in _SECTIONS, without its heading.
    """
    written = {"overview": _overview(data, cells)}
    for key, (_title, _command, section) in _SECTIONS.items():
        if data.merging or key in LINKAGE_SECTIONS:
            written[key] = section(data, cells)
    return written


def _headed(sections: dict[str, str]) -> str:
    """Join the ``sections`` that follow the overview, each under its heading."""
    return "\n\n".join(
        f"== {title} #pprl-step[{command}]\n\n{sections[key]}"
        for key, (title, command, _section) in _SECTIONS.items()
        if key in sections
    )


def _summary(data: _Data) -> dict[str, str]:
    """Write the values of the block that opens the report."""
    received = data.received
    used = [data.holder(Role.COORDINATOR)]
    used += [owner for owner in data.others() if owner in received.used]
    missing = [data.label(owner) for owner in received.not_received]
    return {
        "sites": _literal(", ".join(data.sites)),
        "used": _literal(", ".join(data.label(owner) for owner in used)),
        "not_received": f"flag({_literal(', '.join(missing))})"
        if received.not_received
        else _literal(msg.REPORT_NONE),
        "unused": f"[Not used], flag({_literal('; '.join(received.unused))}),"
        if received.unused
        else "",
    }


@dataclass
class _Saved:
    """What the coordinator's workspace tells of the project's workspaces.

    ``bundle_set`` is the set of bundles that the coordinator's last
    successful ``pprl bundles`` wrote, or None if its log tells none.
    ``fingerprints`` gives the fingerprint (see _locking.fingerprint) of
    each of a participant's roles' keys, by participant, then by role. It is
    None for a key that could not be read.
    """

    bundle_set: str | None
    fingerprints: dict[str, dict[str, str | None]]


def _saved_keys(folder: Path, people: Iterable[Person], coordinator: _Runs) -> _Saved:
    """Read what ``folder``, the coordinator's workspace, tells (see _Saved).

    It reads the public key file saved there for each of ``people``, and the
    bundle set from ``coordinator``, what the coordinator's log holds.
    """
    from ._locking import fingerprint, role_key  # noqa: PLC0415 (loads cryptography)

    fingerprints: dict[str, dict[str, str | None]] = {}
    for person in people:
        roles = [str(role) for role in person.held if role in KEY_ROLES]
        found = fingerprints[person.owner] = dict.fromkeys(roles)
        try:
            saved = read(folder / FILES["public_key"].named(person.owner), "public_key")
        except OSError, PprlFileError:
            continue
        for role in roles:
            with contextlib.suppress(PprlFileError):
                found[role] = fingerprint(role_key(saved, role))
    bundle_set = coordinator.ran.get("bundles", {}).get("bundle_set")
    return _Saved(bundle_set if isinstance(bundle_set, str) else None, fingerprints)


def build(
    folder: Path,
    marker: Marker,
    project: dict,
    *,
    generated: datetime,
) -> str:
    """Write the final report as a complete Typst document.

    ``folder`` is the coordinator's workspace, whose marker is ``marker``,
    with its settings ``project``. ``generated`` is when the report is
    written, in the coordinator's local time, which it shows.
    """
    people = read_people(project)
    coordinator = _read_runs(
        [read_text(path, errors="replace")]
        if (path := folder / marker.log_name).is_file()
        else []
    )
    others = invited(people)
    saved = _saved_keys(folder, others, coordinator)
    received = _receipts(folder, [p.owner for p in others], saved, marker.project)
    runs = {marker.name: coordinator, **received.used}
    data = _Data(project, people, _known(runs), received, coordinator)

    counts = _facts.counts(data.known)
    via = _filled(counts, data.known, received.not_received)
    sections = _write_sections(data, _Cells(counts, via))
    values = {
        "title": _literal(msg.REPORT_TITLE(project=project["name"])),
        "generated": _literal(generated.strftime("%Y-%m-%d %H:%M")),
        "release": _literal(RELEASE),
        "via_used": "true" if via else "false",
        **_summary(data),
        "timeline": _timeline(data),
        "zone": _literal(_zone(data, generated)),
        "code_ran": _code_ran(data),
        "overview": sections["overview"],
        "sections": _headed(sections),
    }
    return Template(read_text(TEMPLATES / "report.typ")).substitute(values)


def write_report(marker: Marker, folder: Path) -> int:
    """Run ``pprl report``: write the final report, and return the exit code.

    It reads project.yml, unchanged since pprl invite (see
    ``fixed_project``), the coordinator's log and the receipts saved in the
    coordinator's workspace ``folder``, whose marker is ``marker``.
    """
    project = fixed_project(marker)
    if isinstance(project, int):
        return project
    ctx = ValidationContext()
    if (folder / REPORT).exists():
        ctx.fail(Label.OUTPUT_FILE, msg.REPORT_EXISTS(name=REPORT))
    if ctx.conclude():
        return 1

    add_work(1)
    generated = now()
    source = build(folder, marker, project, generated=generated)
    with for_writing(folder / REPORT, binary=True) as handle:
        handle.write(pdf(source, generated))
    advance()
    finish_progress()
    ok_user(msg.WROTE_REPORT(name=display_name(folder / REPORT)))
    return 0
