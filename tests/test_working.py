"""Test the encrypted working files that commands keep tables in as they run."""

from typing import TYPE_CHECKING

import pandas as pd
import pytest

from pprl_kit._io import BLOCK
from pprl_kit._working import Buckets, WorkingFile, working_files

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

pytestmark = pytest.mark.security


def _swapped(first: WorkingFile, second: WorkingFile) -> None:
    """Swap the contents of two working files."""
    held = first.path.read_bytes()
    first.path.write_bytes(second.path.read_bytes())
    second.path.write_bytes(held)


def _rewritten(change: Callable[[bytes], bytes]) -> Callable:
    """Make a function that replaces a working file's bytes with ``change`` of them."""

    def rewrite(file: WorkingFile, _other: WorkingFile) -> None:
        file.path.write_bytes(change(file.path.read_bytes()))

    return rewrite


# Ways that a working file of two pieces of the same length can be changed.
CHANGES = {
    "one byte changed": _rewritten(lambda held: held[:-1] + bytes([held[-1] ^ 1])),
    "pieces in another order": _rewritten(
        lambda held: held[len(held) // 2 :] + held[: len(held) // 2]
    ),
    "last piece dropped": _rewritten(lambda held: held[: len(held) // 2]),
    "cut short": _rewritten(lambda held: held[:-1]),
    "swapped with another file": _swapped,
}


class TestWorkingFile:
    """A working file, encrypted with a key that is only in memory."""

    def test_round_trip(self, tmp_path: Path) -> None:
        """What is written is read back, across several writes and blocks."""
        data = bytes(range(256)) * (BLOCK // 256) + b"the rest"
        with working_files(tmp_path) as working:
            file = working.new()
            assert list(file.blocks()) == []
            file.write(data)
            file.write(b"")
            file.write(b", and more")
            assert b"".join(file.blocks()) == data + b", and more"
            assert file.size == len(data) + len(b", and more")
            assert b"the rest" not in file.path.read_bytes()
        assert not list(tmp_path.iterdir()), "The working folder is removed"

    @pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES)
    def test_changed(self, tmp_path: Path, change: Callable) -> None:
        """A working file that is not as it was written is refused."""
        with working_files(tmp_path) as working:
            file, other = working.new(), working.new()
            for each in (file, other):
                each.write(b"first")
                each.write(b"again")
            change(file, other)
            with pytest.raises(OSError, match="not as it was written"):
                list(file.blocks())

    def test_key_of_its_own(self, tmp_path: Path) -> None:
        """Each run has a key of its own, so it can't read another run's files."""
        with working_files(tmp_path) as one, working_files(tmp_path) as other:
            files = one.new(), other.new()
            for file in files:
                file.write(b"the same")
            _swapped(*files)
            with pytest.raises(OSError, match="not as it was written"):
                list(files[0].blocks())


class TestBuckets:
    """A table's rows, split into working files."""

    def test_values_kept(self, tmp_path: Path) -> None:
        """Rows come back as they were, whatever characters their values hold."""
        rows = pd.DataFrame(
            {"id": ["1", "2", "3"], "note": ['a, "b"', "", "é\nnext line"]}
        )
        with working_files(tmp_path) as working:
            buckets = Buckets(working, 3, ["id", "note"])
            buckets.append(rows, pd.Series([0, 2, 0]))
            assert buckets.counts == [2, 0, 1]
            assert buckets.read(0)["note"].tolist() == ['a, "b"', "é\nnext line"]
            assert buckets.read(1).empty
            assert buckets.read(2)["note"].tolist() == [""]
