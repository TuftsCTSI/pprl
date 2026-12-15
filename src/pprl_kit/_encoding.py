"""Encode records as hashes, and score how alike two hashes are.

This is the only module that knows how pprl hashes. The others use:

- The settings: ``SETTINGS``, ``settings_in``, ``check_settings`` and
  ``settle``. A project's settings travel as one dict, its `hashing`
  settings, and only this module reads what is in it.
- Encoding: ``keyed_records`` and ``encode_chunk``.
- A hash as text: ``hash_text``, ``hash_from_text`` and ``hash_bits``.
- Comparing: ``similar_pairs`` and ``highest_similarities``, which score
  two hashes from 0 to 1.
- The same-secret check: ``bit_correlations`` and ``same_secret``.

Every hash in a project has the same number of bits, which is a whole number
of bytes. Two sites' hashes can be compared only if both were made with the
same secret, fields and settings.

The scheme is a Bloom filter for each record, scored by the Dice coefficient.
Its settings, which the coordinator writes in project.yml, are:

- `hash_length`, the number of bits in each hash, and `fill_ratio`, the bits
  that all fields together set, divided by `hash_length` (see
  ``_field_bits``). pprl has no defaults for either: like the weights, a
  project chooses its own, with pprl sweep.
- `xor_folds`, to fold the hashes (see ``settle``). Folded hashes score
  lower, so they need their own threshold.
- `project_salt`, to use the same salt for every record (see ``settle``), and
  `record_salt`, to salt each record by its own value of a field (see
  ``_record_salt_values``).

The last three are not used unless project.yml sets them. Everything else is
fixed here and is not a setting: the key derivation (HKDF-SHA256, with a
fixed label naming the protocol) and the encoding (keyed BLAKE2b). No log
holds any of the settings.
"""

import base64
import itertools
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypeGuard

import numpy as np
from bitarray import bitarray

from . import _messages as msg
from . import _wording
from ._messages import Label
from ._schema import field_weights
from ._shared import RECORD_COLUMNS, is_number, is_text, is_whole_number
from .derived.data61 import clkhash

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

    import pandas as pd

    from ._ui import ValidationContext

# Each setting, and its value if a project leaves it out. None stands for no
# value, which check_settings refuses for a setting that has no default.
_DEFAULTS = {
    "hash_length": None,
    "fill_ratio": None,
    "xor_folds": 0,
    "project_salt": None,
    "record_salt": None,
}
SETTINGS = tuple(_DEFAULTS)

# The limits of `hash_length` and `fill_ratio`. A hash's length is a power of
# 2, and so is the length it is hashed into before folding, hash_length × 2 **
# xor_folds, which can be at most HASH_LENGTH_MAX: clkhash's MAX_LENGTH (see
# derived.data61.clkhash).
HASH_LENGTH_MIN = 64
HASH_LENGTH_MAX = 65_536
FILL_RATIO_MAX = 4.0

# HKDF's info: a fixed label that ties the keys to this use. It is not a
# secret, and every project uses the same one; each project's own secret (and
# its project_salt, if any) makes its keys its own.
KDF_INFO = b"pprl CLK v1"
# The length of each field's key, in bytes.
KEY_SIZE = 64
# HKDF derives a key for each place in a record, in order: the record's row
# number, then its RECORD_COLUMNS, then its fields. Only the fields are
# hashed, so each field uses the key at its own place after the first
# KEY_PLACES_SKIPPED. Changing this would change every hash.
KEY_PLACES_SKIPPED = 1 + len(RECORD_COLUMNS)

# Below this correlation, two sites' hashes do not look made with one secret
# (see bit_correlations).
SAME_SECRET = 0.3
# With fewer records than this at a site, its bits say too little to check.
SAME_SECRET_RECORDS = 1000
# How many hashes bit_correlations counts at a time.
_BIT_CHUNK = 10_000


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


def settings_in(config: object) -> dict:
    """Return the hashing settings in ``config``, with defaults for the rest.

    ``config`` is project.yml's settings, a sweep's, or a bundle's `hashing`
    settings. Other keys are left out. A config that is not a dict holds none.

    >>> settings_in({"name": "Study", "hash_length": 1024, "fill_ratio": 1.0})
    ... # doctest: +NORMALIZE_WHITESPACE
    {'hash_length': 1024, 'fill_ratio': 1.0, 'xor_folds': 0,
     'project_salt': None, 'record_salt': None}
    """
    given = config if isinstance(config, dict) else {}
    return {key: given.get(key, default) for key, default in _DEFAULTS.items()}


def check_settings(ctx: ValidationContext, config: object, weightings: list) -> None:
    """Check every hashing setting in ``config`` (see ``settings_in``).

    ``weightings`` lists each set of fields that the settings are used with.
    A set may be unusable; check_fields reports that.
    """
    settings = settings_in(config)
    weightings = [fields for fields in weightings if isinstance(fields, dict)]
    length = settings["hash_length"]
    _check_hash_length(ctx, length, weightings)
    _check_fill_ratio(ctx, settings["fill_ratio"])
    _check_xor_folds(ctx, settings["xor_folds"], length)
    _check_project_salt(ctx, settings["project_salt"])
    _check_record_salt(ctx, settings["record_salt"], weightings)


def _check_hash_length(ctx: ValidationContext, value: object, weightings: list) -> None:
    """Check `hash_length`, the number of bits in each hash.

    It must be a power of 2 within the limits above, and leave at least 8
    bits for each field.
    """
    count = max(map(len, weightings), default=0)
    if not (_is_hash_length(value) and max(HASH_LENGTH_MIN, 8 * count) <= value):
        ctx.fail(
            Label.HASH_LENGTH_SETTING,
            msg.HASH_LENGTH_INVALID(
                value=_wording.supplied(_wording.shown(value)),
                lo=HASH_LENGTH_MIN,
                hi=HASH_LENGTH_MAX,
            ),
        )


def _check_fill_ratio(ctx: ValidationContext, value: object) -> None:
    """Check `fill_ratio`: a number above 0, up to the limit."""
    if not (is_number(value) and 0 < value <= FILL_RATIO_MAX):
        ctx.fail(
            Label.FILL_RATIO,
            msg.FILL_RATIO_INVALID(
                value=_wording.supplied(_wording.shown(value)), hi=FILL_RATIO_MAX
            ),
        )


def _is_hash_length(value: object) -> TypeGuard[int]:
    """Tell whether ``value`` is a power of 2 within the limits above.

    >>> [_is_hash_length(v) for v in (1024, 1000, 32, 2**17, True)]
    [True, False, False, False, False]
    """
    return (
        is_whole_number(value)
        and HASH_LENGTH_MIN <= value <= HASH_LENGTH_MAX
        and value & (value - 1) == 0
    )


def _check_xor_folds(
    ctx: ValidationContext, value: object, hash_length: object
) -> None:
    """Check `xor_folds`, which must be a whole number >= 0.

    Each fold doubles the number of bits hashed into, which can be at most
    HASH_LENGTH_MAX, so a usable ``hash_length`` limits the folds.
    ``hash_length`` itself may be unusable; _check_hash_length reports that.
    """
    if type(value) is not int or value < 0:
        ctx.fail(
            Label.XOR_FOLDS,
            msg.XOR_FOLDS_INVALID(value=_wording.supplied(_wording.shown(value))),
        )
        return
    if not _is_hash_length(hash_length):
        return
    most = (HASH_LENGTH_MAX // hash_length).bit_length() - 1
    if value > most:
        ctx.fail(
            Label.XOR_FOLDS,
            msg.XOR_FOLDS_TOO_MANY(
                value=value, length=hash_length, most=most, hi=HASH_LENGTH_MAX
            ),
        )


def _check_project_salt(ctx: ValidationContext, value: object) -> None:
    """Check `project_salt`, which must be text if given."""
    if value is not None and not is_text(value):
        ctx.fail(
            Label.PROJECT_SALT,
            msg.PROJECT_SALT_INVALID(value=_wording.supplied(_wording.shown(value))),
        )


def _check_record_salt(ctx: ValidationContext, value: object, weightings: list) -> None:
    """Check `record_salt`, if there is one.

    Its ``field`` must be in every one of ``weightings``, and its ``length``
    must be valid if given.
    """
    if value is None:
        return
    well_formed = (
        isinstance(value, dict)
        and "field" in value
        and value.keys() <= {"field", "length"}
        and is_whole_number(value.get("length", 1))
        and value.get("length", 1) >= 1
    )
    if not well_formed:
        ctx.fail(
            Label.RECORD_SALT,
            msg.RECORD_SALT_INVALID(value=_wording.supplied(_wording.shown(value))),
        )
    elif any(value["field"] not in fields for fields in weightings):
        ctx.fail(
            Label.RECORD_SALT,
            msg.RECORD_SALT_NOT_A_FIELD(
                value=_wording.supplied(_wording.shown(value["field"]))
            ),
        )


def _field_bits(fields: dict, hash_length: int, fill_ratio: float) -> dict:
    """Return the number of bits for each field.

    Each field gets a share of ``fill_ratio`` × ``hash_length`` in proportion
    to its weight, and at least 1 bit. ``fields`` has the form
    ``field_types`` accepts.

    >>> fields = {"name": 0.5, "dob": {"weight": 0.25, "type": "date"}}
    >>> _field_bits(fields, 1024, 1.0)
    {'name': 683, 'dob': 341}
    """
    weights = field_weights(fields)
    total = sum(weights.values())
    return {
        name: max(1, round(weight / total * fill_ratio * hash_length))
        for name, weight in weights.items()
    }


@dataclass(frozen=True)
class Encoding:
    """How every record is hashed: what ``settle`` derives from the settings.

    ``fields`` are the fields hashed, in order, and ``bits`` the number of
    bits each one sets (see ``_field_bits``). Each hash is ``hash_length``
    bits long, after ``xor_folds`` folds. ``salt`` is HKDF's salt, if any,
    and ``record_salt`` the setting that salts each record's keys
    separately, if any (see ``_record_salt_values``).
    """

    fields: tuple[str, ...]
    bits: tuple[int, ...]
    hash_length: int
    xor_folds: int = 0
    salt: bytes | None = None
    record_salt: dict | None = None


def settle(fields: dict, config: object) -> Encoding:
    """Settle how records are hashed, from ``fields`` and the hashing settings.

    ``fields`` and the settings in ``config`` (see ``settings_in``) must
    already be checked. Each field's bits come from `hash_length` and
    `fill_ratio` (see ``_field_bits``).

    Records are hashed into `hash_length` × 2 ** `xor_folds` bits, which are
    then folded down to `hash_length`. This way each field gets the same
    number of bits however many folds there are.

    `project_salt`, if given, becomes HKDF's salt, as UTF-8.

    >>> sizes = {"hash_length": 512, "fill_ratio": 1.5}
    >>> settled = settle({"name": 1, "dob": 2}, sizes)
    >>> settled.fields, settled.bits, settled.salt
    (('name', 'dob'), (256, 512), None)
    >>> settle({"name": 1}, sizes | {"project_salt": "a"}).salt
    b'a'
    """
    settings = settings_in(config)
    bits = _field_bits(fields, settings["hash_length"], settings["fill_ratio"])
    salt = settings["project_salt"]
    return Encoding(
        fields=tuple(bits),
        bits=tuple(bits.values()),
        hash_length=settings["hash_length"],
        xor_folds=settings["xor_folds"],
        salt=None if salt is None else salt.encode("utf-8"),
        record_salt=settings["record_salt"],
    )


# ---------------------------------------------------------------------------
# Encoding records
# ---------------------------------------------------------------------------


def keyed_records(
    rows: pd.DataFrame, secret: str, settled: Encoding
) -> Generator[tuple[Sequence[int], list[tuple[str, ...]], tuple[bytes, ...]]]:
    """Group the records in ``rows`` by the keys that each one is hashed with.

    ``rows`` is a DataFrame of the record columns and the fields, as
    ``check_patients`` returns it. Every field's value is a string.

    Yield each group's positions in ``rows``, its records, and its keys, for
    ``encode_chunk``. A record is its fields' values, in order.

    With a `record_salt`, records with different salt values get different
    keys, so the same bigram sets different bits in them (see
    ``_record_salt_values``). Otherwise every record is in one group.
    """
    places = KEY_PLACES_SKIPPED + len(settled.fields)
    for salt, (positions, records) in _salted_records(rows, settled).items():
        keys = clkhash.field_keys(
            secret.encode("utf-8"), places, key_size=KEY_SIZE, salt=salt, info=KDF_INFO
        )
        yield positions, records, keys[KEY_PLACES_SKIPPED:]


def _salted_records(rows: pd.DataFrame, settled: Encoding) -> dict:
    """Group the records in ``rows`` by the HKDF salt each one uses.

    Each group gives the salt, the records' positions, and the records. A
    record is its fields' values, in order. Without a `record_salt`, all
    records share the project's salt, if any. With one, each record's salt is
    the project's salt followed by the record's own salt value.
    """
    records = list(rows[list(settled.fields)].itertuples(index=False, name=None))
    if settled.record_salt is None:
        return {settled.salt: (range(len(records)), records)}
    groups = {}
    for place, (record, value) in enumerate(
        zip(records, _record_salt_values(rows, settled.record_salt), strict=True)
    ):
        salt = (settled.salt or b"") + b"\0" + value.encode("utf-8")
        places, salted = groups.setdefault(salt, ([], []))
        places.append(place)
        salted.append(record)
    return groups


def _record_salt_values(rows: pd.DataFrame, record_salt: dict) -> pd.Series:
    """Return each row's salt value for a project's `record_salt` setting.

    The value is the row's ``field``, as ``check_patients`` prepared it,
    shortened to ``length`` characters if a length is given.

    Only records with the same salt value can match. If two sites' records
    of the same patient have different values, the match is lost. A record
    with no value gets the empty salt, the same as every other such record.

    >>> import pandas as pd
    >>> rows = pd.DataFrame({"zip": ["02101", "", "10001"]})
    >>> list(_record_salt_values(rows, {"field": "zip", "length": 3}))
    ['021', '', '100']
    >>> list(_record_salt_values(rows, {"field": "zip"}))
    ['02101', '', '10001']
    """
    return rows[record_salt["field"]].str[: record_salt.get("length")]


def encode_chunk(
    records: Sequence[tuple[str, ...]], keys: tuple[bytes, ...], settled: Encoding
) -> list[bitarray]:
    """Hash each of ``records``, which share their fields' ``keys``.

    Every hash has the same number of bits, which is a whole number of bytes.
    """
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


# ---------------------------------------------------------------------------
# A hash as text
# ---------------------------------------------------------------------------


def hash_text(clk: bitarray) -> str:
    """Write a hash as text: its bytes, in base64.

    >>> hash_text(bitarray("1010101011111111"))
    'qv8='
    """
    return base64.b64encode(clk.tobytes()).decode("ascii")


def hash_from_text(text: str) -> bitarray:
    """Read a hash that ``hash_text`` wrote.

    Raise ValueError for any other text, even text that base64 would decode,
    such as a hash with a space or a line break in it.

    >>> hash_from_text("qv8=")
    bitarray('1010101011111111')
    >>> hash_from_text("qv8= ")
    Traceback (most recent call last):
    ...
    ValueError: not a hash as pprl hash writes one
    """
    clk = bitarray()
    clk.frombytes(base64.b64decode(text.encode("utf-8")))
    if hash_text(clk) != text:
        reason = "not a hash as pprl hash writes one"
        raise ValueError(reason)
    return clk


def hash_bits(encoded: str) -> int:
    """Count the bits in a hash, written as text (see ``hash_text``).

    >>> hash_bits("qv8=")
    16
    """
    return 8 * len(base64.b64decode(encoded.encode("utf-8")))


# ---------------------------------------------------------------------------
# Comparing hashes
#
# Each function takes two sites' hashes as arrays, with one row of bytes for
# each hash.
# ---------------------------------------------------------------------------

# _dice_tiles compares tiles of rows: up to _TILE_ROWS rows of one file with as
# many rows of the other as keep the tile within _TILE_WORDS 64-bit words, so
# that its working arrays stay in the processor's cache.
_TILE_ROWS = 64
_TILE_WORDS = 1 << 15


def similar_pairs(
    rows0: np.ndarray, rows1: np.ndarray, threshold: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Find the pairs of rows0 and rows1 whose similarity reaches ``threshold``.

    Return (similarities, row in rows0, row in rows1) for each such pair, in
    no particular order.
    """
    sims, i0, i1 = [np.empty(0)], [np.empty(0, np.uintc)], [np.empty(0, np.uintc)]
    for at0, at1, tile in _dice_tiles(rows0, rows1, threshold):
        found0, found1 = np.nonzero(tile >= threshold)
        sims.append(tile[found0, found1])
        i0.append(at0[found0].astype(np.uintc))
        i1.append(at1[found1].astype(np.uintc))
    return np.concatenate(sims), np.concatenate(i0), np.concatenate(i1)


def highest_similarities(rows0: np.ndarray, rows1: np.ndarray) -> np.ndarray:
    """Return each row of rows0's highest similarity with any row of rows1.

    A row's best is 0 when rows1 has no rows.
    """
    best = np.zeros(len(rows0))
    for at0, _, tile in _dice_tiles(rows0, rows1, 0.0):
        np.maximum.at(best, at0, tile.max(axis=1))
    return best


def _dice_tiles(
    rows0: np.ndarray, rows1: np.ndarray, threshold: float
) -> Generator[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """Compute the Dice coefficient between rows0 and rows1, a tile at a time.

    Yield (row numbers in rows0, row numbers in rows1, similarities), where
    the similarities are a matrix with a row for each of the first and a
    column for each of the second. Tiles whose pairs can't reach
    ``threshold`` are skipped (see _possible_counts), so a pair missing from
    every tile scores below it.

    The Dice coefficient of two rows is 2 × (bits set in both) / (bits set in
    one + bits set in the other), and 0 when neither has any bit set.
    """
    words0, words1 = _words(rows0), _words(rows1)
    counts0 = np.bitwise_count(words0).sum(axis=1, dtype=np.int64)
    counts1 = np.bitwise_count(words1).sum(axis=1, dtype=np.int64)
    # Sorting both by their count of set bits gives each tile a narrow range
    # of counts, so more tiles can be skipped.
    order0 = np.argsort(counts0, kind="stable")
    order1 = np.argsort(counts1, kind="stable")
    sorted1 = counts1[order1]
    width = words0.shape[1]
    tile0 = max(1, min(_TILE_ROWS, _TILE_WORDS // max(1, width)))
    tile1 = max(1, _TILE_WORDS // max(1, width * tile0))
    for start0 in range(0, len(order0), tile0):
        at0 = order0[start0 : start0 + tile0]
        block0 = words0[at0]
        low, high = _possible_counts(counts0[at0], threshold)
        first = int(np.searchsorted(sorted1, low, side="left"))
        last = int(np.searchsorted(sorted1, high, side="right"))
        for start1 in range(first, last, tile1):
            at1 = order1[start1 : min(start1 + tile1, last)]
            both = np.bitwise_and(block0[:, None, :], words1[at1][None, :, :])
            shared = np.bitwise_count(both).sum(axis=2, dtype=np.int64)
            total = counts0[at0][:, None] + counts1[at1][None, :]
            sims = np.divide(
                (2 * shared).astype(np.float64),
                total.astype(np.float64),
                out=np.zeros(shared.shape),
                where=total > 0,
            )
            yield at0, at1, sims


def _words(rows: np.ndarray) -> np.ndarray:
    """View ``rows`` as 64-bit words, or as bytes if a row is not whole words."""
    rows = np.ascontiguousarray(rows)
    return rows.view(np.uint64 if rows.shape[1] % 8 == 0 else np.uint8)


def _possible_counts(counts: np.ndarray, threshold: float) -> tuple[float, float]:
    """Return the fewest and most set bits a row may have to reach ``threshold``.

    Two rows with p and q set bits have a Dice coefficient of at most
    2 × min(p, q) / (p + q). So a row with p bits can only reach a threshold
    t > 0 with a row of p × t / (2 - t) to p × (2 - t) / t bits. The range
    is widened by one bit at each end, so that rounding never drops a pair.
    """
    if threshold <= 0:
        return -np.inf, np.inf
    low, high = int(counts.min()), int(counts.max())
    return low * threshold / (2 - threshold) - 1, high * (2 - threshold) / threshold + 1


# ---------------------------------------------------------------------------
# The same-secret check
# ---------------------------------------------------------------------------


def _bit_shares(hashes: list[bitarray]) -> np.ndarray:
    """Return the share of a site's ``hashes`` that set each bit."""
    counts = 0
    for chunk in itertools.batched(hashes, _BIT_CHUNK, strict=False):
        rows = np.frombuffer(b"".join(chunk), np.uint8).reshape(len(chunk), -1)
        counts = counts + np.unpackbits(rows, axis=1).sum(axis=0, dtype=np.int64)
    return np.asarray(counts / len(hashes))


def bit_correlations(hashes: list[list[bitarray]]) -> dict:
    """Correlate the bits set at each pair of sites, keyed by position in ``hashes``.

    For each pair, this is the correlation between how often each bit is set
    at one site and how often it is set at the other, rounded. It is None if
    a site has too few records, or if a site's bit shares never vary.

    A common bigram sets the same bits at every site that hashes with the
    same secret. So two such sites agree, whoever their patients are. With
    different secrets, the sites' bits are unrelated. The link agent
    could compute this from the hashes it already holds, so the check
    reveals nothing new.

    A high correlation shows one secret, but a low one does not prove two. A
    `record_salt` with many values spreads each bigram over different bits,
    and folding a very full hash leaves every bit set about equally often.
    Either can hide the agreement between sites that share a secret.
    """
    shares = [_bit_shares(h) if len(h) >= SAME_SECRET_RECORDS else None for h in hashes]
    found = {}
    for i, j in itertools.combinations(range(len(hashes)), 2):
        first, second = shares[i], shares[j]
        apart = first is None or second is None or not (first.std() and second.std())
        found[(i, j)] = (
            None if apart else round(float(np.corrcoef(first, second)[0, 1]), 3)
        )
    return found


def same_secret(correlation: float | None) -> bool:
    """Tell whether a pair of sites' hashes look made with one secret.

    See ``bit_correlations``. A correlation of None shows nothing, so it is
    not held against them.
    """
    return correlation is None or correlation >= SAME_SECRET
