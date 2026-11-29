"""Run ``pprl pack``: prepare a site's selected tables for the merge agent.

pack reads the rows that pprl select kept from each table the project
merges. It writes them all into one pprl file. Each row's site id is
replaced with a person key, so no site id leaves the site. pack gives each
patient the study_id that pprl clean gave them, and the group id that the
site's linkage file gives that study_id. The person key is a keyed hash of
the group id, under a key made from the project's secret (see
``_locking.person_key``). Linked patients at different sites share a group
id, so their rows get the same person key, which only a holder of the
secret can make.

- If a selected file, cleaned patient file, linkage file, secret file or
  private key file is missing, damaged, or from another run, pack stops and
  writes nothing. (Clean must have read the same selected file that pack
  reads.)
- The linkage file must have been linked from the hash file that this site
  sent, which pprl hash left in its outbox, and from the cleaned patient
  file that pack reads. It must give each of the cleaned file's study_ids
  exactly one group id.
- pack also stops if a row breaks one of the project's rules, which means
  select should not have written it. pack checks
  every rule again.
- A row whose id has no study_id is left out, with a warning that gives the
  count. This happens for a patient that clean set aside, or one that is
  not in the patient file at all.
- Rows are written in person key order, so their order reveals nothing
  about the order of the site's export, or of its study_ids.

A table can be far larger than memory (tens of millions of rows), so pack
never holds a whole table in memory. It reads each table in chunks and
writes the rows into buckets on disk, inside the workspace. Each bucket
covers the same range of person keys in every table. pack then checks the
rules one bucket at a time. Once every table has passed, it sorts each
bucket in turn and writes the buckets in order (see ``_bucketed`` and
``_sorted``).

The packed file names the linkage file it took the group ids from as its
input. Its lineage holds every site's hash file, which lets merge confirm
that every site packed with linkage files from the same run of pprl link.

The packed file also holds the site's public key, in its ``public key``
member, so that the merge agent can lock the merged dataset to it. pack
derives the key from the site's private key file, and never writes the
private key.
"""

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pandas as pd

from . import _locking, _pprl_file
from . import _messages as msg
from ._inputs import (
    check_exact_columns,
    check_id_column,
    check_output,
    check_pprl_input,
    unlocked_secret,
)
from ._io import CHUNK_ROWS, Buckets, display_name, scratch
from ._messages import Label
from ._pprl_file import PprlFileError, lineage_ids
from ._rules import bucket_keys, check_site_tables, violations
from ._shared import GROUP_ID, PERSON_KEY, STUDY_ID, Member
from ._ui import (
    ValidationContext,
    advance,
    finish_progress,
    ok_user,
    step,
    stoppable,
    warn_user,
)

if TYPE_CHECKING:
    from pathlib import Path

    from ._pprl_file import PprlFile, Spooled

# A bucket holds about this many rows of the largest table. That is a few
# hundred MB once read, whatever the table's size.
BUCKET_ROWS = 1_000_000
# How many hexadecimal digits at the start of a person key choose its bucket.
_BUCKET_DIGITS = 8
# The steps of pack's progress bar, with each step's share of the bar.
STEPS = (
    (msg.STEP_READING_SELECTED, 2),
    (msg.STEP_REPLACING_IDS, 43),
    (msg.STEP_CHECKING_TABLES, 16),
    (msg.STEP_SORTING, 23),
    (msg.STEP_WRITING_PACKED, 16),
)


def _study_ids(
    ctx: ValidationContext,
    clean_file: PprlFile | None,
    cleaned: str | None,
    id_column: str | None,
) -> pd.DataFrame | None:
    """Return the cleaned patient file's study_ids member.

    Check its columns against ``id_column``, unless that is None. Return None
    if the member is missing; the failure is recorded.
    """
    if clean_file is None:
        return None
    mapping = clean_file.members.get(Member.STUDY_IDS)
    if mapping is None:
        ctx.fail(
            Label.PATIENTS_FILE, msg.FILE_DAMAGED(name=display_name(clean_file.path))
        )
    elif id_column is not None:
        check_exact_columns(
            ctx, Label.STUDY_IDS_COLUMNS, mapping, [id_column, STUDY_ID], cleaned
        )
    return mapping


def pack(
    tables: dict | None = None,
    id_column: str | None = None,
    selected: str | None = None,
    cleaned: str | None = None,
    patients: str | None = None,
    *,
    linkage: str | None = None,
    hashes: str | None = None,
    secret_file: str | None = None,
    private_key: str | None = None,
    flagged: str | None = None,
    output: str | None = None,
    provenance: dict,
    data_folder: Path | str,
    output_folder: Path | str,
) -> int:
    """Write each of a site's selected tables with person keys in place of its ids.

    Parameters
    ----------
    tables : dict
        Each table's columns, primary key and rules, from the bundle.
    id_column : str
        The name of the site's id column (the project's `id`).
    selected : str
        Filename of the selected tables file pprl select wrote.
    cleaned : str
        Filename of the cleaned patient file pprl clean wrote. Its
        ``study_ids`` member gives the study_id for each site id.
    patients, flagged : str
        The names of the patient file that clean read, and of the file of
        rows clean set aside. They are used in the warning about rows left
        out.
    linkage : str
        Filename of the site's linkage file, which pprl link wrote. It gives
        each study_id its group id.
    hashes : str
        Filename of the hash file that the site sent, as pprl hash left it
        in the outbox. The linkage file must have been linked from it.
    secret_file : str
        Filename of the site's secret file. The secret makes the person keys.
    private_key : str
        Filename of the site's private key file. It unlocks the secret, and
        the tables file holds its public key.
    output : str
        Filename of the pprl file to write the tables to (in output_folder).
    provenance : dict
        The ``project``, bundle ``set`` and ``site`` the files are for.

    Returns
    -------
    int
        0 on success (even with rows left out), 1 on validation failure.
    """
    ctx = ValidationContext()
    site = provenance["site"]
    id_ok = check_id_column(ctx, id_column)
    tables_ok = check_site_tables(ctx, tables, id_column if id_ok else None)
    out_path = check_output(ctx, Label.OUTPUT_FILE, "output", output, output_folder)
    selected_file = check_pprl_input(
        ctx,
        Label.SELECTED_FILE,
        selected,
        data_folder,
        "selected",
        provenance=provenance,
        site=site,
        lazy=True,
    )
    clean_file = check_pprl_input(
        ctx,
        Label.PATIENTS_FILE,
        cleaned,
        data_folder,
        "clean",
        provenance=provenance,
        site=site,
    )
    linkage_file = _linkage(
        ctx, (linkage, hashes, cleaned), clean_file, data_folder, provenance
    )
    secret, private = unlocked_secret(
        ctx, secret_file, private_key, data_folder, provenance
    )
    public_key = _public_key(ctx, private)
    if (
        selected_file
        and clean_file
        and lineage_ids(clean_file.header["inputs"], "selected")
        != {site: selected_file.id}
    ):
        ctx.fail(
            Label.SELECTED_FILE,
            msg.PACK_OTHER_SELECTION(cleaned=cleaned, selected=selected),
        )
        selected_file = None
    mapping = _study_ids(ctx, clean_file, cleaned, id_column if id_ok else None)
    group_of = _group_ids(ctx, linkage_file, mapping, (linkage, cleaned))
    with scratch(output_folder) as working:
        packed = {}
        if tables_ok and selected_file and not ctx.has_failures:
            # These are None only after a failure.
            if (
                tables is None
                or mapping is None
                or id_column is None
                or group_of is None
                or secret is None
            ):
                raise AssertionError
            described = selected_file.header["members"]
            size = sum(m["rows"] for m in described if m["name"] in tables)
            stoppable("pack", size)
            step(msg.STEP_REPLACING_IDS, size)
            key_of = _person_keys(mapping, id_column, group_of, secret, provenance)
            packed = _bucketed(
                ctx, tables, selected_file, key_of, id_column, working=working
            )
            step(msg.STEP_CHECKING_TABLES, sum(len(t.buckets) for t in packed.values()))
            for name in packed:
                _check_rules(ctx, name, packed, selected_file)
        if ctx.conclude():
            return 1
        # These are None only after a failure, which conclude has reported.
        if (
            id_column is None
            or out_path is None
            or linkage_file is None
            or public_key is None
        ):
            raise AssertionError

        step(msg.STEP_SORTING, sum(t.buckets.rows for t in packed.values()))
        for name, table in packed.items():
            if table.unknown:
                warn_user(
                    msg.PACK_LEFT_OUT(
                        count=table.unknown,
                        table=name,
                        patients=patients,
                        flagged=flagged,
                    )
                )
        spooled = {
            name: _sorted(table, working / f"{name}.csv", id_column)
            for name, table in packed.items()
        }
        step(msg.STEP_WRITING_PACKED)
        _pprl_file.write(
            out_path,
            "tables",
            {Member.PUBLIC_KEY: public_key, **spooled},
            provenance=provenance,
            inputs=[linkage_file],
        )
    finish_progress()
    ok_user(
        msg.WROTE_TABLES(
            count=len(spooled), output=display_name(out_path), id=id_column
        )
    )
    return 0


def _linkage(
    ctx: ValidationContext,
    names: tuple[str | None, str | None, str | None],
    clean_file: PprlFile | None,
    data_folder: Path | str,
    provenance: dict,
) -> PprlFile | None:
    """Return the site's linkage file, once it is checked against its other files.

    ``names`` are the linkage file's, the sent hash file's and the cleaned
    patient file's. The linkage file must have been linked from the hash
    file that the site sent, and from ``clean_file``. Return None if it
    fails; ``ctx`` records the problem.
    """
    linkage, hashes, cleaned = names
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
    if clean_file and lineage_ids(lineage, "clean").get(site) != clean_file.id:
        ctx.fail(
            Label.LINKAGE_FILE,
            msg.FILE_OTHER_RUN(name=cleaned, linkage=linkage, site=site),
        )
        return None
    return linkage_file


def _group_ids(
    ctx: ValidationContext,
    linkage_file: PprlFile | None,
    mapping: pd.DataFrame | None,
    names: tuple[str | None, str | None],
) -> pd.Series | None:
    """Return each study_id's group id, from the site's linkage file.

    ``mapping`` is the cleaned patient file's study_ids member. The linkage
    file must give each of its study_ids exactly one group id, and no other
    study_id any. ``names`` are the linkage file's and the cleaned patient
    file's. Return None if it does not; ``ctx`` records the problem.
    """
    if linkage_file is None or mapping is None or STUDY_ID not in mapping:
        return None
    rows = linkage_file.members[Member.LINKAGE]
    study_ids = rows[STUDY_ID]
    if study_ids.duplicated().any() or set(study_ids) != set(mapping[STUDY_ID]):
        linkage, cleaned = names
        ctx.fail(
            Label.LINKAGE_FILE,
            msg.PACK_LINKAGE_STUDY_IDS(linkage=linkage, cleaned=cleaned),
        )
        return None
    return pd.Series(rows[GROUP_ID].to_numpy(), index=study_ids.to_numpy())


def _person_keys(
    mapping: pd.DataFrame,
    id_column: str,
    group_of: pd.Series,
    secret: str,
    provenance: dict,
) -> pd.Series:
    """Map each of the site's ids to its person key.

    ``mapping`` gives each id its study_id, and ``group_of`` each study_id
    its group id. The key comes from ``secret``, for the project and bundle
    set in ``provenance``.
    """
    key = _locking.rekeying_key(secret, provenance)
    groups = mapping[STUDY_ID].map(group_of)
    return pd.Series(
        [_locking.person_key(key, group) for group in groups],
        index=mapping[id_column].to_numpy(),
        dtype=object,
    )


def _public_key(ctx: ValidationContext, private: PprlFile | None) -> dict | None:
    """Return the site's public key, derived from its private key file ``private``.

    Return None if the file is missing or unusable; ``ctx`` records the
    problem.
    """
    if private is None:
        return None
    with ctx.attempt(Label.PRIVATE_KEY, PprlFileError):
        return _locking.public_key_of(private)
    return None


@dataclass
class _Table:
    """A selected table's settings, and its rows in buckets on disk.

    Each row has its person key in place of its id (see ``_bucketed``). The
    object also counts the rows left out because their ids have no study_id.
    """

    settings: dict
    buckets: Buckets
    unknown: int = 0


def _bucketed(
    ctx: ValidationContext,
    tables: dict,
    selected_file: PprlFile,
    key_of: pd.Series,
    id_column: str,
    *,
    working: Path,
) -> dict[str, _Table]:
    """Write each table of the selected file into buckets in ``working``.

    Read one chunk at a time, and keep only rows whose id has a person key
    in ``key_of``. Rows go into buckets by person key range, using the same
    ranges for every table. Return the _Tables by name. Return None if the
    file does not hold the tables in ``tables`` the way select writes them.
    """
    found = {name: selected_file.member(name) for name in tables}
    described = {name: member for name, member in found.items() if member is not None}
    if len(described) != len(found) or any(
        described[name].get("columns") != settings["columns"]
        for name, settings in tables.items()
    ):
        ctx.fail(
            Label.SELECTED_FILE,
            msg.FILE_DAMAGED(name=display_name(selected_file.path)),
        )
        return {}
    largest = max(described[name]["rows"] for name in tables)
    count = max(1, math.ceil(largest / BUCKET_ROWS))
    packed = {}
    with ctx.attempt(Label.SELECTED_FILE, PprlFileError):
        for name, settings in tables.items():
            table = _Table(settings, Buckets(working, name, count, settings["columns"]))
            for chunk in selected_file.chunks(name, CHUNK_ROWS):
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

    >>> list(_bucket_of(pd.Series(["00" * 32, "80" * 32, "ff" * 32]), 4))
    [0, 2, 3]
    """
    prefixes = keys.str.slice(0, _BUCKET_DIGITS).map(lambda digits: int(digits, 16))
    return prefixes.astype("int64") * count // (1 << (4 * _BUCKET_DIGITS))


def _check_rules(
    ctx: ValidationContext,
    name: str,
    packed: dict[str, _Table],
    selected_file: PprlFile,
) -> None:
    """Check that every row of the table ``name`` meets the project's rules.

    Select should have written only such rows. Check one bucket at a time,
    and return whether every row passes.
    """
    table = packed[name]
    buckets = {other: t.buckets for other, t in packed.items()}
    bad = 0
    for b, rows in enumerate(table.buckets):
        bad += violations(table.settings, rows, bucket_keys(buckets, b))
        advance()
    label = Label.TABLE(table=name)
    if bad:
        ctx.fail(
            label,
            msg.PACK_NOT_SELECTED(
                count=bad, table=name, name=display_name(selected_file.path)
            ),
        )


def _sorted(table: _Table, spool: Path, id_column: str) -> Spooled:
    """Write a table's rows to ``spool`` in person key order, as the packed member.

    Work from the table's buckets, one bucket at a time. Rows with the same
    person key keep the order select wrote them in. The person key replaces
    the id column.
    """
    columns = [PERSON_KEY if c == id_column else c for c in table.settings["columns"]]

    def in_order(part: pd.DataFrame) -> pd.DataFrame:
        advance(len(part))
        order = part[id_column].sort_values(kind="stable").index
        return part.loc[order].set_axis(columns, axis="columns")

    rows = table.buckets.spool(spool, columns, in_order)
    return _pprl_file.Spooled(spool, rows, columns)
