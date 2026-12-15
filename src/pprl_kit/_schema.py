"""Prepare field values for Bloom filter hashing, and settle how each is hashed."""

import base64
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from anyascii import anyascii
from bitarray import bitarray

from . import _messages as msg
from . import _wording
from ._dates import is_date
from ._shared import is_number

if TYPE_CHECKING:
    import pandas as pd

# Compiled once, because preprocessing calls it for every value.
_RE_NON_ALNUM = re.compile(r"[^A-Z0-9]")

# What anyascii writes for any kind of apostrophe
_WITHOUT_APOSTROPHES = str.maketrans("", "", "'`")


# The field types, which decide how a field's values are prepared for hashing:
# - text ignores case, punctuation and word order.
# - date must be written yyyy-mm-dd and keeps its order, so that 1990-03-04
#   and 1990-04-03 hash differently.
# - zip must be 5 digits, and state must be 2 letters. This way a ZIP code
#   that lost its leading zero (2101 for 02101) is an error, rather than a
#   different value.
FIELD_TYPES = ("text", "date", "zip", "state")


def prepare_text(value: object) -> str:
    """Prepare a text value so that word order, punctuation and case don't matter.

    The steps are:
        1. anyascii  -- transliterate Unicode to ASCII
        2. Remove each apostrophe, which joins the parts of a word
        3. upper()   -- convert to uppercase
        4. Replace each character that is not a letter or digit with a space
        5. Sort the words, and join them with single spaces

    After these steps, values that differ only in word order, punctuation,
    or case become the same, and so do their hashes. Hashing itself adds a
    space at each end of the value.

    A name with an apostrophe matches the name without it (OExample), since
    records are assumed to drop one more often than they put a space in its
    place (O Example). A hyphen becomes a space, so that a double name
    matches in either order.

    Examples
    --------
        >>> prepare_text("O'Example Last-Name")
        'LAST NAME OEXAMPLE'
        >>> prepare_text("Name-Last OExample")
        'LAST NAME OEXAMPLE'
        >>> prepare_text("1990-03-15")
        '03 15 1990'
        >>> prepare_text("02101-1234")
        '02101 1234'
        >>> prepare_text("")
        ''
        >>> prepare_text("--")
        ''
        >>> prepare_text(None)
        ''
        >>> prepare_text(12345)
        '12345'
    """
    if value is None:
        return ""
    text = anyascii(str(value)).translate(_WITHOUT_APOSTROPHES)
    return " ".join(sorted(_RE_NON_ALNUM.sub(" ", text.upper()).split()))


def prepare_date(value: str) -> str:
    """Prepare a date value by keeping its digits, in order.

    The value must be a date written yyyy-mm-dd.

    Examples
    --------
        >>> prepare_date("1990-03-04")
        '19900304'
        >>> prepare_date("")
        ''
    """
    return value.replace("-", "")


PREPARERS = {
    "text": prepare_text,
    "date": prepare_date,
    "zip": prepare_text,
    "state": prepare_text,
}

# For each type with a fixed format, a check of whether a non-empty value has
# that format.
FORMATS = {
    "date": is_date,
    "zip": re.compile(r"[0-9]{5}").fullmatch,
    "state": re.compile(r"[A-Z]{2}").fullmatch,
}


# ---------------------------------------------------------------------------
# Fields and hashing settings
#
# A project gives each field to be hashed a weight and a type. Each field
# then gets a share of the hash's bits in proportion to its weight (see
# ``field_bits``). This lets the coordinator choose the weights with pprl
# sweep and write them in project.yml in the same terms. pprl bundles copies
# them into each site's bundle.
#
# A project also sets how long its hashes are and how full, in project.yml:
# `hash_length` is the number of bits in each hash, and `fill_ratio` is the
# bits that all fields together set, divided by `hash_length` (see
# ``field_bits``). pprl has no defaults for either: like the weights, a
# project chooses its own, with pprl sweep. pprl bundles copies them into
# each site's bundle.
#
# A project may also fold its hashes, if project.yml sets `xor_folds` (see
# ``expand_schema``). Folded hashes score lower, so they need their own
# threshold. A project may also salt its keys, in one of two ways:
# - `project_salt` uses the same salt for every record (see ``expand_schema``).
# - `record_salt` salts each record by its own value of a field (see
#   ``record_salt_values``).
# Neither is used unless project.yml sets it.
#
# Everything else is fixed here and is not a setting: the key derivation
# (HKDF-SHA256, with a fixed label naming the protocol) and the encoding
# (keyed BLAKE2b, see ``derived.data61.clkhash``). No log holds any of the settings.
# ---------------------------------------------------------------------------

# The limits of `hash_length` and `fill_ratio`. A hash's length is a power of
# 2, and so is the length it is hashed into before folding, hash_length × 2 **
# xor_folds, which can be at most HASH_LENGTH_MAX: clkhash's MAX_LENGTH (see
# derived.data61.clkhash).
HASH_LENGTH_MIN = 64
HASH_LENGTH_MAX = 65_536
FILL_RATIO_MAX = 4.0

_FIELD_KEYS = frozenset({"weight", "type", "required"})
# HKDF's info: a fixed label that ties the keys to this use. It is not a
# secret, and every project uses the same one; each project's own secret (and
# its project_salt, if any) makes its keys its own.
KDF_INFO = b"pprl CLK v1"
# The length of each field's key, in bytes.
KEY_SIZE = 64


def field_types(fields: object) -> dict:
    """Return each field's type. A field's type is "text" unless it says otherwise.

    Each field is written as ``name: weight``, or as
    ``name: {weight: ..., type: ...}`` for a field that is not text. Every
    weight must be a number above 0. A field may also be ``required: true``
    (see ``required_fields``).

    Raise ValueError, with a message for the user, if ``fields`` does not
    have this form.

    >>> field_types({"name": 0.5, "dob": {"weight": 0.25, "type": "date"}})
    {'name': 'text', 'dob': 'date'}
    """
    if not isinstance(fields, dict) or not fields:
        raise ValueError(
            msg.FIELDS_NOT_SETTINGS(value=_wording.supplied(_wording.shown(fields)))
        )
    for name, config in fields.items():
        if isinstance(config, dict):
            unknown = sorted(map(str, config.keys() - _FIELD_KEYS))
            if unknown:
                raise ValueError(
                    msg.FIELD_UNKNOWN_KEYS(
                        field=_wording.supplied(name),
                        keys=[_wording.supplied(key) for key in unknown],
                    )
                )
            if "weight" not in config:
                raise ValueError(msg.FIELD_NO_WEIGHT(field=_wording.supplied(name)))
            if config.get("type", "text") not in FIELD_TYPES:
                raise ValueError(
                    msg.FIELD_BAD_TYPE(
                        field=_wording.supplied(name),
                        value=_wording.supplied(_wording.shown(config["type"])),
                        types=_wording.listed(FIELD_TYPES),
                    )
                )
            if not isinstance(config.get("required", False), bool):
                raise ValueError(  # noqa: TRY004 (a bad setting)
                    msg.FIELD_BAD_REQUIRED(
                        field=_wording.supplied(name),
                        value=_wording.supplied(_wording.shown(config["required"])),
                    )
                )
        weight = _weight(config)
        if not is_number(weight) or weight <= 0:
            raise ValueError(
                msg.FIELD_BAD_WEIGHT(
                    field=_wording.supplied(name),
                    value=_wording.supplied(_wording.shown(weight)),
                )
            )
    return {
        name: config.get("type", "text") if isinstance(config, dict) else "text"
        for name, config in fields.items()
    }


def required_fields(fields: dict) -> list[str]:
    """List the fields that a record must have a value in to be hashed.

    ``fields`` has the form ``field_types`` accepts. No field is required
    unless it says so.

    >>> required_fields({"name": 0.5, "dob": {"weight": 0.25, "required": True}})
    ['dob']
    """
    return [
        name
        for name, config in fields.items()
        if isinstance(config, dict) and config.get("required", False)
    ]


def _weight(config: dict) -> object:
    return config.get("weight") if isinstance(config, dict) else config


def field_weights(fields: dict) -> dict:
    """Return each field's weight. ``fields`` has the form ``field_types`` accepts.

    >>> field_weights({"name": 0.5, "dob": {"weight": 0.25, "type": "date"}})
    {'name': 0.5, 'dob': 0.25}
    """
    return {name: _weight(config) for name, config in fields.items()}


def field_bits(fields: dict, hash_length: int, fill_ratio: float) -> dict:
    """Return the number of bits for each field.

    Each field gets a share of ``fill_ratio`` × ``hash_length`` in proportion
    to its weight, and at least 1 bit. ``fields`` has the form
    ``field_types`` accepts.

    >>> fields = {"name": 0.5, "dob": {"weight": 0.25, "type": "date"}}
    >>> field_bits(fields, 1024, 1.0)
    {'name': 683, 'dob': 341}
    """
    weights = field_weights(fields)
    total = sum(weights.values())
    return {
        name: max(1, round(weight / total * fill_ratio * hash_length))
        for name, weight in weights.items()
    }


def record_salt_values(rows: pd.DataFrame, record_salt: dict) -> pd.Series:
    """Return each row's salt value for a project's `record_salt` setting.

    The value is the row's ``field``, as ``check_patients`` prepared it,
    shortened to ``length`` characters if a length is given.

    Only records with the same salt value can match. If two sites' records
    of the same patient have different values, the match is lost. A record
    with no value gets the empty salt, the same as every other such record.

    >>> import pandas as pd
    >>> rows = pd.DataFrame({"zip": ["02101", "", "10001"]})
    >>> list(record_salt_values(rows, {"field": "zip", "length": 3}))
    ['021', '', '100']
    >>> list(record_salt_values(rows, {"field": "zip"}))
    ['02101', '', '10001']
    """
    return rows[record_salt["field"]].str[: record_salt.get("length")]


@dataclass(frozen=True)
class Encoding:
    """How every record is hashed: the settings that pprl hash derives from a project.

    ``fields`` are the fields hashed, in order, and ``bits`` the number of
    bits each one sets (see ``field_bits``). Each hash is ``hash_length``
    bits long, after ``xor_folds`` folds. ``salt`` is HKDF's salt, if any.
    """

    fields: tuple[str, ...]
    bits: tuple[int, ...]
    hash_length: int
    xor_folds: int = 0
    salt: bytes | None = None


def encoding(
    fields: dict,
    *,
    hash_length: int,
    fill_ratio: float,
    xor_folds: int = 0,
    project_salt: str | None = None,
) -> Encoding:
    """Settle how records are hashed, from ``fields`` and the project's settings.

    ``fields`` and the settings must already be checked. Each field's bits
    come from ``hash_length`` and ``fill_ratio`` (see ``field_bits``).

    Records are hashed into ``hash_length`` × 2 ** xor_folds bits, which are
    then folded down to ``hash_length``. This way each field gets the same
    number of bits however many folds there are.

    ``project_salt``, if given, becomes HKDF's salt, as UTF-8.

    >>> sizes = {"hash_length": 512, "fill_ratio": 1.5}
    >>> settled = encoding({"name": 1, "dob": 2}, **sizes)
    >>> settled.fields, settled.bits, settled.salt
    (('name', 'dob'), (256, 512), None)
    >>> encoding({"name": 1}, **sizes, project_salt="a").salt
    b'a'
    """
    bits = field_bits(fields, hash_length, fill_ratio)
    return Encoding(
        fields=tuple(bits),
        bits=tuple(bits.values()),
        hash_length=hash_length,
        xor_folds=xor_folds,
        salt=None if project_salt is None else project_salt.encode("utf-8"),
    )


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
