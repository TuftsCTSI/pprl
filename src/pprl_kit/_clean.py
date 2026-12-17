"""Run ``pprl clean``: prepare a site's raw patient file for hashing.

Every site runs clean on its raw patient file after pprl select, and then
hashes what clean writes. clean follows one fixed procedure, set by the
types of the fields, so every site prepares its data the same way:

* It silently drops every row whose id is not one of the study's patients.
  The study's patients are those in the rows that select kept from the
  site's tables. Only the study's patients are hashed.
* It compares ids exactly as they are written, and never repairs one. It
  rejects the file if any row's id is blank or has spaces around it, or if
  no row's id is one of the study's patients.
* It rejects the file, writing nothing, if the file is not a well-formed
  table saved as UTF-8, or if it lacks a column the bundle names: the
  project's id column and the fields.
* It ignores any other column, so that a site can use one export for several
  projects. It names those columns, and writes none of their values.
* It rejects the file if a row of a study patient has an id that is also on
  another row, or a date, ZIP or state that is not written as its type
  requires. An empty value passes. The same problem in another patient's
  row does not matter, since that row is left out.
* It reports every problem it can find at once, so that the site can fix
  its export in one pass.
* It never changes a value. Names and other text fields may hold anything:
  they are expected to be messy, and hashing already ignores their case,
  accents, punctuation and spaces.
* It warns of each study patient who can't be hashed, and so can't be linked,
  with a count for each reason: no row in the file, no identifying value at
  all, or no value in a field that the project requires. pack still keeps
  their rows in the tables. If that leaves nobody to hash, clean stops.
* It gives each of those patients a random group id, as pprl link gives each
  record that it leaves unlinked. pack treats both alike, so the merge agent
  can't tell who was never hashed. The link agent never hears of them.
* It replaces the site's id in every other row with a study_id. The
  study_ids are a random shuffle of 1 to N, so nothing about the site's ids
  or the order of its export leaves the site. It writes one pprl file,
  which stays in the workspace. The file holds the rows in study_id order,
  and, for pack to use, the study_id or random group id for each site id.

Messages identify rows by row number, never by the site's id.
"""

import secrets
from typing import TYPE_CHECKING

import pandas as pd

from . import _locking, _pprl_file, _wording
from . import _messages as msg
from ._inputs import (
    badly_written,
    check_columns,
    check_csv,
    check_fields,
    check_formats,
    check_id_column,
    check_input,
    check_output,
    check_pprl_input,
    find_unhashed,
    ignored_columns,
    note_ignored_columns,
    prepared_fields,
)
from ._io import (
    CHUNK_ROWS,
    display_name,
    spreadsheet_rows,
)
from ._messages import Kind, Label
from ._schema import field_types
from ._shared import GROUP_ID, STUDY_ID, Member, present
from ._ui import (
    ValidationContext,
    fact,
    finish_progress,
    info_log,
    ok_user,
    step,
    stoppable,
    warn_user,
)

if TYPE_CHECKING:
    from pathlib import Path

    from ._inputs import Unhashed
    from ._pprl_file import PprlFile


# ---------------------------------------------------------------------------
# The clean command
# ---------------------------------------------------------------------------


def clean(
    patients: str | None = None,
    id_column: str | None = None,
    fields: dict | None = None,
    selected: str | None = None,
    output: str | None = None,
    *,
    provenance: dict,
    data_folder: Path | str,
    output_folder: Path | str,
) -> int:
    """Prepare a raw patient file for hashing (see the module docstring).

    Parameters
    ----------
    patients : str
        Filename of the raw patient CSV (in data_folder).
    id_column : str
        The name of the site's id column (the project's `patient_id`).
    fields : dict
        The fields the file will be hashed with, and their types.
    selected : str
        Filename of the selected tables file pprl select wrote, which lists
        the study's patients (in data_folder). None keeps every row.
    output : str
        Output filename for the cleaned patient file, a pprl file. Its
        ``patients`` member holds the rows ready to hash, with their
        study_ids. Its ``study_ids`` member holds each of those rows' site
        id and study_id. Its ``not_hashed`` member holds the site id of every
        other patient of the study, each with a random group id.
    provenance : dict
        The ``project``, ``bundle_set`` and ``site`` the file is written for.

    Returns
    -------
    int
        0 on success (even if some patients can't be hashed), 1 on validation failure.
    """
    ctx = ValidationContext()
    path = check_input(
        ctx,
        Label.PATIENTS_FILE,
        "patients",
        Kind.PATIENTS,
        patients,
        folder=data_folder,
    )
    id_ok = check_id_column(ctx, id_column, fields)
    types = check_fields(ctx, fields)
    output_path = check_output(ctx, Label.OUTPUT_FILE, "output", output, output_folder)
    selected_file, study, unhashed = None, None, None
    if selected is not None:
        selected_file = check_pprl_input(
            ctx,
            Label.SELECTED_FILE,
            selected,
            data_folder,
            "selected",
            provenance=provenance,
            site=provenance["site"],
            lazy=True,
        )
        if selected_file and id_ok and isinstance(id_column, str):
            study = _study(ctx, selected_file, id_column)
    columns = [id_column, *types] if id_ok and types and id_column else None
    df, whole = check_csv(
        ctx, Label.PATIENTS_CONTENT, path, need_rows=True, needed=columns
    )
    ignored = []
    if df is not None and columns and fields and id_column is not None:
        stoppable("clean", len(df))
        step(msg.STEP_CLEANING)
        check_columns(ctx, Label.COLUMNS, df, columns, path)
        ignored = ignored_columns(df.columns, columns)
        df = df.drop(columns=ignored)
        _check_ids(ctx, df, id_column, path)
        # A selected file that can't be used says nothing of who is in the study.
        if selected is None or study is not None:
            unhashed = _check_rows(
                ctx, df, id_column, fields, path, study=study, whole=whole
            )
    if ctx.conclude():
        return 1
    # These are None only after a failure, which conclude has reported.
    df, id_column, unhashed = present(df), present(id_column), present(unhashed)
    path, output_path = present(path), present(output_path)

    not_selected, no_row = 0, []
    if study is not None:
        in_study = df[id_column].isin(study)
        not_selected = int((~in_study).sum())
        df = df[in_study]
        no_row = sorted(study.difference(df[id_column]))
    kept, mapping = _with_study_ids(df[~unhashed.rows], id_column)
    others = [*df.loc[unhashed.rows, id_column], *no_row]
    not_hashed = pd.DataFrame(
        {id_column: others, GROUP_ID: _locking.group_ids(len(others))}, dtype=str
    )
    step(msg.STEP_WRITING_CLEANED)
    _pprl_file.write(
        output_path,
        "clean",
        {
            Member.PATIENTS: kept,
            Member.STUDY_IDS: mapping,
            Member.NOT_HASHED: not_hashed,
        },
        provenance=provenance,
        inputs=[selected_file] if selected_file else [],
    )

    finish_progress()
    names = {
        "name": display_name(path),
        "output": display_name(output_path),
        "id": id_column,
    }
    note_ignored_columns(path, ignored)
    if not_selected:
        info_log(msg.CLEAN_NOT_SELECTED(count=not_selected, **names))
    _report(names, len(no_row), unhashed)
    ok_user(msg.WROTE_CLEANED(**names))
    fact("not_selected", not_selected)
    fact("kept", len(kept))
    fact("not_hashed", _reasons(len(no_row), unhashed))
    return 0


def _reasons(no_row: int, unhashed: Unhashed) -> dict[str, int]:
    """Count the patients who are not hashed, each under one reason.

    ``no_row`` is how many have no row in the patient file.
    """
    return {
        "no_row": no_row,
        "no_identifiers": int(unhashed.no_identifiers.sum()),
        "missing_required": int(unhashed.missing_required.sum()),
    }


def _report(names: dict, no_row: int, unhashed: Unhashed) -> None:
    """Warn of the patients who are not hashed, for each reason.

    A patient without a value in several required fields is counted under each.
    """

    def found(rows: pd.Series) -> dict:
        return {"count": int(rows.sum()), "rows": spreadsheet_rows(rows.index[rows])}

    if no_row:
        warn_user(msg.CLEAN_NO_ROW(count=no_row, **names))
    if unhashed.no_identifiers.any():
        warn_user(msg.CLEAN_NO_IDENTIFIERS(**found(unhashed.no_identifiers), **names))
    for column, rows in unhashed.no_value.items():
        if rows.any():
            column = _wording.supplied(column)  # noqa: PLW2901
            warn_user(msg.CLEAN_NO_REQUIRED(column=column, **found(rows), **names))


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
                command="clean",
            ),
        )


def _study_rows(
    df: pd.DataFrame, id_column: str, study: set[str] | None
) -> pd.DataFrame:
    """Return the rows of the study's patients, to check, without spaces around ids.

    ``study`` holds the patients' ids, or is None if every row is a study
    patient's. Spaces around an id are a problem of their own (see
    _check_ids). Ignoring them here means that the rest of the row is checked
    in the same run. Without an id column, no row is known to be the study's.
    """
    if study is None:
        study_rows = df
    elif id_column in df.columns:
        study_rows = df[df[id_column].str.strip().isin(study)]
    else:
        study_rows = df.iloc[:0]
    if id_column in df.columns:
        stripped = study_rows[id_column].str.strip()
        study_rows = study_rows.assign(**{id_column: stripped})
    return study_rows


def _check_rows(
    ctx: ValidationContext,
    df: pd.DataFrame,
    id_column: str,
    fields: dict,
    path: Path | str | None,
    *,
    study: set[str] | None,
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
        patients = set(rows[id_column])
        everyone = patients if study is None else study
        ctx.fail(
            Label.IDENTIFIERS,
            msg.CLEAN_NOBODY(
                count=len(everyone),
                name=name,
                id=id_column,
                **_reasons(len(everyone - patients), unhashed),
            ),
        )
    return unhashed


def _study(
    ctx: ValidationContext, selected_file: PprlFile, id_column: str
) -> set[str] | None:
    """Return the ids of the study's patients from the selected file, as a set.

    Return None if the file does not list them.
    """
    member = selected_file.member(Member.COHORT)
    if member is None or member.get("columns") != [id_column]:
        ctx.fail(
            Label.SELECTED_FILE, msg.FILE_DAMAGED(name=display_name(selected_file.path))
        )
        return None
    study = set()
    with ctx.attempt(Label.SELECTED_FILE, _pprl_file.PprlFileError):
        for chunk in selected_file.chunks(Member.COHORT, CHUNK_ROWS):
            study.update(chunk[id_column])
        return study
    return None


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
