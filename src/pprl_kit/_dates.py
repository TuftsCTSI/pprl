"""Keep every check that pprl makes on a date in one place.

A date must be a real date written yyyy-mm-dd, with no time. This holds for
the dates that a project hashes, and for those that merge's ``take_latest``
and ``take_earliest`` rules compare.

This module imports nothing from pprl, so any module can use it.
"""

import re
from datetime import date

import pandas as pd

# A regular expression for a date written yyyy-mm-dd.
DATE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"


def is_date(value: object) -> bool:
    """Tell whether a value is a real date written yyyy-mm-dd.

    >>> [is_date(v) for v in ("1990-03-04", "1990-02-30", "03/04/1990")]
    [True, False, False]
    """
    if not isinstance(value, str) or not re.fullmatch(DATE, value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def are_dates(values: pd.Series) -> pd.Series:
    """Tell which values are dates, as ``is_date`` does.

    A column has far fewer distinct dates than rows, so each distinct value
    is checked once.

    >>> are_dates(pd.Series(["2024-03-01", "2024-03-01 09:30", None])).tolist()
    [True, False, False]
    """
    return values.isin([value for value in values.unique() if is_date(value)])


def as_dates(values: pd.Series) -> pd.Series:
    """Convert dates to pandas timestamps, and missing values to NaT.

    Every other value must be a date (see ``are_dates``).
    """
    return pd.to_datetime(values, format="%Y-%m-%d")
