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
  table saved as UTF-8, or if it does not have exactly the columns the
  bundle names: the project's id column and the fields.
* It rejects the file if a row of a study patient has an id that is also on
  another row, or a date, ZIP or state that is not written as its type
  requires. An empty value passes. The same problem in another patient's
  row does not matter, since that row is left out.
* It reports every problem it can find at once, so that the site can fix
  its export in one pass.
* It never changes a value. Names and other text fields may hold anything:
  they are expected to be messy, and hashing already ignores their case,
  accents, punctuation and spaces.
* It warns, with a count, of study patients who have no row in the file,
  because pack will leave their rows out. It lists their ids in the file of
  set-aside rows.
* It sets aside, with a warning, each row with no identifying value. The
  file of set-aside rows is the only file a site opens. For each row it
  holds the row number, id and reason, and none of the row's identifying
  details.
* It replaces the site's id in every kept row with a study_id. The
  study_ids are a random shuffle of 1 to N, so nothing about the site's ids
  or the order of its export leaves the site. It writes one pprl file,
  which stays in the workspace. The file holds the rows in study_id order,
  and the study_id for each site id, for pack to use.

Messages identify rows by row number, never by the site's id.
"""

import secrets
from typing import TYPE_CHECKING

import pandas as pd

from . import _messages as msg
from . import _pprl_file
from ._inputs import (
    badly_written,
    check_csv,
    check_fields,
    check_formats,
    check_id_column,
    check_input,
    check_output,
    check_patient_columns,
    check_pprl_input,
    unidentifiable,
)
from ._io import (
    CHUNK_ROWS,
    display_name,
    for_writing_together,
    spreadsheet_rows,
    write_csv_frame,
)
from ._messages import Kind, Label
from ._shared import STUDY_ID, Member, present
from ._ui import (
    ValidationContext,
    add_work,
    advance,
    fact,
    finish_progress,
    info_log,
    ok_user,
    step,
    stoppable,
    warn_user,
)

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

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
    flagged: str | None = None,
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
        The name of the site's id column (the project's `id`).
    fields : dict
        The fields the file will be hashed with, and their types.
    selected : str
        Filename of the selected tables file pprl select wrote, which lists
        the study's patients (in data_folder). None keeps every row.
    output : str
        Output filename for the cleaned patient file, a pprl file. Its
        ``patients`` member holds the rows ready to hash, with their
        study_ids. Its ``study_ids`` member holds each kept row's site id
        and study_id.
    flagged : str
        Output filename for the rows set aside, and the study's patients
        with no row in the patient file, each with the reason (CSV).
    provenance : dict
        The ``project``, bundle ``set`` and ``site`` the file is written for.

    Returns
    -------
    int
        0 on success (even with rows set aside), 1 on validation failure.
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
    flagged_path = check_output(
        ctx, Label.FLAGGED_FILE, "flagged", flagged, output_folder
    )
    selected_file, study = None, None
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
    df, whole = check_csv(ctx, Label.PATIENTS_CONTENT, path, need_rows=True)
    if df is not None and id_ok and types and id_column is not None:
        check_patient_columns(ctx, df, id_column, types, path)
        _check_ids(ctx, df, id_column, path)
        # A selected file that can't be used says nothing of who is in the study.
        if selected is None or study is not None:
            _check_rows(ctx, df, id_column, types, path, study=study, whole=whole)
    if ctx.conclude():
        return 1
    # These are None only after a failure, which conclude has reported.
    df, id_column, types = present(df), present(id_column), present(types)
    path, output_path = present(path), present(output_path)
    flagged_path = present(flagged_path)

    not_selected, without = 0, []
    if study is not None:
        in_study = df[id_column].isin(study)
        not_selected = int((~in_study).sum())
        df = df[in_study]
        without = sorted(study.difference(df[id_column]))

    stoppable("clean", len(df))
    step(msg.STEP_CLEANING)
    add_work(len(df))
    empty = unidentifiable(df, types)
    advance(len(df))
    name = display_name(path)
    flagged_df = pd.concat(
        [
            _listed(
                spreadsheet_rows(df.index[empty]),
                df.loc[empty, id_column],
                id_column,
                msg.REASON_NO_IDENTIFIERS(),
            ),
            _listed(
                [""] * len(without),
                without,
                id_column,
                msg.REASON_NO_PATIENT(name=name),
            ),
        ]
    )
    kept, mapping = _with_study_ids(df[~empty], id_column)
    step(msg.STEP_WRITING_CLEANED)
    with for_writing_together(output_path, flagged_path):
        _pprl_file.write(
            output_path,
            "clean",
            {Member.PATIENTS: kept, Member.STUDY_IDS: mapping},
            provenance=provenance,
            inputs=[selected_file] if selected_file else [],
        )
        write_csv_frame(flagged_df, flagged_path)

    finish_progress()
    _report(
        {"name": name, "flagged": display_name(flagged_path), "id": id_column},
        not_selected=not_selected,
        without=len(without),
        set_aside=spreadsheet_rows(df.index[empty]),
    )
    ok_user(msg.WROTE_CLEANED(output=display_name(output_path), id=id_column))
    fact("patients", len(df))
    fact("not_selected", not_selected)
    fact("without_patient", len(without))
    fact("kept", len(kept))
    fact("set_aside", int(empty.sum()))
    return 0


def _report(
    names: dict, *, not_selected: int, without: int, set_aside: list[int]
) -> None:
    """Log what clean left out, and warn of the patients who need attention."""
    if not_selected:
        info_log(
            msg.CLEAN_NOT_SELECTED(
                count=not_selected, name=names["name"], id=names["id"]
            )
        )
    if without:
        warn_user(msg.CLEAN_NO_PATIENT(count=without, **names))
    if set_aside:
        info_log(
            msg.CLEAN_SET_ASIDE(
                count=len(set_aside),
                name=names["name"],
                reason=msg.REASON_NO_IDENTIFIERS(),
                rows=set_aside,
            )
        )
        warn_user(
            msg.CLEAN_SET_ASIDE_FILE(flagged=names["flagged"], name=names["name"])
        )


def _listed(
    rows: Iterable[object], ids: Iterable[str], id_column: str, reason: str
) -> pd.DataFrame:
    """List patients in the form of the set-aside file, all for one ``reason``.

    The site participant uses the file to find them in the site's records.
    Each has a row number in the patient file, empty for a patient with no
    row, and an id. No identifying detail is included.
    """
    return pd.DataFrame(
        {msg.ROW_COLUMN: list(rows), id_column: list(ids), msg.REASON_COLUMN: reason},
        dtype=str,
    )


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
    types: dict,
    path: Path | str | None,
    *,
    study: set[str] | None,
    whole: bool,
) -> None:
    """Check that the rows of the study's patients can be hashed (see _study_rows).

    There must be at least one. Each patient must have one row, and each
    value the format its type in ``types`` requires. Columns that the file
    lacks are skipped. ``whole`` says whether ``df`` holds every row of the
    file: if not, the study's rows may be among those that could not be read.
    """
    name = display_name(present(path))
    rows = _study_rows(df, id_column, study)
    matchable = whole and study is not None and id_column in df.columns
    if matchable and len(rows) == 0:
        ctx.fail(Label.IDS, msg.CLEAN_NO_MATCH(id=id_column, name=name))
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
    """Replace the site's id in the kept rows with a study_id.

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
