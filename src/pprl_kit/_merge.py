"""Run ``pprl merge``: combine linked records from several sites, one row per person.

``merge`` checks the config and every site's tables, then merges each
table. Each row carries the person key that pprl pack gave it, and rows
with the same person key, at any site, belong to the same person. Every
site's tables must have been packed with linkage files from the same run
of pprl link. Each site's tables file is locked to the merge agent's
public key. merge unlocks it with the merge agent's private key, and
decrypts its tables in memory, a chunk at a time, each time it reads them:
once to check them, and once to merge them. What it writes to disk as it
works is encrypted too. merge writes
the merged tables into one merged dataset file for the recipient, locked
to the recipient's public key, which is in the merge agent's bundle, and
signed with the merge agent's signing key.
A merge agent who is also the link agent held the sites' hashes, and must
not hold them with the sites' tables. pprl link deleted the hash files and
the link agent's private key, and merge stops if any of them is still in
the workspace.
When several sites' records belong to the same person, strategies resolve
the conflicts. A column's ``prefer`` lists strategies in order, each
comparing a column it names. A tie under one strategy goes to the next. A
column with ``same_row_as`` follows another, its lead: it takes its values
from the same rows.
Partitioned tables apply different rules for each partition value. The
rules are read, and their strategies defined, in _merge_rules, and checked
in _merge_checks.
"""

import math
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from . import _locking, _pprl_file, _wording
from . import _messages as msg
from ._inputs import (
    check_columns,
    check_id_column,
    check_output,
    check_pprl_input,
    check_sites,
    checked_key_file,
    opened_bundle,
)
from ._io import CHUNK_ROWS
from ._locking import Compressed
from ._merge_checks import TableFacts, check_table, check_tables
from ._merge_rules import (
    GROUP_COLUMN,
    SITE_COLUMN,
    Strategy,
    has_value,
    merged_columns,
    strategy_of,
    table_partitions,
)
from ._messages import Label
from ._pprl_file import PprlFileError, file_name, lineage_ids
from ._shared import PERSON_KEY, Role, present
from ._ui import (
    ValidationContext,
    advance,
    fact,
    fail,
    finish_progress,
    info_log,
    ok_user,
    step,
    stoppable,
)
from ._working import Buckets, working_files

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from ._locking import Unlocked
    from ._pprl_file import PprlFile
    from ._working import WorkingFiles


# ---------------------------------------------------------------------------
# The merge command
# ---------------------------------------------------------------------------


def merge(
    sites: list[str] | None = None,
    id_column: str | None = None,
    tables: dict | None = None,
    bundle: str | None = None,
    output: str | None = None,
    *,
    private_key: str | None = None,
    link_files: Sequence[str] = (),
    provenance: dict,
    data_folder: Path | str,
    output_folder: Path | str,
) -> int:
    """Merge linked records from multiple sites into one dataset.

    Unlock and read each site's packed tables. Resolve conflicts with the
    declared strategies, and write the merged tables, one per table, into
    the recipient's merged dataset file.

    Parameters
    ----------
    sites : list of str
        The sites, in tie-breaking order. Each site's tables are in the pprl
        file site_X.tables.pprl (in data_folder).
    id_column : str
        The project's `patient_id`. The merged tables use this name for each
        person's new id, which replaces the person key from the sites'
        tables.
    tables : dict
        Per-table merge configuration (primary keys and column rules).
    bundle : str
        Filename of the merge agent's bundle (in data_folder), which holds
        the recipient's public key.
    output : str
        Filename of the recipient's merged dataset file (in output_folder),
        locked to the recipient's public key.
    private_key : str
        Filename of the merge agent's private key file (in data_folder). It
        unlocks every site's tables file, which pprl pack locks to the merge
        agent's public key.
    link_files : list of str, optional
        For a merge agent who is also the link agent: the filenames of
        every site's hash file and of the link agent's private key (in
        data_folder). merge stops if any of them is there.
    provenance : dict
        The ``project`` and ``bundle_set`` that every file must belong to.

    Returns
    -------
    int
        0 on success, 1 on validation failure.
    """
    ctx = ValidationContext()
    check_sites(ctx, sites, msg.MERGE_SITES_NOT_LIST)
    id_ok = check_id_column(ctx, id_column)
    check_tables(ctx, tables, id_column if id_ok else None)
    out_path = check_output(ctx, Label.OUTPUT, "output", output, output_folder)
    _check_link_files_gone(ctx, link_files, data_folder)
    site_files = _site_files(ctx, sites, data_folder, provenance)
    _check_same_linkage(ctx, site_files)
    private_file = checked_key_file(
        ctx,
        Label.PRIVATE_KEY,
        private_key,
        data_folder,
        "private_key",
        check=_locking.check_signer,
        provenance=provenance,
    )
    key_file = opened_bundle(
        ctx,
        bundle,
        private_file,
        data_folder,
        provenance,
        role=Role.MERGE,
        check=_locking.check_public_key,
    )

    with working_files(output_folder) as working:
        unlocked = _unlocked_sites(ctx, site_files, private_file)
        if ctx.conclude():
            return 1
        # These are None only after a failure, which conclude has reported.
        id_column, tables, sites = present(id_column), present(tables), present(sites)
        output, out_path = present(output), present(out_path)
        key_file, private_file = present(key_file), present(private_file)
        site_files = _present(site_files)
        if set(unlocked) != set(site_files):  # Never, as with _present.
            raise AssertionError
        stoppable("merge", _rows_to_merge(unlocked, tables))

        # Find every person: each person key is one.
        sources = _Sources(unlocked, id_column)
        people: set[str] = set()
        scanned = _scanned_tables(tables, sources, people)
        if scanned is None:
            return 1

        # Give each person one new id, the same in every table.
        sources.person_ids = _merged_person_ids(people)

        info_log(msg.MERGE_SITE_ORDER(sites=_wording.listed(sites)))
        try:
            reports, compressed, by_sites = _merged_tables(
                tables, scanned, sources, sites, working
            )
        except _InconsistentError as problem:
            return fail(
                msg.MERGE_INCONSISTENT(table=problem.table, check=problem.check)
            )
        except PprlFileError as problem:  # A file changed after it was checked.
            return fail(str(problem))
        step(msg.STEP_WRITING_MERGED)
        _locking.write_merged(
            out_path,
            compressed,
            key_file,
            private_file,
            provenance=provenance,
            inputs=list(site_files.values()),
        )
    finish_progress()
    _report_merged(reports, output)
    fact("people_by_sites", by_sites)
    return 0


def _check_link_files_gone(
    ctx: ValidationContext, link_files: Sequence[str], data_folder: Path | str
) -> None:
    """Check that none of ``link_files`` is in ``data_folder`` (see ``merge``)."""
    folder = Path(data_folder)
    if left := [name for name in link_files if (folder / name).exists()]:
        ctx.fail(
            Label.HASH_FILES, msg.MERGE_LINK_FILES_LEFT(names=_wording.listed(left))
        )


def _site_files(
    ctx: ValidationContext,
    sites: object,
    data_folder: Path | str,
    provenance: dict,
) -> dict[str, PprlFile | None]:
    """Read and check each site's packed tables, keyed by site.

    Return the PprlFile, or None, for each site (see _check_site_file).
    """
    if not isinstance(sites, list):
        return {}
    return {
        site: _check_site_file(ctx, site, data_folder, provenance) for site in sites
    }


def _check_same_linkage(
    ctx: ValidationContext, site_files: dict[str, PprlFile | None]
) -> None:
    """Check that every site packed with linkage files from one run of pprl link.

    Each tables file's lineage holds its site's linkage file, and that file's
    lineage every site's hash file. The hash files must be the same in every
    tables file, and must be those of every site.
    """
    linked = {
        site: lineage_ids(site_file.header["inputs"], "hashes")
        for site, site_file in site_files.items()
        if site_file is not None
    }
    if not linked:
        return
    first, expected = next(iter(linked.items()))
    other = [
        site
        for site, hashes in linked.items()
        if hashes != expected or set(hashes) != set(site_files)
    ]
    if other:
        ctx.fail(
            Label.SITES,
            msg.MERGE_OTHER_LINKAGE(sites=_wording.listed(other), first=first),
        )


def _unlocked_sites(
    ctx: ValidationContext,
    site_files: dict[str, PprlFile | None],
    private_file: PprlFile | None,
) -> dict[str, Unlocked]:
    """Unlock each site's tables file with the merge agent's ``private_file``.

    A file that failed its own checks is not unlocked, and none is if the
    private key file failed its own. Return each site's unlocked tables, by
    site; ``ctx`` records each failure. The tables themselves are decrypted,
    and checked, only as they are read (see _scan).
    """
    unlocked: dict[str, Unlocked] = {}
    if private_file is None:  # Its own check failed, and ctx has the problem.
        return unlocked
    for site, site_file in site_files.items():
        if site_file is None:
            continue
        with ctx.attempt(Label.SITE_FILE(site=site), PprlFileError):
            unlocked[site] = _locking.unlock_for_agent(site_file, private_file)
    return unlocked


def _present(site_files: dict[str, PprlFile | None]) -> dict[str, PprlFile]:
    """Return ``site_files``, all of them read, once the checks have concluded."""
    present = {site: file for site, file in site_files.items() if file is not None}
    if len(present) != len(site_files):  # Never: a failure would have stopped the run.
        raise AssertionError
    return present


def _rows_to_merge(site_files: dict[str, Unlocked], tables: dict) -> int:
    """Count the table rows that merge reads, across every site."""
    return sum(
        rows
        for site_tables in site_files.values()
        for name, (rows, _columns) in site_tables.tables.items()
        if name in tables
    )


def _scanned_tables(
    tables: dict, sources: _Sources, people: set[str]
) -> dict[str, _Scanned] | None:
    """Read and check every table, one chunk at a time, before merging any.

    Add each row's person to ``people``. Return each table's _Scanned, keyed
    by name, or None if any table failed.
    """
    ctx = ValidationContext()
    step(msg.STEP_SCANNING, _rows_to_merge(sources.site_files, tables))
    scanned = {}
    for name, config in tables.items():
        found = _scan(ctx, name, config, sources, people)
        if found is not None:
            scanned[name] = found
    if ctx.conclude():
        return None
    return scanned


def _merged_tables(
    tables: dict,
    scanned: dict[str, _Scanned],
    sources: _Sources,
    sites: list[str],
    working: WorkingFiles,
) -> tuple[dict, dict[str, Compressed], dict]:
    """Merge every table, and compress it, into ``working`` files.

    Merge one bucket of people at a time (see _merge_in_buckets). Raise
    _InconsistentError if a table fails its check. Return what merging did
    and each compressed table, each keyed by table name, and how many people
    have rows from each number of sites, in any table (see _people_by_sites).
    """
    reports, compressed = {}, {}
    # Whether each person, by new id, has rows from each site, in any table.
    held = np.zeros((len(sources.person_ids) + 1, len(sites)), dtype=bool)
    # Each row counts twice: once as it goes into a bucket, and once as its
    # bucket is merged.
    step(msg.STEP_MERGING, 2 * sum(table.facts.rows for table in scanned.values()))
    for name, config in tables.items():
        reports[name], compressed[name] = _merge_in_buckets(
            name,
            config,
            scanned[name],
            sources,
            sites,
            working=working,
            held=held,
        )
    return reports, compressed, _people_by_sites(held[1:])


def _people_by_sites(held: np.ndarray) -> dict:
    """Count the people with rows from each number of sites, from 1 to every site.

    ``held`` has a row for each person and a column for each site, true
    where the site has rows for the person. Keys are the numbers as text.

    >>> _people_by_sites(np.array([[1, 0, 0], [1, 1, 0], [0, 1, 1]], dtype=bool))
    {'1': 1, '2': 2, '3': 0}
    """
    sites = held.shape[1]
    found = np.bincount(held.sum(axis=1), minlength=sites + 1)
    return {str(count): int(found[count]) for count in range(1, sites + 1)}


def _report_merged(reports: dict, written: str) -> None:
    """Report what merging each table did, and the file ``written``.

    See _log_report. Record the same, partition by partition, in the run's
    data line (see _facts).
    """
    for name, report in reports.items():
        _log_report(name, report)
    fact(
        "merge",
        {
            name: [
                {"partition": part_value, **_part_facts(part)}
                for part_value, part in report.items()
            ]
            for name, report in reports.items()
        },
    )
    ok_user(msg.WROTE_MERGED(name=written))


# A bucket holds about this many rows of a table, from all sites together.
# merge holds one bucket at a time, whatever the table's size.
BUCKET_ROWS = 1_000_000


class _InconsistentError(Exception):
    """Raised when a merged table fails merge's check of its own counts."""

    def __init__(self, table: str, check: str) -> None:
        super().__init__(table, check)
        self.table, self.check = table, check


@dataclass
class _Scanned:
    """A table that has been read and checked.

    It holds the table's facts, the columns of every site's rows together,
    and which primary-key columns hold only numbers. Rows are sorted by
    those columns numerically (see _sorted_by_key).
    """

    facts: TableFacts
    columns: list
    numeric: dict


@dataclass
class _Sources:
    """Where merge reads every site's rows, and which person each row belongs to.

    ``site_files`` holds each site's unlocked tables, by site. Each
    row belongs to the person its person key names. Once every table is
    scanned, it also holds each person's new id (see _merged_person_ids).
    """

    site_files: dict[str, Unlocked]
    id_column: str
    person_ids: dict = field(default_factory=dict)

    def people(self, rows: pd.DataFrame) -> pd.Series:
        """Name the person each of a table's ``rows`` belongs to: its person key."""
        return rows[self.id_column]

    def chunks(self, table_name: str) -> Iterator[pd.DataFrame]:
        """Read every site's rows of a table, one chunk at a time, site by site.

        Each chunk gets SITE_COLUMN, and its person key becomes the id column.
        """
        for site, site_file in self.site_files.items():
            for chunk in site_file.chunks(table_name, CHUNK_ROWS):
                yield chunk.rename(columns={PERSON_KEY: self.id_column}).assign(
                    **{SITE_COLUMN: site}
                )


def _site_columns(
    ctx: ValidationContext, table_name: str, sources: _Sources
) -> list[str] | None:
    """Return a table's columns, combined from every site's copy.

    The person key column becomes the id column. Return None if a site's table
    is missing or not as pack wrote it.
    """
    id_column = sources.id_column
    columns, ok = [], True
    for site, site_file in sources.site_files.items():
        names = {"table": table_name, "site": site}
        if table_name not in site_file.tables:
            ctx.fail(
                Label.TABLE_SITE(**names),
                msg.SITE_TABLE_MISSING(name=file_name("tables", site), **names),
            )
            ok = False
            continue
        _rows, described = site_file.tables[table_name]
        header = pd.DataFrame(columns=described)
        if not check_columns(
            ctx,
            Label.TABLE_SITE_COLUMNS(**names),
            header,
            (PERSON_KEY,),
            table_name,
        ):
            ok = False
            continue
        for name in header.columns:
            column = id_column if name == PERSON_KEY else name
            if column not in columns:
                columns.append(column)
    return columns if ok else None


def _scan(
    ctx: ValidationContext,
    table_name: str,
    config: dict,
    sources: _Sources,
    people: set[str],
) -> _Scanned | None:
    """Read and check every site's rows of a table, one chunk at a time.

    The rows are checked against the table's rules (see check_table), and
    each row's person is added to ``people``. Return a _Scanned, or None if
    a site's table is missing or not as pack wrote it.
    """
    id_column = sources.id_column
    columns = _site_columns(ctx, table_name, sources)
    if columns is None:
        return None
    columns.append(SITE_COLUMN)
    rules = config if isinstance(config, dict) else {}
    partition_by = rules.get("partition_by")
    if not isinstance(partition_by, str) or partition_by not in columns:
        partition_by = None
    facts = TableFacts(columns, config, partition_by)
    key = rules.get("primary_key")
    if not isinstance(key, list):
        key = []
    numeric = {c: True for c in key if c != id_column and c in columns}
    label = Label.TABLE(table=table_name)
    with ctx.attempt(label, _pprl_file.PprlFileError) as attempt:
        for chunk in sources.chunks(table_name):
            advance(len(chunk))
            facts.add(chunk)
            people.update(sources.people(chunk).unique())
            for column, so_far in numeric.items():
                numbers = pd.to_numeric(chunk[column], errors="coerce").notna()
                numeric[column] = so_far and bool(numbers.all())
    if attempt.failed:
        return None
    check_table(ctx, table_name, config, id_column, facts=facts)
    return _Scanned(facts, columns, numeric)


def _merge_in_buckets(
    table_name: str,
    config: dict,
    scanned: _Scanned,
    sources: _Sources,
    sites: list[str],
    *,
    working: WorkingFiles,
    held: np.ndarray,
) -> tuple[dict[str | None, PartCounts], Compressed]:
    """Merge a table, and compress it, one bucket of people at a time.

    Return what merging did (see merge_table) and the merged table. Mark,
    in ``held``, each site that has rows for each person (see _merged_tables).

    Every site's rows are written into buckets of ``working`` files. Each bucket
    covers a range of new person ids, so all of a person's rows land in one
    bucket. Each bucket is merged the same way the whole table would be,
    checked (see inconsistency), sorted by primary key, and appended after
    the previous bucket. Since the person id is the first column of the
    primary key, the rows come out in the same order as for the whole table.
    A table whose primary key starts with another column is merged as a
    single bucket.
    """
    id_column, primary_key = sources.id_column, config["primary_key"]
    count = 1
    if primary_key[0] == id_column:
        count = max(1, math.ceil(scanned.facts.rows / BUCKET_ROWS))
    stored = [c for c in scanned.columns if c != id_column] + [GROUP_COLUMN]
    buckets = Buckets(working, count, stored)
    people = len(sources.person_ids)
    site_of = {site: place for place, site in enumerate(sites)}
    for chunk in sources.chunks(table_name):
        ids = sources.people(chunk).map(sources.person_ids)
        rows = chunk.reindex(columns=stored[:-1]).assign(
            **{GROUP_COLUMN: ids.to_numpy()}
        )
        numbers = ids.astype(int)
        at_site = chunk[SITE_COLUMN].map(site_of).to_numpy(dtype=np.int64)
        held[numbers.to_numpy(), at_site] = True
        buckets.append(rows, (numbers - 1) * count // people)
        advance(len(chunk))

    report = {}
    numeric = {id_column: True, **scanned.numeric}

    def merged(df: pd.DataFrame) -> pd.DataFrame:
        advance(len(df))
        result, found = merge_table(df, config, sites, id_column)
        check = inconsistency(result, primary_key, found)
        if check:
            raise _InconsistentError(table_name, check)
        for part, counts in found.items():
            report.setdefault(part, PartCounts()).add(counts)
        return _sorted_by_key(result, primary_key, numeric)

    if "columns" in config:
        rules = [config["columns"]]
    else:
        rules = [
            spec["columns"]
            for value, spec in table_partitions(config).items()
            if value in scanned.facts.values  # noqa: PD011 (a set, not pandas)
        ]
    columns = merged_columns(primary_key, rules)
    file = working.new()
    with _locking.compressing(file) as write:
        rows = buckets.spool(write, columns, merged)
    return report, Compressed(file, rows, columns)


def inconsistency(
    result: pd.DataFrame, primary_key: list[str], report: dict[str | None, PartCounts]
) -> str | None:
    """Describe what is wrong with a merged table, using merge's own counts.

    Return None if nothing is wrong. The counts are in PartCounts. Each check
    must hold whatever the data, so a failure means a fault in pprl. The
    checks are:

    - Each primary key appears once.
    - No more rows come out than went in.
    - For each column, the rows that differed, and the rows with no value,
      are each no more than the number of rows.
    - The values not kept are no more than the rows merged into others,
      since each merged row keeps one of its values if it has one. For a
      column that follows another, the limit also includes the rows with no value,
      because none of their values are kept.
    - Every row that differed has a recorded decision.
    """
    if len(result.columns) and result.duplicated(primary_key).any():
        return msg.MERGE_CHECKS["key"]()
    for part in report.values():
        if part.rows_out > part.rows_in:
            return msg.MERGE_CHECKS["rows"]()
        for column, counts in part.columns.items():
            merged_away = part.rows_in - part.rows_out
            if counts.lead is not None:
                merged_away += counts.empty
            for check, broken in (
                ("conflicts", counts.conflicts > part.rows_out),
                ("changed", counts.changed > merged_away),
                ("empty", counts.empty > part.rows_out),
                (
                    "decided",
                    counts.lead is None
                    and sum(counts.decided.values()) != counts.conflicts,
                ),
            ):
                if broken:
                    return msg.MERGE_CHECKS[check](column=column)
    return None


def _described(criterion: tuple[str, str | None]) -> str:
    """Describe what decided a conflict: a strategy, on a column or not."""
    strategy, column = criterion
    if strategy == BY_SITES:
        return msg.MERGE_BY_SITES
    if column is None:
        return strategy
    return msg.MERGE_BY_STRATEGY(strategy=strategy, column=column)


def _how(counts: ColumnCounts) -> str:
    """Describe, in brackets, what decided a column's rows where the sites differed."""
    if not counts.conflicts:
        return ""
    if counts.lead is not None:
        return f" ({msg.MERGE_SAME_ROW(lead=counts.lead)})"
    decided = sorted(counts.decided.items(), key=lambda item: -item[1])
    return (
        " ("
        + _wording.listed(
            msg.MERGE_DECIDED(count=count, criterion=_described(criterion))
            for criterion, count in decided
        )
        + ")"
    )


def _part_facts(part: PartCounts) -> dict:
    """Write a table's or partition's counts for the run's data line."""
    return {
        "rows_in": part.rows_in,
        "rows_out": part.rows_out,
        "rows_by_site": part.rows_by_site,
        "people": part.people,
        "people_by_site": part.people_by_site,
        "several_sites": part.several_sites,
        "columns": {
            column: {
                "conflicts": counts.conflicts,
                "changed": counts.changed,
                "empty": counts.empty,
                "decided": [
                    [strategy, on, count]
                    for (strategy, on), count in counts.decided.items()
                ],
            }
            for column, counts in part.columns.items()
        },
    }


def _log_report(table_name: str, report: dict[str | None, PartCounts]) -> None:
    """Log what merging a table did, column by column, across its partitions."""
    total = PartCounts()
    for part in report.values():
        total.add(part)
    info_log(
        msg.MERGE_TABLE_REPORT(
            table=table_name, rows_in=total.rows_in, rows_out=total.rows_out
        )
    )
    for column, counts in total.columns.items():
        info_log(
            msg.MERGE_COLUMN_REPORT(
                column=column,
                conflicts=counts.conflicts,
                how=_how(counts),
                changed=counts.changed,
                empty=counts.empty,
            )
        )


def _check_site_file(
    ctx: ValidationContext,
    site: str,
    data_folder: Path | str,
    provenance: dict,
) -> PprlFile | None:
    """Check a site's packed tables. Return the PprlFile, or None.

    The file must be complete, belong to this project and bundle set, and be
    the site's.
    """
    return check_pprl_input(
        ctx,
        Label.SITE_FILE(site=site),
        file_name("tables", site),
        data_folder,
        "tables",
        provenance=provenance,
        site=site,
        lazy=True,
    )


def _merged_person_ids(people: set[str]) -> dict[str, str]:
    """Map each person to the id they have in every merged table.

    The people are every person key in the sites' tables. The ids are a
    random shuffle of 1 to M, drawn from the operating system's randomness,
    so they reveal nothing about the sites or their person keys.
    """
    ordered = sorted(people)
    ids = secrets.SystemRandom().sample(range(1, len(ordered) + 1), len(ordered))
    return dict(zip(ordered, map(str, ids), strict=True))


def _sorted_by_key(
    result: pd.DataFrame, primary_key: list[str], numeric: dict[str, bool]
) -> pd.DataFrame:
    """Sort rows by primary key, comparing numeric columns as numbers.

    ``numeric`` says which columns hold only numbers in the whole table, not
    just in this bucket.
    """
    sort_cols = [c for c in primary_key if c in result.columns]
    keys = {
        col: pd.to_numeric(result[col], errors="coerce")
        if numeric[col]
        else result[col]
        for col in sort_cols
    }
    order = pd.DataFrame(keys).sort_values(sort_cols, kind="stable").index
    return result.loc[order].reset_index(drop=True)


# ---------------------------------------------------------------------------
# Merging one table
# ---------------------------------------------------------------------------


def _criteria(prefer: list) -> list[tuple[Strategy, dict]]:
    """Return ``prefer`` as ``(strategy, settings)`` pairs, in order.

    Each strategy is one of _merge_rules.STRATEGIES.
    """
    return list(map(strategy_of, prefer))


# What decided a merged row's value when the sites' values differed: either
# the strategy's position in its prefer, or the order of the sites.
BY_SITES = "sites"


def _winners(
    df: pd.DataFrame,
    groups: pd.Series,
    column: str,
    criteria: list[tuple[Strategy, dict]],
    site_order: list[str],
) -> tuple[pd.Series, pd.Series]:
    """Find the row whose ``column`` value wins in each group, and why.

    ``groups`` gives each row's group number. Return two Series, keyed by
    group. The first gives the index label of each group's winning row; a
    group with no values at all has none. The second says, for each group
    whose values differ, what decided it (see BY_SITES).

    Only rows with a value in ``column`` take part. Each strategy in turn
    keeps the rows it ranks highest, in every group at once, so a tie under
    one strategy goes to the next. Rows that a strategy cannot rank at all
    stay tied. A tie under every strategy goes to the first site in
    ``site_order``, then to the first row.
    """
    filled = has_value(df[column])
    rows, keys = df[filled], groups[filled]
    differ = rows[column].groupby(keys).nunique() > 1  # noqa: PD101 (per group)
    decided = pd.Series(BY_SITES, index=differ.index[differ], dtype=object)
    for position, (strategy, settings) in enumerate(criteria):
        ranks = strategy.ranks(rows, settings, site_order)
        best = ranks.groupby(keys).transform("max")
        kept = best.isna() | (ranks == best)
        rows, keys = rows[kept], keys[kept]
        agreed = rows[column].groupby(keys).nunique() == 1  # noqa: PD101 (per group)
        settled = agreed.index[agreed].intersection(decided.index)
        settled = settled[decided[settled] == BY_SITES]
        decided[settled] = position
    order = pd.DataFrame(
        {
            "group": keys.to_numpy(),
            "site": rows[SITE_COLUMN].map({s: i for i, s in enumerate(site_order)}),
            "position": range(len(rows)),
        },
        index=rows.index,
    ).sort_values(["group", "site", "position"], kind="stable")
    first = ~order["group"].duplicated()
    winners = pd.Series(order.index[first], index=order["group"][first].to_numpy())
    return winners, decided


def _lead_rules(column_config: dict) -> dict:
    """List the columns that have ``prefer``, each with the columns that follow it."""
    return {
        name: {
            "criteria": _criteria(spec["prefer"]),
            "followers": [
                f for f, fs in column_config.items() if fs.get("same_row_as") == name
            ],
        }
        for name, spec in column_config.items()
        if "prefer" in spec
    }


@dataclass
class ColumnCounts:
    """What merging decided for one column of a table or partition.

    - ``conflicts``: merged rows whose sites had different values.
    - ``changed``: sites' values that differ from the merged row's value.
    - ``empty``: merged rows with no value.
    - ``decided``: for a column with prefer, how many conflicts each
      criterion decided, keyed by (strategy, the column it ranks by or None).
      The order of the sites is (BY_SITES, None).
    - ``lead``: for a column that follows another, the column whose row its value
      comes from.
    """

    lead: str | None
    conflicts: int = 0
    changed: int = 0
    empty: int = 0
    decided: dict = field(default_factory=dict)

    def add(self, other: ColumnCounts) -> None:
        """Add the counts from ``other``, the same column in another partition."""
        self.conflicts += other.conflicts
        self.changed += other.changed
        self.empty += other.empty
        for reason, count in other.decided.items():
            self.decided[reason] = self.decided.get(reason, 0) + count


@dataclass
class PartCounts:
    """What merging one table, or one partition of it, did.

    It holds the rows read and written, and each column's counts. It also
    holds each site's rows (``rows_by_site``), the people with rows
    (``people``), each site's people with rows (``people_by_site``), and
    the people with rows from two or more sites (``several_sites``).

    The counts of people add up across buckets, which hold different
    people, but not across partitions, which may hold the same people.
    """

    rows_in: int = 0
    rows_out: int = 0
    columns: dict = field(default_factory=dict)
    rows_by_site: dict = field(default_factory=dict)
    people: int = 0
    people_by_site: dict = field(default_factory=dict)
    several_sites: int = 0

    def add(self, other: PartCounts) -> None:
        """Add the counts from ``other``.

        ``other`` covers another bucket of the same rows, or another partition.
        """
        self.rows_in += other.rows_in
        self.rows_out += other.rows_out
        for column, counts in other.columns.items():
            self.columns.setdefault(column, ColumnCounts(counts.lead)).add(counts)
        for mine, theirs in (
            (self.rows_by_site, other.rows_by_site),
            (self.people_by_site, other.people_by_site),
        ):
            for site, count in theirs.items():
                mine[site] = mine.get(site, 0) + count
        self.people += other.people
        self.several_sites += other.several_sites


def _criterion(
    position: object, criteria: Sequence[tuple[Strategy, dict]]
) -> tuple[str, str | None]:
    """Name what decided a conflict, as (strategy, the column it ranks by or None).

    That is a strategy in ``criteria``, given by its position, or the order
    of the sites, (BY_SITES, None).
    """
    if not isinstance(position, int):  # BY_SITES
        return BY_SITES, None
    strategy, settings = criteria[position]
    if "column" not in strategy.settings:
        return strategy.name, None
    return strategy.name, settings["column"]


def _counted(
    df: pd.DataFrame,
    groups: pd.Series,
    column: str,
    merged: pd.Series,
    lead: str | None,
    *,
    decided: pd.Series | None = None,
    criteria: Sequence[tuple[Strategy, dict]] = (),
) -> ColumnCounts:
    """Count what merging one column did.

    The column's rule is ``criteria``, and ``decided`` records what decided
    each conflict. Alternatively, the column follows ``lead``.
    ``merged`` holds each group's value.
    """
    filled = has_value(df[column])
    values, keys = df.loc[filled, column], groups[filled].to_numpy()
    kept = merged.to_numpy()[keys]
    counts = ColumnCounts(
        lead=lead,
        conflicts=int((values.groupby(keys).nunique() > 1).sum()),  # noqa: PD101 (per group)
        changed=int((values.to_numpy() != kept).sum()),
        empty=int((merged == "").sum()),
    )
    if decided is not None:
        for position, count in decided.value_counts().items():
            counts.add(
                ColumnCounts(None, decided={_criterion(position, criteria): count})
            )
    return counts


def _site_counts(df: pd.DataFrame, site_order: list[str]) -> PartCounts:
    """Count the rows in ``df`` and the people they belong to, site by site.

    ``df`` holds every site's rows, with GROUP_COLUMN and SITE_COLUMN. Every
    site in ``site_order`` is counted, even one with no rows.
    """
    rows = df[SITE_COLUMN].value_counts()
    held = df[[GROUP_COLUMN, SITE_COLUMN]].drop_duplicates()
    people = held[SITE_COLUMN].value_counts()
    sites_each = held[GROUP_COLUMN].value_counts()
    return PartCounts(
        rows_in=len(df),
        rows_by_site={site: int(rows.get(site, 0)) for site in site_order},
        people=len(sites_each),
        people_by_site={site: int(people.get(site, 0)) for site in site_order},
        several_sites=int((sites_each > 1).sum()),
    )


def merge_table(
    df: pd.DataFrame, table_config: dict, site_order: list[str], id_column: str
) -> tuple[pd.DataFrame, dict[str | None, PartCounts]]:
    """Merge a single table's combined rows from every site.

    ``check_table`` has already checked the data and config.

    Parameters
    ----------
    df : DataFrame
        Every site's rows, with GROUP_COLUMN and SITE_COLUMN.
    table_config : dict
        The table's merge rules, from the bundle.
    site_order : list[str]
        The sites, in tie-breaking order.
    id_column : str
        The id column of the primary key, whose values are GROUP_COLUMN's.

    Returns
    -------
    DataFrame
        Merged output.
    dict
        What merging did (a PartCounts). For an unpartitioned table, the key
        is None. Otherwise there is one entry for each partition value that
        has rows.
    """
    primary_key = table_config["primary_key"]
    report = {}
    if "columns" in table_config:
        column_config = table_config["columns"]
        result, report[None] = _merge_simple_table(
            df, column_config, primary_key, site_order, id_column
        )
        return result, report

    partition_by = table_config["partition_by"]
    partition_results = []
    for partition_value, partition_spec in table_partitions(table_config).items():
        partition_df = df[df[partition_by] == partition_value]
        if len(partition_df) == 0:
            continue
        column_config = partition_spec["columns"]
        result, report[partition_value] = _merge_simple_table(
            partition_df, column_config, primary_key, site_order, id_column
        )
        partition_results.append(result)
    if not partition_results:
        return pd.DataFrame(), report
    return pd.concat(partition_results, ignore_index=True), report


def _merge_simple_table(
    df: pd.DataFrame,
    column_config: dict,
    primary_key: list[str],
    site_order: list[str],
    id_column: str,
) -> tuple[pd.DataFrame, PartCounts]:
    """Merge a table, or one partition of it, with one set of column rules.

    Return the merged rows, one per primary-key value, in the order each
    value first appears. Also return what merging did (a PartCounts).
    """
    group_cols = [GROUP_COLUMN if c == id_column else c for c in primary_key]
    groups = df.groupby(group_cols, sort=False).ngroup()
    result = df.loc[~groups.duplicated(), group_cols].reset_index(drop=True)
    counts = _site_counts(df, site_order)
    counts.rows_out = len(result)

    for lead, rule in _lead_rules(column_config).items():
        winners, decided = _winners(df, groups, lead, rule["criteria"], site_order)
        for column in (lead, *rule["followers"]):
            if "drop" in column_config[column]:
                continue
            merged = pd.Series("", index=result.index, dtype=object)
            merged[winners.index] = df.loc[winners.to_numpy(), column].to_numpy()
            result[column] = merged
            if column == lead:
                found = _counted(
                    df,
                    groups,
                    column,
                    merged,
                    None,
                    decided=decided,
                    criteria=rule["criteria"],
                )
            else:
                found = _counted(df, groups, column, merged, lead)
            counts.columns[column] = found

    result = result.rename(columns={GROUP_COLUMN: id_column})
    columns = merged_columns(primary_key, [column_config])
    return result[[c for c in columns if c in result.columns]], counts
