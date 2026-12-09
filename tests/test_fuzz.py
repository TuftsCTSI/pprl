"""Fuzz the readers of files that other parties write, with Hypothesis.

pprl files and CSV files arrive from other sites, agents and users. Whatever
their bytes, reading one either gives back what was written or fails with a
message for the user. No other exception escapes, and no message quotes a
value from the file.

Hypothesis generates the inputs, and shrinks any that breaks a property to
the smallest it can find. It keeps such inputs in ``.hypothesis`` and tries
them first on the next run.
"""

import csv
import io
import json
import struct
import zlib
from typing import TYPE_CHECKING

import pandas as pd
import pytest
from bitarray import bitarray
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from pprl import _locking, _pprl_file
from pprl._inputs import log_pprl_file
from pprl._io import read_csv_converting
from pprl._pprl_file import PprlFileError, Streamed
from pprl._schema import hash_from_text, hash_text
from pprl._shared import Member
from tests.helpers import agent_private_key, provenance, write_locked_hashes

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from hypothesis.strategies import DrawFn

FUZZ = settings(
    max_examples=200,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
LENGTH = struct.Struct(">Q")
ID = "11111111-1111-4111-8111-111111111111"
# A value planted in every row of a file. No message may quote it.
PLANTED = "PLANTED-VALUE-7f3a"
SITE = "site_a"
# Text as a value or a column name of a CSV file may hold it: anything but a
# NUL character, which no text file pprl reads holds, and half a surrogate
# pair, which UTF-8 can't encode.
CHARACTERS = st.characters(codec="utf-8", exclude_characters="\x00")
# The characters that mean something to a CSV file. Text made only of them
# is drawn as often as any other.
CSV_CHARACTERS = st.sampled_from(' \t\r\n",;')
TEXT = st.text(CHARACTERS, max_size=12) | st.text(CSV_CHARACTERS, max_size=4)
NAME = (
    st.text(CHARACTERS, min_size=1, max_size=12)
    | st.text(CSV_CHARACTERS | CHARACTERS, min_size=1, max_size=4)
).filter(lambda name: name == name.strip())

# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------


def _write(folder: Path, kind: str) -> Path:
    """Write a valid file of ``kind`` in ``folder``, as pprl writes one.

    ``kind`` is one of FILES. Every CSV member holds PLANTED.
    """
    path = folder / f"{kind}.pprl"
    rows = pd.DataFrame({"study_id": ["1", "2"], "hash": [PLANTED, "qv8="]})
    source = {"kind": "clean", "id": ID, "site": SITE, "inputs": []}
    if kind == "locked hashes":
        write_locked_hashes(path, rows, provenance=provenance(SITE), inputs=[source])
        return path
    members: dict = {
        "linkage": {
            Member.LINKAGE: pd.DataFrame({"study_id": [PLANTED], "group_id": ["1"]})
        },
        "hashes": {Member.HASHES: rows},
        "bundle": {Member.SETTINGS: {"name": PLANTED}},
        "tables": {Member.KEY: {"locked": "00"}, "t": Streamed(3, [b"abc"])},
    }[kind]
    extra = {"role": "site"} if kind == "bundle" else {}
    _pprl_file.write(
        path,
        kind.rsplit(maxsplit=1)[-1],
        members,
        provenance=provenance(SITE),
        inputs=[source],
        **extra,
    )
    return path


FILES = ("linkage", "hashes", "bundle", "tables", "locked hashes")


def _parts(path: Path) -> tuple[bytes, list[bytes]]:
    """Split a pprl file into its first line and the parts of its payload."""
    first, newline, compressed = path.read_bytes().partition(b"\n")
    data = zlib.decompress(compressed)
    parts = []
    while data:
        (length,) = LENGTH.unpack(data[: LENGTH.size])
        parts.append(data[LENGTH.size : LENGTH.size + length])
        data = data[LENGTH.size + length :]
    return first + newline, parts


def _framed(first: bytes, parts: list[bytes]) -> bytes:
    """Frame ``parts`` as a pprl file's payload, after its ``first`` line."""
    body = b"".join(LENGTH.pack(len(part)) + part for part in parts)
    return first + zlib.compress(body)


@st.composite
def _changed(draw: DrawFn, data: bytes) -> bytes:
    """Change ``data`` once: flip bits, cut it, or insert, remove or replace bytes."""
    at = draw(st.integers(0, len(data)))
    end = draw(st.integers(at, min(len(data), at + 16)))
    new = draw(st.binary(min_size=1, max_size=16))
    change = draw(st.sampled_from(("flip", "cut", "insert", "remove", "replace")))
    if change == "flip" and at < len(data):
        flipped = data[at] ^ draw(st.integers(1, 255))
        return data[:at] + bytes([flipped]) + data[at + 1 :]
    if change == "cut":
        return data[:at]
    if change == "insert":
        return data[:at] + new + data[at:]
    if change == "remove":
        return data[:at] + data[end:]
    return data[:at] + new + data[end:]


@st.composite
def _damaged(draw: DrawFn, path: Path) -> bytes:
    """Damage the pprl file at ``path``, as stored or inside its payload.

    A change inside the payload is compressed again, so that zlib's own check
    passes and the reader's checks have to catch it.
    """
    data = path.read_bytes()
    if draw(st.booleans()):
        return draw(_changed(data))
    first, parts = _parts(path)
    which = draw(st.integers(0, len(parts) - 1))
    parts[which] = draw(_changed(parts[which]))
    return _framed(first, parts)


JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=8),
    lambda inner: (
        st.lists(inner, max_size=4)
        | st.dictionaries(st.text(max_size=8), inner, max_size=4)
    ),
    max_leaves=12,
)


@st.composite
def _header(draw: DrawFn, header: dict) -> object:
    """Return ``header`` with one value, at any depth, replaced by any JSON value.

    Sometimes return any JSON value instead of a header.
    """
    if draw(st.integers(0, 9)) == 0:
        return draw(JSON)
    header = json.loads(json.dumps(header))
    place: dict | list = header
    while True:
        keys = list(place) if isinstance(place, dict) else range(len(place))
        if not keys:
            return header
        key = draw(st.sampled_from(keys))
        inner = place[key]
        if isinstance(inner, dict | list) and inner and draw(st.booleans()):
            place = inner
            continue
        place[key] = draw(JSON)
        return header


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def _read_every_way(path: Path) -> list[PprlFileError]:
    """Read the pprl file at ``path`` in every way a command reads one.

    Read the whole file; its header; and lazily, then each member one part
    at a time. Also log it, and unlock a locked hash file, as pprl link does.
    Return the errors raised; any but PprlFileError fails the test.
    """
    problems = []

    def attempt(read: Callable[[], object]) -> None:
        try:
            read()
        except PprlFileError as e:
            problems.append(e)

    def lazily() -> None:
        pprl_file = _pprl_file.read(path, lazy=True)
        for member in pprl_file.header["members"]:
            if member["type"] == "csv":
                list(pprl_file.chunks(member["name"], 1))
            else:
                list(pprl_file.blocks(member["name"], 2))

    def logged() -> None:
        log_pprl_file(path, _pprl_file.read(path, lazy=True))

    def unlocked() -> None:
        pprl_file = _pprl_file.read(path, "hashes")
        if pprl_file.locked:
            _locking.unlock_hashes(pprl_file, agent_private_key("link"))

    for read in (
        lambda: _pprl_file.read(path),
        lambda: _pprl_file.read_header(path),
        lazily,
        logged,
        unlocked,
    ):
        attempt(read)
    return problems


def _quotes_nothing(problems: Sequence[Exception]) -> bool:
    """Tell whether no message quotes the value planted in the file."""
    return not any(PLANTED in str(problem) for problem in problems)


@pytest.fixture(scope="module")
def written(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Write one valid file of each of FILES."""
    folder = tmp_path_factory.mktemp("written")
    return {kind: _write(folder, kind) for kind in FILES}


class TestPprlFiles:
    """Any pprl file reads as written, or fails with a message for the user."""

    @pytest.mark.security
    @FUZZ
    @given(data=st.data(), kind=st.sampled_from(FILES))
    def test_damaged(
        self,
        written: dict[str, Path],
        tmp_path_factory: pytest.TempPathFactory,
        data: st.DataObject,
        kind: str,
    ) -> None:
        """A damaged file fails with a message that quotes none of its values."""
        path = tmp_path_factory.mktemp("damaged") / f"{kind}.pprl"
        path.write_bytes(data.draw(_damaged(written[kind])))
        assert _quotes_nothing(_read_every_way(path))

    @pytest.mark.reliability
    @FUZZ
    @given(data=st.data(), kind=st.sampled_from(FILES))
    def test_any_header(
        self,
        written: dict[str, Path],
        tmp_path_factory: pytest.TempPathFactory,
        data: st.DataObject,
        kind: str,
    ) -> None:
        """A file with any header fails with a message, or reads."""
        first, parts = _parts(written[kind])
        header = data.draw(_header(json.loads(parts[0])))
        parts[0] = json.dumps(header).encode("utf-8")
        path = tmp_path_factory.mktemp("header") / f"{kind}.pprl"
        path.write_bytes(_framed(first, parts))
        assert _quotes_nothing(_read_every_way(path))

    @pytest.mark.reliability
    @FUZZ
    @given(
        columns=st.lists(NAME, min_size=1, max_size=4, unique=True),
        data=st.data(),
    )
    def test_round_trip(
        self,
        tmp_path_factory: pytest.TempPathFactory,
        columns: list[str],
        data: st.DataObject,
    ) -> None:
        """A file of any text reads back exactly as written, whole or in parts."""
        rows = data.draw(
            st.lists(st.lists(TEXT, min_size=len(columns), max_size=len(columns)))
        )
        written = pd.DataFrame(rows, columns=columns, dtype=str)
        path = tmp_path_factory.mktemp("round_trip") / "clean.pprl"
        _pprl_file.write(
            path, "clean", {Member.PATIENTS: written}, provenance=provenance(SITE)
        )
        pprl_file = _pprl_file.read(path, "clean")
        pd.testing.assert_frame_equal(pprl_file.members[Member.PATIENTS], written)
        chunks = list(_pprl_file.read(path, lazy=True).chunks(Member.PATIENTS, 2))
        pd.testing.assert_frame_equal(
            pd.concat(chunks, ignore_index=True), written, check_index_type=False
        )


# ---------------------------------------------------------------------------
# CSV files
# ---------------------------------------------------------------------------


def _csv_bytes(header: list[str], rows: list[list[str]], ending: str) -> bytes:
    """Write a table as a CSV file's bytes, with the line ``ending``."""
    text = io.StringIO()
    writer = csv.writer(text, lineterminator=ending)
    writer.writerow(header)
    writer.writerows(rows)
    return text.getvalue().encode("utf-8")


def _blank(row: list[str]) -> bool:
    """Tell whether a row is one a CSV file can't tell from a blank line."""
    return len(row) == 1 and not row[0].strip()


@st.composite
def _table(draw: DrawFn) -> tuple[list[str], list[list[str]]]:
    """Draw a header that pprl accepts, and rows of any text for it.

    A row that a CSV file can't tell from a blank line is left out.
    """
    header = draw(st.lists(NAME, min_size=1, max_size=4, unique=True))
    if len(header) == 1:
        header = [name for name in header if not set(name) & {";", "\t"}] or ["a"]
    width = len(header)
    rows = draw(st.lists(st.lists(TEXT, min_size=width, max_size=width), max_size=6))
    return header, [row for row in rows if not _blank(row)]


class TestCsvFiles:
    """Any CSV file reads as written, or fails with a message for the user."""

    @pytest.mark.reliability
    @FUZZ
    @given(data=st.binary(max_size=200), convert=st.booleans())
    def test_any_bytes(
        self,
        tmp_path_factory: pytest.TempPathFactory,
        data: bytes,
        convert: bool,  # noqa: FBT001 (drawn by Hypothesis)
    ) -> None:
        """A file of any bytes is read as a table of text, or fails with a message."""
        path = tmp_path_factory.mktemp("bytes") / "input.csv"
        path.write_bytes(data)
        try:
            df, _ = read_csv_converting(path, convert=convert)
        except ValueError:
            return
        assert all(isinstance(column, str) for column in df.columns)

    @pytest.mark.reliability
    @FUZZ
    @given(table=_table(), ending=st.sampled_from(("\n", "\r\n", "\r")))
    def test_round_trip(
        self,
        tmp_path_factory: pytest.TempPathFactory,
        table: tuple[list[str], list[list[str]]],
        ending: str,
    ) -> None:
        """A table of any text reads back exactly, whatever its line endings."""
        header, rows = table
        path = tmp_path_factory.mktemp("csv_round_trip") / "input.csv"
        path.write_bytes(_csv_bytes(header, rows, ending))
        df, converted = read_csv_converting(path)
        assert not converted
        assert list(df.columns) == header
        assert df.to_numpy().tolist() == rows

    @pytest.mark.security
    @FUZZ
    @given(table=_table(), data=st.data())
    def test_damaged(
        self,
        tmp_path_factory: pytest.TempPathFactory,
        table: tuple[list[str], list[list[str]]],
        data: st.DataObject,
    ) -> None:
        """A damaged file fails with a message that quotes none of its values."""
        header, rows = table
        width = len(header)
        planted = [[PLANTED, *row[1:]] for row in rows] or [[PLANTED] * width]
        head = _csv_bytes(header, [], "\n")
        body = _csv_bytes(header, planted, "\n")[len(head) :]
        path = tmp_path_factory.mktemp("csv_damaged") / "input.csv"
        path.write_bytes(head + data.draw(_changed(body)))
        problems: list[ValueError] = []
        try:
            read_csv_converting(path)
        except ValueError as e:
            problems.append(e)
        assert _quotes_nothing(problems)


# ---------------------------------------------------------------------------
# Hashes
# ---------------------------------------------------------------------------


@pytest.mark.reliability
@FUZZ
@given(text=st.text(max_size=12) | st.from_regex(r"[A-Za-z0-9+/=\s]{0,12}"))
def test_hash_text(text: str) -> None:
    """Read only a hash as pprl hash writes it, and refuse any other text."""
    try:
        clk = hash_from_text(text)
    except ValueError:
        return
    assert hash_text(clk) == text


@pytest.mark.reliability
@FUZZ
@given(data=st.binary(max_size=64))
def test_hash_round_trip(data: bytes) -> None:
    """Read back every hash as written."""
    clk = bitarray()
    clk.frombytes(data)
    assert hash_from_text(hash_text(clk)) == clk
