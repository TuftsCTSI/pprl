"""Prepare field values for hashing, and read each field's type and weight."""

import re

from anyascii import anyascii

from . import _messages as msg
from . import _wording
from ._dates import is_date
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
# A project gives each field to be hashed a weight and a type. A field's
# weight is its share of a hash. The coordinator chooses the weights with pprl
# sweep and writes them in project.yml in the same terms. pprl bundles copies
# them into each site's bundle.
# ---------------------------------------------------------------------------

_FIELD_KEYS = frozenset({"weight", "type", "required"})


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
