"""Write the final report with ``pprl report``, from the receipts the coordinator saved.

At the end of a project, every role but the coordinator destroys its
workspace and sends its receipt to the coordinator, who saves each in the
coordinator's workspace, under the name it came with (such as
site_a.receipt.txt). ``pprl report`` then reads the data line of
each run in those receipts and in the coordinator's own log (see _facts),
and only those lines,
and writes the final report, report.pdf: a PDF/A file of counts and times,
for readers inside and outside the organization. It is sent to no role: the
coordinator moves it to the project's records. The coordinator's ``pprl
destroy`` keeps it.

Every count is exact, however small, as in the logs and receipts it comes from.
The report says so, since the rules for some data limit who may see a small
count.

A receipt that was not received never stops the report. Each section that
needs it says so. Where another role logged the same count (link logs each
site's records; merge logs the patients that each site packed rows for), the
report shows that count, marked ‡. A receipt is not used, and the report lists
it, if it is from another project, from another release, from a workspace whose
bundle is not of the set that the coordinator's last ``pprl bundles`` wrote, or
from a workspace whose key is not the public key that the coordinator saved for
its owner.

The report holds no identifier, hash or supplied text: its names come from
pprl, project.yml and the data lines, which hold none.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from string import Template
from typing import TYPE_CHECKING

from . import _encoding, _facts, _names, _quality, _system
from . import _messages as msg
from ._commands import FILES
from ._config import load_config
from ._destroy import REPORT
from ._guides import TEMPLATES, pdf
from ._histogram import histogram_svg
from ._io import display_name, for_writing, read_text
from ._messages import Label
from ._people import read_people, sites_of
from ._pprl_file import PprlFileError, read
from ._project import BUNDLE_ROLES, PROJECT_KEYS, check_project
from ._rules import rendered
from ._shared import PROJECT_FILE, RELEASE, Role, log_name, now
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

# A receipt as the coordinator saves it: its owner, then any _2.
_RECEIPT = re.compile(rf"({_names.PATTERN})\.receipt(?:_\d+)?\.txt")
# The roles other than the sites whose receipts the report uses.
_OTHERS = tuple(str(role) for role in BUNDLE_ROLES)
_COORDINATOR = str(Role.COORDINATOR)
# The name of a total that the report adds up itself.
_OWN = "report"
# The keys of pprl destroy's data line that name the workspace it destroyed.
_RECORD = ("project", "bundle_set", "key_fingerprint")


@dataclass
class _Role:
    """What one role's receipts, or the coordinator's log, hold.

    ``ran`` holds the data line of the last successful run of each command,
    by command, and ``finished`` when that run ended, on the role's computer.
    ``owners`` holds the role named in each data line, and ``records`` what
    each data line of pprl destroy says about the workspace it destroyed
    (see _RECORD), leaving out what it could not tell.
    """

    ran: dict[str, dict] = field(default_factory=dict)
    finished: dict[str, datetime] = field(default_factory=dict)
    destroyed: datetime | None = None
    owners: set = field(default_factory=set)
    records: dict[str, set] = field(default_factory=dict)
    other_release: bool = False


def _moment(value: object) -> datetime | None:
    """Read when a run started, as its data line gives it, or return None."""
    try:
        moment = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
    return moment if moment and moment.utcoffset() is not None else None


def _read_role(texts: Iterable[str]) -> _Role:
    """Read what a role's receipts, or its log, hold (see _Role)."""
    role = _Role()
    for text in texts:
        for run in logged_runs(text):
            facts = _facts.read(run.lines)
            if facts is None:
                continue
            if facts.get("release") != RELEASE:
                role.other_release = True
                continue
            _read_run(role, facts)
    return role


def _read_run(role: _Role, facts: dict) -> None:
    """Add what one run's data line ``facts`` says to ``role``."""
    role.owners.add(facts.get("role"))
    started = _moment(facts.get("started"))
    command = facts.get("command")
    if command == "destroy":
        for key in _RECORD:
            if facts.get(key) is not None:
                role.records.setdefault(key, set()).add(facts[key])
    if facts.get("exit_code") != 0 or not command:
        return
    if command == "destroy":
        if started and (role.destroyed is None or started > role.destroyed):
            role.destroyed = started
        return
    role.ran[command] = facts
    if started is not None:
        role.finished[command] = started + timedelta(
            seconds=float(facts.get("seconds") or 0)
        )


@dataclass
class _Received:
    """The roles whose receipts the report uses, and those it doesn't."""

    used: dict[str, _Role]
    not_received: list[str]
    unused: list[str]


def _receipts(
    folder: Path, owners: list[str], saved: _Saved, project: str
) -> _Received:
    """Read the receipts saved in ``folder``, for the roles in ``owners``.

    A receipt is used if every data line in it is from this release and
    names its owner, and the workspace it records belongs to the project
    ``project``, has a bundle of the ``saved`` bundle set, and has the
    owner's saved key, as far as each is known.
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
        role = _read_role(received)
        expected = {
            "project": project,
            "bundle_set": saved.bundle_set,
            "key_fingerprint": saved.fingerprints.get(owner),
        }
        differs = {
            key
            for key, value in expected.items()
            if value is not None and role.records.get(key, {value}) != {value}
        }
        if role.other_release:
            unused.append(msg.REPORT_UNUSED["other release"](owner=owner))
        elif (
            owner not in owners
            or role.owners - {owner}
            or differs - {"key_fingerprint"}
        ):
            unused.append(msg.REPORT_UNUSED["other project"](owner=owner))
        elif differs:
            unused.append(msg.REPORT_UNUSED["other workspace"](owner=owner))
        else:
            used[owner] = role
    not_received = [owner for owner in owners if owner not in texts]
    return _Received(used, not_received, unused)


def _known(roles: dict[str, _Role]) -> dict[str, dict]:
    """Merge each role's data lines into one dict, as _facts.counts takes them."""
    return {
        owner: {
            key: value for facts in role.ran.values() for key, value in facts.items()
        }
        for owner, role in roles.items()
    }


def _filled(counts: dict, known: dict[str, dict], missing: list[str]) -> set:
    """Fill in the counts of the sites in ``missing`` that another role logged.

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
    """What the report is made from."""

    project: dict
    sites: list[str]
    known: dict[str, dict]
    received: _Received
    coordinator: _Role


def _select(data: _Data, cells: _Cells) -> str:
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
        _table(
            f"(auto, auto, {', '.join(['1fr'] * (2 + most))})",
            header,
            rows,
            align="(x, _) => if x <= 1 { left } else { right }",
        )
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


def _clean(data: _Data, cells: _Cells) -> str:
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
    linkage = data.known.get("link", {}).get("linkage")
    if linkage is None:
        return _not_received("link")
    summary = ("link", "linkage")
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
    expected = linkage.get("expected_overlap")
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
            + (f"expected {float(expected):.0%}; " if expected is not None else "")
            + f"limit, none or above {_quality.MOST_LINKED:.0%}. "
            + f"Weak pairs: linked pairs scoring {threshold:.2f} to {high:.2f}, "
            + "and their share of linked pairs; limit, above "
            + f"{_quality.MOSTLY_WEAK:.0%}. Near misses: records not linked that "
            + f"scored {low:.2f} to {threshold:.2f}, estimated from a sample. "
            + f"False pairs: limit, above {_quality.MANY_FALSE:.0%} of linked pairs. "
            + "Same secret: limit, a bit correlation below "
            + f"{_encoding.SAME_SECRET:.2f}, which salted or folded hashes can also "
            + "cause."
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
    merged = data.known.get("merge", {}).get("merge")
    if merged is None:
        return _not_received("merge")
    rows, conflicts = [], []
    for table, parts in merged.items():
        for n, part in enumerate(parts):
            name = ("merge", "merge", table, n)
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
    merge = data.known.get("merge", {})
    parts = []
    if "people_by_sites" in merge:
        names = [("merge", "people_by_sites", k) for k in merge["people_by_sites"]]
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
        parts.append(_not_received("merge"))
    tables = data.known.get("recipient", {}).get("tables")
    if tables is None:
        parts.append(_not_received("recipient"))
    else:
        parts.append(
            _table(
                "(auto, 1fr)",
                ["[Table]", "[Rows unpacked]"],
                [
                    [_literal(t), cells.count(("recipient", "tables", t))]
                    for t in tables
                ],
            )
        )
    return "\n\n".join(parts)


def _not_received(owner: str) -> str:
    return f"#missing: the receipt of {_text(owner)}."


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
    roles = [data.coordinator, *data.received.used.values()]
    moments = [m for role in roles for m in role.finished.values()]
    moments += [role.destroyed for role in roles if role.destroyed]
    local = [m.astimezone() for m in moments] or [generated]
    return listed_and(sorted({utc_offset(m) for m in local}))


def _timeline(data: _Data) -> str:
    roles = {_COORDINATOR: data.coordinator, **data.received.used}
    steps = [
        ("guides", [_COORDINATOR]),
        ("bundles", [_COORDINATOR]),
        ("hash", data.sites),
        ("link", ["link"]),
        ("pack", data.sites),
        ("merge", ["merge"]),
        ("unpack", ["recipient"]),
    ]
    rows = []
    for command, owners in steps:
        for i, owner in enumerate(owners):
            role = roles.get(owner)
            label = msg.REPORT_TIMES[command] if i == 0 else ""
            if role is None:
                finished, took = "missing", "missing"
            else:
                ran = role.ran.get(command, {})
                finished = _literal(_at(role.finished.get(command)))
                took = _literal(_took(ran.get("seconds")))
            rows.append([_literal(label), _literal(owner), finished, took])
    destroyed = [*data.sites, *_OTHERS]
    for i, owner in enumerate(destroyed):
        role = roles.get(owner)
        rows.append(
            [
                _literal(msg.REPORT_TIMES["destroy"] if i == 0 else ""),
                _literal(owner),
                "missing" if role is None else _literal(_at(role.destroyed)),
                "[]",
            ]
        )
    return _table(
        "(auto, auto, auto, 1fr)",
        ["[Step]", "[Role]", "[Finished]", "[Took]"],
        rows,
        align="(x, _) => if x == 3 { right } else { left }",
    )


def _fingerprint(code: object) -> str:
    if not isinstance(code, str) or len(code) < 12:  # noqa: PLR2004 (3 groups of 4)
        return msg.REPORT_UNKNOWN
    return f"{code[:4]} {code[4:8]} … {code[-4:]}"


def _ended(role: _Role, command: str) -> float:
    """Return when ``role``'s run of ``command`` ended, as a timestamp."""
    ended = role.finished.get(command)
    return ended.timestamp() if ended else float("-inf")


def _code_ran(data: _Data) -> str:
    roles = {_COORDINATOR: data.coordinator, **data.received.used}
    latest = {}
    for owner, role in roles.items():
        if role.ran:
            last = max(role.ran, key=lambda c, r=role: _ended(r, c))
            latest[owner] = role.ran[last]
    reference = latest.get(_COORDINATOR, {})
    rows, differ = [], []
    for owner in (_COORDINATOR, *data.sites, *_OTHERS):
        facts = latest.get(owner)
        if facts is None:
            rows.append([_literal(owner), "missing", "missing", "missing"])
            continue
        method = facts.get("install") or {}
        source = method.get("source") if isinstance(method, dict) else None
        installed = msg.REPORT_SOURCES.get(source, msg.REPORT_UNKNOWN)
        same = facts.get("code") == reference.get("code") and facts.get("code")
        rows.append(
            [
                _literal(owner),
                _literal(facts.get("release") or msg.REPORT_UNKNOWN),
                _flagged(_literal(installed), outside=source not in _system.RELEASED),
                _flagged(_code(_fingerprint(facts.get("code"))), outside=not same),
            ]
        )
        if facts.get("packages") != reference.get("packages"):
            differ.append(owner)
    packages = (
        msg.REPORT_PACKAGES_DIFFER(roles=listed(differ))
        if differ
        else msg.REPORT_PACKAGES_SAME
    )
    return "\n\n".join(
        [
            _table(
                "(auto, auto, auto, 1fr)",
                ["[Role]", "[pprl]", "[Installed from]", "[Code fingerprint]"],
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


# The report's sections that hold counts, each written from its data and cells.
_SECTIONS = {
    "select": _select,
    "clean": _clean,
    "hash": _hash,
    "link": _link,
    "pack": _pack,
    "merge": _merge,
    "merged": _merged,
}


def _overview(data: _Data, cells: _Cells) -> str:
    link = data.known.get("link", {}).get("linkage") or {}
    groups = [
        ("link", "linkage", "groups_by_sites", k)
        for k in link.get("groups_by_sites", {})
    ]
    several = [name for name in groups if int(name[-1]) > 1]
    merge = data.known.get("merge", {})
    people = [("merge", "people_by_sites", k) for k in merge.get("people_by_sites", {})]
    tables = data.known.get("recipient", {}).get("tables") or merge.get("merge")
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
        [
            "[Patients in the merged dataset]",
            cells.count(cells.add((_OWN, "people"), people)) if people else "missing",
        ],
        [
            "[Tables in the merged dataset]",
            _number(len(tables)) if tables is not None else "missing",
        ],
    ]
    return _table("(auto, 1fr)", ["[Overview]", "[]"], rows)


def _write_sections(data: _Data, cells: _Cells) -> dict[str, str]:
    """Write every section that holds counts, as Typst."""
    written = {"overview": _overview(data, cells)}
    for key, section in _SECTIONS.items():
        written[key] = section(data, cells)
    return written


def _summary(data: _Data) -> dict[str, str]:
    """Write the values of the block that opens the report."""
    received = data.received
    used = [_COORDINATOR, *(o for o in (*data.sites, *_OTHERS) if o in received.used)]
    return {
        "sites": _literal(", ".join(data.sites)),
        "used": _literal(", ".join(used)),
        "not_received": f"flag({_literal(', '.join(received.not_received))})"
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
    ``fingerprints`` gives each readable public key's fingerprint (see
    _locking.fingerprint), by its owner.
    """

    bundle_set: str | None
    fingerprints: dict[str, str]


def _saved_keys(folder: Path, owners: Iterable[str], coordinator: _Role) -> _Saved:
    """Read what ``folder``, the coordinator's workspace, tells (see _Saved).

    It reads the public keys of ``owners`` saved there, and the bundle set
    from ``coordinator``, what the coordinator's log holds.
    """
    from ._locking import fingerprint  # noqa: PLC0415 (loads cryptography)

    fingerprints = {}
    for owner in owners:
        path = folder / FILES["public_key"].named(owner)
        try:
            fingerprints[owner] = fingerprint(read(path, "public_key"))
        except OSError, PprlFileError:
            continue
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
    sites = sites_of(read_people(project))
    coordinator = _read_role(
        [read_text(path, errors="replace")]
        if (path := folder / log_name(Role.COORDINATOR)).is_file()
        else []
    )
    owners = [*sites, *_OTHERS]
    saved = _saved_keys(folder, owners, coordinator)
    received = _receipts(folder, owners, saved, marker.project)
    data = _Data(project, sites, _known(received.used), received, coordinator)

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
        **sections,
    }
    return Template(read_text(TEMPLATES / "report.typ")).substitute(values)


def write_report(marker: Marker, folder: Path) -> int:
    """Run ``pprl report``: write the final report, and return the exit code.

    It checks project.yml, then reads it, the coordinator's log and the
    receipts saved in the coordinator's workspace ``folder``, whose marker is
    ``marker``.
    """
    project = load_config(PROJECT_FILE, PROJECT_KEYS)
    if isinstance(project, int):
        return project
    ctx = ValidationContext()
    check_project(ctx, project)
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
