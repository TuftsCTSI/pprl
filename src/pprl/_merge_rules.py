"""Read a table's merge rules, and define the strategies that ``rank_by`` names.

A table's rules in project.yml give its ``primary_key``, and a rule for each
column, either for the whole table (``column``) or for each value of a
partition column (``partition_by`` and ``partitions``). The functions here
read rules that _merge_checks has checked.

Each strategy is a class, listed in ``STRATEGIES``. The class defines the
settings it takes, how it ranks rows, and which values it cannot compare,
along with its wording for them.
"""

from typing import TYPE_CHECKING, Any, override

import pandas as pd

from . import _messages as msg
from . import _wording
from ._dates import are_iso_8601, as_iso_8601, zoned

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
            if not spec.get("drop", False) and name not in columns
        ]
    return columns


def table_columns(config: dict) -> list:
    """List the columns that a table's merge rules name, in order.

    These are the primary key, then every column with a rule. A site's table
    has exactly these columns, with a study_id in place of the id.
    >>> table_columns({"primary_key": ["person_id"], "column": {"score": {}}})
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

    >>> column_rules({"column": {"a": {}}, "partitions": {"p": {}}})
    [{'a': {}}, {}]
    """

    def block(settings: dict) -> dict:
        rules = settings.get("column") if isinstance(settings, dict) else None
        return rules if isinstance(rules, dict) else {}

    partitions = config.get("partitions")
    partitions = partitions.values() if isinstance(partitions, dict) else []
    return [block(config), *map(block, partitions)]


def has_value(series: pd.Series) -> pd.Series:
    """Return which values are present, meaning not missing and not empty."""
    return series.notna() & (series != "")


class Strategy:
    """A ``rank_by`` strategy, identified by its name, with the settings it takes.

    It also has wording for values it cannot compare (``unreadable``, one of
    the VALUES_NOT_* messages). Every strategy except take_first_site names
    the ``column`` it compares.
    """

    name: str
    settings: tuple[str, ...] = ("column",)
    unreadable: Message | None = None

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
        site_order: list[str],  # noqa: ARG002 (take_first_site uses it)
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

    def zoned(self, values: pd.Series) -> pd.Series | None:  # noqa: ARG002 (take_latest uses it)
        """Return which ``values`` have a time zone, or None if zones do not matter.

        A strategy that returns a Series cannot compare values with a time
        zone against values without one.
        """
        return None


class _TakeHighest(Strategy):
    """``take_highest: {column: <column>}``: keep the largest number."""

    name = "take_highest"
    unreadable = msg.VALUES_NOT_NUMBERS

    @override
    def ranked(self, values: pd.Series, settings: dict) -> pd.Series:
        return pd.to_numeric(values)

    @override
    def comparable(self, values: pd.Series, settings: dict) -> pd.Series:
        return pd.to_numeric(values, errors="coerce").notna()


class _TakeLatest(Strategy):
    """``take_latest: {column: <column>}``: keep the latest ISO 8601 date."""

    name = "take_latest"
    unreadable = msg.VALUES_NOT_DATES

    @override
    def ranked(self, values: pd.Series, settings: dict) -> pd.Series:
        return as_iso_8601(values)

    @override
    def comparable(self, values: pd.Series, settings: dict) -> pd.Series:
        return are_iso_8601(values)

    @override
    def zoned(self, values: pd.Series) -> pd.Series:
        return zoned(values)


class _TakeEarliest(_TakeLatest):
    """``take_earliest: {column: <column>}``: keep the earliest ISO 8601 date.

    A row without a date still ranks below every dated row.
    """

    name = "take_earliest"

    @override
    def ranked(self, values: pd.Series, settings: dict) -> pd.Series:
        dates = as_iso_8601(values)
        return -(dates - dates.min())


class _TakeTopOrdinal(Strategy):
    """``take_top_ordinal: {column: <column>, scale: [<value>, ...]}``.

    Keep the highest value on the scale. The scale lists values lowest first.
    """

    name = "take_top_ordinal"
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


class _TakeFirstSite(Strategy):
    """``take_first_site: {}``: keep the first site, in the order of ``sites``.

    This strategy compares no column.
    """

    name = "take_first_site"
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
        _TakeHighest(),
        _TakeLatest(),
        _TakeEarliest(),
        _TakeTopOrdinal(),
        _TakeFirstSite(),
    )
}


def scale_of(settings: dict) -> list[str]:
    """Return a take_top_ordinal's scale as text, which is how every value is read."""
    return [str(v) for v in settings["scale"]]


def strategy_of(item: dict) -> tuple[Strategy, dict]:
    """Read a checked ``rank_by`` item, returning its strategy and settings.

    The strategy is one of STRATEGIES.
    """
    ((name, settings),) = item.items()
    return STRATEGIES[name], settings


def _settings_problem(
    column: str, name: str, strategy: Strategy, settings: dict, columns: list[str]
) -> str | None:
    """Describe what is wrong with the ``settings`` of the strategy ``name``.

    Return None if nothing is wrong (see ranking_problem).
    """
    if not strategy.settings:
        if settings != {}:
            return msg.STRATEGY_NO_SETTINGS(column=column, strategy=name)
        return None
    if not isinstance(settings, dict) or set(map(str, settings)) != set(
        strategy.settings
    ):
        return msg.STRATEGY_SETTINGS(
            column=column, strategy=name, settings=_wording.listed(strategy.settings)
        )
    compared = settings["column"]
    if compared not in columns:
        return msg.RANK_COLUMN_NOT_IN_DATA(
            column=column, strategy=name, compared=compared
        )
    return strategy.problem(settings, column)


def ranking_problem(
    column: str, position: int, item: object, columns: list[str]
) -> str | None:
    """Describe what is wrong with an item of a ``rank_by``.

    The item is at ``position`` in the ``rank_by`` of ``column``. Return None
    if nothing is wrong. A strategy that compares a column must compare one
    of ``columns``.
    """
    if not isinstance(item, dict) or len(item) != 1:
        return msg.RANK_BY_ITEM(column=column, position=position)
    ((name, settings),) = item.items()
    strategy = STRATEGIES.get(name)
    if strategy is None:
        return msg.STRATEGY_UNKNOWN(
            column=column,
            strategy=_wording.shown(name),
            strategies=_wording.listed(STRATEGIES),
        )
    return _settings_problem(column, name, strategy, settings, columns)
