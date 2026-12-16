"""Check the merge rules in project.yml, and check them against the sites' data.

pprl bundles checks the rules alone, and pprl merge checks them again
against every site's rows (see ``TableFacts``) before it merges anything.
"""

from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter
from typing import TYPE_CHECKING, Any

from . import _messages as msg
from . import _wording
from ._io import PLAIN_NAME
from ._merge_rules import (
    GROUP_COLUMN,
    SITE_COLUMN,
    Strategy,
    has_value,
    ranking_problem,
    scale_of,
    strategy_of,
    table_columns,
    table_partitions,
)
from ._messages import Label
from ._pprl_file import file_name
from ._shared import repeated

if TYPE_CHECKING:
    from collections.abc import Iterator

    import pandas as pd

    from ._ui import ValidationContext
    from ._wording import Message

_TABLE_KEYS = frozenset({"primary_key", "column", "partition_by", "partitions"})
_COLUMN_KEYS = frozenset({"rank_by", "tether", "drop"})


def check_tables(
    ctx: ValidationContext, tables: object, id_column: str | None = None
) -> bool:
    """Check `tables`, and return whether it is usable.

    It must be a non-empty mapping with usable table names. Each table needs
    a `primary_key` list that includes the id column, if one is given.
    """
    if not isinstance(tables, dict) or len(tables) == 0:
        ctx.fail(Label.TABLES, msg.TABLES_NOT_SETTINGS(value=_wording.shown(tables)))
        return False
    bad_names = [name for name in tables if not PLAIN_NAME.fullmatch(str(name))]
    if bad_names:
        ctx.fail(
            Label.TABLES, msg.TABLE_NAMES_INVALID(names=_wording.listed(bad_names))
        )
        return False
    if id_column is not None:
        for name, config in tables.items():
            if not _keyed_by(config, id_column):
                ctx.fail(
                    Label.TABLES, msg.PRIMARY_KEY_INVALID(table=name, column=id_column)
                )
                return False
    return True


def _keyed_by(config: dict, id_column: str) -> bool:
    """Tell whether a table's settings have a `primary_key` list with the id column."""
    return (
        isinstance(config, dict)
        and isinstance(config.get("primary_key"), list)
        and id_column in config["primary_key"]
    )


class TableFacts:
    """What the checks of a table's rules need to know about its rows.

    The facts are gathered one chunk at a time (``add``), so a table is
    never held in memory all at once. They are the table's columns and
    rows, its partitions, and, for each comparison its rules make (see
    _comparisons), the values the strategy cannot compare.
    """

    def __init__(
        self, columns: list[str], config: dict, partition_by: str | None = None
    ) -> None:
        self.columns, self.partition_by = list(columns), partition_by
        self.rows = self.empty = 0
        self.values = set()  # The non-empty partition values
        self.bad = {}
        for scope, strategy, settings in _comparisons(
            config, self.columns, partition_by
        ):
            key = _compared(scope, strategy, settings)
            self.bad.setdefault(key, _Uncompared(strategy, settings))

    def add(self, chunk: pd.DataFrame) -> None:
        """Add a chunk of rows from every site (with SITE_COLUMN).

        The chunk is split by partition once, for every comparison.
        """
        self.rows += len(chunk)
        parts = {None: chunk}
        if self.partition_by:
            filled = has_value(chunk[self.partition_by])
            self.empty += int((~filled).sum())
            self.values.update(chunk.loc[filled, self.partition_by])
            parts = dict(list(chunk.groupby(self.partition_by, sort=False)))
        for (scope, *_), found in self.bad.items():
            rows = parts.get(scope)
            if rows is None:  # No row of the chunk is in this partition.
                continue
            compared = found.settings["column"]
            if compared not in rows.columns:
                continue
            bad = found.strategy.bad(rows[compared], found.settings)
            found.count += int(bad.sum())
            _note_sites(found.sites, rows.loc[bad, SITE_COLUMN])

    def whole(self) -> _PartFacts:
        """Return the facts of the whole table."""
        return _PartFacts(self, None)

    def part(self, scope: str | None) -> _PartFacts | None:
        """Return the facts of one partition, or of the whole table for None.

        Return None for a partition with no rows.
        """
        if scope is not None and scope not in self.values:
            return None
        return _PartFacts(self, scope)


def _note_sites(sites: list[str], found: pd.Series) -> None:
    """Add the sites in ``found`` to ``sites``, keeping the order they were found."""
    for site in found.unique():
        if site not in sites:
            sites.append(site)


@dataclass
class _Uncompared:
    """The values that one comparison in a table's rules cannot compare.

    It holds how many there are, and their sites in the order found.
    """

    strategy: Strategy
    settings: dict
    count: int = 0
    sites: list = field(default_factory=list)


class _PartFacts:
    """The facts of one partition of a table, or of the whole table."""

    def __init__(self, facts: TableFacts, scope: str | None) -> None:
        self.facts, self.scope, self.columns = facts, scope, facts.columns

    def bad(self, strategy: Strategy, settings: dict) -> tuple[int, list[str]]:
        """Count the values ``strategy`` cannot compare, and list their sites.

        The sites are in the order they were found.
        """
        found = self.facts.bad[_compared(self.scope, strategy, settings)]
        return found.count, found.sites


def _compared(scope: str | None, strategy: Strategy, settings: dict) -> tuple:
    """Return the key for what a comparison compares, in a partition (or None).

    Rules that compare the same thing share one key, so their uncomparable
    values are counted once.
    """
    scale = tuple(scale_of(settings)) if "scale" in settings else ()
    return scope, strategy.name, settings["column"], scale


def _comparisons(
    config: dict, columns: list[str], partition_by: str | None
) -> Iterator[tuple]:
    """List every comparison in a table's rules whose values the checks count.

    Each comparison is (partition or None, strategy, settings); see
    _check_rank_by. ``partition_by`` is the table's partition column, if it
    is one of ``columns``. The list may include rules that the checks find
    wrong for other reasons.
    """
    if not isinstance(config, dict):
        return
    parts = {None: config.get("column")}
    if partition_by:
        parts = {
            value: spec.get("column")
            for value, spec in table_partitions(config).items()
            if isinstance(spec, dict)
        }
    for scope, column_config in parts.items():
        if not isinstance(column_config, dict):
            continue
        for column, spec in column_config.items():
            rank_by = spec.get("rank_by") if isinstance(spec, dict) else None
            if not isinstance(rank_by, list):
                continue
            for position, item in enumerate(rank_by, start=1):
                if ranking_problem(column, position, item, columns) is None:
                    strategy, settings = strategy_of(item)
                    if strategy.unreadable is not None:
                        yield scope, strategy, settings


def site_comparisons(config: dict, censored: object = None) -> dict:
    """Return what merge will compare in a table, for a site's bundle.

    ``partitions`` maps the partition column to its values, or is empty.
    ``compared`` lists each comparison as a ``rank_by`` item (``compare``),
    with the partition whose rows it applies to, or None for every row (see
    _rules). Comparisons that need the same values of the same rows are
    listed once. Those of a column in the list ``censored``, if given, are
    left out, since pprl select empties it.

    >>> site_comparisons({"primary_key": ["id"], "column": {
    ...     "a": {"rank_by": [{"take_latest": {"column": "day"}}]},
    ...     "b": {"rank_by": [{"take_earliest": {"column": "day"}}]}, "day": {},
    ... }})["compared"]
    [{'partition': None, 'compare': {'take_latest': {'column': 'day'}}}]
    """
    columns = table_columns(config)
    partition_by = config.get("partition_by")
    if not isinstance(partition_by, str) or partition_by not in columns:
        partition_by = None
    compared = {}
    for scope, strategy, settings in _comparisons(config, columns, partition_by):
        if isinstance(censored, list) and settings["column"] in censored:
            continue
        scale = tuple(scale_of(settings)) if "scale" in settings else ()
        compared.setdefault(
            (scope, strategy.unreadable, settings["column"], scale),
            {"partition": scope, "compare": {strategy.name: settings}},
        )
    return {
        "partitions": (
            {partition_by: list(table_partitions(config))} if partition_by else {}
        ),
        "compared": list(compared.values()),
    }


def _checked_key(
    ctx: ValidationContext,
    label: str,
    table_name: str,
    table_config: object,
    *,
    facts: TableFacts | None,
    id_column: str,
) -> list[str] | None:
    """Check and return the primary key from a table's settings.

    Check its keys, and, given ``facts``, find its columns in the data.
    Return None, after recording a failure, if the check fails.
    """
    if not isinstance(table_config, dict):
        ctx.fail(label, msg.TABLE_NOT_SETTINGS(table=table_name))
        return None
    unknown = sorted(map(str, table_config.keys() - _TABLE_KEYS))
    if unknown:
        ctx.fail(
            label,
            msg.TABLE_UNKNOWN_KEYS(
                table=table_name,
                keys=unknown,
                allowed=_wording.listed(sorted(_TABLE_KEYS)),
            ),
        )
        return None

    primary_key = table_config.get("primary_key")
    if not isinstance(primary_key, list) or id_column not in primary_key:
        ctx.fail(label, msg.PRIMARY_KEY_INVALID(table=table_name, column=id_column))
        return None
    if facts is None:
        return primary_key
    missing = [c for c in primary_key if c != id_column and c not in facts.columns]
    if missing:
        ctx.fail(
            label,
            msg.PRIMARY_KEY_NOT_IN_DATA(table=table_name, columns=missing),
        )
        return None
    return primary_key


def check_table(
    ctx: ValidationContext,
    table_name: str,
    table_config: object,
    id_column: str,
    *,
    facts: TableFacts | None = None,
) -> None:
    """Check a table's merge rules, and, given ``facts``, check them against its data.

    Anything the config leaves unclear is an error: an unknown key, a column
    with no rule, or a strategy that does not exist. Without ``facts``, only
    the rules are checked, and a strategy may compare any column that the
    rules name. With ``facts``, the data must have the columns the rules
    name, and every value must be one its strategy can compare.

    Parameters
    ----------
    ctx : ValidationContext
        Collects the results.
    table_name : str
        Table name for error messages.
    table_config : dict
        Table configuration dict.
    id_column : str
        The id column, which every primary key includes.
    facts : TableFacts, optional
        What every site's rows hold, with SITE_COLUMN, and with their
        study_ids as id_column.
    """
    label = Label.TABLE(table=table_name)
    primary_key = _checked_key(
        ctx, label, table_name, table_config, facts=facts, id_column=id_column
    )
    if primary_key is None or not isinstance(table_config, dict):  # Failed above
        return
    has_column = "column" in table_config
    has_partition = "partition_by" in table_config or "partitions" in table_config
    if has_column and has_partition:
        ctx.fail(label, msg.COLUMN_AND_PARTITIONS(table=table_name))
        return

    columns = table_columns(table_config) if facts is None else facts.columns
    partition_by = table_config.get("partition_by")
    if not partition_by:
        column_config = table_config.get("column", {})
        _check_columns(
            ctx,
            table_name,
            table_name,
            column_config,
            primary_key,
            columns=columns,
            part=None if facts is None else facts.whole(),
            id_column=id_column,
        )
        return
    if partition_by not in primary_key:
        ctx.fail(
            label, msg.PARTITION_BY_NOT_IN_KEY(table=table_name, column=partition_by)
        )
        return
    _check_partitions(
        ctx, table_name, table_config, columns, facts=facts, id_column=id_column
    )


def _fail_rows(
    ctx: ValidationContext,
    label: str,
    message: Message,
    count: int,
    sites: list[str],
    *,
    table_name: str,
    **values: object,
) -> None:
    """Fail with ``message`` if any row is bad.

    Show the ``count`` of bad rows and the ``sites`` whose files hold them.
    Never show a value or a study_id.
    """
    if not count:
        return
    ctx.fail(label, message(count=count, where=_where(sites, table_name), **values))


def _where(sites: list[str], table_name: str) -> str:
    """Name the rows of ``table_name`` in each of the ``sites``' files."""
    return _wording.listed(
        msg.ROWS_IN_TABLE(name=file_name("tables", site), table=table_name)
        for site in sites
    )


def _check_columns(
    ctx: ValidationContext,
    table_name: str,
    part_name: str,
    column_config: dict,
    primary_key: list[str],
    *,
    columns: list[str],
    part: _PartFacts | None,
    id_column: str,
) -> None:
    """Check the column declarations, and, given ``part``, check them against the data.

    ``part_name`` names the table, or the table and partition, for messages.
    A strategy may compare any of ``columns``.
    """
    label = Label.TABLE(table=part_name)
    if not isinstance(column_config, dict):
        ctx.fail(label, msg.COLUMNS_NOT_SETTINGS(table=part_name))
        return
    if part is not None:
        _check_declared(
            ctx, part_name, column_config, primary_key, part=part, id_column=id_column
        )

    for col_name, col_spec in column_config.items():
        _check_column(
            ctx,
            Label.TABLE_COLUMN(table=part_name, column=col_name),
            col_name,
            col_spec,
            column_config,
            columns=columns,
            part=part,
            table_name=table_name,
        )

    _check_circular_tethers(ctx, part_name, column_config)


def _check_declared(
    ctx: ValidationContext,
    part_name: str,
    column_config: dict,
    primary_key: list[str],
    *,
    part: _PartFacts,
    id_column: str,
) -> None:
    """Check that the data has a rule for each column, and a column for each rule."""
    label = Label.TABLE(table=part_name)
    internal_cols = {SITE_COLUMN, GROUP_COLUMN}
    data_cols = set(part.columns) - set(primary_key) - internal_cols
    data_cols.discard(id_column)
    declared_cols = set(column_config.keys())

    undeclared = data_cols - declared_cols
    if undeclared:
        ctx.fail(
            label,
            msg.COLUMNS_UNDECLARED(table=part_name, columns=sorted(undeclared)),
        )
    absent = declared_cols - data_cols
    if absent:
        ctx.fail(
            label,
            msg.COLUMNS_NOT_IN_DATA(table=part_name, columns=sorted(map(str, absent))),
        )


def _check_column(
    ctx: ValidationContext,
    label: str,
    col_name: str,
    col_spec: object,
    column_config: dict,
    *,
    columns: list[str],
    part: _PartFacts | None,
    table_name: str,
) -> None:
    """Check one column's rule (``col_spec``) in a table's ``column_config``."""
    if not isinstance(col_spec, dict):
        ctx.fail(label, msg.COLUMN_RULE_NOT_SETTINGS(column=col_name))
        return
    unknown = sorted(map(str, col_spec.keys() - _COLUMN_KEYS))
    if unknown:
        ctx.fail(
            label,
            msg.COLUMN_RULE_UNKNOWN_KEYS(
                column=col_name,
                keys=unknown,
                allowed=_wording.listed(sorted(_COLUMN_KEYS)),
            ),
        )
        return
    if not isinstance(drop := col_spec.get("drop", False), bool):
        ctx.fail(
            label, msg.COLUMN_BAD_DROP(column=col_name, value=_wording.shown(drop))
        )
        return
    rank_by = col_spec.get("rank_by")
    tether_target = col_spec.get("tether")
    if rank_by is None and tether_target is None and not drop:
        ctx.fail(label, msg.COLUMN_NO_RULE(column=col_name))
    if rank_by is not None:
        _check_rank_by(
            ctx,
            label,
            col_name,
            rank_by,
            columns=columns,
            part=part,
            table_name=table_name,
        )
    if tether_target is not None:
        if not isinstance(tether_target, str) or tether_target not in column_config:
            ctx.fail(
                label,
                msg.TETHER_UNKNOWN(
                    column=col_name, target=_wording.shown(tether_target)
                ),
            )
        elif not _has_rank_by(column_config[tether_target]):
            ctx.fail(
                label,
                msg.TETHER_TARGET_NO_STRATEGY(column=col_name, target=tether_target),
            )
        if rank_by is not None:
            ctx.fail(label, msg.TETHER_WITH_STRATEGY(column=col_name))


def _check_rank_by(
    ctx: ValidationContext,
    label: str,
    column: str,
    rank_by: object,
    *,
    columns: list[str],
    part: _PartFacts | None,
    table_name: str,
) -> None:
    """Check each strategy in a column's ``rank_by``.

    A strategy may compare any of ``columns``. Given ``part``, every value
    it compares there must be one it can compare.
    """
    if not isinstance(rank_by, list) or not rank_by:
        ctx.fail(label, msg.RANK_BY_NOT_LIST(column=column))
        return
    for position, item in enumerate(rank_by, start=1):
        problem = ranking_problem(column, position, item, columns)
        if problem is not None:
            ctx.fail(label, problem)
            continue
        strategy, settings = strategy_of(item)
        if part is None or strategy.unreadable is None:
            continue
        count, sites = part.bad(strategy, settings)
        _fail_rows(
            ctx,
            label,
            strategy.unreadable,
            count,
            sites,
            table_name=table_name,
            strategy=strategy.name,
            column=settings["column"],
        )


def _has_rank_by(spec: object) -> bool:
    """Tell whether a column's rule has ``rank_by``. The rule may not be a dict."""
    return isinstance(spec, dict) and "rank_by" in spec


def _tether_of(column_config: dict, column: str) -> str | None:
    """Return the column that ``column`` is tethered to, or None.

    Also return None for a column with no rule, or with a rule that is not a
    dict (which _check_columns reports).
    """
    spec = column_config.get(column)
    target = spec.get("tether") if isinstance(spec, dict) else None
    return target if isinstance(target, str) else None


def _check_circular_tethers(
    ctx: ValidationContext, part_name: str, column_config: dict
) -> None:
    """Report each column in a loop of tethers.

    Only the first loop found is reported. Once it is fixed, the next run
    reports the next loop.
    """
    tethers = {
        column: [target]
        for column in column_config
        if (target := _tether_of(column_config, column)) is not None
    }
    try:
        TopologicalSorter(tethers).prepare()
    except CycleError as error:
        loop = set(error.args[1])
        for column in column_config:
            if column in loop:
                ctx.fail(
                    Label.TABLE_COLUMN(table=part_name, column=column),
                    msg.TETHER_CIRCULAR(column=column),
                )


def _check_partitions(
    ctx: ValidationContext,
    table_name: str,
    table_config: dict,
    columns: list[str],
    *,
    facts: TableFacts | None,
    id_column: str,
) -> None:
    """Check the partitions' rules, and, given ``facts``, check them against the data.

    A strategy may compare any of ``columns``. Given ``facts``, a partition
    with no rows is not checked further.
    """
    label = Label.TABLE(table=table_name)
    partition_by = table_config["partition_by"]
    partitions_config = table_config.get("partitions", {})
    primary_key = table_config["primary_key"]

    if not partitions_config:
        ctx.fail(label, msg.PARTITIONS_MISSING(table=table_name))
        return
    if not isinstance(partitions_config, dict):
        ctx.fail(
            label,
            msg.PARTITIONS_NOT_SETTINGS(table=table_name, column=partition_by),
        )
        return
    if twice := repeated(str(value) for value in partitions_config):
        ctx.fail(
            label,
            msg.PARTITIONS_REPEATED(
                table=table_name, values=_wording.listed(twice), column=partition_by
            ),
        )
        return
    partitions_config = table_partitions(table_config)
    if facts is not None:
        _check_partition_values(ctx, table_name, partition_by, partitions_config, facts)

    for partition_value, partition_spec in partitions_config.items():
        part_label = Label.PARTITION(table=table_name, value=partition_value)
        if not isinstance(partition_spec, dict):
            ctx.fail(
                part_label,
                msg.PARTITION_NOT_SETTINGS(table=table_name, value=partition_value),
            )
            continue
        part = None
        if facts is not None:
            part = facts.part(partition_value)
            if part is None:  # No rows to merge
                continue
        _check_columns(
            ctx,
            table_name,
            part_label,
            partition_spec.get("column", {}),
            primary_key,
            columns=columns,
            part=part,
            id_column=id_column,
        )


def _check_partition_values(
    ctx: ValidationContext,
    table_name: str,
    partition_by: str,
    partitions_config: dict[str, Any],
    facts: TableFacts,
) -> None:
    """Check that every row of the data is in a partition that has rules."""
    label = Label.TABLE(table=table_name)
    if facts.empty:
        ctx.fail(
            label,
            msg.PARTITION_VALUES_EMPTY(
                table=table_name, count=facts.empty, column=partition_by
            ),
        )
    undeclared = facts.values - set(partitions_config.keys())  # noqa: PD011 (a set)
    if undeclared:
        ctx.fail(
            label,
            msg.PARTITIONS_UNDECLARED(
                table=table_name, count=len(undeclared), column=partition_by
            ),
        )
