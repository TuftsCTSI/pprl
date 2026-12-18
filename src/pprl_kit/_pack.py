"""Run ``pprl pack``: prepare a site's kept tables for merging.

pack reads the rows that pprl hash kept from each table the project merges.
It writes them all into one pprl file. Each row's site id is replaced with a
person key, so no site id leaves the site. pack gives each patient the
study_id that pprl hash gave them, and the group id that the site's linkage
file gives that study_id. A patient who was not hashed has a random group
id from pprl hash instead. The person key is a keyed hash of the group id,
under a key made from the project's secret (see
``_locking.person_key``). Linked patients at different sites share a group
id, so their rows get the same person key, which only a holder of the
secret can make. So a separate merge agent can't join the tables to the
link agent's hashes by any key, even with the link agent's help. One agent
who both links and merges has deleted the hashes before any tables file can
reach them: pack needs the linkage file, which they send only once the
hashes are gone. The tables file is locked to the merge agent's public key,
which the site's bundle holds beside the secret.

- If the prepared file, linkage file, bundle or private key file is
  missing, damaged, or from another run, pack stops and writes nothing.
- The linkage file must be locked to this site's public key, as pprl link
  locks it, and is unlocked with the site's private key. It must have been
  linked from the hash file that this site sent, which pprl hash left in
  its outbox, and so from the prepared file that pprl hash wrote with it.
  It must give each of the prepared file's study_ids exactly one group id.
- pack also stops if a row breaks one of the project's rules, which means
  pprl hash should not have kept it. pack checks every rule again.
- pack keeps every row that pprl hash kept, whether or not its patient could
  be linked. The rows of a patient who was not hashed get person keys like
  any others, the same in every table, and the same if pack runs again. So
  the merge agent can't tell them from a hashed patient whom link left
  unlinked.
- pack stops if a row is of a patient to whom the prepared file gives no
  study_id or group id, because pprl hash gives one to every patient of the
  kept rows.
- Rows are written in person key order, and rows with the same person key
  are ordered by their values, so their order reveals nothing about the
  order of the site's export, or of its study_ids.

A table can be far larger than memory (tens of millions of rows), so pack
never holds a whole table in memory. It reads each table in chunks and
writes the rows into encrypted buckets on disk, inside the workspace. Each bucket
covers the same range of person keys in every table. pack then checks the
rules one bucket at a time. Once every table has passed, it sorts each
bucket in turn and writes the buckets in order (see ``_bucketed`` and
``_sorted``).

Once the tables file is written, pack deletes what the site exported and
every file made from it: the patient file, the project's tables, the
prepared file, the linkage file, and the hash file in the outbox. No
command can use them again, and pprl hash refuses to run while the tables
file is there. A pack that stops deletes nothing.

The packed file names the linkage file it took the group ids from as its
input. Its lineage holds every site's hash file, which lets merge confirm
that every site packed with linkage files from the same run of pprl link.
"""

import math
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from . import _locking
from . import _messages as msg
from ._inputs import (
    check_exact_columns,
    check_id_column,
    check_output,
    check_pprl_input,
    delete_spent,
    unlocked_secret,
)
from ._io import CHUNK_ROWS, display_name
from ._messages import Label
from ._pprl_file import PprlFileError, lineage_ids
from ._rules import bucket_rows, check_site_tables, keys_from, looked_in, violations
from ._shared import (
    GROUP_ID,
    LINKAGE_COLUMNS,
    PERSON_KEY,
    STUDY_ID,
    Member,
    Role,
    present,
)
from ._ui import (
    ValidationContext,
    advance,
    fact,
    finish_progress,
    ok_user,
    step,
    stoppable,
)
from ._working import Buckets, working_files

if TYPE_CHECKING:
    from ._pprl_file import PprlFile
    from ._working import WorkingFile, WorkingFiles

# A bucket holds about this many rows of the largest table. That is a few
# hundred MB once read, whatever the table's size.
BUCKET_ROWS = 1_000_000
# How many hexadecimal digits at the start of a person key choose its bucket.
_BUCKET_DIGITS = 8


def _patients(
    ctx: ValidationContext,
    prepared_file: PprlFile | None,
    id_column: str | None,
) -> tuple[pd.DataFrame | None, pd.DataFrame | None]:
    """Return the prepared file's study ids and not hashed members.

    Check their columns against ``id_column``, unless that is None, and that
    they list each patient once. Return None for both if a member is missing
    or a patient is listed twice; the failure is recorded.
    """
    if prepared_file is None:
        return None, None
    name = display_name(prepared_file.path)
    with ctx.attempt(Label.PREPARED_FILE, PprlFileError) as attempt:
        mapping, not_hashed = (
            pd.concat(list(prepared_file.chunks(member, CHUNK_ROWS)))
            for member in (Member.STUDY_IDS, Member.NOT_HASHED)
        )
    if attempt.failed:
        return None, None
    damaged = False
    if id_column is not None:
        columns_ok = [
            check_exact_columns(ctx, label, member, [id_column, other], name)
            for label, member, other in (
                (Label.STUDY_IDS_COLUMNS, mapping, STUDY_ID),
                (Label.NOT_HASHED_COLUMNS, not_hashed, GROUP_ID),
            )
        ]
        if all(columns_ok):
            ids = pd.concat([mapping[id_column], not_hashed[id_column]])
            damaged = bool(ids.duplicated().any())
    if damaged:
        ctx.fail(Label.PREPARED_FILE, msg.FILE_DAMAGED(name=name))
        return None, None
    return mapping, not_hashed


def pack(
    tables: dict | None = None,
    id_column: str | None = None,
    prepared: str | None = None,
    *,
    exports: str | None = None,
    patients: str | None = None,
    linkage: str | None = None,
    hashes: str | None = None,
    bundle: str | None = None,
    private_key: str | None = None,
    output: str | None = None,
    provenance: dict,
    data_folder: Path | str,
    output_folder: Path | str,
) -> int:
    """Write each of a site's kept tables with person keys in place of its ids.

    Parameters
    ----------
    tables : dict
        Each table's columns, primary key and rules, from the bundle.
    id_column : str
        The name of the site's id column (the project's `patient_id`).
    prepared : str
        Filename of the prepared file pprl hash wrote. It holds the rows
        kept from each table. Its study ids member gives the study_id for
        each site id that was hashed, and its not hashed member the group id
        of every other.
    exports : str, optional
        Name of the folder that holds the site's exported tables, one CSV
        file per table, which pprl hash read. Once the tables file is
        written, pack deletes the project's tables from it, and the folder
        too if nothing else is left in it.
    patients : str, optional
        Filename of the site's patient file, which pprl hash read. Once the
        tables file is written, pack deletes it.
    linkage : str
        Filename of the site's linkage file, which pprl link wrote. It gives
        each study_id its group id.
    hashes : str
        Filename of the hash file that the site sent, as pprl hash left it
        in the outbox. The linkage file must have been linked from it.
    bundle : str
        Filename of the site's bundle. Its secret makes the person keys, and
        the tables file is locked to the merge agent's public key, which the
        bundle holds beside the secret.
    private_key : str
        Filename of the site's private key file. It unlocks the secret.
    output : str
        Filename of the pprl file to write the tables to (in output_folder),
        locked to the merge agent's public key.
    provenance : dict
        The ``project``, ``bundle_set`` and ``site`` the files are for.

    Returns
    -------
    int
        0 on success, 1 on validation failure.
    """
    ctx = ValidationContext()
    site = provenance["site"]
    id_ok = check_id_column(ctx, id_column)
    tables_ok = check_site_tables(ctx, tables, id_column if id_ok else None)
    out_path = check_output(ctx, Label.OUTPUT_FILE, "output", output, output_folder)
    prepared_file = check_pprl_input(
        ctx,
        Label.PREPARED_FILE,
        prepared,
        data_folder,
        "prepared",
        provenance=provenance,
        site=site,
        lazy=True,
    )
    linkage_file = _linkage(
        ctx, (linkage, hashes, prepared), prepared_file, data_folder, provenance
    )
    secret, locked, private = unlocked_secret(
        ctx, bundle, private_key, data_folder, provenance, agent=Role.MERGE
    )
    linkage_rows = _unlocked_linkage(ctx, linkage_file, private)
    mapping, not_hashed = _patients(ctx, prepared_file, id_column if id_ok else None)
    group_of = _group_ids(ctx, linkage_rows, mapping, (linkage, prepared))
    with working_files(output_folder) as working:
        packed = {}
        if tables_ok and prepared_file and not ctx.has_failures:
            # These are None only after a failure.
            tables, mapping = present(tables), present(mapping)
            not_hashed = present(not_hashed)
            id_column, group_of = present(id_column), present(group_of)
            secret = present(secret)
            described = prepared_file.header["members"]
            size = sum(m["rows"] for m in described if m["name"] in tables)
            stoppable("pack", size)
            step(msg.STEP_REPLACING_IDS, size)
            groups = mapping[STUDY_ID].map(group_of)
            group_of_id = pd.Series(
                [*groups, *not_hashed[GROUP_ID]],
                index=[*mapping[id_column], *not_hashed[id_column]],
                dtype=object,
            )
            key_of = _person_keys(group_of_id, secret, provenance)
            packed = _bucketed(
                ctx, tables, prepared_file, key_of, id_column, working=working
            )
            if unknown := sum(table.unknown for table in packed.values()):
                ctx.fail(
                    Label.PREPARED_FILE,
                    msg.PACK_UNKNOWN_PATIENTS(count=unknown, prepared=prepared),
                )
            step(msg.STEP_CHECKING_TABLES, sum(len(t.buckets) for t in packed.values()))
            with_rows = _check_rules(ctx, packed, prepared_file, id_column)
            fact(
                "packed",
                {
                    name: {"with_rows": found, "without_rows": len(key_of) - found}
                    for name, found in with_rows.items()
                },
            )
        if ctx.conclude():
            return 1
        # These are None only after a failure, which conclude has reported.
        id_column, out_path = present(id_column), present(out_path)
        linkage_file, locked = present(linkage_file), present(locked)
        prepared_file = present(prepared_file)

        step(msg.STEP_SORTING, sum(t.buckets.rows for t in packed.values()))
        compressed = {}
        for name, table in packed.items():
            compressed[name] = _sorted(table, working.new(), id_column)
        step(msg.STEP_WRITING_PACKED)
        _locking.write_for_agent(
            out_path,
            "tables",
            compressed,
            locked,
            provenance=provenance,
            inputs=[linkage_file],
        )
    finish_progress()
    ok_user(msg.WROTE_TABLES(output=display_name(out_path), id=id_column))
    _delete_spent(
        Path(data_folder),
        present(tables),
        exports=exports,
        patients=patients,
        made=[prepared_file.path, linkage_file.path],
        sent=Path(data_folder) / present(hashes),
    )
    return 0


def _delete_spent(
    folder: Path,
    tables: dict,
    *,
    exports: str | None,
    patients: str | None,
    made: list[Path],
    sent: Path,
) -> None:
    """Delete what the site exported, and every file made from it, once packed.

    These are the patient file and the project's ``tables`` in the
    ``exports`` folder, in ``folder``; the ``made`` files, which are the
    prepared and linkage files; and the hash file that was ``sent``, in
    the outbox. No command can use them once the tables file is written.
    The exports folder, and the hash file's outbox folder, are deleted too
    if they are left empty.
    """
    exported = [folder / patients] if patients else []
    folders = [sent.parent]
    if exports:
        exported += [folder / exports / f"{name}.csv" for name in tables]
        folders.insert(0, folder / exports)
    delete_spent([*exported, *made, sent], folders)


def _linkage(
    ctx: ValidationContext,
    names: tuple[str | None, str | None, str | None],
    prepared_file: PprlFile | None,
    data_folder: Path | str,
    provenance: dict,
) -> PprlFile | None:
    """Return the site's linkage file, once it is checked against its other files.

    ``names`` are the linkage file's, the sent hash file's and the prepared
    file's. The linkage file must have been linked from the hash file that
    the site sent, and from ``prepared_file``. Return None if it fails;
    ``ctx`` records the problem.
    """
    linkage, hashes, prepared = names
    site = provenance["site"]
    linkage_file = check_pprl_input(
        ctx,
        Label.LINKAGE_FILE,
        linkage,
        data_folder,
        "linkage",
        provenance=provenance,
        site=site,
    )
    hashes_file = check_pprl_input(
        ctx,
        Label.SENT_HASHES,
        hashes,
        data_folder,
        "hashes",
        provenance=provenance,
        site=site,
        lazy=True,
    )
    if linkage_file is None:
        return None
    lineage = linkage_file.header["inputs"]
    if hashes_file and lineage_ids(lineage, "hashes").get(site) != hashes_file.id:
        ctx.fail(
            Label.LINKAGE_FILE,
            msg.PACK_OTHER_HASHES(linkage=linkage, hashes=hashes),
        )
        return None
    if prepared_file and lineage_ids(lineage, "prepared").get(site) != prepared_file.id:
        ctx.fail(
            Label.LINKAGE_FILE,
            msg.FILE_OTHER_RUN(name=prepared, linkage=linkage, site=site),
        )
        return None
    return linkage_file


def _unlocked_linkage(
    ctx: ValidationContext, linkage_file: PprlFile | None, private: PprlFile | None
) -> pd.DataFrame | None:
    """Return the rows of the site's ``linkage_file``, unlocked with ``private``.

    The file must be locked to the site's public key, as pprl link locks it.
    Return None if either file failed its own checks, or if this fails;
    ``ctx`` records the problem.
    """
    if linkage_file is None:
        return None
    if not linkage_file.locked:
        ctx.fail(
            Label.LINKAGE_FILE,
            msg.LINKAGE_NOT_LOCKED(
                name=display_name(linkage_file.path),
                site=linkage_file.header["site"],
            ),
        )
        return None
    if private is None:  # Its own check failed, and ctx has the problem.
        return None
    with ctx.attempt(Label.LINKAGE_FILE, PprlFileError):
        return _locking.unlock_linkage(linkage_file, private)
    return None


def _group_ids(
    ctx: ValidationContext,
    rows: pd.DataFrame | None,
    mapping: pd.DataFrame | None,
    names: tuple[str | None, str | None],
) -> pd.Series | None:
    """Return each study_id's group id, from the rows of the site's linkage file.

    ``mapping`` is the prepared file's study ids member. The linkage file
    must give each of its study_ids exactly one group id, and no other
    study_id any. ``names`` are the linkage file's and the prepared file's.
    Return None if it does not; ``ctx`` records the problem.
    """
    if rows is None or mapping is None or STUDY_ID not in mapping:
        return None
    if list(rows.columns) != list(LINKAGE_COLUMNS):
        ctx.fail(Label.LINKAGE_FILE, msg.FILE_DAMAGED(name=names[0]))
        return None
    study_ids = rows[STUDY_ID]
    if study_ids.duplicated().any() or set(study_ids) != set(mapping[STUDY_ID]):
        linkage, prepared = names
        ctx.fail(
            Label.LINKAGE_FILE,
            msg.PACK_LINKAGE_STUDY_IDS(linkage=linkage, prepared=prepared),
        )
        return None
    return pd.Series(rows[GROUP_ID].to_numpy(), index=study_ids.to_numpy())


def _person_keys(group_of: pd.Series, secret: str, provenance: dict) -> pd.Series:
    """Map each of the site's ids to its person key.

    ``group_of`` gives each id its group id. The key comes from ``secret``,
    for the project and bundle set in ``provenance``.
    """
    key = _locking.rekeying_key(secret, provenance)
    return pd.Series(
        [_locking.person_key(key, group) for group in group_of],
        index=group_of.index,
        dtype=object,
    )


@dataclass
class _Table:
    """A kept table's settings, and its rows in buckets on disk.

    Each row has its person key in place of its id (see ``_bucketed``).
    ``unknown`` counts the rows whose id has no person key, which are not in
    the buckets.
    """

    settings: dict
    buckets: Buckets
    unknown: int = 0


def _bucketed(
    ctx: ValidationContext,
    tables: dict,
    prepared_file: PprlFile,
    key_of: pd.Series,
    id_column: str,
    *,
    working: WorkingFiles,
) -> dict[str, _Table]:
    """Write each table of the prepared file into buckets in ``working``.

    Read one chunk at a time, and count the rows whose id has no person key
    in ``key_of``, which pack refuses. The others go into buckets by person
    key range, using the same ranges for every table. Return the _Tables by
    name. If the file does not hold the tables in ``tables`` the way pprl
    hash writes them, or cannot be read, record the failure in ``ctx`` and return
    an empty dict.
    """
    found = {name: prepared_file.member(name) for name in tables}
    described = {name: member for name, member in found.items() if member is not None}
    if len(described) != len(found) or any(
        described[name].get("columns") != settings["columns"]
        for name, settings in tables.items()
    ):
        ctx.fail(
            Label.PREPARED_FILE,
            msg.FILE_DAMAGED(name=display_name(prepared_file.path)),
        )
        return {}
    largest = max(described[name]["rows"] for name in tables)
    count = max(1, math.ceil(largest / BUCKET_ROWS))
    packed = {}
    with ctx.attempt(Label.PREPARED_FILE, PprlFileError):
        for name, settings in tables.items():
            table = _Table(settings, Buckets(working, count, settings["columns"]))
            for chunk in prepared_file.chunks(name, CHUNK_ROWS):
                keys = chunk[id_column].map(key_of)
                known = keys.notna()
                table.unknown += int((~known).sum())
                rows = chunk[known].copy()
                rows[id_column] = keys[known]
                table.buckets.append(rows, _bucket_of(rows[id_column], count))
                advance(len(chunk))
            packed[name] = table
        return packed
    return {}


def _bucket_of(keys: pd.Series, count: int) -> pd.Series:
    """Return the bucket, of ``count``, that each of the person ``keys`` goes in.

    Each bucket covers an equal range of keys, so the buckets in order hold
    the keys in order.

    The first _BUCKET_DIGITS digits of every key are decoded together, as
    big-endian whole numbers.

    >>> list(_bucket_of(pd.Series(["00" * 32, "80" * 32, "ff" * 32]), 4))
    [0, 2, 3]
    >>> list(_bucket_of(pd.Series([], dtype=object), 4))
    []
    """
    digits = "".join(keys.str.slice(0, _BUCKET_DIGITS))
    prefixes = np.frombuffer(bytes.fromhex(digits), f">u{_BUCKET_DIGITS // 2}")
    buckets = prefixes.astype("int64") * count // (1 << (4 * _BUCKET_DIGITS))
    return pd.Series(buckets, index=keys.index)


def _check_rules(
    ctx: ValidationContext,
    packed: dict[str, _Table],
    prepared_file: PprlFile,
    id_column: str,
) -> dict[str, int]:
    """Check that every row of every ``packed`` table meets the project's rules.

    pprl hash should have kept only such rows. Check one bucket at a time,
    every table's in turn. A table that rules look in has its bucket read
    once, both for those rules and for its own check. Record a failure in
    ``ctx`` for each table with a row that does not pass.

    Return how many patients each table has rows for: its person keys in
    ``id_column``. A person key's rows are all in one bucket, in every table.
    """
    buckets = {name: table.buckets for name, table in packed.items()}
    looked = looked_in({name: table.settings for name, table in packed.items()})
    bad, with_rows = dict.fromkeys(packed, 0), dict.fromkeys(packed, 0)
    # Every table has the same number of buckets (see _bucketed).
    count = max((len(b) for b in buckets.values()), default=0)
    for b in range(count):
        rows = bucket_rows(buckets, b, looked)
        keys = keys_from(rows)
        for name, table in packed.items():
            found = rows(name)
            bad[name] += violations(table.settings, found, keys)
            with_rows[name] += found[id_column].nunique()
            advance()
    for name, count_bad in bad.items():
        if count_bad:
            ctx.fail(
                Label.TABLE(table=name),
                msg.PACK_NOT_SELECTED(
                    count=count_bad, table=name, name=display_name(prepared_file.path)
                ),
            )
    return with_rows


def _sorted(table: _Table, file: WorkingFile, id_column: str) -> _locking.Compressed:
    """Compress a table's rows into ``file`` in person key order, as packed.

    Work from the table's buckets, one bucket at a time. Rows with the same
    person key are ordered by their values, compared as text, so identical
    rows are interchangeable and the order of the export is lost.
    The person key replaces the id column.
    """
    columns = [PERSON_KEY if c == id_column else c for c in table.settings["columns"]]

    def in_order(part: pd.DataFrame) -> pd.DataFrame:
        advance(len(part))
        by = [id_column, *(c for c in part.columns if c != id_column)]
        return part.sort_values(by).set_axis(columns, axis="columns")

    with _locking.compressing(file) as write:
        rows = table.buckets.spool(write, columns, in_order)
    return _locking.Compressed(file, rows, columns)
