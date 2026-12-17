"""Read a table's merge rules, and define the strategies that ``prefer`` names.

A table's rules in project.yml give its ``primary_key``, and a rule for each
column, either for the whole table (``columns``) or for each value of a
partition column (``partition_by`` and ``partitions``). A column's rule is
one of:

* ``prefer: [<item>, ...]``: keep one site's value. Each item is a strategy,
  and a tie under one goes to the next.
* ``same_row_as: <column>``: take the value from the row that another column's
  value came from. That column's rule must be ``prefer``.
* ``drop: true``: leave the column out of the merged table. With ``prefer``,
  the column is left out, but still decides the rows that other columns take
  their values from.

The functions here read rules that _merge_checks has checked.

Each strategy is a class, listed in ``STRATEGIES``. The class defines the
settings it takes, how it ranks rows, and which values it cannot compare,
along with its wording for them.
"""

from typing import TYPE_CHECKING, Any, override

import pandas as pd

from . import _messages as msg
from . import _wording
from ._dates import are_dates, as_dates

if TYPE_CHECKING:
    from ._wording import Message

# Columns that merge adds to every site's rows while it works: the site each
# row came from and, once rows are in buckets, the person each row belongs to.
SITE_COLUMN = "__site__"
GROUP_COLUMN = "__group_id__"


def merged_columns(primary_key: list[str], rules: list[dict]) -> list[str]:
    """List a merged table's columns: its primary key, then the rules' columns.

    The rule columns are those each rule keeps, in the rules' order.
    ``rules`` holds the column rules for each part of the table that has
    rows, in order. An unpartitioned table has one entry. With no entries,
    the table has no columns.
    """
    columns = list(primary_key) if rules else []
    for column_config in rules:
        columns += [
            name
            for name, spec in column_config.items()
            if "drop" not in spec and name not in columns
        ]
    return columns


def table_columns(config: dict) -> list:
    """List the columns that a table's merge rules name, in order.

    These are the primary key, then every column with a rule. A site's table
    has exactly these columns, with a study_id in place of the id.

    >>> table_columns({"primary_key": ["person_id"], "columns": {"score": {}}})
    ['person_id', 'score']
    """
    columns = list(config["primary_key"])
    for rules in column_rules(config):
        columns += [c for c in rules if c not in columns]
    return columns


def table_partitions(config: dict) -> dict[str, Any]:
    """Return a table's ``partitions``, keyed by each value as text.

    The YAML loader reads a key such as ``1`` or ``2024-01-01`` as a number
    or a date, but every value in the data is text. Return {} if
    ``partitions`` is not a dict. Each entry is a dict once the checks pass
    (see _merge_checks).

    >>> table_partitions({"partitions": {1: {}, "b": {}}})
    {'1': {}, 'b': {}}
    """
    partitions = config.get("partitions")
    if not isinstance(partitions, dict):
        return {}
    return {str(value): spec for value, spec in partitions.items()}


def column_rules(config: dict) -> list:
    """List a table's column rules: the table's, then each partition's, in order.

    Each entry is a dict, or {} where there are no rules.

    >>> column_rules({"columns": {"a": {}}, "partitions": {"p": {}}})
    [{'a': {}}, {}]
    """

    def block(settings: dict) -> dict:
        rules = settings.get("columns") if isinstance(settings, dict) else None
        return rules if isinstance(rules, dict) else {}

    partitions = config.get("partitions")
    partitions = partitions.values() if isinstance(partitions, dict) else []
    return [block(config), *map(block, partitions)]


def has_value(series: pd.Series) -> pd.Series:
    """Return which values are present, meaning not missing and not empty."""
    return series.notna() & (series != "")


# The settings of a strategy that takes only the column it compares.
_ONE_COLUMN = ("column",)


class Strategy:
    """A ``prefer`` strategy, identified by its name, with the settings it takes.

    It also has wording for values it cannot compare (``unreadable``, one of
    the VALUES_NOT_* messages) and, unless its settings list them, for the
    values it needs (``needs``). Every strategy except first_site names
    the ``column`` it compares.
    """

    name: str
    settings: tuple[str, ...] = _ONE_COLUMN
    unreadable: Message | None = None
    needs: str | None = None

    def written(self, settings: dict) -> str | dict:
        """Write the strategy with its ``settings`` as an item of a ``prefer``.

        This is the opposite of ``strategy_of``.
        """
        if not self.settings:
            return self.name
        if self.settings == _ONE_COLUMN:
            return {self.name: settings["column"]}
        return {self.name: settings}

    def problem(
        self,
        settings: dict,  # noqa: ARG002 (subclasses use it)
        column: str,  # noqa: ARG002 (as above)
    ) -> str | None:
        """Describe what is wrong with ``settings``, or return None if nothing is.

        The settings must have the expected names, in the rule for ``column``.
        """
        return

    def ranks(
        self,
        rows: pd.DataFrame,
        settings: dict,
        site_order: list[str],  # noqa: ARG002 (first_site uses it)
    ) -> pd.Series:
        """Rank each of ``rows``. A higher rank wins.

        An empty value in the compared column ranks below every other value
        (as NaN, or NaT for dates). So a row without a date counts as older
        than any dated row.
        """
        compared = rows[settings["column"]]
        return self.ranked(compared.where(has_value(compared)), settings)

    def ranked(self, values: pd.Series, settings: dict) -> pd.Series:
        """Return how each of ``values`` ranks. Empty values become missing."""
        raise NotImplementedError

    def comparable(self, values: pd.Series, settings: dict) -> pd.Series:
        """Return which ``values`` the strategy can compare (empty ones are missing)."""
        raise NotImplementedError

    def bad(self, values: pd.Series, settings: dict) -> pd.Series:
        """Return which ``values`` the strategy cannot compare (never empty ones)."""
        filled = has_value(values)
        return filled & ~self.comparable(values.where(filled), settings)


class _Highest(Strategy):
    """``highest: <column>``: keep the largest number."""

    name = "highest"
    unreadable = msg.VALUES_NOT_NUMBERS
    needs = msg.NEEDS_NUMBER

    @override
    def ranked(self, values: pd.Series, settings: dict) -> pd.Series:
        return pd.to_numeric(values)

    @override
    def comparable(self, values: pd.Series, settings: dict) -> pd.Series:
        return pd.to_numeric(values, errors="coerce").notna()


class _Latest(Strategy):
    """``latest: <column>``: keep the latest date."""

    name = "latest"
    unreadable = msg.VALUES_NOT_DATES
    needs = msg.NEEDS_DATE

    @override
    def ranked(self, values: pd.Series, settings: dict) -> pd.Series:
        return as_dates(values)

    @override
    def comparable(self, values: pd.Series, settings: dict) -> pd.Series:
        return are_dates(values)


class _Earliest(_Latest):
    """``earliest: <column>``: keep the earliest date.

    A row without a date still ranks below every dated row.
    """

    name = "earliest"

    @override
    def ranked(self, values: pd.Series, settings: dict) -> pd.Series:
        dates = as_dates(values)
        return -(dates - dates.min())


class _TopOrdinal(Strategy):
    """``top_ordinal: {column: <column>, scale: [<value>, ...]}``.

    Keep the highest value on the scale. The scale lists values lowest first.
    """

    name = "top_ordinal"
    settings = ("column", "scale")
    unreadable = msg.VALUES_NOT_IN_SCALE

    @override
    def problem(self, settings: dict, column: str) -> str | None:
        scale = settings["scale"]
        if not isinstance(scale, list) or not scale:
            return msg.SCALE_MISSING(column=column)
        return None

    @override
    def ranked(self, values: pd.Series, settings: dict) -> pd.Series:
        # Built in reverse, so a value listed twice keeps its first place.
        ranks = {
            value: place
            for place, value in reversed(list(enumerate(scale_of(settings))))
        }
        return values.map(ranks)

    @override
    def comparable(self, values: pd.Series, settings: dict) -> pd.Series:
        return values.isin(scale_of(settings))


class _FirstSite(Strategy):
    """``first_site``, with no settings: keep the first site, in the order of ``sites``.

    This strategy compares no column.
    """

    name = "first_site"
    settings = ()

    @override
    def ranks(
        self, rows: pd.DataFrame, settings: dict, site_order: list[str]
    ) -> pd.Series:
        places = {site: place for place, site in enumerate(site_order)}
        return -rows[SITE_COLUMN].map(places)


# Every strategy, keyed by its name.
STRATEGIES = {
    strategy.name: strategy
    for strategy in (
        _Highest(),
        _Latest(),
        _Earliest(),
        _TopOrdinal(),
        _FirstSite(),
    )
}


def scale_of(settings: dict) -> list[str]:
    """Return a top_ordinal's scale as text, which is how every value is read."""
    return [str(v) for v in settings["scale"]]


def strategy_of(item: str | dict) -> tuple[Strategy, dict]:
    """Read a checked ``prefer`` item, returning its strategy and settings.

    The strategy is one of STRATEGIES, and its settings are keyed by name.

    >>> strategy, settings = strategy_of({"highest": "score"})
    >>> strategy.name, settings
    ('highest', {'column': 'score'})
    """
    if isinstance(item, str):
        return STRATEGIES[item], {}
    ((name, settings),) = item.items()
    strategy = STRATEGIES[name]
    if strategy.settings == _ONE_COLUMN:
        settings = {"column": settings}
    return strategy, settings


def ranking_problem(
    column: str, position: int, item: object, columns: list[str]
) -> str | None:
    """Describe what is wrong with an item of a ``prefer``.

    The item is at ``position`` in the ``prefer`` of ``column``. Return None
    if nothing is wrong. A strategy that compares a column must compare one
    of ``columns``.
    """
    alone = isinstance(item, str)
    if isinstance(item, dict) and len(item) == 1:
        ((name, settings),) = item.items()
    elif alone:
        name, settings = item, None
    else:
        return msg.PREFER_ITEM(column=column, position=position)
    strategy = STRATEGIES.get(name)
    if strategy is None:
        return msg.STRATEGY_UNKNOWN(
            column=column,
            strategy=_wording.shown(name),
            strategies=_wording.listed(STRATEGIES),
        )
    if strategy.settings:
        return _settings_problem(column, strategy, settings, columns)
    if not alone:
        return msg.STRATEGY_NO_SETTINGS(column=column, strategy=name)
    return None


def _settings_problem(
    column: str, strategy: Strategy, settings: object, columns: list[str]
) -> str | None:
    """Describe what is wrong with a ``strategy``'s settings, as an item gives them.

    Return None if nothing is wrong (see ranking_problem).
    """
    name = strategy.name
    if strategy.settings == _ONE_COLUMN:
        if not isinstance(settings, str):
            return msg.STRATEGY_COLUMN(column=column, strategy=name)
        settings = {"column": settings}
    if not isinstance(settings, dict) or set(settings) != set(strategy.settings):
        return msg.STRATEGY_SETTINGS(
            column=column, strategy=name, settings=_wording.listed(strategy.settings)
        )
    compared = settings["column"]
    if compared not in columns:
        return msg.STRATEGY_COLUMN_NOT_IN_DATA(
            column=column, strategy=name, compared=_wording.shown(compared)
        )
    return strategy.problem(settings, column)
