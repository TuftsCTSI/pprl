"""Open, read and write files, and check the file names users give.

This module defines the workspace folder, and every way pprl opens, reads,
writes and deletes a file: text, YAML and CSV, and files or folders that
are written completely or not at all. It also checks the names a user may
give a file.

While a command runs, every function here that makes, changes, moves or
deletes a file or folder first checks that it is inside the workspace, where
links really lead (see ``inside_workspace``). Every file and folder made here
is private: other users of the computer have no access to it. No other module
changes files itself.
"""

import codecs
import contextlib
import contextvars
import csv
import io
import os
import re
import stat
import tempfile
from collections.abc import Hashable
from pathlib import Path
from typing import TYPE_CHECKING, Literal, overload, override

import yaml

from . import _messages as msg
from . import _wording
from ._shared import repeated

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable, Iterator, Sequence
    from typing import IO, BinaryIO, TextIO

    import pandas as pd
    from _typeshed import WriteableBuffer

# ---------------------------------------------------------------------------
# The workspace
# ---------------------------------------------------------------------------


def workspace() -> Path:
    """Return the folder that holds every file a user names: the current folder.

    pprl never searches parent folders, so there is never any doubt about
    which folder is in use. pprl checks that the folder is a
    workspace before any command runs.
    """
    return Path.cwd()


class OutsideWorkspaceError(OSError):
    """Raised instead of changing a file or folder outside the workspace."""


# Whether files may be changed only inside the workspace (see confined).
_confined: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "confined", default=False
)


@contextlib.contextmanager
def confined() -> Generator[None]:
    """Let nothing in the block change a file outside the workspace.

    Every pprl command runs in such a block. Outside one, as in the tests,
    the functions here change files anywhere.
    """
    token = _confined.set(True)
    try:
        yield
    finally:
        _confined.reset(token)


def inside_workspace(path: Path | str, *, through_link: bool = False) -> Path:
    """Return ``path``, or raise OutsideWorkspaceError if it isn't in the workspace.

    This follows every link in the folders above ``path``, symbolic links and
    Windows junctions alike, so it decides by where the path really leads. If
    ``path`` is itself a link, the link is what is checked, as that is what
    is deleted or replaced. To open what it leads to, check it
    ``through_link``. The workspace folder itself is not inside it.

    Nothing is checked unless the block is ``confined``.
    """
    path = Path(path)
    if not _confined.get():
        return path
    if through_link or path.name in ("", os.pardir):
        real = path.resolve()
    else:
        real = path.parent.resolve() / path.name
    if workspace().resolve() not in real.parents:
        raise OutsideWorkspaceError(msg.OUTPUT_OUTSIDE(name=_path_in_workspace(path)))
    return path


def _path_in_workspace(path: Path) -> str:
    """Return ``path`` relative to the workspace, as written, or only its name."""
    try:
        return path.absolute().relative_to(workspace()).as_posix()
    except ValueError:
        return path.name


# ---------------------------------------------------------------------------
# File I/O
# ---------------------------------------------------------------------------


@contextlib.contextmanager
def for_reading(
    file: Path | str,
    encoding: str = "utf_8",
    newline: str | None = None,
    *,
    errors: str = "strict",
) -> Generator[TextIO]:
    """Open a text file for reading, as UTF-8 unless ``encoding`` says otherwise.

    ``newline`` and ``errors`` are passed to open. With the default
    ``errors``, a byte that the encoding doesn't allow raises
    UnicodeDecodeError.

    All reading goes through this single function, so encoding, error
    handling, and any future auditing or logging hooks can be changed here
    without updating every caller.
    """
    with Path(file).open(encoding=encoding, newline=newline, errors=errors) as fh:
        yield fh


@overload
def for_appending(file: Path | str, newline: str | None = None) -> TextIO: ...
@overload
def for_appending(file: Path | str, *, binary: Literal[True]) -> BinaryIO: ...
def for_appending(
    file: Path | str, newline: str | None = None, *, binary: bool = False
) -> IO:
    r"""Open a text file for appending as UTF-8, creating it if needed.

    Examples are the log (such as site_a.log), which every run adds a
    section to, and a command's working file. ``newline`` is passed to open.
    Pass "\n" for CSV, so it is written the same way on any computer. With
    ``binary``, the file is opened for bytes instead. A new file is private,
    and a file that exists keeps its permissions.
    """
    file = inside_workspace(file, through_link=True)
    if binary:
        return open(file, mode="ab", opener=_private)
    return open(file, "a", encoding="utf_8", newline=newline, opener=_private)


def _private(file: str, flags: int) -> int:
    """Open ``file`` for ``open``. If this makes it, only its owner has access."""
    return os.open(file, flags, mode=0o600)


def read_text(file: Path | str, *, errors: str = "strict") -> str:
    r"""Read a whole text file as UTF-8, converting any line endings to \n.

    This ignores the computer's own default encoding. Every text file that
    pprl and the tests read goes through this function or ``for_reading``.
    ``errors`` is passed to open: "replace" reads each byte that isn't UTF-8
    as U+FFFD instead of raising UnicodeDecodeError.
    """
    with for_reading(file, errors=errors) as fh:
        return fh.read()


def write_text(file: Path | str, text: str, *, replace: bool = False) -> None:
    """Write ``text`` to ``file`` as UTF-8, all at once (see ``for_writing``).

    The file must be new, unless ``replace`` is true. Every text file that
    pprl and the tests write in one go goes through this function.
    """
    with for_writing(file, replace=replace) as fh:
        fh.write(text)


def _must_be_new(path: Path) -> None:
    """Raise FileExistsError, with a message, if ``path`` already exists.

    ``path`` may be a file or a folder.
    """
    if path.exists():
        raise FileExistsError(msg.OUTPUT_EXISTS(name=display_name(path)))


# The files of the for_writing_together block in progress, if any. Each file
# maps to the temp file that for_writing wrote it to, or None until it has.
_together: contextvars.ContextVar[dict[Path, Path | None] | None] = (
    contextvars.ContextVar("together", default=None)
)


@contextlib.contextmanager
def for_writing(
    file: Path | str, *, binary: bool = False, replace: bool = False
) -> Generator[IO]:
    """Open a file for writing, as UTF-8 text or, with ``binary``, as bytes.

    The data goes to a temp file, which is renamed atomically on success.
    Inside a for_writing_together block, the rename waits until the block
    succeeds. On failure, the temp file is removed. An existing file is never
    replaced unless ``replace`` is true; otherwise FileExistsError is raised.
    """
    file = inside_workspace(file)
    if not replace:
        _must_be_new(file)
    _make_folders(file.parent)
    fd, tmp = tempfile.mkstemp(dir=file.parent, prefix=".tmp.")  # Private
    tmp = Path(tmp)
    try:
        with (
            os.fdopen(fd, "wb")
            if binary
            else os.fdopen(fd, "w", encoding="utf_8", newline="\n")
        ) as fh:
            yield fh
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    staged = _together.get()
    if staged is not None and file.absolute() in staged:
        staged[file.absolute()] = tmp
    elif replace:
        tmp.replace(inside_workspace(file))
    else:
        _put_in_place(tmp, file)


def _put_in_place(tmp: Path, file: Path) -> None:
    """Move the finished temp file ``tmp`` to ``file``, which must not exist.

    If ``file`` exists, even one that appeared while ``tmp`` was written,
    leave it as it is, remove ``tmp``, and raise FileExistsError with a
    message.
    """
    try:
        rename_new(tmp, file)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def rename_new(path: Path, new: Path) -> None:
    """Rename the file ``path`` to ``new``, which must not exist.

    If ``new`` exists, even one that appeared just before the rename, leave
    both files as they are and raise FileExistsError with a message. On
    Windows, a rename refuses an existing file. Elsewhere, a hard link does:
    it either makes the name or fails. A drive without hard links (such as a
    FAT drive) falls back to checking just before the rename.
    """
    path, new = inside_workspace(path), inside_workspace(new)
    try:
        if os.name == "nt":
            path.rename(new)
            return
        try:
            os.link(path, new)
        except FileExistsError:
            raise
        except OSError:  # This drive has no hard links.
            _must_be_new(new)
            path.replace(new)
            return
        with contextlib.suppress(OSError):  # The file has its new name either way.
            path.unlink()
    except FileExistsError:
        raise FileExistsError(msg.OUTPUT_EXISTS(name=display_name(new))) from None


@contextlib.contextmanager
def for_writing_together(*files: Path | str) -> Generator[None]:
    """Write several new files, so that either all of them are written or none.

    Inside the block, write each file with for_writing as usual. Each file
    stays in its temp file until the block succeeds, and only then are they
    all moved into place. This way a command never leaves only some of its
    outputs. Raise FileExistsError before the block starts if any of the
    files already exists. If one appears while the block runs, raise
    FileExistsError at the end instead, and leave none of the files.
    """
    for file in files:
        _must_be_new(inside_workspace(file))
    staged = dict.fromkeys(Path(f).absolute() for f in files)
    token = _together.set(staged)
    try:
        yield
    except BaseException:
        _discard(staged.values())
        raise
    finally:
        _together.reset(token)
    placed = []
    try:
        for file, tmp in staged.items():
            if tmp is not None:
                _put_in_place(tmp, file)
                placed.append(file)
    except BaseException:
        _discard([*placed, *staged.values()])
        raise


def _discard(paths: Iterable[Path | None]) -> None:
    """Delete each file in ``paths`` that exists. None stands for no file."""
    for path in paths:
        if path is not None:
            path.unlink(missing_ok=True)


def make_folder(folder: Path) -> None:
    """Make ``folder``, and any folders above it, unless it already exists.

    Each folder made is private, and one that exists keeps its permissions.
    """
    _make_folders(inside_workspace(folder))


def _make_folders(folder: Path) -> None:
    """Make ``folder``, and any folders above it, without checking where it is.

    Path.mkdir would make the folders above with the computer's default
    permissions, whatever mode it is given, so each is made here in turn.
    """
    try:
        folder.mkdir(mode=0o700, exist_ok=True)
    except FileNotFoundError:
        if folder.parent == folder:  # A drive, or the current folder, is gone.
            raise
        _make_folders(folder.parent)
        folder.mkdir(mode=0o700, exist_ok=True)


def remove_folder(folder: Path) -> None:
    """Delete ``folder``. Raise OSError if it is not empty."""
    inside_workspace(folder).rmdir()


@contextlib.contextmanager
def temporary_folder(
    parent: Path | str, *, ignore_cleanup_errors: bool = False
) -> Generator[Path]:
    """Make a new folder in ``parent``, deleted with its contents after the block.

    A run that is killed leaves it behind, as .tmp.*.
    """
    with tempfile.TemporaryDirectory(
        prefix=".tmp.",
        dir=inside_workspace(Path(parent) / ".tmp.").parent,
        ignore_cleanup_errors=ignore_cleanup_errors,
    ) as folder:
        yield Path(folder)


def files_below(folder: Path) -> Iterator[Path]:
    """Find every file and link in ``folder`` and the folders in it.

    A link is found as itself, whether it is a symbolic link or a junction.
    It is never followed, so nothing outside ``folder`` is found.
    """
    for root, _folders, files in folder.walk():
        for name in files:  # walk counts each link as a file
            yield root / name


def remove_empty_folders(folder: Path) -> None:
    """Delete each folder in ``folder`` that holds no file or link.

    Links are never followed (see ``files_below``).
    """
    for root, folders, _files in folder.walk(top_down=False):
        for name in folders:
            with contextlib.suppress(OSError):  # It still holds something.
                remove_folder(root / name)


def is_link(path: Path) -> bool:
    """Tell whether ``path`` is a symbolic link or a Windows junction."""
    return path.is_symlink() or path.is_junction()


def remove(path: Path) -> None:
    """Delete a file or a link, but never what a link points to.

    This works for links to files or folders, and for read-only files. On
    Windows, a file's read-only attribute is cleared first.
    """
    inside_workspace(path)
    try:
        path.unlink()
    except IsADirectoryError, PermissionError:
        if is_link(path):
            path.rmdir()  # On Windows, a link to a folder
            return
        if not path.is_file():
            raise
        path.chmod(stat.S_IWRITE)
        path.unlink()


@contextlib.contextmanager
def for_writing_folder(folder: Path) -> Generator[Path]:
    """Write a new folder all at once.

    Yield a temporary path to build the folder at. Move the folder into place
    only if the block succeeds. A failure leaves no folder, so a command
    never leaves half of its output. Raise FileExistsError, with a message,
    if ``folder`` exists before the block starts or by the time it ends. In
    the latter case, it is left as it is. A folder made in the instant
    between the last check and the move can still be replaced if it is
    empty, because a rename can't be told to refuse an existing folder.
    """
    folder = inside_workspace(folder)
    _must_be_new(folder)
    _make_folders(folder.parent)
    with temporary_folder(folder.parent) as staging:
        staged = staging / folder.name
        yield staged
        _must_be_new(inside_workspace(folder))
        try:
            staged.replace(folder)
        except OSError:
            _must_be_new(folder)
            raise


class YamlParseError(Exception):
    """Raised for a YAML file that can't be parsed, near ``line`` and ``column``.

    ``line`` and ``column`` count from 1.
    """

    def __init__(self, line: int | str, column: int | str) -> None:
        super().__init__(line, column)
        self.line, self.column = line, column


class YamlRepeatedKeyError(YamlParseError):
    """Raised for a YAML mapping that gives a key again, after line ``first``."""

    def __init__(self, line: int, column: int, first: int) -> None:
        super().__init__(line, column)
        self.first = first


class _Loader(yaml.SafeLoader):
    """YAML's safe loader, made stricter about keys and plain values.

    A key may appear only once in a mapping. YAML's own loader would keep
    the last value and silently ignore the others.

    A date that does not exist, such as 2026-02-30, is kept as text instead
    of stopping the parser, so that the setting's own check can report it.
    As in YAML 1.2, only true and false are booleans. So `on` (a key in
    found_in rules), `yes`, `no` and `off` stay text. Only a number written
    plainly, in base 10, is read as one. So a time such as 11:00, and a code
    such as 010, stay text too.
    """

    def construct_object(self, node: yaml.Node, deep: bool = False) -> object:  # noqa: FBT001, FBT002 (as SafeLoader has it)
        """Read a value, and raise a YAMLError at its place if that fails.

        The safe loader lets Python's own errors through for a value that
        its tag does not fit, such as `!!int abc`, or a number that is too long.
        """
        try:
            return super().construct_object(node, deep=deep)
        except AttributeError, LookupError, ValueError:
            raise yaml.MarkedYAMLError(
                problem="unreadable value", problem_mark=node.start_mark
            ) from None

    def construct_yaml_timestamp(self, node: yaml.ScalarNode) -> object:
        try:
            return super().construct_yaml_timestamp(node)
        except ValueError:
            return self.construct_scalar(node)

    def compose_mapping_node(self, anchor: str | None) -> yaml.MappingNode:
        """Read a mapping, and raise YamlRepeatedKeyError if it repeats a key.

        Keys are compared as the values they stand for, so `name` and
        `"name"` are the same key. Keys merged in with `<<` don't count, since
        a mapping may replace them with its own.
        """
        node = super().compose_mapping_node(anchor)
        lines = {}
        for key_node, _value in node.value:
            key = (
                key_node.value
                if key_node.tag in _SPECIAL_KEYS
                else self.construct_object(key_node)
            )
            if not isinstance(key, Hashable):
                continue  # Not usable as a key, which the loader reports itself
            mark = key_node.start_mark
            if key in lines:
                raise YamlRepeatedKeyError(mark.line + 1, mark.column + 1, lines[key])
            lines[key] = mark.line + 1
        return node


# The tags of `<<` and `=`, which have no value of their own as keys.
_SPECIAL_KEYS = ("tag:yaml.org,2002:merge", "tag:yaml.org,2002:value")
_Loader.add_constructor("tag:yaml.org,2002:timestamp", _Loader.construct_yaml_timestamp)
_BOOL, _INT = "tag:yaml.org,2002:bool", "tag:yaml.org,2002:int"
_FLOAT = "tag:yaml.org,2002:float"
_Loader.yaml_implicit_resolvers = {
    first: [
        (tag, pattern) for tag, pattern in resolvers if tag not in (_BOOL, _INT, _FLOAT)
    ]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Loader.add_implicit_resolver(
    _BOOL, re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF")
)
_Loader.add_implicit_resolver(
    _INT, re.compile(r"^[-+]?(?:0|[1-9][0-9]*)$"), list("-+0123456789")
)
_Loader.add_implicit_resolver(
    _FLOAT,
    re.compile(
        r"^(?:[-+]?(?:(?:0|[1-9][0-9]*)\.[0-9]*|\.[0-9]+)(?:[eE][-+][0-9]+)?"
        r"|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))$"
    ),
    list("-+0123456789."),
)


def load_yaml(path: Path | str) -> object:
    """Read the contents of a YAML file. Return None if it is empty.

    Raise YamlParseError if it can't be parsed, or YamlRepeatedKeyError if a
    mapping gives the same key more than once. The parser's own message is
    left out, because it can quote the file, which may hold the secret.
    """
    with for_reading(path) as handle:
        try:
            return yaml.load(handle, Loader=_Loader)  # noqa: S506 (_Loader is a SafeLoader)
        except (yaml.YAMLError, RecursionError) as error:  # Or nested too deeply
            mark = getattr(error, "problem_mark", None) or getattr(
                error, "context_mark", None
            )
            if mark is None:
                unknown = "?"
                raise YamlParseError(unknown, unknown) from None
            raise YamlParseError(mark.line + 1, mark.column + 1) from None


# ---------------------------------------------------------------------------
# Path validation
# ---------------------------------------------------------------------------


# The allowed characters in a site or table name, since the name becomes part
# of file names.
PLAIN_NAME = re.compile(r"[A-Za-z0-9_]+")


def validated_site(site: object) -> str:
    """Ensure that a site name is strictly formatted, since it is part of file names.

    Examples
    --------
        >>> validated_site("site_a")
        'site_a'
        >>> validated_site("Hospital1")
        'Hospital1'
        >>> validated_site("has spaces")  # doctest: +NORMALIZE_WHITESPACE
        Traceback (most recent call last):
            ...
        ValueError: The site name "has spaces" cannot be used: a site name may
        contain only letters, digits and underscores.
        [IDEA] Send your log (the .log file in this folder) to the coordinator
        over a secure channel.
    """
    if isinstance(site, str) and PLAIN_NAME.fullmatch(site):
        return site
    raise ValueError(msg.INVALID_SITE(site=_wording.shown(site)))


def validated_name(
    file_name: object,
    *,
    key: str | None = None,
    what: str | None = None,
    supplied: bool = False,
) -> str:
    """Ensure that a file name stays inside the folder it is resolved against.

    ``key`` is the setting that holds the name, such as "patients". If there
    is no setting, ``what`` names the file for messages, such as "The config
    file name". Names with a drive or a root are rejected, and so are names
    whose ``..`` parts lead out of the folder. A ``..`` that stays inside is
    allowed. If the user ``supplied`` the name, messages mark it that way,
    so that the log withholds it.

    Examples
    --------
        >>> validated_name("site_a/patients.csv", key="patients")
        'site_a/patients.csv'
        >>> validated_name("site_a/../patients.csv", key="patients")
        'site_a/../patients.csv'
        >>> validated_name("../patients.csv", key="patients")
        ... # doctest: +NORMALIZE_WHITESPACE
        Traceback (most recent call last):
            ...
        ValueError: `patients` is outside the workspace (../patients.csv), and
        pprl reads and writes files only inside it.
        [IDEA] Move the file into the workspace, and give its name there, such
        as site_a/patients.csv.
    """
    if not isinstance(file_name, str) or not file_name:
        raise TypeError(_name_problem(file_name, key, what))

    what = f"`{key}`" if key else what
    name = _named(file_name, supplied=supplied)
    if Path(file_name).anchor or Path(os.path.normpath(file_name)).parts[:1] == (
        os.pardir,
    ):
        raise ValueError(msg.NAME_OUTSIDE(what=what, name=name))

    return file_name


def _name_problem(file_name: object, key: str | None, what: str | None) -> str:
    """Return the message for a file name that is missing or not a valid name.

    The name is the value of the setting ``key``, or the name that ``what``
    describes (see validated_name).
    """
    if file_name is None or file_name == "":
        return msg.CONFIG_MISSING_KEY(key=key or "file name")
    return msg.CONFIG_KEY_NOT_A_NAME(key=key or what, value=_wording.shown(file_name))


def validated_file_path(
    key: str,
    kind: str,
    file_name: object,
    file_directory: Path | str,
    *,
    supplied: bool = False,
) -> Path:
    """Build, validate, and return the path to an existing file.

    ``key`` is the config setting that names the file, and ``kind`` says what
    the file is (msg.Kind). Both are used in messages. If the user
    ``supplied`` the name, messages mark it that way.
    """
    file_path = Path(file_directory) / validated_name(
        file_name, key=key, supplied=supplied
    )

    if not file_path.is_file():
        raise FileNotFoundError(
            msg.FILE_NOT_FOUND(what=kind, name=_named(file_name, supplied=supplied))
        )

    return file_path


def validated_out_path(key: str, file_name: object, file_directory: Path | str) -> Path:
    """Build, validate, and return the path for a new export file or folder."""
    file_path = inside_workspace(
        Path(file_directory) / validated_name(file_name, key=key)
    )
    _must_be_new(file_path)
    return file_path


def display_name(path: Path | str, *, supplied: bool = False) -> str:
    """Return a file's name as the user knows it.

    The name is relative to the workspace if the file is inside it. If the
    user ``supplied`` the name, as for the file pprl inspect reads, it is
    marked that way, so that the log withholds it.

    Messages never show a full path.
    """
    path = Path(path)
    try:
        name = path.resolve().relative_to(workspace().resolve()).as_posix()
    except ValueError:
        name = path.name
    return _named(name, supplied=supplied)


def _named(name: object, *, supplied: bool) -> str:
    """Return a file's ``name`` for a message, marked if the user supplied it."""
    return _wording.supplied(name) if supplied else str(name)


def resolve_in_workspace(path: Path | str) -> Path:
    """Resolve a filename or relative path against the workspace.

    Absolute paths are returned unchanged. This is intentional: internal
    callers (tests and sweep) pass absolute paths to temporary folders
    outside the workspace. The CLI layer makes sure that a path a user
    supplies never reaches this function as an absolute path.
    """
    p = Path(path)
    if p.is_absolute():
        return p
    return workspace() / p


# ---------------------------------------------------------------------------
# CSV helpers
# ---------------------------------------------------------------------------


# The header is row 1 of a CSV file, as a spreadsheet numbers it. So the
# DataFrame row with index i is row i + FIRST_DATA_ROW.
FIRST_DATA_ROW = 2


def spreadsheet_rows(index: Iterable[int]) -> list[int]:
    """Return the row numbers a spreadsheet shows for DataFrame index labels.

    >>> spreadsheet_rows([0, 1, 5])
    [2, 3, 7]
    """
    return [i + FIRST_DATA_ROW for i in index]


class FileProblemsError(ValueError):
    """Raised for a file with one or more problems, each a message for the user.

    ``problems`` lists every problem found, so that they are all reported at
    once.
    """

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


def read_csv_frame(file_path: Path | str) -> pd.DataFrame:
    """Read a CSV file into a DataFrame with every column as strings.

    The file must be UTF-8. It may have a byte-order mark (which Excel's
    "CSV UTF-8" writes), Windows or Mac line endings, and blank lines at the
    end. Every row must have as many values as the header, and every column
    must have its own name. Values are kept exactly as written.

    Raise ValueError with a message for the user if the file can't be read.
    The message never quotes the file's contents.
    """
    import pandas as pd  # noqa: PLC0415 (slow to load)

    return pd.concat(list(csv_chunks(file_path)))


# How many rows each chunk of a CSV file holds (see csv_chunks).
CHUNK_ROWS = 200_000
# How many bytes of a file are read or written at a time. This applies when
# checking how a CSV file was saved, and when reading or writing pprl files.
BLOCK = 1 << 20


def csv_chunks(
    file_path: Path | str,
    chunk_rows: int = CHUNK_ROWS,
    *,
    supplied: bool = False,
    on_read: Callable[[int], None] | None = None,
) -> Iterator[pd.DataFrame]:
    """Read a CSV file's rows as DataFrames of up to ``chunk_rows`` rows each.

    Yield at least one DataFrame, even an empty one for a file with only a
    header. Each DataFrame is indexed by the rows' positions in the file.

    Raise ValueError at once for a file with no text to read. Any other
    problem is raised only after the last chunk, with every other problem
    found (see FileProblemsError). The chunks of such a file hold the rows
    that could be read, so that a caller can check their values too and
    report everything at once. They are fit only for checking: use no chunk
    until the last one has been read without a problem.

    If the user ``supplied`` the file's name, messages mark it that way (see
    display_name). ``on_read``, if given, is called with each chunk and told
    how many bytes were read since the last call.
    """
    name = display_name(file_path, supplied=supplied)
    utf8 = _is_utf8(file_path, name)
    return _chunks(file_path, name, chunk_rows, on_read, utf8=utf8)


def _is_utf8(path: Path | str, name: str) -> bool:
    """Tell whether the file at ``path`` is UTF-8 text.

    Raise ValueError with a message if it holds a NUL byte or no text at all.
    """
    utf8, has_text, is_utf8 = codecs.getincrementaldecoder("utf-8-sig")(), False, True
    with Path(path).open("rb") as fh:
        while block := fh.read(BLOCK):
            if b"\x00" in block:  # UTF-16 ("Unicode text"), or not text at all
                raise ValueError(msg.FILE_NOT_UTF8(name=name))
            has_text = has_text or bool(block.strip())
            if is_utf8:
                try:
                    utf8.decode(block)
                except UnicodeDecodeError:
                    is_utf8 = False
    if not has_text:
        raise ValueError(msg.FILE_EMPTY(name=name))
    try:
        utf8.decode(b"", final=True)
    except UnicodeDecodeError:
        is_utf8 = False
    return is_utf8


def _chunks(
    path: Path | str,
    name: str,
    chunk_rows: int,
    on_read: Callable[[int], None] | None,
    *,
    utf8: bool,
) -> Iterator[pd.DataFrame]:
    r"""Read the rows of a CSV file in chunks, then raise its problems, if any.

    If the file is not ``utf8``, each byte that can't be read is written as
    an escape such as \xe9. The other bytes mean the same in nearly every
    encoding, so the file's structure and most values can still be checked.
    """
    problems = [] if utf8 else [msg.FILE_NOT_UTF8(name=name)]
    errors = "strict" if utf8 else "backslashreplace"
    with for_reading(path, encoding="utf-8-sig", newline="", errors=errors) as fh:
        told = 0
        for chunk in _table(fh, name, chunk_rows, problems):
            if on_read is not None:
                position = fh.buffer.tell()
                on_read(position - told)
                told = position
            yield chunk
    if problems:
        raise FileProblemsError(problems)


def _rows(fh: TextIO, name: str, problems: list[str]) -> Iterator[list[str]]:
    """Read each row of a CSV file, up to the first that is not well formed."""
    reader = csv.reader(fh, strict=True)
    try:
        yield from reader
    except csv.Error:
        near = f" (near line {reader.line_num})"
        problems.append(msg.FILE_MALFORMED(name=name, near=near))


def _table(
    fh: TextIO, name: str, chunk_rows: int, problems: list[str]
) -> Iterator[pd.DataFrame]:
    """Turn a CSV file into chunks of DataFrames, adding to ``problems``.

    Yield nothing if the header gives no columns to read the rows by.
    """
    lines = _rows(fh, name, problems)
    header = next(lines, None)
    if header is not None:  # If it is None, _rows has added the problem.
        problems += _header_problems(header, name)
    if header is None or _is_blank(header) or _is_unseparated(header):
        return
    columns = _columns(header)
    blank, pending, ragged = _wording.Some(), _wording.Some(), _wording.Some()
    rows, positions = [], []
    for position, row in enumerate(lines):
        number = position + FIRST_DATA_ROW
        if _is_blank(row):  # Only a problem if a row with values follows
            pending.add(number)
            continue
        if len(pending):
            blank.merge(pending)
            pending = _wording.Some()
        if len(row) != len(header):
            ragged.add(number)
            continue
        rows.append(row)
        positions.append(position)
        if len(rows) == chunk_rows:
            yield _frame(rows, positions, columns)
            rows, positions = [], []
    yield _frame(rows, positions, columns)
    if len(blank):
        problems.append(msg.BLANK_ROWS(name=name, rows=blank))
    if len(ragged):
        problems.append(
            msg.RAGGED_ROWS(
                name=name, count=len(ragged), columns=len(header), rows=ragged
            )
        )


def _frame(
    rows: list[list[str]], positions: list[int], columns: dict[str, int]
) -> pd.DataFrame:
    """Return rows as a DataFrame of strings, indexed by their ``positions``.

    ``columns`` gives each column's name and its place in the rows.
    """
    import pandas as pd  # noqa: PLC0415 (slow to load)

    if rows and len(columns) < len(rows[0]):
        rows = [[row[place] for place in columns.values()] for row in rows]
    return pd.DataFrame(rows, columns=list(columns), dtype=str, index=positions)


def _is_blank(row: list[str]) -> bool:
    return not row or (len(row) == 1 and not row[0].strip())


def _is_unseparated(header: list[str]) -> bool:
    """Tell whether a header is one name with another separator in it."""
    return len(header) == 1 and re.search(r"[;\t]", header[0]) is not None


def _columns(header: list[str]) -> dict[str, int]:
    """Return each column's name and place, without the header's problems.

    Names have no spaces around them, and a column without a name, or with
    an earlier column's name, is left out.

    >>> _columns(["id", " name", "", "id"])
    {'id': 0, 'name': 1}
    """
    columns = {}
    for place, column in enumerate(header):
        if column.strip():
            columns.setdefault(column.strip(), place)
    return columns


def _header_problems(header: list[str], name: str) -> list[str]:
    """Check that every column has its own name, written exactly.

    A column's name is text the user supplied, which the log withholds.
    """
    if _is_blank(header):
        return [msg.BLANK_ROWS(name=name, rows=[1])]
    if _is_unseparated(header):
        return [msg.WRONG_SEPARATOR(name=name)]
    problems = []
    named = [column for column in header if column.strip()]
    if len(named) < len(header):
        unnamed = len(header) - len(named)
        problems.append(msg.UNNAMED_COLUMNS(name=name, count=unnamed))
    if spaced := [column for column in named if column != column.strip()]:
        columns = [_wording.supplied(f'"{column}"') for column in spaced]
        problems.append(msg.SPACED_COLUMNS(name=name, columns=columns))
    if twice := repeated([column.strip() for column in named]):
        columns = _wording.supplied_list(twice)
        problems.append(msg.DUPLICATE_COLUMNS(name=name, columns=columns))
    return problems


@overload
def read_strings_csv(
    source: Path | str | IO, *, header: int | None = 0, names: list[str] | None = None
) -> pd.DataFrame: ...
@overload
def read_strings_csv(
    source: Path | str | IO,
    *,
    header: int | None = 0,
    names: list[str] | None = None,
    chunksize: int,
) -> Iterator[pd.DataFrame]: ...
def read_strings_csv(
    source: Path | str | IO,
    *,
    header: int | None = 0,
    names: list[str] | None = None,
    chunksize: int | None = None,
) -> pd.DataFrame | Iterator[pd.DataFrame]:
    """Read a CSV file that pprl wrote, as a DataFrame of strings.

    Each value is kept exactly as written; an empty value is "", never NaN.
    No line is skipped as blank, since in a file of one column a line of
    spaces is a value. ``header`` and ``names`` are passed to pandas.read_csv.
    With ``chunksize``, the rows are read that many at a time, as DataFrames.
    """
    import pandas as pd  # noqa: PLC0415 (slow to load)

    return pd.read_csv(
        source,
        dtype=str,
        keep_default_na=False,
        skip_blank_lines=False,
        header=header,
        names=names,
        chunksize=chunksize,
    )


class _Blocks(io.RawIOBase):
    """Blocks of bytes, joined end to end, as a readable file."""

    def __init__(self, blocks: Iterator[bytes]) -> None:
        self.blocks, self.block = blocks, memoryview(b"")

    def readable(self) -> bool:
        return True

    @override
    def readinto(self, buffer: WriteableBuffer, /) -> int:
        while not self.block:
            following = next(self.blocks, None)
            if following is None:
                return 0
            self.block = memoryview(following)
        view = memoryview(buffer)
        size = min(len(view), len(self.block))
        view[:size] = self.block[:size]
        self.block = self.block[size:]
        return size


def as_file(blocks: Iterator[bytes]) -> BinaryIO:
    """Open ``blocks`` of bytes as one file to read, taking each as it is needed.

    An error that ``blocks`` raises reaches whoever reads the file.

    >>> as_file(iter([b"ab", b"", b"c"])).read()
    b'abc'
    """
    return io.BufferedReader(_Blocks(blocks), BLOCK)


def write_linkages(
    path: Path | str, rows: Iterable[Sequence], columns: Sequence[str]
) -> None:
    """Write a CSV file of linked records, one row per record, under ``columns``.

    Synth uses this for its true linkage, with each site's id where pprl
    link writes a study_id.
    """
    with for_writing(path) as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def write_csv_frame(df: pd.DataFrame, path: Path | str, *, index: bool = False) -> None:
    """Write a DataFrame to a new CSV file. Fail if the file already exists.

    The default index=False suits all file exports. Internal uses that need
    the index call df.to_csv directly.
    """
    with for_writing(path) as fh:
        df.to_csv(fh, index=index, lineterminator="\n")
