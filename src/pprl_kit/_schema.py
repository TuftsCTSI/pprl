"""Prepare field values for hashing, and read each field's type and weight."""

import re

from anyascii import anyascii

from . import _messages as msg
from . import _wording
from ._dates import is_date
from ._settings import form_problems
from ._shared import is_number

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
# Fields
#
# A project gives each field to be hashed a type and a weight, and says whether
# a record needs a value in it. A field's weight is its share of a hash. The
# coordinator chooses the weights with pprl sweep and writes them in
# project.yml in the same terms. pprl bundles copies them into each site's
# bundle.
# ---------------------------------------------------------------------------

FIELD_KEYS = ("type", "weight", "required")


def field_problems(fields: object) -> list[str]:
    """List what is wrong with ``fields``, as messages.

    Each field is written as ``name: {type: ..., weight: ..., required: ...}``.
    Its type is one of FIELD_TYPES, its weight a number above 0, and whether
    it is required true or false.

    >>> field_problems({"dob": {"type": "date", "weight": 0.25, "required": False}})
    []
    """
    if not isinstance(fields, dict) or not fields:
        return [
            msg.FIELDS_NOT_SETTINGS(value=_wording.supplied(_wording.shown(fields)))
        ]
    problems = []
    for name, field in fields.items():
        shown_name = _wording.supplied(name)
        place = msg.PLACE_FIELD(field=shown_name)
        problems += form_problems(place, field, FIELD_KEYS)
        if isinstance(field, dict):
            problems += _value_problems(shown_name, field)
    return problems


def _value_problems(name: str, field: dict) -> list[str]:
    """List what is wrong with the settings that ``field`` gives, as messages."""

    def shown(key: str) -> str:
        return _wording.supplied(_wording.shown(field[key]))

    problems = []
    if "type" in field and field["type"] not in FIELD_TYPES:
        problems.append(
            msg.FIELD_BAD_TYPE(
                field=name, value=shown("type"), types=_wording.listed(FIELD_TYPES)
            )
        )
    if "weight" in field and not (is_number(field["weight"]) and field["weight"] > 0):
        problems.append(msg.FIELD_BAD_WEIGHT(field=name, value=shown("weight")))
    if "required" in field and not isinstance(field["required"], bool):
        problems.append(msg.FIELD_BAD_REQUIRED(field=name, value=shown("required")))
    return problems


def field_types(fields: dict) -> dict:
    """Return each field's type. ``fields`` must already be checked.

    >>> field_types({"dob": {"type": "date", "weight": 0.25, "required": True}})
    {'dob': 'date'}
    """
    return {name: field["type"] for name, field in fields.items()}


def required_fields(fields: dict) -> list[str]:
    """List the fields that a record must have a value in to be hashed.

    ``fields`` must already be checked.

    >>> required_fields({"dob": {"type": "date", "weight": 0.25, "required": True}})
    ['dob']
    """
    return [name for name, field in fields.items() if field["required"]]


def field_weights(fields: dict) -> dict:
    """Return each field's weight. ``fields`` must already be checked.

    >>> field_weights({"dob": {"type": "date", "weight": 0.25, "required": True}})
    {'dob': 0.25}
    """
    return {name: field["weight"] for name, field in fields.items()}
