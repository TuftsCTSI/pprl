"""Run ``pprl hash``: prepare a site's exports, and hash the study's patients.

In a merged dataset project, the site exports its tables and its patient
file. In a linkage report project, which has no tables, it exports only the
study's patients: everyone in its patient file is in the study, step 1 is
skipped, and the hash file is all that pprl hash writes.

The site exports its tables and its patient file, and runs pprl hash to
check them as soon as its workspace is made. Until its bundle arrives, pprl
hash takes the settings from the site's invitation, and only does steps 1
to 3: it reports every problem, and warns of the patients who can't be
linked, but writes nothing and needs no secret. Once the bundle is saved,
pprl hash does every step.

1. It checks the tables and applies the project's ``keep`` rules (see
   _select). The patients left are the study's.
2. It checks the patient file's rows of those patients (see _patients).
3. It reports every problem in both, and in the settings and the bundle. If
   there are any, it writes nothing.
4. It hashes the study's patients, and writes the hash file to the outbox,
   locked to the link agent's public key. What pprl pack needs stays in the
   workspace, in the prepared file: the kept rows of the tables, and each
   patient's site id with their study_id, or with a random group id if they
   were not hashed. No identifier is written to any file but as a hash.

The two files are written together, or not at all. The hash file names the
prepared file as its input, so pack can tell that both come from one run.

pprl hash refuses to run while the site's hash file is in the outbox, or
its tables file. To correct the exports after a run, the site deletes the
hash file, if it has not been sent, and runs pprl hash again. That run then
replaces the prepared file, the one file that pprl replaces. Once the
tables are packed, the prepared file can't be replaced, since pack read it.
"""

from itertools import repeat
from pathlib import Path
from typing import TYPE_CHECKING

from . import _encoding, _locking, _patients, _pprl_file, _select, _system
from . import _messages as msg
from ._inputs import check_fields, check_id_column, check_output, unlocked_secret
from ._io import display_name, for_writing_together, remove
from ._messages import Label
from ._shared import HASH_COLUMNS, RECORD_COLUMNS, Member, Role, present
from ._ui import (
    ValidationContext,
    advance,
    fact,
    fail,
    finish_progress,
    ok_user,
    step,
    stoppable,
)
from ._workers import worker_pool
from ._working import working_files

if TYPE_CHECKING:
    from collections.abc import Iterable

    import pandas as pd

    from ._pprl_file import PprlFile

# Records are hashed in chunks of HASH_CHUNK_ROWS. When there is more than one
# chunk, the chunks run in worker processes. The result is the same either
# way.
HASH_CHUNK_ROWS = 10_000


def hash_all(
    rows: pd.DataFrame,
    secret: str,
    settled: _encoding.Encoding,
    workers: int | None = None,
    chunk_rows: int = HASH_CHUNK_ROWS,
) -> list:
    """Hash each row of ``rows``, in order, as ``settled`` says.

    The work runs in worker processes that leave Ctrl+C to pprl.

    ``rows`` is a DataFrame of the record columns and the fields, as
    ``check_patients`` returns it. Records that share their keys are hashed
    together, in chunks.
    """
    order, chunks, keys = [], [], []
    for positions, records, shared_keys in _encoding.keyed_records(
        rows, secret, settled
    ):
        order.extend(positions)
        for start in range(0, len(records), chunk_rows):
            chunks.append(records[start : start + chunk_rows])
            keys.append(shared_keys)
    workers = min(workers or _system.cpus(), len(chunks))
    # The repeat() iterator never ends, so the chunks decide the length.
    if workers <= 1:
        hashed = _collected(map(_encoding.encode_chunk, chunks, keys, repeat(settled)))
    else:
        with worker_pool(workers) as run:
            hashed = _collected(
                run(_encoding.encode_chunk, chunks, keys, repeat(settled))
            )
    in_order = [None] * len(hashed)
    for place, value in zip(order, hashed, strict=True):
        in_order[place] = value
    return in_order


def _collected(results: Iterable) -> list:
    """Collect every hash from ``results``, each chunk as encode_chunk returns it.

    The progress bar counts records, never chunks. The number of chunks can
    depend on the records' values, through their keys, so showing it could
    reveal something about them.
    """
    hashed = []
    for clks in results:
        hashed.extend(clks)
        advance(len(clks))
    return hashed


def hash_site(
    *,
    merging: bool,
    tables: dict | None,
    id_column: str | None,
    fields: dict | None,
    hashing: dict | None,
    exports: str,
    patients: str,
    bundle: str,
    private_key: str,
    prepared: str,
    output: str,
    packed: str,
    provenance: dict,
    data_folder: Path | str,
    output_folder: Path | str,
    check_only: bool = False,
) -> int:
    """Prepare a site's exports and hash its patients (see the module docstring).

    Parameters
    ----------
    merging : bool
        Whether the project merges the sites' tables. Without, there are no
        tables, everyone in the patient file is in the study, and no
        prepared file is written.
    tables : dict
        Each table's columns, primary key and rules, from the bundle. Not
        used without ``merging``.
    id_column : str
        The name of the site's id column (the project's `patient_id`).
    fields : dict
        The columns to hash, each with its share and type.
    hashing : dict
        The project's hashing settings, such as the hashes' length. None
        when ``check_only``.
    exports : str
        The folder of the site's tables, each <table>.csv (in data_folder).
    patients : str
        Filename of the site's patient file (in data_folder).
    bundle, private_key : str
        Filenames of the site's bundle and private key file (in
        data_folder). The key unlocks the secret, and the bundle holds the
        link agent's public key beside it.
    prepared : str
        Filename of the prepared file, which pprl pack reads (in
        output_folder). It is replaced if it exists.
    output : str
        Filename of the hash file (in output_folder).
    packed : str
        Filename of the site's tables file, as pprl pack writes it (in
        output_folder). While it exists, nothing is hashed.
    provenance : dict
        The ``project``, ``bundle_set`` and ``site`` the files are for.
    check_only : bool, optional
        Whether to check the exports alone, before the bundle arrives, with
        the settings of the site's invitation. Its fields have no shares,
        and nothing is hashed or written.

    Returns
    -------
    int
        0 on success (even if some patients can't be hashed), 1 on failure.
    """
    site = provenance["site"]
    if refused := _refusal(output_folder, output, packed):
        return fail(refused)
    ctx = ValidationContext()
    secret = link_key = None
    if not check_only:
        secret, link_key, _private = unlocked_secret(
            ctx, bundle, private_key, data_folder, provenance, agent=Role.LINK
        )
    id_ok = check_id_column(ctx, id_column, fields)
    types = check_fields(ctx, fields, shares=not check_only)
    hashes_path = (
        None
        if check_only
        else _hashing_checked(ctx, hashing, fields, (output, output_folder))
    )
    prepared_path = Path(output_folder) / prepared
    id_column = id_column if id_ok and isinstance(id_column, str) else None
    told = merging and stoppable(
        "tables", _select.export_size(tables, exports, data_folder)
    )
    with working_files(output_folder) as working:
        before = len(ctx.rows)
        selection = None
        if merging:
            selection = _select.select(
                ctx, tables, id_column, exports, data_folder, working=working
            )
        tables_ok = selection is not None and len(ctx.rows) == before
        study = selection.cohort if selection and selection.cohort else None
        found = _patients.check(
            ctx,
            patients,
            id_column,
            fields,
            types,
            study=study,
            data_folder=data_folder,
            whole_file=not merging,
        )
        nothing_kept = selection and selection.complete and not selection.cohort
        if ctx.has_failures and selection and (tables_ok or nothing_kept):
            finish_progress()
            _select.report(selection)
        if ctx.conclude():
            return 1
        if check_only:
            return _checked(selection, present(found), present(id_column))
        # These are None only after a failure, which conclude has reported.
        found, secret = present(found), present(secret)
        hashes_path, link_key = present(hashes_path), present(link_key)
        id_column, hashing = present(id_column), present(hashing)

        settled = _encoding.settle(present(fields), hashing)
        if not told:
            stoppable("patients", len(found.rows))
        step(msg.STEP_HASHING, len(found.rows))
        hashes = hashes_of(found.rows, secret, settled)
        if selection is None:
            step(msg.STEP_WRITING_HASHES)
            with for_writing_together(hashes_path):
                write_hashes(
                    hashes_path, hashes, provenance=provenance, link_key=link_key
                )
        else:
            _write_prepared(
                (prepared_path, hashes_path),
                hashes,
                {
                    Member.STUDY_IDS: found.study_ids,
                    Member.NOT_HASHED: found.not_hashed,
                    **_select.kept_rows(selection, working),
                },
                count=_select.kept_count(selection),
                provenance=provenance,
                link_key=link_key,
            )
    finish_progress()
    _hashed(selection, found, id_column, (len(hashes), display_name(hashes_path)))
    if selection is not None:
        ok_user(msg.WROTE_PREPARED(output=display_name(prepared_path), id=id_column))
    ok_user(msg.WROTE_HASHES(site=site, output=display_name(hashes_path)))
    return 0


def _hashed(
    selection: _select.Selection | None,
    found: _patients.Patients,
    id_column: str,
    hashed: tuple[int, str],
) -> None:
    """Report and record what pprl hash found, once it has hashed the patients.

    ``hashed`` gives how many records were hashed, and the hash file's name.
    ``selection`` is None in a project with no tables.
    """
    records, hashes = hashed
    if selection is not None:
        _select.report(selection)
    _patients.report(found, id_column, hashes)
    _record(selection, found)
    fact("records", records)


def _write_prepared(
    paths: tuple[Path, Path],
    hashes: pd.DataFrame,
    members: dict,
    *,
    count: int,
    provenance: dict,
    link_key: PprlFile,
) -> None:
    """Write the prepared file and the hash file, at ``paths``, together.

    ``members`` are the prepared file's, which hold ``count`` kept rows of
    the tables. An earlier prepared file is replaced. The hash file names the
    prepared file as its input.
    """
    prepared_path, hashes_path = paths
    step(msg.STEP_WRITING_PREPARED, count)
    if prepared_path.exists():
        remove(prepared_path)
    with for_writing_together(prepared_path, hashes_path):
        header = _pprl_file.write(
            prepared_path, "prepared", members, provenance=provenance
        )
        step(msg.STEP_WRITING_HASHES)
        write_hashes(
            hashes_path,
            hashes,
            provenance=provenance,
            link_key=link_key,
            inputs=[_pprl_file.lineage_of(header)],
        )


def hashes_of(
    rows: pd.DataFrame, secret: str, settled: _encoding.Encoding
) -> pd.DataFrame:
    """Hash each of ``rows``, and return each record's study_id with its hash.

    ``rows`` holds the record columns and the fields, each prepared for
    hashing, as ``hash_all`` takes them.
    """
    hashes = rows[list(RECORD_COLUMNS)].copy()
    hashes["hash"] = [_encoding.hash_text(x) for x in hash_all(rows, secret, settled)]
    return hashes


def _hashing_checked(
    ctx: ValidationContext,
    hashing: dict | None,
    fields: dict | None,
    output: tuple[str, Path | str],
) -> Path | None:
    """Check the hashing settings, and where the hash file goes.

    ``output`` is the hash file's name and its folder. Return its path, or
    None if it can't be written there; ``ctx`` records the problem.
    """
    _encoding.check_settings(ctx, hashing, [fields])
    return check_output(ctx, Label.OUTPUT_FILE, "output", *output)


def _checked(
    selection: _select.Selection | None, found: _patients.Patients, id_column: str
) -> int:
    """Report a check of the exports that found no problem, and return 0.

    ``selection`` is None in a project with no tables. The run's data line
    says that nothing was hashed, so that the report doesn't count it as
    hashing.
    """
    finish_progress()
    if selection is not None:
        _select.report(selection)
    _patients.report(found, id_column)
    _record(selection, found)
    fact("checked", value=True)
    ok_user(msg.HASH_CHECKED())
    return 0


def _record(selection: _select.Selection | None, found: _patients.Patients) -> None:
    """Record what selecting and checking counted in the run's data line.

    Without a ``selection``, in a project with no tables, everyone in the
    patient file is in the study.
    """
    if selection is None:
        fact("cohort", len(found.study_ids) + len(found.not_hashed))
    else:
        _select.record(selection)
    _patients.record(found)


def _refusal(folder: Path | str, hashes: str, packed: str) -> str | None:
    """Say why pprl hash can't run, if the hash file or the tables file exists."""
    if (Path(folder) / packed).exists():
        return msg.HASH_AFTER_PACK(tables=packed)
    if (Path(folder) / hashes).exists():
        return msg.HASH_FILE_EXISTS(name=hashes)
    return None


def write_hashes(
    path: Path,
    hashes: pd.DataFrame,
    *,
    provenance: dict,
    link_key: PprlFile | None,
    inputs: Iterable[PprlFile | dict] = (),
) -> dict:
    """Write ``hashes``, each record's study_id and hash, as a hash file at ``path``.

    With a ``link_key``, the site's opened bundle, the file is locked to the
    link agent's public key, which the bundle holds beside the secret.
    Without one, it is not locked. ``provenance`` and ``inputs`` are as
    ``_pprl_file.write`` takes them. Return the file's header.
    """
    hashes = hashes[list(HASH_COLUMNS)]
    if link_key is None:
        return _pprl_file.write(
            path,
            "hashes",
            {Member.HASHES: hashes},
            provenance=provenance,
            inputs=inputs,
        )
    return _locking.write_for_agent(
        path,
        "hashes",
        {Member.HASHES: _locking.compress_frame(hashes)},
        link_key,
        provenance=provenance,
        inputs=inputs,
    )
