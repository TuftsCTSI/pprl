"""Check a site's patient file, and prepare the study's patients for hashing.

pprl hash checks the patient file once it knows, from the tables, who the
study's patients are. Every site prepares its data by the same fixed
procedure, set by the types of the fields:

* Every row whose id is not one of the study's patients is left out
  silently. Only the study's patients are hashed.
* Ids are compared exactly as they are written, and none is ever repaired.
  The file is refused if any row's id is blank or has spaces around it, or
  if no row's id is one of the study's patients.
* The file is refused if it is not a well-formed table saved as UTF-8, or
  if it lacks a column the bundle names: the project's id column and the
  fields.
* Any other column is ignored, so that a site can use one export for several
  projects. Its name is shown, and none of its values is written.
* The file is refused if a row of a study patient has an id that is also on
  another row, or a date, ZIP or state that is not written as its type
  requires. An empty value passes. The same problem in another patient's
  row does not matter, since that row is left out.
* Every problem that can be found is reported at once, so that the site can
  fix its export in one pass.
* No value is changed. Names and other text fields may hold anything: they
  are expected to be messy, and hashing already ignores their case,
  accents, punctuation and spaces.
* Each study patient who can't be hashed, and so can't be linked, is warned
  of, with a count for each reason: no row in the file, no identifying value
  at all, or no value in a field that the project requires. pack still
  keeps their rows in the tables. If that leaves nobody to hash, nothing is
  written.
* Each of those patients gets a random group id, as pprl link gives each
  record that it leaves unlinked. pack treats both alike, so the merge agent
  can't tell who was never hashed. The link agent never hears of them.
* Each other patient gets a study_id in place of the site's id. The
  study_ids are a random shuffle of 1 to N, so nothing about the site's ids
  or the order of its export leaves the site.

The prepared identifiers are only ever held in memory, to be hashed. What
pack needs is kept: each patient's site id with their study_id, or with
their random group id.

Messages identify rows by row number, never by the site's id.
"""

import secrets
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pandas as pd

from . import _locking, _wording
from . import _messages as msg
from ._inputs import (
    badly_written,
    check_columns,
    check_csv,
    check_formats,
    check_input,
    find_unhashed,
    ignored_columns,
    note_ignored_columns,
    prepared_fields,
)
from ._io import display_name, spreadsheet_rows
from ._messages import Kind, Label
from ._schema import field_types
from ._shared import GROUP_ID, STUDY_ID, present
from ._ui import ValidationContext, fact, info_log, step, warn_user

if TYPE_CHECKING:
    from pathlib import Path

    from ._inputs import Unhashed


@dataclass
class Patients:
    """The study's patients, as the patient file gives them.

    It holds:

    - ``rows``: the patients to hash, each with a study_id in place of the
      site's id and each field prepared for hashing, in study_id order
    - ``study_ids``: each of those patients' site id with their study_id, in
      study_id order
    - ``not_hashed``: the site id of every other patient of the study, each
      with a random group id
    - what the summary reports: the file's name, the columns ignored, the
      rows left out as not the study's, the study's patients with no row,
      and why the others are not hashed
    """

    rows: pd.DataFrame
    study_ids: pd.DataFrame
    not_hashed: pd.DataFrame
    path: Path
    ignored: list[str]
    not_selected: int
    no_row: int
    unhashed: Unhashed


def check(
    ctx: ValidationContext,
    patients: str,
    id_column: str | None,
    fields: dict | None,
    types: dict | None,
    *,
    study: set[str] | None,
    data_folder: Path | str,
    whole_file: bool = False,
) -> Patients | None:
    """Check the patient file, and prepare the study's patients for hashing.

    ``patients`` is the file's name in ``data_folder``. ``id_column`` is the
    site's id column, and ``types`` the type of each of the ``fields``, each
    None if it is not usable. ``study`` holds the site ids of the study's
    patients, or is None if the tables could not say who they are: then
    only the file's form and ids are checked. With ``whole_file``, as in a
    project with no tables, every patient in the file is the study's, and
    ``study`` is not used.

    Record every problem in ``ctx``. Return the Patients, or None if
    anything failed.
    """
    step(msg.STEP_READING_PATIENTS)
    path = check_input(
        ctx,
        Label.PATIENTS_FILE,
        "patients",
        Kind.PATIENTS,
        patients,
        folder=data_folder,
    )
    columns = [id_column, *types] if id_column and types else None
    df, whole = check_csv(
        ctx, Label.PATIENTS_CONTENT, path, need_rows=True, needed=columns
    )
    if df is None or not columns or not fields or not types or not id_column:
        return None
    step(msg.STEP_CHECKING_PATIENTS)
    check_columns(ctx, Label.COLUMNS, df, columns, path)
    ignored = ignored_columns(df.columns, columns)
    df = df.drop(columns=ignored)
    _check_ids(ctx, df, id_column, path)
    if whole_file:
        study = set(df[id_column])
    unhashed = None
    if study is not None:
        unhashed = _check_rows(
            ctx, df, id_column, fields, path, study=study, whole=whole
        )
    if unhashed is None or ctx.has_failures:
        return None
    # These are None only after a failure.
    path, study = present(path), present(study)

    in_study = df[id_column].isin(study)
    df = df[in_study]
    no_row = sorted(study.difference(df[id_column]))
    kept = df[~unhashed.rows]
    rows, study_ids = _with_study_ids(kept, id_column)
    others = [*df.loc[unhashed.rows, id_column], *no_row]
    not_hashed = pd.DataFrame(
        {id_column: others, GROUP_ID: _locking.group_ids(len(others))}, dtype=str
    )
    return Patients(
        rows=_prepared(rows, types),
        study_ids=study_ids,
        not_hashed=not_hashed,
        path=path,
        ignored=ignored,
        not_selected=int((~in_study).sum()),
        no_row=len(no_row),
        unhashed=unhashed,
    )


def report(patients: Patients, id_column: str, hashes: str | None = None) -> None:
    """Show what was left out of the patient file, and who can't be linked.

    ``hashes`` is the hash file's name, as the site sends it, or None if
    the run only checked the exports.
    """
    redo = msg.REDO_HASHED(output=hashes) if hashes else msg.REDO_CHECKED()
    names = {"name": display_name(patients.path), "id": id_column, "redo": redo}
    note_ignored_columns(patients.path, patients.ignored)
    if patients.not_selected:
        info_log(msg.PATIENTS_NOT_SELECTED(count=patients.not_selected, **names))
    _warn(names, patients.no_row, patients.unhashed)


def record(patients: Patients) -> None:
    """Record what checking the patient file counted in the run's data line."""
    fact("not_selected", patients.not_selected)
    fact("kept", len(patients.rows))
    fact("not_hashed", _reasons(patients.no_row, patients.unhashed))


def _prepared(rows: pd.DataFrame, types: dict) -> pd.DataFrame:
    """Return ``rows``, each with its study_id and its fields prepared for hashing."""
    return pd.concat([rows[[STUDY_ID]], prepared_fields(rows, types)], axis="columns")


def _reasons(no_row: int, unhashed: Unhashed) -> dict[str, int]:
    """Count the patients who are not hashed, each under one reason.

    ``no_row`` is how many have no row in the patient file.
    """
    return {
        "no_row": no_row,
        "no_identifiers": int(unhashed.no_identifiers.sum()),
        "missing_required": int(unhashed.missing_required.sum()),
    }


def _warn(names: dict, no_row: int, unhashed: Unhashed) -> None:
    """Warn of the patients who are not hashed, for each reason.

    A patient without a value in several required fields is counted under each.
    """

    def found(rows: pd.Series) -> dict:
        return {"count": int(rows.sum()), "rows": spreadsheet_rows(rows.index[rows])}

    if no_row:
        warn_user(msg.PATIENTS_NO_ROW(count=no_row, **names))
    if unhashed.no_identifiers.any():
        warn_user(
            msg.PATIENTS_NO_IDENTIFIERS(**found(unhashed.no_identifiers), **names)
        )
    for column, rows in unhashed.no_value.items():
        if rows.any():
            column = _wording.supplied(column)  # noqa: PLW2901
            warn_user(msg.PATIENTS_NO_REQUIRED(column=column, **found(rows), **names))


def _check_ids(
    ctx: ValidationContext, df: pd.DataFrame, id_column: str, path: Path | str | None
) -> None:
    """Check that no id in the patient file is blank or has spaces around it."""
    if id_column not in df.columns:
        return
    bad = badly_written(df[id_column])
    if bad.any():
        ctx.fail(
            Label.IDS,
            msg.EXPORT_IDS_INVALID(
                name=display_name(present(path)),
                column=id_column,
                count=int(bad.sum()),
                rows=spreadsheet_rows(df.index[bad]),
            ),
        )


def _study_rows(df: pd.DataFrame, id_column: str, study: set[str]) -> pd.DataFrame:
    """Return the rows of the study's patients, to check, without spaces around ids.

    ``study`` holds the patients' ids. Spaces around an id are a problem of
    their own (see _check_ids). Ignoring them here means that the rest of the
    row is checked in the same run. Without an id column, no row is known to
    be the study's.
    """
    if id_column not in df.columns:
        return df.iloc[:0]
    study_rows = df[df[id_column].str.strip().isin(study)]
    return study_rows.assign(**{id_column: study_rows[id_column].str.strip()})


def _check_rows(
    ctx: ValidationContext,
    df: pd.DataFrame,
    id_column: str,
    fields: dict,
    path: Path | str | None,
    *,
    study: set[str],
    whole: bool,
) -> Unhashed | None:
    """Check that the rows of the study's patients can be hashed (see _study_rows).

    Each patient must have one row, and each value the format its type in
    ``fields`` requires. Columns that the file lacks are skipped. There must
    be at least one patient to hash. ``whole`` says whether ``df`` holds
    every row of the file: if not, the study's rows may be among those that
    could not be read.

    Return which of the study's rows are not hashed, or None if the file
    lacks a column.
    """
    name = display_name(present(path))
    types = field_types(fields)
    rows = _study_rows(df, id_column, study)
    if id_column in rows.columns:
        ids = rows[id_column]
        repeated = (ids != "") & ids.duplicated(keep=False)
        if repeated.any():
            ctx.fail(
                Label.IDS,
                msg.EXPORT_DUPLICATE_IDS(
                    name=name,
                    column=id_column,
                    count=ids[repeated].nunique(),
                    rows=spreadsheet_rows(ids.index[repeated]),
                ),
            )
    check_formats(ctx, rows, types, name, msg.EXPORT_BAD_FORMAT)
    if not {id_column, *types} <= set(rows.columns):
        return None
    unhashed = find_unhashed(prepared_fields(rows, types), fields)
    if whole and unhashed.rows.all():
        ctx.fail(
            Label.IDENTIFIERS,
            msg.PATIENTS_NOBODY(
                count=len(study),
                name=name,
                id=id_column,
                **_reasons(len(study - set(rows[id_column])), unhashed),
            ),
        )
    return unhashed


def _with_study_ids(kept: pd.DataFrame, id_column: str) -> tuple[pd.DataFrame, ...]:
    """Replace the site's id in the rows to hash with a study_id.

    Return two DataFrames, both in study_id order: the rows, and each site
    id with its study_id.

    The study_ids are a random shuffle of 1 to N, drawn from the operating
    system's randomness. So they reveal nothing about the site's ids, and the
    order of the rows reveals nothing about the order of the export.
    """
    shuffled = secrets.SystemRandom().sample(range(1, len(kept) + 1), len(kept))
    rows = kept.drop(columns=id_column)
    rows.insert(0, STUDY_ID, shuffled)
    mapping = pd.DataFrame({id_column: kept[id_column], STUDY_ID: shuffled})
    return tuple(
        df.sort_values(STUDY_ID).astype({STUDY_ID: str}).reset_index(drop=True)
        for df in (rows, mapping)
    )
