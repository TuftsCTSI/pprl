"""Run ``pprl select``: keep the rows of a site's tables that are in the study.

The site participant exports each table the project merges into the
workspace's ``tables/`` folder, keyed by the site's own id. select is the
site's first command. It keeps only the rows that the project's rules keep,
and writes them to one pprl file, which stays in the workspace. pprl clean
then prepares only the patients those rows belong to, so no other patient
is hashed. pprl pack later packs the rows that select kept.

* If a table is missing, is not a well-formed table, or lacks an expected
  column, select stops and writes nothing.
* select ignores any other column, so that a site's export can gain one. It
  names those columns, and writes none of their values.
* select also stops if any row's id is blank or has spaces around it. Ids
  are compared exactly as they are written, here and in pprl clean, so
  select never repairs one. The message names the row numbers.
* select also stops if two kept rows share a primary key, or if a kept row
  lacks what merge will need (see _rules.requirements): a value in every
  primary key column, and a number, a date or a listed value where merge
  compares them. Merge would otherwise find this only after the sites have
  hashed, linked and sent their tables. The messages name the row numbers.
* select also stops if no table has a row to keep.
* One problem hides no other. select checks every row it can read of every
  table with the expected columns, even if the table has another problem.
  The rows it can't read can only make found_in keep fewer rows, so each
  problem it reports is real. A table is skipped only if it, or a table its
  rules look in, can't be read or lacks a column.
* Each table's rules are applied in order, and select reports how many rows
  each rule left out. Rows that are left out are not written anywhere.
* A censored column is emptied in every kept row.

A table can be far larger than memory (tens of millions of rows), so select
never holds a whole table in memory. It reads each table in chunks, checks
it, and writes its rows into encrypted buckets on disk, inside the
workspace. Each bucket holds the same subset of patients in every table. select then
applies the rules one bucket at a time, starting with the tables that other
rules look in. It writes the kept rows one bucket
at a time.

The file's first member lists, by id, the patients of every kept row
(``Member.COHORT``). Clean reads this member. Then comes each table, in the
bundle's order.
"""

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import pandas as pd

from . import _messages as msg
from . import _pprl_file, _wording
from ._inputs import (
    badly_written,
    check_columns,
    check_id_column,
    check_output,
    ignored_columns,
    log_csv,
    note_ignored_columns,
)
from ._io import (
    FIRST_DATA_ROW,
    csv_chunks,
    display_name,
    spreadsheet_rows,
)
from ._messages import Label
from ._rules import (
    bucket_keys,
    check_site_tables,
    described,
    in_order,
    kept,
    looked_in,
    repeats_key,
    requirements,
)
from ._shared import Member, present
from ._ui import (
    ValidationContext,
    add_work,
    advance,
    fact,
    finish_progress,
    info_log,
    note_user,
    ok_user,
    show,
    step,
    stoppable,
)
from ._working import Buckets, working_files

if TYPE_CHECKING:
    import numpy as np

    from ._pprl_file import Spooled
    from ._rules import Requirement
    from ._working import WorkingFile, WorkingFiles

# A bucket holds the rows from about this many bytes of the largest table's
# export. That is roughly a million rows, or a few hundred MB once read.
BUCKET_BYTES = 64 * 1024**2
# The bucket column that holds each row's row number in the export.
_ROW = "__row__"
# Matches a byte that could not be read as UTF-8, as csv_chunks writes it. A
# value that holds one can't be compared with a list.
_ESCAPE = r"\\x[0-9a-f]{2}"


def _report(exported: dict[str, _Table]) -> None:
    """Show, for each table, the columns ignored, and the rows kept and left out.

    Log the censored columns.
    """
    for name, table in exported.items():
        note_ignored_columns(table.path, table.ignored)
        note_user(
            msg.SELECT_TABLE_REPORT(
                table=name, kept=table.kept_buckets.rows, rows=table.rows
            )
        )
        for rule, left_out in zip(table.settings["keep"], table.left_out, strict=True):
            show(msg.SELECT_RULE_REPORT(count=left_out, rule=described(rule)))
        if table.settings["censor"]:
            info_log(
                msg.SELECT_CENSORED(columns=_wording.listed(table.settings["censor"]))
            )


def _read_tables(
    ctx: ValidationContext,
    tables: dict,
    exports: str,
    data_folder: Path | str,
    *,
    id_column: str,
    working: WorkingFiles,
) -> tuple[dict[str, _Table], int]:
    """Read each of the site's tables into buckets.

    Return the _Tables by name, and the number of buckets each table's rows
    go into.
    """
    size = sum(_export_sizes(tables, exports, data_folder))
    stoppable("select", size)
    add_work(size)
    count = _bucket_count(tables, exports, data_folder)
    exported = {}
    for name, settings in tables.items():
        table = _read_table(
            ctx,
            name,
            settings,
            exports,
            data_folder,
            id_column=id_column,
            count=count,
            working=working,
        )
        if table is not None:
            exported[name] = table
    return exported, count


def _selected(
    ctx: ValidationContext,
    tables: dict,
    exported: dict[str, _Table],
    *,
    id_column: str,
    count: int,
) -> set[str]:
    """Apply every table's rules in order and check its kept rows. Return the cohort.

    Skip a table that is not in ``exported``, and any whose rules look in a
    skipped table.
    """
    cohort: set[str] = set()
    selected = set()
    step(msg.STEP_SELECTING, count * len(tables))
    for name in in_order(tables):
        if name in exported and looked_in({name: tables[name]}) <= selected:
            _select(exported, name, id_column, cohort)
            selected.add(name)
    for name, table in exported.items():
        if name in selected:
            _check_kept(ctx, name, table)
    return cohort


def select(
    tables: dict | None = None,
    id_column: str | None = None,
    exports: str | None = None,
    output: str | None = None,
    *,
    provenance: dict,
    data_folder: Path | str,
    output_folder: Path | str,
) -> int:
    """Write the rows of a site's tables that the project's rules keep.

    Parameters
    ----------
    tables : dict
        Each table's columns, primary key and rules, from the bundle.
    id_column : str
        The name of the site's id column (the project's `patient_id`).
    exports : str
        The folder of the site's tables, each <table>.csv (in data_folder).
    output : str
        Filename of the pprl file to write the rows kept to (in
        output_folder).
    provenance : dict
        The ``project``, ``bundle_set`` and ``site`` the file is for.

    Returns
    -------
    int
        0 on success, 1 on validation failure.
    """
    ctx = ValidationContext()
    id_ok = check_id_column(ctx, id_column)
    tables_ok = check_site_tables(ctx, tables, id_column if id_ok else None)
    out_path = check_output(ctx, Label.OUTPUT_FILE, "output", output, output_folder)
    with working_files(output_folder) as working:
        exported: dict[str, _Table] = {}
        cohort: set[str] = set()
        if tables_ok and id_ok:
            # check_site_tables and check_id_column have found these usable,
            # and exports is a fixed name.
            tables, id_column = present(tables), present(id_column)
            exports = present(exports)
            exported, count = _read_tables(
                ctx, tables, exports, data_folder, id_column=id_column, working=working
            )
            cohort = _selected(ctx, tables, exported, id_column=id_column, count=count)
            if not cohort and not ctx.has_failures:
                finish_progress()
                _report(exported)
                ctx.fail(Label.TABLES, msg.SELECT_NOTHING_KEPT())
        if ctx.conclude():
            return 1
        # These are None only after a failure, which conclude has reported.
        out_path, id_column = present(out_path), present(id_column)

        step(
            msg.STEP_WRITING_SELECTED,
            sum(t.kept_buckets.rows for t in exported.values()),
        )
        members: dict[str, pd.DataFrame | Spooled] = {
            Member.COHORT: pd.DataFrame({id_column: sorted(cohort)}, dtype=str)
        }
        members |= {
            name: _spooled(table, working.new()) for name, table in exported.items()
        }
        step(msg.STEP_WRITING_SELECTED)
        _pprl_file.write(
            out_path,
            "selected",
            members,
            provenance=provenance,
        )
    finish_progress()
    _report(exported)
    _record(exported, len(cohort))
    ok_user(msg.WROTE_SELECTED(output=display_name(out_path)))
    return 0


def _record(exported: dict[str, _Table], cohort: int) -> None:
    """Record what select counted in the run's data line (see _facts)."""
    fact(
        "select",
        {
            name: {
                "rows": table.rows,
                "kept": table.kept_buckets.rows,
                "left_out": list(table.left_out),
            }
            for name, table in exported.items()
        },
    )
    fact("cohort", cohort)


@dataclass
class _Table:
    """A table that has been read and checked, and then selected.

    It holds:

    - the export's path and the table's settings
    - its rows in buckets on disk, each with its row number in the export
    - the kept rows once selected, in buckets of their own
    - the export's columns that the project does not use
    - how many rows the export has, and how many each rule left out
    - the rows that repeat a primary key
    - what merge needs of the kept rows, each with the rows that lack it
    - whether every row of the export could be read
    """

    path: Path
    settings: dict
    buckets: Buckets
    kept_buckets: Buckets
    ignored: list[str] = field(default_factory=list)
    rows: int = 0
    left_out: list = field(default_factory=list)
    repeated: _wording.Some = field(default_factory=_wording.Some)
    unmet: list[tuple[Requirement, _wording.Some]] = field(default_factory=list)
    whole: bool = True


def _export_sizes(tables: dict, exports: str, data_folder: Path | str) -> list:
    """Return the size in bytes of each table export that exists."""
    return [
        path.stat().st_size
        for name in tables
        if (path := Path(data_folder) / exports / f"{name}.csv").is_file()
    ]


def _bucket_count(tables: dict, exports: str, data_folder: Path | str) -> int:
    """Count the buckets that every table's rows go into.

    There are enough buckets for the largest export to fit in BUCKET_BYTES
    per bucket.
    """
    sizes = _export_sizes(tables, exports, data_folder)
    return max(1, math.ceil(max(sizes, default=0) / BUCKET_BYTES))


def bucket_of(ids: pd.Series, count: int) -> np.ndarray:
    """Find the bucket, out of ``count`` buckets, for each of ``ids``.

    ``ids`` is a Series of strings. Every row of a patient goes into the same
    bucket, in every table.
    """
    # pandas' type stubs leave pd.util untyped.
    hashes = pd.util.hash_array(ids.to_numpy(dtype=object))  # ty: ignore[call-non-callable]
    return hashes % count


def _read_table(
    ctx: ValidationContext,
    name: str,
    settings: dict,
    exports: str,
    data_folder: Path | str,
    *,
    id_column: str,
    count: int,
    working: WorkingFiles,
) -> _Table | None:
    """Read a site's table ``name`` one chunk at a time, and return a _Table or None.

    The table must have every expected column, and every id must be
    written as badly_written requires. As rows are read, they are written
    into buckets in ``working``, each with its row number.

    Record every problem in ``ctx``. Return None only if the rows can't be
    checked further: if the table can't be read, or lacks a column.
    """
    label = Label.TABLE(table=name)
    path = Path(data_folder) / exports / f"{name}.csv"
    if not path.is_file():
        ctx.fail(
            label,
            msg.SELECT_TABLE_MISSING(name=f"{exports}/{name}.csv", folder=exports),
        )
        return None
    columns = settings["columns"]
    table = _Table(
        path,
        settings,
        Buckets(working, count, [_ROW, *columns]),
        Buckets(working, count, columns),
    )
    header, has_columns = None, False
    bad_ids = _wording.Some()
    with ctx.attempt(label, ValueError) as attempt:
        for chunk in csv_chunks(path, needed=columns, on_read=advance):
            if header is None:
                header = chunk.columns
                table.ignored = ignored_columns(header, columns)
                has_columns = check_columns(
                    ctx,
                    Label.TABLE_COLUMNS(table=name),
                    chunk,
                    columns,
                    path,
                )
            table.rows += len(chunk)
            if id_column in chunk.columns:
                bad = badly_written(chunk[id_column])
                bad_ids.extend(spreadsheet_rows(chunk.index[bad]))
            if has_columns:
                rows = (
                    chunk[columns]
                    .set_axis(chunk.index + FIRST_DATA_ROW)
                    .reset_index(names=_ROW)
                )
                table.buckets.append(rows, bucket_of(rows[id_column], count))
        if header is None:  # Never: csv_chunks yields at least one chunk.
            raise AssertionError
        log_csv(path, table.rows, len(header))
    if len(bad_ids):
        ctx.fail(
            label,
            msg.EXPORT_IDS_INVALID(
                name=display_name(path),
                column=id_column,
                count=len(bad_ids),
                rows=bad_ids,
                command="select",
            ),
        )
    table.whole = not attempt.failed
    return table if has_columns else None


def _select(
    exported: dict[str, _Table], name: str, id_column: str, cohort: set[str]
) -> None:
    """Apply the rules of the table ``name`` to its rows, one bucket at a time.

    Every table that these rules look in must already be selected. Write the
    kept rows to buckets of their own. Count what each rule left out, and note
    the rows that repeat a primary key or lack what merge needs. Add the
    kept rows' patients to ``cohort``.
    """
    table = exported[name]
    settings = table.settings
    table.left_out = [0] * len(settings["keep"])
    table.unmet = [
        (requirement, _wording.Some())
        for requirement in requirements(settings)
        if requirement.column != id_column  # Already checked in every row
    ]
    kept_buckets = {other: t.kept_buckets for other, t in exported.items()}
    for b, bucket in enumerate(table.buckets):
        rows = bucket
        keys = bucket_keys(kept_buckets, b)
        for n, rule in enumerate(settings["keep"]):
            meets = kept(rule, rows, keys)
            table.left_out[n] += int((~meets).sum())
            rows = rows[meets]
        for column in settings["censor"]:
            rows[column] = ""
        _note_rows(table.repeated, rows, repeats_key(settings, rows))
        for requirement, found in table.unmet:
            bad = requirement.bad(rows)
            if requirement.listed and not table.whole:
                bad &= ~rows[requirement.column].str.contains(_ESCAPE)
            _note_rows(found, rows, bad)
        cohort.update(rows[id_column])
        table.kept_buckets.append(rows, b)
        advance()


def _note_rows(found: _wording.Some, rows: pd.DataFrame, bad: pd.Series) -> None:
    """Add to ``found`` the numbers, in the export, of the ``rows`` that are ``bad``."""
    found.extend(sorted(rows.loc[bad, _ROW].astype(int)))


def _check_kept(ctx: ValidationContext, name: str, table: _Table) -> None:
    """Check the rows select kept from a table.

    Each must have a primary key of its own, and what merge needs of it.
    """
    label = Label.TABLE_KEY(table=name)
    columns = _wording.listed(table.settings["primary_key"])
    if len(table.repeated):
        ctx.fail(
            label,
            msg.SELECT_KEY_REPEATED(
                count=len(table.repeated),
                name=display_name(table.path),
                columns=columns,
                rows=table.repeated,
            ),
        )
    for requirement, found in table.unmet:
        if len(found):
            ctx.fail(
                Label.TABLE(table=name),
                requirement.problem(display_name(table.path), found),
            )


def _spooled(table: _Table, file: WorkingFile) -> Spooled:
    """Write a table's kept rows to ``file``, as the selected file's member.

    The rows are read from the table's buckets, one bucket at a time.
    """
    rows = table.kept_buckets.spool(file.write, on_rows=advance)
    return _pprl_file.Spooled(file, rows, table.settings["columns"])
