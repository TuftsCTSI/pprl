"""Run ``pprl hash``: turn a site's cleaned patients into hashes.

The command checks all of its inputs before it writes any output. It reads
input files from ``data_folder`` and writes output to ``output_folder``.
The CLI passes the workspace for both.
"""

from itertools import repeat
from typing import TYPE_CHECKING

from . import _encoding, _locking, _pprl_file, _system
from . import _messages as msg
from ._inputs import (
    check_output,
    check_patients,
    check_pprl_input,
    check_site,
    unlocked_secret,
)
from ._io import display_name, scratch
from ._messages import Label
from ._shared import HASH_COLUMNS, RECORD_COLUMNS, Member, Role, present
from ._ui import (
    ValidationContext,
    advance,
    fact,
    finish_progress,
    ok_user,
    step,
    stoppable,
)
from ._workers import worker_pool

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    import pandas as pd

    from ._pprl_file import PprlFile

# Records are hashed in chunks of HASH_CHUNK_ROWS. When there is more than one
# chunk, the chunks run in worker processes. The result is the same either
# way.
HASH_CHUNK_ROWS = 10_000


def _hash_rows(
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


def hash_with_key(
    bundle: str,
    private_key: str,
    *,
    provenance: dict,
    data_folder: Path | str,
    output_folder: Path | str,
    patients: str | None = None,
    fields: dict | None = None,
    output: str | None = None,
    hashing: dict | None = None,
) -> int:
    """Run ``pprl hash``: unlock the secret, then call ``hash_records`` with it.

    The secret is in the site's ``bundle`` and is unlocked with
    ``private_key``. Both files are in data_folder. The hash file is locked
    to the link agent's public key, which the bundle holds beside the
    secret. The other arguments are passed on to ``hash_records``.
    """
    ctx = ValidationContext()
    secret, locked, _private = unlocked_secret(
        ctx, bundle, private_key, data_folder, provenance, agent=Role.LINK
    )
    return hash_records(
        patients,
        secret,
        fields,
        output,
        provenance=provenance,
        data_folder=data_folder,
        output_folder=output_folder,
        hashing=hashing,
        link_key=locked,
        ctx=ctx,
    )


def hash_records(
    patients: str | None = None,
    secret: str | None = None,
    fields: dict | None = None,
    output: str | None = None,
    *,
    provenance: dict,
    data_folder: Path | str,
    output_folder: Path | str,
    hashing: dict | None = None,
    link_key: PprlFile | None = None,
    ctx: ValidationContext | None = None,
) -> int:
    """Hash patient records.

    Read the cleaned patient file that pprl clean wrote, and check it.
    Prepare each field according to its type. Then write a hash file with
    one hash per record. Each hash comes with the record's study_id and
    nothing else. With a ``link_key``, the hash file is locked to the link
    agent's public key. Without one, as in a sweep, it is not locked.

    Parameters
    ----------
    patients : str
        Filename of the cleaned patient file (in data_folder).
    secret : str
        Shared secret for HMAC-based hashing.
    fields : dict
        The columns to hash, each with its weight and type.
    output : str
        Output filename for the hash file (in output_folder).
    provenance : dict
        The ``project``, ``bundle_set`` and ``site`` the file is for. The
        cleaned file must belong to them, and the hash file is written for them.
    hashing : dict
        The project's hashing settings, such as the hashes' length.
    link_key : PprlFile
        The site's bundle, whose secret is unlocked, which holds the link agent's
        public key, if the hash file is to be locked to it.
    ctx : ValidationContext
        Holds the problems already found, if any.

    Returns
    -------
    int
        0 on success, 1 on validation failure.
    """
    ctx = ValidationContext() if ctx is None else ctx
    site = check_site(ctx, provenance["site"])
    output_file_path = check_output(
        ctx, Label.OUTPUT_FILE, "output", output, output_folder
    )
    cleaned = check_pprl_input(
        ctx,
        Label.PATIENTS_FILE,
        patients,
        data_folder,
        "clean",
        provenance=provenance,
        site=site,
    )
    rows = check_patients(
        ctx, cleaned.members[Member.PATIENTS] if cleaned else None, patients, fields
    )
    _encoding.check_settings(ctx, hashing, [fields])
    if ctx.conclude():
        return 1
    # These are None only after a failure, which conclude has reported.
    fields, rows, secret = present(fields), present(rows), present(secret)
    output_file_path = present(output_file_path)
    settled = _encoding.settle(fields, hashing)

    stoppable("hash", len(rows))
    step(msg.STEP_HASHING, len(rows))
    hashed_data = _hash_rows(rows, secret, settled)
    output_df = rows[list(RECORD_COLUMNS)].copy()
    output_df["hash"] = [_encoding.hash_text(x) for x in hashed_data]
    output_df = output_df[list(HASH_COLUMNS)]
    step(msg.STEP_WRITING_HASHES)
    inputs = [cleaned] if cleaned else []
    if link_key is None:
        _pprl_file.write(
            output_file_path,
            "hashes",
            {Member.HASHES: output_df},
            provenance=provenance,
            inputs=inputs,
        )
    else:
        with scratch(output_folder) as working:
            _locking.write_for_agent(
                output_file_path,
                "hashes",
                {Member.HASHES: _locking.compress_frame(output_df, working, "hashes")},
                link_key,
                provenance=provenance,
                inputs=inputs,
            )

    finish_progress()
    fact("records", len(output_df))
    ok_user(msg.WROTE_HASHES(site=site, output=display_name(output_file_path)))
    return 0
