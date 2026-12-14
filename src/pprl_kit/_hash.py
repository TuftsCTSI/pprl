"""Run ``pprl hash``: turn a site's cleaned patients into Bloom filter hashes (CLKs).

The command checks all of its inputs before it writes any output. It reads
input files from ``data_folder`` and writes output to ``output_folder``.
The CLI passes the workspace for both.
"""

from itertools import repeat
from typing import TYPE_CHECKING

from . import _locking, _pprl_file, _system
from . import _messages as msg
from ._inputs import (
    check_fill_ratio,
    check_hash_length,
    check_output,
    check_patients,
    check_pprl_input,
    check_project_salt,
    check_record_salt,
    check_site,
    check_xor_folds,
    unlocked_secret,
)
from ._io import display_name, scratch
from ._messages import Label
from ._schema import (
    KDF_INFO,
    KEY_SIZE,
    Encoding,
    encoding,
    hash_text,
    record_salt_values,
)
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
from .derived.data61 import clkhash

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path

    import pandas as pd
    from bitarray import bitarray

    from ._pprl_file import PprlFile

# Records are hashed in chunks of HASH_CHUNK_ROWS. When there is more than one
# chunk, the chunks run in worker processes. The result is the same either
# way.
HASH_CHUNK_ROWS = 10_000
# HKDF derives a key for each place in a record, in order: the record's row
# number, then its RECORD_COLUMNS, then its fields. Only the fields are
# hashed, so each field uses the key at its own place after the first
# KEY_PLACES_SKIPPED. Changing this would change every hash.
KEY_PLACES_SKIPPED = 1 + len(RECORD_COLUMNS)


def _salted_records(
    rows: pd.DataFrame, settled: Encoding, record_salt: dict | None
) -> dict:
    """Group the records in ``rows`` by the HKDF salt each one uses.

    Each group gives the salt, the records' positions, and the records. A
    record is its fields' values, in order. Without a ``record_salt``, all
    records share the project's salt, if any. With one, each record's salt is
    the project's salt followed by the record's own salt value.
    """
    records = list(rows[list(settled.fields)].itertuples(index=False, name=None))
    if record_salt is None:
        return {settled.salt: (range(len(records)), records)}
    groups = {}
    for place, (record, value) in enumerate(
        zip(records, record_salt_values(rows, record_salt), strict=True)
    ):
        salt = (settled.salt or b"") + b"\0" + value.encode("utf-8")
        places, salted = groups.setdefault(salt, ([], []))
        places.append(place)
        salted.append(record)
    return groups


def _hash_chunk(
    records: Sequence[tuple[str, ...]], keys: tuple[bytes, ...], settled: Encoding
) -> list[bitarray]:
    """Hash each of ``records``, using its fields' ``keys``."""
    return [
        clkhash.encode(
            record,
            keys,
            settled.bits,
            length=settled.hash_length,
            xor_folds=settled.xor_folds,
        )
        for record in records
    ]


def _hash_rows(
    rows: pd.DataFrame,
    secret: str,
    settled: Encoding,
    workers: int | None = None,
    chunk_rows: int = HASH_CHUNK_ROWS,
    *,
    record_salt: dict | None = None,
) -> list:
    """Hash each row of ``rows``, in order, as ``settled`` says.

    The work runs in worker processes that leave Ctrl+C to pprl.

    ``rows`` is a DataFrame of the record columns and the fields, as
    ``check_patients`` returns it. Every field's value is a string.

    With a ``record_salt``, records with different salt values get different
    keys, so the same bigram sets different bits in them (see
    ``record_salt_values``).
    """
    order, chunks, keys = [], [], []
    places = KEY_PLACES_SKIPPED + len(settled.fields)
    for salt, (positions, salted) in _salted_records(
        rows, settled, record_salt
    ).items():
        salted_keys = clkhash.field_keys(
            secret.encode("utf-8"), places, key_size=KEY_SIZE, salt=salt, info=KDF_INFO
        )[KEY_PLACES_SKIPPED:]
        order.extend(positions)
        for start in range(0, len(salted), chunk_rows):
            chunks.append(salted[start : start + chunk_rows])
            keys.append(salted_keys)
    workers = min(workers or _system.cpus(), len(chunks))
    # The repeat() iterator never ends, so the chunks decide the length.
    if workers <= 1:
        hashed = _collected(map(_hash_chunk, chunks, keys, repeat(settled)))
    else:
        with worker_pool(workers) as pool:
            hashed = _collected(pool.map(_hash_chunk, chunks, keys, repeat(settled)))
    in_order = [None] * len(hashed)
    for place, clk in zip(order, hashed, strict=True):
        in_order[place] = clk
    return in_order


def _collected(results: Iterable) -> list:
    """Collect every hash from ``results``, each chunk as _hash_chunk returns it.

    The progress bar counts records, never chunks. With a record salt, the
    number of chunks depends on the salt values, so showing it could reveal
    something about them.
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
    hash_length: int | None = None,
    fill_ratio: float | None = None,
    xor_folds: int = 0,
    project_salt: str | None = None,
    record_salt: dict | None = None,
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
        hash_length=hash_length,
        fill_ratio=fill_ratio,
        xor_folds=xor_folds,
        project_salt=project_salt,
        record_salt=record_salt,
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
    hash_length: int | None = None,
    fill_ratio: float | None = None,
    xor_folds: int = 0,
    project_salt: str | None = None,
    record_salt: dict | None = None,
    link_key: PprlFile | None = None,
    ctx: ValidationContext | None = None,
) -> int:
    """Hash patient records into Bloom filter hashes.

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
        The ``project``, bundle ``set`` and ``site`` the file is for. The
        cleaned file must belong to them, and the hash file is written for them.
    hash_length : int
        The number of bits in each hash (see ``field_bits``).
    fill_ratio : float
        The bits that all fields together set, divided by ``hash_length``.
    xor_folds : int
        How many times to fold the hashes (see ``encoding``).
    project_salt : str
        The salt for every record's keys, if any (see ``encoding``).
    record_salt : dict
        The setting that salts each record's keys separately, if any (see
        ``record_salt_values``).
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
    check_hash_length(ctx, hash_length, fields)
    check_fill_ratio(ctx, fill_ratio)
    check_xor_folds(ctx, xor_folds, hash_length)
    check_project_salt(ctx, project_salt)
    check_record_salt(ctx, record_salt, fields)
    if ctx.conclude():
        return 1
    # These are None only after a failure, which conclude has reported.
    fields, rows, secret = present(fields), present(rows), present(secret)
    hash_length, fill_ratio = present(hash_length), present(fill_ratio)
    output_file_path = present(output_file_path)
    settled = encoding(
        fields,
        hash_length=hash_length,
        fill_ratio=fill_ratio,
        xor_folds=xor_folds,
        project_salt=project_salt,
    )

    stoppable("hash", len(rows))
    step(msg.STEP_HASHING, len(rows))
    hashed_data = _hash_rows(rows, secret, settled, record_salt=record_salt)
    output_df = rows[list(RECORD_COLUMNS)].copy()
    output_df["hash"] = [hash_text(x) for x in hashed_data]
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
