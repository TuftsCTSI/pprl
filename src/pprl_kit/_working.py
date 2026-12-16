"""Keep a command's working data on disk, encrypted with a key it never writes.

A table can be far larger than memory, so select, pack and merge write parts
of it to working files as they go, in a folder inside the workspace that is
removed when the command ends. The rows in them are the same patient data as
the files around them, or data that those files hold only locked.

Each run of a command draws a random AES-256 key for its working files. The
key is only ever in memory. So once the run ends, however it ends, nothing
can read its working files: neither one that a killed run left behind, nor
one that was deleted but is still somewhere on the disk. This protects what
is written to these files, not what the system itself copies from memory to
disk, as it does to swap or to hibernate.

A working file is a series of pieces, each written as its length (4 bytes,
big-endian) and then its AES-256-GCM encryption. A piece's nonce is its
file's number in the run (4 bytes) and its place in the file (8 bytes), so
no nonce is used twice. The run remembers how many pieces each file has. So
a piece that is changed, moved, dropped or swapped with another file's does
not decrypt.
"""

import contextlib
import errno
import itertools
import struct
from typing import TYPE_CHECKING, cast

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ._io import (
    BLOCK,
    CHUNK_ROWS,
    as_file,
    for_appending,
    read_strings_csv,
    temporary_folder,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator
    from pathlib import Path

    import numpy as np
    import pandas as pd

_LENGTH = struct.Struct(">I")
_NONCE = struct.Struct(">IQ")


class WorkingFile:
    """A working file, encrypted with its run's key.

    It is on disk only once something has been written to it. ``size`` is
    how many bytes have been written, before encryption.
    """

    def __init__(self, path: Path, aead: AESGCM, number: int) -> None:
        self.path, self.size = path, 0
        self._aead, self._number, self._pieces = aead, number, 0

    def write(self, data: bytes) -> None:
        """Append ``data`` to the end of the file, encrypted."""
        if not data:
            return
        with for_appending(self.path, binary=True) as fh:
            for start in range(0, len(data), BLOCK):
                piece = data[start : start + BLOCK]
                nonce = _NONCE.pack(self._number, self._pieces)
                self._pieces += 1
                locked = self._aead.encrypt(nonce, piece, None)
                fh.write(_LENGTH.pack(len(locked)))
                fh.write(locked)
        self.size += len(data)

    def blocks(self) -> Generator[bytes]:
        """Decrypt what was written to the file, a block at a time.

        Raise OSError if the file is not as it was written.
        """
        if not self._pieces:
            return
        with self.path.open("rb") as fh:
            for place in range(self._pieces):
                try:
                    (length,) = _LENGTH.unpack(fh.read(_LENGTH.size))
                    nonce = _NONCE.pack(self._number, place)
                    piece = self._aead.decrypt(nonce, fh.read(length), None)
                except InvalidTag, ValueError, struct.error:
                    reason = "a working file is not as it was written"
                    raise OSError(errno.EIO, reason) from None
                yield piece


class WorkingFiles:
    """The working files of one run of a command, in ``folder``."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._aead = AESGCM(AESGCM.generate_key(bit_length=256))
        self._numbers = itertools.count()

    def new(self) -> WorkingFile:
        """Return a new, empty working file. Its name says nothing about it."""
        number = next(self._numbers)
        return WorkingFile(self.folder / str(number), self._aead, number)


@contextlib.contextmanager
def working_files(folder: Path | str) -> Generator[WorkingFiles]:
    """Make a new folder for a command's working files, inside ``folder``.

    ``folder`` is the workspace. The working folder and everything in it are
    removed when the block ends, however it ends. A run that is killed
    leaves it behind as .tmp.*, unreadable, and pprl destroy deletes it with
    everything else.
    """
    with temporary_folder(folder, ignore_cleanup_errors=True) as path:
        yield WorkingFiles(path)


def _csv(rows: pd.DataFrame) -> Iterator[bytes]:
    """Write ``rows`` as CSV without a header, a chunk of rows at a time."""
    for start in range(0, len(rows), CHUNK_ROWS):
        chunk = rows.iloc[start : start + CHUNK_ROWS]
        text = chunk.to_csv(header=False, index=False, lineterminator="\n")
        yield text.encode("utf-8")


class Buckets:
    """A table's rows, split into ``count`` of the run's working files (buckets).

    Buckets let a command handle more data than fits in memory, by holding
    one bucket at a time. select, pack and merge put each row in the bucket
    for its patient or person. This keeps each patient's rows together, in
    the same bucket number in every table.

    Each bucket is a CSV file of ``columns`` without a header. ``counts``
    counts the rows appended to each bucket, and ``rows`` every row appended.
    """

    def __init__(self, working: WorkingFiles, count: int, columns: list[str]) -> None:
        self.files = [working.new() for _ in range(count)]
        self.columns = list(columns)
        self.counts = [0] * count

    @property
    def rows(self) -> int:
        """Count every row appended to the buckets."""
        return sum(self.counts)

    def __len__(self) -> int:
        return len(self.files)

    def __iter__(self) -> Iterator[pd.DataFrame]:
        """Yield each bucket's rows in turn (see ``read``)."""
        return map(self.read, range(len(self)))

    def append(self, rows: pd.DataFrame, of: pd.Series | np.ndarray | int) -> None:
        """Append ``rows`` to the end of their buckets.

        ``rows`` is a DataFrame that includes the buckets' columns. ``of`` gives
        each row's bucket, in a form DataFrame.groupby accepts, or a single
        bucket number for all of them.
        """
        parts = [(of, rows)] if isinstance(of, int) else rows.groupby(of)
        for b, part in parts:
            b = cast("int", b)  # groupby's keys are buckets
            for block in _csv(part[self.columns]):
                self.files[b].write(block)
            self.counts[b] += len(part)

    def read(self, b: int) -> pd.DataFrame:
        """Read the rows of bucket ``b`` as a DataFrame of strings.

        The DataFrame has the buckets' columns. It is empty if no row was
        appended to the bucket.
        """
        if not self.counts[b]:
            import pandas as pd  # noqa: PLC0415 (slow to load)

            return pd.DataFrame(columns=self.columns, dtype=str)
        with contextlib.closing(self.files[b].blocks()) as blocks:
            return read_strings_csv(as_file(blocks), header=None, names=self.columns)

    def spool(
        self,
        write: Callable[[bytes], object],
        columns: list[str] | None = None,
        each: Callable[[pd.DataFrame], pd.DataFrame] | None = None,
        on_rows: Callable[[int], None] | None = None,
    ) -> int:
        """Pass every non-empty bucket to ``write``, in turn, as one CSV file.

        Write a header of ``columns`` (the buckets' own columns by default).
        Write each bucket's rows as they are, or, if ``each`` is given, the
        rows that ``each(rows)`` returns. Return how many rows were written.
        ``on_rows``, if given, is called with each bucket's row count (see
        ``counts``) once the bucket is written, either way.
        """
        import pandas as pd  # noqa: PLC0415 (slow to load)

        columns = self.columns if columns is None else columns
        header = pd.DataFrame(columns=columns).to_csv(index=False, lineterminator="\n")
        write(header.encode("utf-8"))
        written = 0
        for b, count in enumerate(self.counts):
            if not count:
                continue
            if each is None:
                for block in self.files[b].blocks():
                    write(block)
                written += count
            else:
                rows = each(self.read(b)).reindex(columns=columns)
                for block in _csv(rows):
                    write(block)
                written += len(rows)
            if on_rows is not None:
                on_rows(count)
        return written
