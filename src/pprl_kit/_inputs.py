"""Check a command's inputs, recording each problem as a row of a table.

Every command checks all of its inputs before it writes anything. The
inputs are files and their names, file contents, and settings. Each check
returns what it checked (a path, a DataFrame or a value), or None if the
check failed. The wording comes from the message catalog.
"""

import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pandas as pd

from . import _encoding, _locking, _pprl_file, _system, _wording
from . import _messages as msg
from ._io import (
    OutsideWorkspaceError,
    csv_chunks,
    display_name,
    remove,
    remove_folder,
    spreadsheet_rows,
    validated_file_path,
    validated_out_path,
)
from ._messages import Label
from ._names import SITE, check_names
from ._schema import (
    FIELD_KEYS,
    FORMATS,
    PREPARERS,
    field_problems,
    field_types,
    required_fields,
)
from ._shared import (
    CHECKED_FIELD_KEYS,
    STUDY_ID,
    Member,
    Role,
    is_number,
    is_whole_number,
    repeated,
)
from ._ui import ValidationContext, info_log, note_user, warn_user

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Sequence

    from ._pprl_file import PprlFile

# ---------------------------------------------------------------------------
# Files and their names
# ---------------------------------------------------------------------------


def _checked_path(
    ctx: ValidationContext,
    label: str,
    find: Callable[[], Path],
    problems: tuple[type[Exception], ...],
) -> Path | None:
    """Return the path that ``find()`` returns, or record its problem and return None.

    If ``find()`` raises one of ``problems``, the recorded row holds that
    error's message.
    """
    with ctx.attempt(label, problems):
        return find()
    return None


def check_input(
    ctx: ValidationContext,
    label: str,
    key: str,
    kind: str,
    name: str | None,
    *,
    folder: Path | str,
    supplied: bool = False,
) -> Path | None:
    """Check that the input file ``name`` (from setting ``key``) exists.

    ``supplied`` means the user named the file, so every message marks the
    name that way, so that the log withholds it.
    """
    return _checked_path(
        ctx,
        label,
        lambda: validated_file_path(key, kind, name, folder, supplied=supplied),
        (FileNotFoundError, TypeError, ValueError),
    )


def check_output(
    ctx: ValidationContext,
    label: str,
    key: str,
    name: str | None,
    folder: Path | str,
) -> Path | None:
    """Check that the output ``name`` (from setting ``key``) does not exist yet.

    The output may be a file or a folder. It must be inside the workspace.
    """
    return _checked_path(
        ctx,
        label,
        lambda: validated_out_path(key, name, folder),
        (FileExistsError, OutsideWorkspaceError, TypeError, ValueError),
    )


# How many bytes at the start of a file are examined to see how it was saved.
_SAMPLED = 64 * 1024


def _endings(data: bytes) -> str:
    r"""Name the line endings used at the start of a file.

    The result is Windows, Unix, classic Mac, mixed or none.

    >>> _endings(b"a,b\r\n1,2\r\n"), _endings(b"a\nb\r\n"), _endings(b"a,b")
    ('\r\n', 'mixed', 'none')
    """
    windows = data.count(b"\r\n")
    unix = data.count(b"\n") - windows
    mac = data.count(b"\r") - windows
    found = [e for e, n in (("\r\n", windows), ("\n", unix), ("\r", mac)) if n]
    return found[0] if len(found) == 1 else ("mixed" if found else "none")


def log_csv(path: Path, rows: int, columns: int, *, supplied: bool = False) -> None:
    """Log how a CSV file that a command read was saved, and its shape.

    Never log its contents or its column names, which the user supplied.
    Also leave out its name if the user ``supplied`` it.
    """
    with Path(path).open("rb") as handle:
        start = handle.read(_SAMPLED)
    encoding = "utf-8-sig" if start.startswith(b"\xef\xbb\xbf") else "utf-8"
    info_log(
        msg.INFO_INPUT_CSV(
            name=display_name(path, supplied=supplied),
            size=_wording.size(path.stat().st_size),
            rows=rows,
            columns=columns,
            encoding=msg.ENCODINGS[encoding],
            endings=msg.LINE_ENDINGS[_endings(start)],
        )
    )


def log_pprl_file(path: Path, pprl_file: PprlFile) -> None:
    """Log a pprl file that a command read.

    Log the header's kind, release and random ids, the members' shapes, and
    the files it was made from.
    """
    header = pprl_file.header
    members = _wording.listed(
        msg.INFO_MEMBER(
            name=m["name"], rows=m.get("rows", 0), columns=len(m.get("columns", ()))
        )
        for m in header["members"]
    )
    inputs = _wording.listed(
        msg.INFO_FROM_FILE(kind=entry["kind"], id=entry["id"])
        for entry in header["inputs"]
    )
    info_log(
        msg.INFO_INPUT_PPRL(
            name=_file_name(path),
            size=_wording.size(path.stat().st_size),
            kind=header["kind"],
            release=header["release"],
            id=header["id"],
            bundle_set=header["bundle_set"],
            members=members,
            inputs=msg.INFO_FROM(files=inputs) if inputs else "",
        )
    )


def check_csv(
    ctx: ValidationContext,
    label: str,
    path: Path | None,
    *,
    need_rows: bool = False,
    supplied: bool = False,
    needed: Collection[str] | None = None,
) -> tuple[pd.DataFrame | None, bool]:
    """Read the CSV file at ``path`` (from check_input), recording problems in ctx.

    Return its rows, and whether the whole file was read without a problem.
    If not, the rows are those that could be read, or None, and are fit only
    for checking (see csv_chunks).

    With ``need_rows``, a file with a header but no rows fails. ``supplied``
    means the user named the file (see check_input). ``needed`` gives the
    columns that the caller will use, if not all of them (see csv_chunks).
    """
    if path is None:
        return None, False
    chunks = []
    with ctx.attempt(label, ValueError) as attempt:
        for chunk in csv_chunks(path, supplied=supplied, needed=needed):
            chunks.append(chunk)  # noqa: PERF402 (keeps the chunks before a problem)
    df = pd.concat(chunks) if chunks else None
    if attempt.failed or df is None:
        return df, False
    log_csv(path, len(df), len(df.columns), supplied=supplied)
    if need_rows and len(df) == 0:
        ctx.fail(label, msg.FILE_NO_ROWS(name=display_name(path, supplied=supplied)))
        return df, False
    return df, True


def check_input_csv(
    ctx: ValidationContext,
    labels: tuple[str, str],
    key: str,
    kind: str,
    name: str | None,
    *,
    folder: Path | str,
    need_rows: bool = False,
    supplied: bool = False,
) -> tuple[Path | None, pd.DataFrame | None]:
    """Run check_input, then check_csv. ``labels`` are for the file and its contents.

    Return the path, and the rows that could be read, or None if there are none
    because of a problem.
    """
    file_label, content_label = labels
    path = check_input(
        ctx, file_label, key, kind, name, folder=folder, supplied=supplied
    )
    df, whole = check_csv(
        ctx, content_label, path, need_rows=need_rows, supplied=supplied
    )
    return path, df if whole or (df is not None and len(df)) else None


# ---------------------------------------------------------------------------
# File contents
# ---------------------------------------------------------------------------


def check_sites(
    ctx: ValidationContext,
    sites: object,
    not_list: _wording.Message,
    at_least: int = 1,
) -> bool:
    """Check `sites`, and return whether it is usable.

    `sites` must be a list of at least ``at_least`` names that can be a
    site's; ``not_list`` is the message if it is not.
    """
    if not (isinstance(sites, list) and len(sites) >= at_least):
        ctx.fail(Label.SITES, not_list(value=_wording.shown(sites)))
        return False
    return check_names(ctx, Label.SITES, sites, SITE)


def check_columns(
    ctx: ValidationContext,
    label: str,
    df: pd.DataFrame | None,
    required: Iterable[str],
    path: Path | str | None,
) -> bool:
    """Check that every required column exists in df.

    Return True if all are present, and False otherwise.
    """
    if df is None:
        return False
    missing = [c for c in required if c not in df.columns]
    if missing:
        ctx.fail(label, _missing_columns(df, missing, path))
        return False
    return True


def ignored_columns(found: Iterable[str], used: Collection[str]) -> list[str]:
    """List the columns of a site's export that the project does not use.

    ``found`` gives the export's columns, and ``used`` those the project uses.
    """
    return [column for column in found if column not in used]


def note_ignored_columns(path: Path | str, columns: list[str]) -> None:
    """Name the ``columns`` of the export at ``path`` that were ignored, if any.

    Their names are text the user supplied, which the log withholds.
    """
    if columns:
        note_user(
            msg.IGNORED_COLUMNS(
                name=display_name(path), columns=[_wording.supplied(c) for c in columns]
            )
        )


def _file_name(path: Path | str | None) -> str:
    """Return the name of the file whose rows are checked (see display_name)."""
    if path is None:  # Never: a file's rows always come with its name.
        raise AssertionError
    return display_name(path)


def _missing_columns(
    df: pd.DataFrame, missing: Iterable[str], path: Path | str | None
) -> str:
    """Return the message for missing columns. It also lists the file's columns."""
    return msg.MISSING_COLUMNS(
        name=_file_name(path),
        columns=[_wording.supplied(column) for column in missing],
        found=_wording.supplied_list(df.columns),
    )


def badly_written(ids: pd.Series) -> pd.Series:
    """Find the ids that are blank or have spaces around them.

    pprl compares ids exactly as they are written and never repairs one.

    >>> list(badly_written(pd.Series(["1", "", " ", "2 ", "A 3"])))
    [False, True, True, True, False]
    """
    stripped = ids.str.strip()
    return (stripped == "") | (ids != stripped)


def check_ids(
    ctx: ValidationContext,
    label: str,
    df: pd.DataFrame,
    path: Path | str | None,
    column: str = STUDY_ID,
) -> bool:
    """Check that every id in ``column`` has no surrounding spaces and is unique.

    Each offending row is listed by its row number, never by its id.
    """
    ok = True
    ids = df[column]
    bad = badly_written(ids)
    if bad.any():
        ctx.fail(
            label,
            msg.IDS_INVALID(
                column=column,
                name=_file_name(path),
                count=int(bad.sum()),
                rows=spreadsheet_rows(df.index[bad]),
            ),
        )
        ok = False
    counts = ids[~bad].value_counts()
    repeated = counts[counts > 1].index
    if len(repeated):
        ctx.fail(
            label,
            msg.DUPLICATE_IDS(
                column=column,
                name=_file_name(path),
                count=len(repeated),
                rows=spreadsheet_rows(df.index[ids.isin(repeated) & ~bad]),
            ),
        )
        ok = False
    return ok


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


def check_number_in_range(
    ctx: ValidationContext,
    label: str,
    message: _wording.Message,
    value: object,
    lo: float = 0.0,
    *,
    hi: float = 1.0,
) -> bool:
    """Check that value is a number within [lo, hi], or fail with ``message``.

    Return True on success and False on failure.
    """
    if not is_number(value) or not (lo <= value <= hi):
        ctx.fail(label, message(value=_wording.shown(value)))
        return False
    return True


def check_workers(ctx: ValidationContext, workers: object) -> int:
    """Check the number of worker processes.

    It must be a positive whole number, or absent, meaning all cores.
    """
    if workers is None:
        return _system.cpus()
    if is_whole_number(workers) and workers > 0:
        return workers
    ctx.fail(Label.WORKERS, msg.WORKERS_INVALID(value=_wording.shown(workers)))
    return 1


# If hashes leak, the secret is the only thing that stops someone from hashing
# guessed values and comparing. It is 32 random bytes, written in hexadecimal.
SECRET_LENGTH = 64


def new_secret() -> str:
    """Make a new random secret to hash with.

    >>> len(new_secret()) == SECRET_LENGTH
    True
    """
    return secrets.token_hex(SECRET_LENGTH // 2)


# ---------------------------------------------------------------------------
# Patient files and their fields
# ---------------------------------------------------------------------------


def check_fields(
    ctx: ValidationContext, fields: object, *, shares: bool = True
) -> dict | None:
    """Check the fields to hash. Return each field's type, or None.

    Without ``shares``, the fields have none, as a site's invitation gives
    them.
    """
    keys = FIELD_KEYS if shares else CHECKED_FIELD_KEYS
    problems = field_problems(fields, keys)
    for problem in problems:
        ctx.fail(Label.FIELDS, problem)
    if problems or not isinstance(fields, dict):
        return None
    return field_types(fields)


# Column names that pprl uses in its own files. A site's id column may not use
# them.
RESERVED_COLUMNS = frozenset({STUDY_ID, "group_id", "site", "hash"})


def check_id_column(
    ctx: ValidationContext, id_column: object, fields: object = None
) -> bool:
    """Check `patient_id`, the column that holds a site's own id.

    It may not be a column name that pprl uses, and may not be a field.
    """
    if (
        not isinstance(id_column, str)
        or not id_column
        or id_column != id_column.strip()
    ):
        ctx.fail(
            Label.ID_COLUMN, msg.ID_COLUMN_INVALID(value=_wording.shown(id_column))
        )
        return False
    if id_column in RESERVED_COLUMNS:
        ctx.fail(Label.ID_COLUMN, msg.ID_COLUMN_RESERVED(value=id_column))
        return False
    if isinstance(fields, dict) and id_column in fields:
        ctx.fail(
            Label.ID_COLUMN,
            msg.ID_COLUMN_IS_FIELD(value=_wording.supplied(id_column)),
        )
        return False
    return True


def check_formats(
    ctx: ValidationContext,
    df: pd.DataFrame,
    types: dict,
    name: str | None,
    message: _wording.Message = msg.BAD_FORMAT,
) -> None:
    """Check every date, zip and state field against its format, as written.

    Spaces around a value, or a lowercase state, count as errors. An empty
    value passes. A field that ``df`` has no column for is skipped.

    ``message`` lists rows by their row number, never by a value or id.
    """
    for column, field_type in types.items():
        if field_type not in FORMATS or column not in df.columns:
            continue
        has_format = FORMATS[field_type]
        bad = df[(df[column] != "") & ~df[column].map(has_format).astype(bool)]
        if len(bad):
            description, how = msg.FORMATS[field_type]
            ctx.fail(
                Label.FORMAT(column=_wording.supplied(column)),
                message(
                    count=len(bad),
                    column=_wording.supplied(column),
                    name=name,
                    format=description,
                    rows=spreadsheet_rows(bad.index),
                    how=how,
                ),
            )


def prepared_fields(df: pd.DataFrame, types: dict) -> pd.DataFrame:
    """Prepare each field of ``df`` for hashing, as its type in ``types`` says."""
    return pd.DataFrame(
        {column: df[column].map(PREPARERS[kind]) for column, kind in types.items()},
        index=df.index,
    )


@dataclass
class Unhashed:
    """The rows of a patient file that are not hashed, and why.

    A value counts as empty if it is empty once prepared for hashing, such as
    a value of only spaces or punctuation.

    - ``no_identifiers`` marks the rows with every field empty. Hashed, such
      rows would all match each other.
    - ``no_value`` marks, for each field that the project requires, the other
      rows where it is empty.
    """

    no_identifiers: pd.Series
    no_value: dict[str, pd.Series]

    @property
    def missing_required(self) -> pd.Series:
        """Mark the rows with a value, but with none in some required field."""
        found = pd.Series(data=False, index=self.no_identifiers.index)
        for rows in self.no_value.values():
            found |= rows
        return found

    @property
    def rows(self) -> pd.Series:
        """Mark every row that is not hashed."""
        return self.no_identifiers | self.missing_required


def find_unhashed(prepared: pd.DataFrame, fields: dict) -> Unhashed:
    """Find the rows that are not hashed, from their ``prepared_fields``."""
    empty = prepared == ""
    nothing = empty.all(axis="columns")
    return Unhashed(
        nothing, {name: empty[name] & ~nothing for name in required_fields(fields)}
    )


def check_exact_columns(
    ctx: ValidationContext,
    label: str,
    df: pd.DataFrame,
    columns: list[str],
    path: Path | str | None,
) -> bool:
    """Check that a file has exactly ``columns``, in any order."""
    name = _file_name(path)
    missing = [c for c in columns if c not in df.columns]
    unexpected = [c for c in df.columns if c not in columns]
    if missing:
        ctx.fail(label, _missing_columns(df, missing, path))
    if unexpected:
        ctx.fail(
            label,
            msg.UNEXPECTED_COLUMNS(
                name=name, columns=[_wording.supplied(c) for c in unexpected]
            ),
        )
    return not (missing or unexpected)


def check_patients(
    ctx: ValidationContext,
    df: pd.DataFrame | None,
    name: str | None,
    fields: object,
    *,
    ignore_other_columns: bool = False,
    id_column: str = STUDY_ID,
    allow_unhashed: bool = False,
) -> pd.DataFrame | None:
    """Check the rows of a synthetic patient file named ``name``, and the fields.

    ``df`` is None if the file could not be read.

    The rows must have exactly the columns study_id and the fields. Any other
    column is an error, so that a file that doesn't match the fields is
    refused. ``ignore_other_columns`` allows other columns, and
    ``id_column`` allows an id column other than study_id. Rows that pprl
    hash would not hash (see Unhashed) are an error, unless
    ``allow_unhashed`` is set and other rows remain.

    Return the rows ready to hash, or None if anything failed.
    """
    types = check_fields(ctx, fields)
    if df is not None and len(df) == 0:
        ctx.fail(Label.PATIENTS_CONTENT, msg.FILE_NO_ROWS(name=name))
        df = None

    if df is None:
        return None
    check = check_columns if ignore_other_columns else check_exact_columns
    columns_ok = types is not None and check(
        ctx, Label.COLUMNS, df, [id_column, *types], name
    )
    if id_column in df.columns:
        check_ids(ctx, Label.IDS, df, name, id_column)
    if types is None:
        return None
    check_formats(ctx, df, types, name)
    if not columns_ok:
        return None
    prepared = prepared_fields(df, types)
    unhashed = find_unhashed(prepared, cast("dict", fields)).rows
    if unhashed.all() if allow_unhashed else unhashed.any():
        ctx.fail(
            Label.IDENTIFIERS,
            msg.NO_IDENTIFIERS(
                name=name,
                count=int(unhashed.sum()),
                rows=spreadsheet_rows(df.index[unhashed]),
            ),
        )
    if ctx.has_failures:
        return None
    ids = df[[id_column]].rename(columns={id_column: STUDY_ID})
    return pd.concat([ids, prepared], axis="columns")


# ---------------------------------------------------------------------------
# pprl files
# ---------------------------------------------------------------------------


def check_pprl_input(
    ctx: ValidationContext,
    label: str,
    name: object,
    folder: Path | str,
    kind: str,
    *,
    provenance: dict | None = None,
    site: str | None = None,
    lazy: bool = False,
) -> PprlFile | None:
    """Check the pprl file ``name`` in ``folder``.

    Check that the file exists, is complete, and is a file of ``kind`` for
    this release. With ``provenance`` (a dict of the workspace's ``project``
    and ``bundle_set``), also check that the file belongs to this project
    and bundle set, and to ``site`` if given. Return the PprlFile, or None.
    With ``lazy``, only the JSON members are loaded.
    """
    provenance = provenance or {}
    problems = (FileNotFoundError, TypeError, ValueError, _pprl_file.PprlFileError)
    with ctx.attempt(label, problems) as attempt:
        path = validated_file_path(kind, msg.FILE_KINDS[kind], name, folder)
        pprl_file = _pprl_file.read(
            path,
            kind,
            project=provenance.get("project"),
            bundle_set=provenance.get("bundle_set"),
            site=site,
            lazy=lazy,
        )
    if attempt.failed:
        return None
    log_pprl_file(path, pprl_file)
    return pprl_file


def checked_key_file(
    ctx: ValidationContext,
    label: str,
    name: object,
    folder: Path | str,
    kind: str,
    *,
    check: Callable[[PprlFile], None],
    provenance: dict,
) -> PprlFile | None:
    """Check the pprl file ``name`` in ``folder``, and the key it holds.

    Check the file as check_pprl_input does, then its key with ``check``, one
    of _locking's checks, which raises PprlFileError if the key is not
    usable. Return the PprlFile, or None.
    """
    key_file = check_pprl_input(ctx, label, name, folder, kind, provenance=provenance)
    if key_file is None:
        return None
    with ctx.attempt(label, _pprl_file.PprlFileError) as attempt:
        check(key_file)
    return None if attempt.failed else key_file


def opened_bundle(
    ctx: ValidationContext,
    bundle: object,
    private_file: PprlFile | None,
    folder: Path | str,
    provenance: dict,
    *,
    role: str,
    check: Callable[[PprlFile], object],
) -> PprlFile | None:
    """Open ``role``'s part of ``bundle`` in ``folder`` with its ``private_file``.

    Check the bundle as check_pprl_input does, open the part, then check the
    keys it holds with ``check``, which raises PprlFileError if a key the
    command needs is not usable. Return the opened part (see
    _locking.open_bundle), or None if any of this fails or ``private_file``
    is None; ``ctx`` records the problem.
    """
    bundle_file = check_pprl_input(
        ctx,
        Label.OWN_BUNDLE,
        bundle,
        folder,
        "bundle",
        provenance=provenance,
        site=provenance.get("site"),
    )
    if bundle_file is None or private_file is None:
        return None
    with ctx.attempt(Label.OWN_BUNDLE, _pprl_file.PprlFileError) as attempt:
        opened = _locking.open_bundle(bundle_file, private_file, role)
        check(opened)
    return None if attempt.failed else opened


def unlocked_secret(
    ctx: ValidationContext,
    bundle: object,
    private_key: object,
    folder: Path | str,
    provenance: dict,
    *,
    agent: str,
) -> tuple[str | None, PprlFile | None, PprlFile | None]:
    """Open the site's ``bundle`` with the site's private key, for its secret.

    Return the secret, the opened bundle, which also holds the agents'
    public keys, and the private key file. The public key of ``agent``, the
    role that the command's output is locked to, must be usable. Each is
    None if it fails; ``ctx`` records the problem.
    """
    site = provenance["site"]
    private = check_pprl_input(
        ctx,
        Label.PRIVATE_KEY,
        private_key,
        folder,
        "private_key",
        provenance=provenance,
        site=site,
    )

    def usable(opened: PprlFile) -> None:
        _locking.secret_of(opened)
        _locking.check_public_key(opened, agent)

    opened = opened_bundle(
        ctx, bundle, private, folder, provenance, role=Role.SITE, check=usable
    )
    if opened is None:
        return None, None, private
    return _locking.secret_of(opened), opened, private


# ---------------------------------------------------------------------------
# Hash files
# ---------------------------------------------------------------------------


@dataclass
class HashFile:
    """A hash file that has been checked (see check_hash_files).

    It holds the file, its site, its rows, and their hashes as bitarrays.
    The file is None for hashes that were made in memory, as a sweep
    makes them.
    """

    file: _pprl_file.PprlFile | None
    site: str
    rows: pd.DataFrame
    hashes: list = field(default_factory=list)


def check_hash_files(
    ctx: ValidationContext,
    hashes: object,
    data_folder: Path | str,
    sites: list[str] | None = None,
    provenance: dict | None = None,
    *,
    private_key: PprlFile | None = None,
    locked: bool = False,
) -> list[HashFile | None]:
    """Check the hash files for link, recording results in ctx.

    Check that there are at least 2 files, and that each is a complete hash
    file with rows (see check_pprl_input). Check that their sites differ and
    that every hash, in every file, has the same length, as pprl hash writes
    them. With ``sites``, the i-th file must belong to the i-th site.

    If ``locked``, as in pprl link, each file must be locked, as pprl hash
    locks it, and is unlocked with the link agent's ``private_key`` file. If
    that file failed its own checks, the files are not unlocked. If not
    ``locked``, the files are taken to be unlocked.

    Return a HashFile for each file, in order, with None for a file that
    failed.
    """
    names: list = []
    if isinstance(hashes, list) and len(hashes) > 1:
        names = hashes
    else:
        ctx.fail(Label.HASH_FILES, msg.HASHES_NOT_LIST(value=_wording.shown(hashes)))

    n_files = len(names)
    found: list[HashFile | None] = [None] * n_files
    for i in range(n_files):
        n = i + 1
        pprl_file = check_pprl_input(
            ctx,
            Label.HASH_FILE(n=n),
            names[i],
            data_folder,
            "hashes",
            provenance=provenance,
            site=sites[i] if sites else None,
        )
        if pprl_file is None:
            continue
        df = _hashes_of(
            ctx, pprl_file, Label.HASH_FILE(n=n), private_key, locked=locked
        )
        if df is None:
            continue
        if len(df) == 0:
            ctx.fail(Label.HASH_RECORDS(n=n), msg.FILE_NO_ROWS(name=names[i]))
            continue
        found[i] = HashFile(pprl_file, pprl_file.header["site"], df)

    known_sites = [record.site for record in found if record is not None]
    if duplicates := repeated(known_sites):
        ctx.fail(
            Label.SITE_PAIRING,
            msg.DUPLICATE_SITES(sites=_wording.listed(duplicates)),
        )

    _check_hashes(ctx, names, found)
    return found


def _hashes_of(
    ctx: ValidationContext,
    pprl_file: PprlFile,
    label: str,
    private_key: PprlFile | None,
    *,
    locked: bool,
) -> pd.DataFrame | None:
    """Return the rows of the hash file ``pprl_file``, unlocking it if need be.

    If ``locked``, the file must be locked, and is unlocked with the link
    agent's ``private_key`` file, if there is one. If not, the file is taken
    to be unlocked. Return None if it fails; ``ctx`` records the problem under
    ``label``.
    """
    if not locked:
        return pprl_file.members[Member.HASHES]
    name = display_name(pprl_file.path)
    if not pprl_file.locked:
        ctx.fail(label, msg.HASHES_NOT_LOCKED(name=name, site=pprl_file.header["site"]))
        return None
    if private_key is None:  # Its own check failed, and ctx has the problem.
        return None
    with ctx.attempt(label, _pprl_file.PprlFileError):
        return _locking.unlock_hashes(pprl_file, private_key)
    return None


def checked_hash_files(found: list[HashFile | None]) -> list[HashFile]:
    """Return the hash files that check_hash_files found, all of them usable.

    Call this only after the checks have concluded without a failure.
    """
    usable = [hash_file for hash_file in found if hash_file is not None]
    if len(usable) != len(found):  # Never: a failure would have stopped the run.
        raise AssertionError
    return usable


def _check_hashes(
    ctx: ValidationContext, hashes: list, found: list[HashFile | None]
) -> None:
    """Read each file's hashes, and check that they all have the same length.

    ``found`` comes from check_hash_files. A file whose hashes can't be read,
    or differ in length, is recorded as failed and set to None.
    """
    bit_lengths = []
    for i, record in enumerate(found):
        if record is None:
            continue
        try:
            record.hashes = list(map(_encoding.hash_from_text, record.rows["hash"]))
        except ValueError:
            ctx.fail(Label.HASH_VALUES(n=i + 1), msg.HASHES_UNREADABLE(name=hashes[i]))
            found[i] = None
            continue
        if len(set(map(len, record.hashes))) > 1:
            ctx.fail(Label.HASH_VALUES(n=i + 1), msg.HASHES_UNEVEN(name=hashes[i]))
            found[i] = None
            continue
        bit_lengths.append((i, len(record.hashes[0])))
    if len(bit_lengths) > 1:
        first_bits = bit_lengths[0][1]
        if any(bits != first_bits for _, bits in bit_lengths):
            details = _wording.listed(
                msg.HASH_BITS(name=hashes[i], bits=bits) for i, bits in bit_lengths
            )
            ctx.fail(Label.HASH_LENGTH, msg.HASH_LENGTH_MISMATCH(details=details))


# ---------------------------------------------------------------------------
# Inputs that are no longer needed
# ---------------------------------------------------------------------------


def delete_spent(files: Sequence[Path], folders: Sequence[Path] = ()) -> None:
    """Delete ``files``, which no later command can need.

    Then delete each of ``folders`` that is left empty. Log every file that
    was deleted, and warn of every one that could not be. The command has
    done its work, so it succeeds either way.
    """
    deleted, left = [], []
    for path in files:
        try:
            remove(path)
        except FileNotFoundError:
            continue
        except OSError:
            left.append(path)
        else:
            deleted.append(path)
    for folder in folders:
        try:
            remove_folder(folder)
        except OSError:  # It is missing, or still holds something.
            continue
    if deleted:
        info_log(msg.DELETED_SPENT(names=_listed_names(deleted)))
    if left:
        warn_user(msg.SPENT_LEFT(names=_listed_names(left)))


def _listed_names(paths: Sequence[Path]) -> str:
    """List the names of ``paths`` as the user knows them."""
    return _wording.listed([display_name(p) for p in paths])
