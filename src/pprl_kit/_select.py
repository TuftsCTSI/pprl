"""Keep the rows of a site's tables that are in the study, for ``pprl hash``.

The site participant exports each table the project merges into the
workspace's ``tables/`` folder, keyed by the site's own id. pprl hash first
selects: it keeps only the rows that the project's rules keep. The patients
of those rows are the study's, and only they are hashed. The kept rows stay
in the workspace, in the file that pprl pack reads.

* If a table is missing, is not a well-formed table, or lacks an expected
  column, nothing is written.
* Any other column is ignored, so that a site's export can gain one. Its
  name is shown, and none of its values is written.
* Every row's id must be written without blanks or spaces around it. Ids
  are compared exactly as they are written, here and in the patient file,
  so none is ever repaired. The message names the row numbers.
* Two kept rows may not share a primary key, and a kept row must have what
  merge will need (see _rules.requirements): a value in every primary key
  column, and a number, a date or a listed value where merge compares them.
  Merge would otherwise find this only after the sites have hashed, linked
  and sent their tables. The messages name the row numbers.
* At least one table must have a row to keep.
* One problem hides no other. Every row that can be read is checked, in
  every table with the expected columns, even if the table has another
  problem. The rows that can't be read can only make found_in keep fewer
  rows, so each problem reported is real. A table is skipped only if it, or
  a table its rules look in, can't be read or lacks a column.
* Each table's rules are applied in order, and the summary says how many
  rows each rule left out. Rows that are left out are not written anywhere.

A table can be far larger than memory (tens of millions of rows), so no
whole table is ever held in memory. Each table is read in chunks, checked,
and written into encrypted buckets on disk, inside the workspace. Each
bucket holds the same subset of patients in every table. The rules are then
applied one bucket at a time, starting with the tables that other rules
look in, and the kept rows are written to buckets of their own.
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
from ._shared import present
from ._ui import (
    ValidationContext,
    add_work,
    advance,
    fact,
    note_user,
    show,
    step,
)
from ._working import Buckets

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


@dataclass
class Selection:
    """The rows kept from each of a site's tables, and the study's patients.

    ``tables`` holds every table that could be read, by name. ``cohort``
    holds the site ids of the patients of the kept rows. ``complete`` tells
    whether every table was read and its rules applied, so that what each
    rule left out is known.
    """

    tables: dict[str, _Table]
    cohort: set[str]
    complete: bool


def select(
    ctx: ValidationContext,
    tables: dict | None,
    id_column: str | None,
    exports: str,
    data_folder: Path | str,
    *,
    working: WorkingFiles,
) -> Selection | None:
    """Check a site's tables, and keep the rows that the project's rules keep.

    ``tables`` gives each table's columns, primary key and rules, from the
    bundle. ``id_column`` is the site's id column, or None if it is not
    usable. ``exports`` is the folder of the tables, each <table>.csv, in
    ``data_folder``. The rows are held in buckets in ``working``.

    Record every problem in ``ctx``. Return the Selection, or None if the
    settings can't be used, and so nothing could be read.
    """
    if not check_site_tables(ctx, tables, id_column) or id_column is None:
        return None
    # check_site_tables has found these usable.
    tables = present(tables)
    size = sum(_export_sizes(tables, exports, data_folder))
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
    cohort, selected = _selected(
        ctx, tables, exported, id_column=id_column, count=count
    )
    if not cohort and not ctx.has_failures:
        ctx.fail(Label.TABLES, msg.SELECT_NOTHING_KEPT())
    return Selection(exported, cohort, complete=selected == set(tables))


def export_size(tables: dict | None, exports: str, data_folder: Path | str) -> int:
    """Return the size in bytes of the site's table exports that exist."""
    if not isinstance(tables, dict):
        return 0
    return sum(_export_sizes(tables, exports, data_folder))


def _selected(
    ctx: ValidationContext,
    tables: dict,
    exported: dict[str, _Table],
    *,
    id_column: str,
    count: int,
) -> tuple[set[str], set[str]]:
    """Apply every table's rules in order and check its kept rows.

    Skip a table that is not in ``exported``, and any whose rules look in a
    skipped table. Return the cohort, and the names of the tables selected.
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
    return cohort, selected


def report(selection: Selection) -> None:
    """Show, for each table, the columns ignored, and the rows kept and left out."""
    for name, table in selection.tables.items():
        note_ignored_columns(table.path, table.ignored)
        note_user(
            msg.SELECT_TABLE_REPORT(
                table=name, kept=table.kept_buckets.rows, rows=table.rows
            )
        )
        for rule, left_out in zip(table.settings["keep"], table.left_out, strict=True):
            show(msg.SELECT_RULE_REPORT(count=left_out, rule=described(rule)))


def record(selection: Selection) -> None:
    """Record what selecting counted in the run's data line (see _facts)."""
    fact(
        "select",
        {
            name: {
                "rows": table.rows,
                "kept": table.kept_buckets.rows,
                "left_out": list(table.left_out),
            }
            for name, table in selection.tables.items()
        },
    )
    fact("cohort", len(selection.cohort))


def kept_rows(selection: Selection, working: WorkingFiles) -> dict[str, Spooled]:
    """Return each table's kept rows, by name, ready to write as members of a file.

    The rows are written to working files in ``working``, one bucket at a
    time.
    """
    return {
        name: _spooled(table, working.new()) for name, table in selection.tables.items()
    }


def kept_count(selection: Selection) -> int:
    """Count the rows kept from every table."""
    return sum(t.kept_buckets.rows for t in selection.tables.values())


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
    """Write a table's kept rows to ``file``, as a member of the file pack reads.

    The rows are read from the table's buckets, one bucket at a time.
    """
    rows = table.kept_buckets.spool(file.write, on_rows=advance)
    return _pprl_file.Spooled(file, rows, table.settings["columns"])
