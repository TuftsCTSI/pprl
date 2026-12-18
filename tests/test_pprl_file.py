"""Test pprl file headers.

Only valid headers are written, and invalid headers are handled without
crashing.
"""

import copy
import io
import json
import os
import shutil
import struct
import tracemalloc
import zlib
from typing import TYPE_CHECKING

import pandas as pd
import pytest

from pprl_kit import _messages as msg
from pprl_kit import _pprl_file
from pprl_kit._io import BLOCK, write_text
from pprl_kit._names import LONGEST
from pprl_kit._pprl_file import (
    FIRST_LINE,
    KINDS,
    MAGIC,
    MAX_HEADER,
    MAX_LINEAGE,
    PprlFileError,
)
from pprl_kit._shared import LINKAGE_COLUMNS, Member
from tests.helpers import (
    PROJECT_SETTINGS,
    SITE_TABLES,
    SITES,
    coordinator_workspace,
    make_workspace,
    provenance,
    run_in,
    shows,
    write_again,
    write_yaml,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Sequence
    from pathlib import Path

    from pprl_kit._pprl_file import _Payload

pytestmark = pytest.mark.reliability

LENGTH = struct.Struct(">Q")
ID = "11111111-1111-4111-8111-111111111111"
LONG = "x" * 10_000
# The value each header key is set to, keyed by the name of the test case.
VALUES = {
    "none": None,
    "true": True,
    "zero": 0,
    "negative": -1,
    "empty": "",
    "no_items": [],
    "no_keys": {},
    "long": LONG,
}
HEADER_KEYS = (
    "kind",
    "id",
    "project",
    "bundle_set",
    "site",
    "release",
    "created",
    "members",
    "inputs",
)
CSV_MEMBER_KEYS = ("name", "type", "rows", "columns")
JSON_MEMBER_KEYS = ("name", "type")
INPUT_KEYS = ("kind", "id", "site", "inputs")
# The names in VALUES of the wrong values each key is set to: one for each
# check of that key that no hand-written case in BROKEN or BROKEN_JSON
# reaches, and at least one for each key that no hand-written case covers.
WRONG = {
    "header": {
        "id": ("none",),
        "site": ("long",),
        "release": ("none",),
        "created": ("none",),
        "members": ("no_items",),
        "inputs": ("none",),
    },
    "csv member": {
        "name": ("none",),
        "type": ("none",),
        "rows": ("negative",),
        "columns": ("none", "no_items"),
    },
    "json member": {"name": ("long",), "type": ("none",)},
    "input": {"site": ("true",), "inputs": ("none",)},
}


def _valid(folder: Path, kind: str = "linkage") -> tuple[dict, list[bytes]]:
    """Make the header and member bytes of a valid file of ``kind``.

    The file is as pprl writes it, with an input: a linkage file, with a CSV
    member; or a bundle, with a JSON member.
    """
    path = folder / "valid.pprl"
    source = {
        "kind": "prepared",
        "id": ID,
        "site": "site_a",
        "inputs": [],
    }
    if kind == "bundle":
        members = {Member.KEY: {"locked": "00"}}
    else:
        members = {
            Member.LINKAGE: pd.DataFrame({"study_id": ["1"], "group_id": ["1"]}),
        }
    _pprl_file.write(
        path, kind, members, provenance=provenance("site_a"), inputs=[source]
    )
    _first, _newline, compressed = path.read_bytes().partition(b"\n")
    data = zlib.decompress(compressed)
    parts = []
    while data:
        (length,) = LENGTH.unpack(data[: LENGTH.size])
        parts.append(data[LENGTH.size : LENGTH.size + length])
        data = data[LENGTH.size + length :]
    path.unlink()
    return json.loads(parts[0]), parts[1:]


def _framed(path: Path, header: dict | bytes, parts: Iterable[bytes]) -> Path:
    """Write ``header`` and ``parts`` at ``path``, framed the way pprl frames a file.

    ``header`` is either bytes, or a value to write as JSON. The framing
    matches the way pprl writes one.
    """
    data = header if isinstance(header, bytes) else json.dumps(header).encode("utf-8")
    body = b"".join(LENGTH.pack(len(part)) + part for part in (data, *parts))
    first = FIRST_LINE.format(kind="hashes", release="3.0.0").encode("ascii")
    path.write_bytes(first + zlib.compress(body))
    return path


def _readers(path: Path) -> tuple[Callable[[], object], ...]:
    """Return each way of reading the file at ``path``, as a no-argument function."""
    return (
        lambda: _pprl_file.read(path),
        lambda: _pprl_file.read(path, lazy=True),
        lambda: _pprl_file.read_header(path),
    )


def _assert_damaged(path: Path) -> None:
    """Assert that every way of reading the file at ``path`` says it is damaged."""
    for reader in _readers(path):
        with pytest.raises(PprlFileError) as problem:
            reader()
        assert shows(msg.FILE_DAMAGED, str(problem.value))


def _assert_reads(path: Path) -> None:
    """Assert that every way of reading the file at ``path`` succeeds."""
    for reader in _readers(path):
        reader()


def _removed(key: str, where: Callable[[dict], dict]) -> Callable[[dict], None]:
    def change(header: dict) -> None:
        del where(header)[key]

    return change


def _set(
    key: str | int, value: object, where: Callable[[dict], dict]
) -> Callable[[dict], None]:
    def change(header: dict) -> None:
        where(header)[key] = copy.deepcopy(value)

    return change


def _header(header: dict) -> dict:
    return header


def _csv_member(header: dict) -> dict:
    return header["members"][0]


def _json_member(header: dict) -> dict:
    """Return a bundle's JSON member (see BROKEN_JSON)."""
    return header["members"][0]


def _input(header: dict) -> dict:
    return header["inputs"][0]


def _broken_keys(
    what: str, keys: Iterable[str], where: Callable[[dict], dict]
) -> Iterator[tuple[str, Callable[[dict], None]]]:
    """Make test cases that remove each of ``keys``, or set it to its WRONG values.

    Each case is (test id, change to make to a header).
    """
    for key in keys:
        yield f"{what} no_{key}", _removed(key, where)
        for name in WRONG[what].get(key, ()):
            yield f"{what} {key}={name}", _set(key, VALUES[name], where)


def _nested(depth: int) -> list:
    """Make an ``inputs`` list nested ``depth`` levels deep, one input per level."""
    inputs = []
    for _ in range(depth):
        inputs = [{"kind": "prepared", "id": ID, "site": None, "inputs": inputs}]
    return inputs


def _duplicate_member(header: dict) -> None:
    header["members"].append(copy.deepcopy(header["members"][0]))


BROKEN = {
    **dict(_broken_keys("header", HEADER_KEYS, _header)),
    **dict(_broken_keys("csv member", CSV_MEMBER_KEYS, _csv_member)),
    **dict(_broken_keys("input", INPUT_KEYS, _input)),
    "an unknown key": _set("more", 1, _header),
    "a role": _set("role", "site", _header),
    "an unknown kind": _set("kind", "other", _header),
    "id without dashes": _set("id", ID.replace("-", ""), _header),
    "id in capitals": _set("id", "ABCDEF12-1111-4111-8111-111111111111", _header),
    "id in braces": _set("id", "{" + ID + "}", _header),
    "bundle set not an id": _set("bundle_set", "other", _header),
    "project not an id": _set("project", "other", _header),
    "site with a space": _set("site", "site a", _header),
    "site named for a device": _set("site", "con", _header),
    "site name too long": _set("site", "x" * (LONGEST + 1), _header),
    "release with a space": _set("release", "3.0 0", _header),
    "release too long": _set("release", "3" * 65, _header),
    "release not ASCII": _set("release", "3.0.é", _header),
    "created without a time zone": _set("created", "2026-11-16T10:15:02", _header),
    "created only a date": _set("created", "2026-11-16", _header),
    "created not a time": _set("created", "yesterday", _header),
    "members not a list": _set("members", {"a": 1}, _header),
    "a member not a dict": _set(0, "hashes", lambda h: h["members"]),
    "a CSV member with more": _set("more", 1, _csv_member),
    "rows true": _set("rows", value=True, where=_csv_member),
    "rows float": _set("rows", 1.0, _csv_member),
    "columns not text": _set("columns", ["group_id", "site", 1], _csv_member),
    "columns blank": _set("columns", ["group_id", "site", " "], _csv_member),
    "a column of half a character": _set("columns", ["\ud800"], _csv_member),
    "a name of half a character": _set("name", "\ud800", _csv_member),
    "duplicate member names": _duplicate_member,
    "an input not a dict": _set("inputs", ["prepared"], _header),
    "an input with more": _set("more", 1, _input),
    "an input of an unknown kind": _set("kind", "other", _input),
    "an input's id not an id": _set("id", "other", _input),
    "inputs too deep": _set("inputs", _nested(MAX_LINEAGE + 1), _header),
}
# These two cases raised a KeyError before headers were checked strictly.
assert {"csv member no_name", "csv member no_columns"} <= set(BROKEN)
# Broken headers of a bundle, whose only member is JSON.
BROKEN_JSON = {
    **dict(_broken_keys("json member", JSON_MEMBER_KEYS, _json_member)),
    "a member of an unknown type": _set("type", "xml", _json_member),
    "a JSON member with rows": _set("rows", 1, _json_member),
    "a JSON member as CSV": _set("type", "csv", _json_member),
}


class TestBrokenHeaders:
    """Headers that are not as pprl writes them."""

    @pytest.mark.parametrize("change", BROKEN.values(), ids=BROKEN.keys())
    def test_is_damaged(self, tmp_path: Path, change: Callable[[dict], None]) -> None:
        """A header that differs from what pprl writes counts as damaged.

        This covers a missing key, a value of the wrong type, and any other
        difference.
        """
        header, parts = _valid(tmp_path)
        change(header)
        _assert_damaged(_framed(tmp_path / "broken.pprl", header, parts))

    @pytest.mark.parametrize("change", BROKEN_JSON.values(), ids=BROKEN_JSON.keys())
    def test_json_is_damaged(
        self, tmp_path: Path, change: Callable[[dict], None]
    ) -> None:
        """A JSON member that differs from what pprl writes counts as damaged."""
        header, parts = _valid(tmp_path, "bundle")
        change(header)
        _assert_damaged(_framed(tmp_path / "broken.pprl", header, parts))

    @pytest.mark.parametrize("kind", ["linkage", "bundle"])
    def test_valid_is_read(self, tmp_path: Path, kind: str) -> None:
        """These tests frame files the way pprl does: a valid header reads back.

        This way each broken header fails only because of what is broken.
        """
        header, parts = _valid(tmp_path, kind)
        _assert_reads(_framed(tmp_path / "valid.pprl", header, parts))

    @pytest.mark.parametrize(
        ("key", "value"),
        [
            ("site", None),
            ("site", "x" * LONGEST),
            ("release", "1!3.0.0rc1.dev0+local-1"),
            ("created", "2026-11-16T15:15:02+00:00"),
            ("inputs", []),
            ("inputs", _nested(MAX_LINEAGE)),
        ],
        ids=[
            "no site",
            "longest site",
            "every release character",
            "UTC",
            "no inputs",
            "deepest inputs",
        ],
    )
    def test_allowed(self, tmp_path: Path, key: str, value: object) -> None:
        """Values that a header may hold are not refused."""
        header, parts = _valid(tmp_path)
        header[key] = value
        path = _framed(tmp_path / "allowed.pprl", header, parts)
        for read in (
            lambda: _pprl_file.read(path, check_release=False),
            lambda: _pprl_file.read(path, check_release=False, lazy=True),
            lambda: _pprl_file.read_header(path),
        ):
            read()

    def test_no_rows(self, tmp_path: Path) -> None:
        """A CSV member with no rows is well formed."""
        frame = pd.DataFrame({"study_id": [], "hash": []}, dtype=str)
        path = tmp_path / "empty.pprl"
        _pprl_file.write(path, "hashes", {"hashes": frame}, provenance=provenance())
        _assert_reads(path)

    @pytest.mark.parametrize(
        "data",
        [b"[]", b"1", b"null", b'"text"', b"{", b"\xff", b"[" * 200_000],
        ids=["list", "number", "null", "text", "cut short", "not UTF-8", "too deep"],
    )
    def test_not_a_header(self, tmp_path: Path, data: bytes) -> None:
        """A header that is not a JSON object, or not JSON, is damaged."""
        _assert_damaged(_framed(tmp_path / "broken.pprl", data, []))


class TestFraming:
    """Files whose parts are not framed as pprl frames them."""

    def _refused(self, path: Path) -> None:
        """Check that reading the file at ``path``, whole or lazily, finds damage."""
        for lazy in (False, True):
            with pytest.raises(PprlFileError) as problem:
                _pprl_file.read(path, lazy=lazy)
            assert shows(msg.FILE_DAMAGED, str(problem.value)), lazy

    def test_part_after_the_members(self, tmp_path: Path) -> None:
        """A file with a part after the members its header describes is damaged."""
        header, parts = _valid(tmp_path)
        self._refused(_framed(tmp_path / "longer.pprl", header, [*parts, b"more"]))

    def test_part_past_the_end(self, tmp_path: Path) -> None:
        """A file whose last part is said to be longer than what is left is damaged.

        Its compressed stream is whole, so the file is not merely cut short.
        """
        header, [part] = _valid(tmp_path)
        data = json.dumps(header).encode("utf-8")
        body = LENGTH.pack(len(data)) + data + LENGTH.pack(len(part) + 1) + part
        first = FIRST_LINE.format(kind="linkage", release="3.0.0").encode("ascii")
        path = tmp_path / "short.pprl"
        path.write_bytes(first + zlib.compress(body))
        self._refused(path)


class TestMemberReading:
    """Reading one member of a file that was read lazily."""

    def _written(self, folder: Path) -> Path:
        """Write a valid linkage file in ``folder``, and return its path."""
        header, parts = _valid(folder)
        return _framed(folder / "linkage.pprl", header, parts)

    def _damaged(self, reading: Callable[[], Iterator[object]]) -> None:
        """Check that ``reading`` says the file is damaged once read to the end."""
        with pytest.raises(PprlFileError) as problem:
            list(reading())
        assert shows(msg.FILE_DAMAGED, str(problem.value))

    def test_member_not_there(self, tmp_path: Path) -> None:
        """Members the header does not describe can't be read, nor JSON ones as CSV."""
        pprl_file = _pprl_file.read(self._written(tmp_path), lazy=True)
        self._damaged(lambda: pprl_file.chunks("absent", 1))
        self._damaged(lambda: pprl_file.blocks("absent"))
        bundle, parts = _valid(tmp_path, "bundle")
        path = _framed(tmp_path / "bundle.pprl", bundle, parts)
        self._damaged(lambda: _pprl_file.read(path).chunks(Member.KEY, 1))

    def test_other_rows(self, tmp_path: Path) -> None:
        """A CSV member with other rows than its header says is damaged.

        A lazy read finds this only once the member is read.
        """
        header, parts = _valid(tmp_path)
        header["members"][0]["rows"] += 1
        path = _framed(tmp_path / "rows.pprl", header, parts)
        pprl_file = _pprl_file.read(path, lazy=True)
        self._damaged(lambda: pprl_file.chunks(Member.LINKAGE, 1))

    def test_cut_short_since_read(self, tmp_path: Path) -> None:
        """A file cut short after it was read is damaged when a member is read."""
        path = self._written(tmp_path)
        pprl_file = _pprl_file.read(path, lazy=True)
        path.write_bytes(path.read_bytes()[:-20])
        self._damaged(lambda: pprl_file.blocks(Member.LINKAGE))
        self._damaged(lambda: pprl_file.chunks(Member.LINKAGE, 1))


class TestHeaderSize:
    """A header's declared size."""

    def _padded(self, folder: Path, size: int) -> Path:
        """Pad a valid header with spaces to ``size`` bytes, as a file."""
        header, parts = _valid(folder)
        data = json.dumps(header).encode("utf-8")
        return _framed(folder / "padded.pprl", data + b" " * (size - len(data)), parts)

    def test_over_the_limit(self, tmp_path: Path) -> None:
        """A 2 MiB header counts as damaged, even though it is otherwise valid."""
        _assert_damaged(self._padded(tmp_path, 2 * MAX_HEADER))

    def test_first_line_never_ends(self, tmp_path: Path) -> None:
        """A file whose first line has no end in reach is not a pprl file."""
        path = tmp_path / "endless.pprl"
        path.write_bytes(MAGIC + b"x" * 10_000)
        for reader in _readers(path):
            with pytest.raises(PprlFileError) as problem:
                reader()
            assert shows(msg.NOT_A_PPRL_FILE, str(problem.value))

    def test_at_the_limit(self, tmp_path: Path) -> None:
        """A header exactly as long as the limit is read."""
        _assert_reads(self._padded(tmp_path, MAX_HEADER))

    def test_declared_not_read(self, tmp_path: Path) -> None:
        """A file that declares an enormous header length counts as damaged.

        Nothing is read to fill it.
        """
        path = tmp_path / "huge.pprl"
        first = FIRST_LINE.format(kind="hashes", release="3.0.0").encode("ascii")
        path.write_bytes(first + zlib.compress(LENGTH.pack(2**63)))
        _assert_damaged(path)


CSV_OTHER = {"name": "other", "type": "csv", "rows": 0, "columns": ["a"]}
JSON_OTHER = {"name": "other", "type": "json"}
# Kinds of file that need a particular member to be usable, and its type.
NEEDED = {
    "bundle": (Member.KEY, "json"),
    "private_key": (Member.KEY, "json"),
    "public_key": (Member.KEY, "json"),
    "invitation": (Member.SETTINGS, "json"),
    "prepared": (Member.STUDY_IDS, "csv"),
    "hashes": (Member.HASHES, "csv"),
    "linkage": (Member.LINKAGE, "csv"),
    "tables": (Member.KEY, "json"),
    "merged": (Member.KEY, "json"),
}
KEY = {"name": Member.KEY, "type": "json"}
LOCKED = {"name": "scores", "type": "locked"}


def _csv(name: str, columns: Sequence[str] = ("a",)) -> dict:
    return {"name": name, "type": "csv", "rows": 0, "columns": list(columns)}


class TestMembersOfEachKind:
    """The members a file of each kind must have."""

    def _written(self, folder: Path, kind: str, members: list) -> Path:
        """Write a file of ``kind`` whose header describes ``members``.

        Each member is as small as its type allows.
        """
        header, _parts = _valid(folder)
        header |= {"kind": kind, "members": members}
        parts = [b"a\n" if m["type"] == "csv" else b"{}" for m in members]
        return _framed(folder / "file.pprl", header, parts)

    def test_locked_only_where_allowed(self, tmp_path: Path) -> None:
        """A locked member in a kind of file that is never locked counts as damaged.

        Only merged dataset files, tables files and hash files may be locked.
        """
        members = [_csv(Member.LINKAGE, LINKAGE_COLUMNS), LOCKED]
        _assert_damaged(self._written(tmp_path, "linkage", members))

    @pytest.mark.parametrize("kind", ["tables", "merged"])
    def test_tables_are_locked(self, tmp_path: Path, kind: str) -> None:
        """Every table of a tables file or a merged dataset file is a locked member."""
        _assert_damaged(self._written(tmp_path, kind, [KEY, _csv("scores")]))

    def test_locked_described_by_name(self, tmp_path: Path) -> None:
        """A locked member's description gives no rows or columns."""
        locked = LOCKED | {"rows": 0}
        _assert_damaged(self._written(tmp_path, "merged", [KEY, locked]))

    def test_locked_never_loaded(self, tmp_path: Path) -> None:
        """Reading a merged dataset file loads only its key.

        Its locked members are read only as bytes, a block at a time.
        """
        path = self._written(tmp_path, "merged", [KEY, LOCKED])
        _assert_reads(path)
        pprl_file = _pprl_file.read(path)
        assert list(pprl_file.members) == [Member.KEY]
        assert list(pprl_file.blocks(LOCKED["name"], 1)) == [b"{", b"}"]

    @pytest.mark.parametrize("kind", NEEDED)
    def test_without_its_member(self, tmp_path: Path, kind: str) -> None:
        """A file missing the member its kind needs counts as damaged."""
        _assert_damaged(self._written(tmp_path, kind, [CSV_OTHER]))

    @pytest.mark.parametrize("kind", NEEDED)
    def test_member_of_the_wrong_type(self, tmp_path: Path, kind: str) -> None:
        """Each required member must have the type pprl writes it as."""
        name, kept = NEEDED[kind]
        member = {"name": name, "type": "json"} if kept == "csv" else _csv(name)
        _assert_damaged(self._written(tmp_path, kind, [member]))

    def test_tables_are_csv(self, tmp_path: Path) -> None:
        """Every table of a prepared file is a CSV member."""
        members = [_csv(Member.STUDY_IDS), _csv(Member.NOT_HASHED), JSON_OTHER]
        _assert_damaged(self._written(tmp_path, "prepared", members))

    @pytest.mark.parametrize(
        ("kind", "name", "columns"),
        [
            ("hashes", Member.HASHES, ["study_id", "other"]),
            ("linkage", Member.LINKAGE, ["group_id", "other"]),
        ],
    )
    def test_without_its_columns(
        self, tmp_path: Path, kind: str, name: str, columns: list[str]
    ) -> None:
        """A member missing the columns that commands read counts as damaged."""
        _assert_damaged(self._written(tmp_path, kind, [_csv(name, columns)]))

    def test_link_says_damaged(self, tmp_path: Path) -> None:
        """Pprl link refuses a hash file without its hashes as damaged.

        It does not fail with an unexpected error.
        """
        make_workspace(tmp_path, role="link")
        for site in SITES:
            header, _parts = _valid(tmp_path)
            header |= {
                "kind": "hashes",
                "site": site,
                "members": [CSV_OTHER],
                **provenance(site),
            }
            _framed(tmp_path / f"{site}.hashes.pprl", header, [b"a\n"])
        rc, output = run_in(tmp_path, ["link"])
        assert rc == 1, output
        assert shows(msg.FILE_DAMAGED, output), output
        assert not shows(msg.UNEXPECTED, output), output

    def test_pack_says_damaged(self, tmp_path: Path) -> None:
        """Pprl pack refuses a prepared file without its study ids as damaged.

        It does not fail with an unexpected error.
        """
        _site_workspace(tmp_path, "site_a")
        rc, output = run_in(tmp_path, ["hash"])
        assert rc == 0, output
        path = tmp_path / "site_a.prepared.pprl"
        prepared = _pprl_file.read(path)
        members = dict(prepared.members)
        del members[Member.STUDY_IDS]
        write_again(path, members, prepared.header)
        rc, output = run_in(tmp_path, ["pack"])
        assert rc == 1, output
        assert shows(msg.FILE_DAMAGED, output), output
        assert not shows(msg.UNEXPECTED, output), output


class TestDecompression:
    """Reading a payload, however much it expands."""

    def _payload(self, data: bytes) -> _Payload:
        return _pprl_file._Payload(io.BytesIO(zlib.compress(data)))

    def test_small_file_of_much_data(self, tmp_path: Path) -> None:
        """A small file that expands to far more is read one block at a time.

        So rejecting it takes little memory.
        """
        expanded = 64 * BLOCK
        path = tmp_path / "expands.pprl"
        first = FIRST_LINE.format(kind="hashes", release="3.0.0").encode("ascii")
        body = LENGTH.pack(10) + bytes(expanded)
        path.write_bytes(first + zlib.compress(body))
        tracemalloc.start()
        try:
            with pytest.raises(PprlFileError):
                _pprl_file.read_header(path)
            _current, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        assert peak < expanded / 4

    @pytest.mark.parametrize(
        "data",
        [
            bytes(3 * BLOCK),
            os.urandom(3 * BLOCK + 17),
            bytes(BLOCK) + os.urandom(BLOCK) + bytes(BLOCK + 1),
        ],
        ids=["exact blocks of one byte", "random", "both"],
    )
    @pytest.mark.parametrize("step", [1000, BLOCK, 3 * BLOCK + 1])
    def test_reads_all(self, data: bytes, step: int) -> None:
        """A payload reads back as what was compressed, and then ends.

        This holds however much it expands, and for reads of any size.
        """
        payload = self._payload(data)
        read = bytearray()
        while len(read) < len(data):
            read += payload.read(min(step, len(data) - len(read)))
        assert read == data
        assert payload.at_end()

    def test_cut_short(self) -> None:
        """A payload that stops before its stream ends raises EOFError."""
        compressed = zlib.compress(os.urandom(2 * BLOCK))
        payload = _pprl_file._Payload(io.BytesIO(compressed[:-100]))
        with pytest.raises(EOFError):
            payload.read(2 * BLOCK)


def _depth(inputs: list) -> int:
    """Return how deeply a file's ``inputs`` are nested."""
    return max((1 + _depth(entry["inputs"]) for entry in inputs), default=0)


def _site_workspace(folder: Path, site: str) -> None:
    """Make ``site``'s workspace ``folder``, with its patients and tables."""
    make_workspace(folder, site=site, tables=SITE_TABLES)
    write_text(
        folder / "patients.csv",
        "person_id,name,city,state,zip,dob\n"
        + "".join(f"{i},Pat {i},Boston,MA,02101,1990-01-0{i}\n" for i in range(1, 6)),
    )
    write_text(
        folder / "tables" / "scores.csv",
        "person_id,score\n" + "".join(f"{i},{i}\n" for i in range(1, 6)),
    )


@pytest.fixture(scope="module")
def written(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    """Return every pprl file that a project's roles write, as the commands write it.

    A copy is kept of each file that a later command deletes.
    """
    root = tmp_path_factory.mktemp("project")
    kept = root / "kept"
    kept.mkdir()
    coordinator_workspace(root / "coordinator")
    invited = root / "invited"
    invited.mkdir()
    write_yaml(invited / "project.yml", PROJECT_SETTINGS)
    rc, output = run_in(invited, ["invite"])
    assert rc == 0, output
    linker = root / "link"
    make_workspace(linker, role="link")
    merger = root / "merge"
    make_workspace(merger, role="merge")
    for site in SITES:
        folder = root / site
        _site_workspace(folder, site)
        rc, output = run_in(folder, ["hash"])
        assert rc == 0, output
        shutil.copy(folder / "outbox" / "link" / f"{site}.hashes.pprl", linker)
    rc, output = run_in(linker, ["link"])
    assert rc == 0, output
    for site in SITES:
        folder = root / site
        shutil.copy(linker / "outbox" / site / f"{site}.linkage.pprl", folder)
        for name in (f"{site}.prepared.pprl", f"outbox/link/{site}.hashes.pprl"):
            shutil.copy(folder / name, kept)
        rc, output = run_in(folder, ["pack"])
        assert rc == 0, output
        shutil.copy(folder / "outbox" / "merge" / f"{site}.tables.pprl", merger)
    rc, output = run_in(merger, ["merge"])
    assert rc == 0, output
    return sorted(root.rglob("*.pprl"))


# One worker runs these, so it writes the project's files once.
@pytest.mark.xdist_group("round_trip")
class TestRoundTrip:
    """A pprl file reads back as it was written."""

    def test_every_kind(self, written: list[Path]) -> None:
        """Every kind of file pprl writes reads back."""
        kinds = set()
        for path in written:
            _assert_reads(path)
            kinds.add(_pprl_file.read_header(path)["kind"])
        assert kinds == set(KINDS)

    def test_lineage_within_the_limit(self, written: list[Path]) -> None:
        """The longest real chain of files is 5 long, ending in a merged dataset file.

        The chain is prepared, hashes, linkage, tables and merged, so the
        merged dataset file's ``inputs`` are 4 deep, within the limit.
        """
        depths = [_depth(_pprl_file.read_header(p)["inputs"]) for p in written]
        assert max(depths) == 4 < MAX_LINEAGE
