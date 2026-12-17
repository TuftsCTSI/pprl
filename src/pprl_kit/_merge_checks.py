"""Check the merge rules in project.yml, and check them against the sites' data.

pprl bundles checks the rules alone, and pprl merge checks them again
against every site's rows (see ``TableFacts``) before it merges anything.
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

from . import _messages as msg
from . import _wording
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
from ._names import TABLE, check_names
from ._pprl_file import file_name
from ._settings import form_problems
from ._shared import repeated

if TYPE_CHECKING:
    from collections.abc import Iterator

    import pandas as pd

    from ._ui import ValidationContext
    from ._wording import Message

# The table settings that pprl select applies, which only project.yml gives
# beside the merge rules.
SELECTION_KEYS = ("keep", "censor")
# A table has its rules for each column in one of these two forms.
_RULES = ("columns",)
_PARTITIONED_RULES = ("partition_by", "partitions")
# A column's rule has exactly one of these, or the two in _HIDDEN_LEAD.
_COLUMN_KEYS = ("prefer", "same_row_as", "drop")
# A column left out of the merged table can still choose the row that other
# columns take their values from.
_HIDDEN_LEAD = {"prefer", "drop"}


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
    if not check_names(ctx, Label.TABLES, tables, TABLE):
        return False
    if id_column is not None:
        for name, config in tables.items():
            key = config.get("primary_key") if isinstance(config, dict) else None
            if not is_primary_key(key, id_column):
                ctx.fail(
                    Label.TABLES, msg.PRIMARY_KEY_INVALID(table=name, column=id_column)
                )
                return False
    return True


def is_primary_key(value: object, id_column: str | None) -> bool:
    """Tell whether ``value`` is a list of columns with the id column, if one is given.

    >>> [is_primary_key(v, "id") for v in (["id", "day"], ["day"], "id", [])]
    [True, False, False, False]
    """
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(column, str) for column in value)
        and (id_column is None or id_column in value)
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
    _check_prefer. ``partition_by`` is the table's partition column, if it
    is one of ``columns``. The list may include rules that the checks find
    wrong for other reasons.
    """
    if not isinstance(config, dict):
        return
    parts = {None: config.get("columns")}
    if partition_by:
        parts = {
            value: spec.get("columns")
            for value, spec in table_partitions(config).items()
            if isinstance(spec, dict)
        }
    for scope, column_config in parts.items():
        if not isinstance(column_config, dict):
            continue
        for column, spec in column_config.items():
            prefer = spec.get("prefer") if isinstance(spec, dict) else None
            if not isinstance(prefer, list):
                continue
            for position, item in enumerate(prefer, start=1):
                if ranking_problem(column, position, item, columns) is None:
                    strategy, settings = strategy_of(item)
                    if strategy.unreadable is not None:
                        yield scope, strategy, settings


def site_comparisons(config: dict, censored: object = None) -> dict:
    """Return what merge will compare in a table, for a site's bundle.

    ``partitions`` maps the partition column to its values, or is empty.
    ``compared`` lists each comparison as a ``prefer`` item (``compare``),
    with the partition whose rows it applies to, or None for every row (see
    _rules). Comparisons that need the same values of the same rows are
    listed once. Those of a column in the list ``censored``, if given, are
    left out, since pprl select empties it.

    >>> site_comparisons({"primary_key": ["id"], "columns": {
    ...     "a": {"prefer": [{"latest": "day"}]},
    ...     "b": {"prefer": [{"earliest": "day"}]}, "day": {},
    ... }})["compared"]
    [{'partition': None, 'compare': {'latest': 'day'}}]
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
            {"partition": scope, "compare": strategy.written(settings)},
        )
    return {
        "partitions": (
            {partition_by: list(table_partitions(config))} if partition_by else {}
        ),
        "compared": list(compared.values()),
    }


def _form_problems(
    table_name: str, config: object, *, selection: bool
) -> Iterator[tuple[str, str]]:
    """List what is wrong with the form of a table's settings, at every level.

    Each problem is a label and a message. A table has a primary key, its
    selection rules if ``selection``, and either `columns`, or `partition_by`
    and `partitions`. Each partition has its own `columns`.
    """
    label = Label.TABLE(table=table_name)
    place = msg.PLACE_TABLE(table=table_name)
    common = ("primary_key", *(SELECTION_KEYS if selection else ()))
    allowed = (*common, *_RULES, *_PARTITIONED_RULES)
    given = config if isinstance(config, dict) else {}
    partitioned = any(key in given for key in _PARTITIONED_RULES)
    both = partitioned and "columns" in given
    rules = _PARTITIONED_RULES if partitioned else _RULES
    needed = common if both else (*common, *rules)
    for problem in form_problems(place, config, needed, allowed):
        yield label, problem
    if both:
        yield label, msg.COLUMNS_AND_PARTITIONS(table=table_name)
    if "columns" in given:
        yield from _column_form_problems(table_name, given["columns"])
    if "partitions" not in given:
        return
    if not isinstance(given["partitions"], dict) or not given["partitions"]:
        yield label, msg.PARTITIONS_NOT_SETTINGS(table=table_name)
        return
    for value, spec in given["partitions"].items():
        part = Label.PARTITION(table=table_name, value=value)
        place = msg.PLACE_PARTITION(table=table_name, value=value)
        for problem in form_problems(place, spec, _RULES):
            yield part, problem
        if isinstance(spec, dict) and "columns" in spec:
            yield from _column_form_problems(part, spec["columns"])


def _column_form_problems(
    part_name: str, column_config: object
) -> Iterator[tuple[str, str]]:
    """List what is wrong with the form of a table's or partition's `columns`.

    ``part_name`` names the table, or the table and partition, for messages.
    Each column's rule must have exactly one of _COLUMN_KEYS, or be a
    _HIDDEN_LEAD.
    """
    if not isinstance(column_config, dict):
        yield (
            Label.TABLE(table=part_name),
            msg.COLUMNS_NOT_SETTINGS(table=part_name),
        )
        return
    for column, rule in column_config.items():
        label = Label.TABLE_COLUMN(table=part_name, column=column)
        place = msg.PLACE_COLUMN(column=column)
        problems = form_problems(place, rule, (), _COLUMN_KEYS)
        for problem in problems:
            yield label, problem
        if problems or not isinstance(rule, dict):
            continue
        if len(rule) != 1 and rule.keys() != _HIDDEN_LEAD:
            yield (
                label,
                msg.COLUMN_RULE_INVALID(
                    column=column, found=_wording.listed(rule) or "none of them"
                ),
            )


def _check_form(
    ctx: ValidationContext,
    table_name: str,
    config: object,
    id_column: str | None,
    *,
    selection: bool,
) -> bool:
    """Check the form of a table's settings, and its primary key.

    Return whether the table's rules can be checked (see check_table).
    """
    problems = list(_form_problems(table_name, config, selection=selection))
    usable = False
    if isinstance(config, dict) and "primary_key" in config:
        usable = is_primary_key(config["primary_key"], id_column)
        # Without a usable id column, there is no key to ask for.
        if not usable and id_column is not None:
            problem = msg.PRIMARY_KEY_INVALID(table=table_name, column=id_column)
            problems.append((Label.TABLE(table=table_name), problem))
    for label, problem in problems:
        ctx.fail(label, problem)
    return usable and not problems


def check_table(
    ctx: ValidationContext,
    table_name: str,
    table_config: object,
    id_column: str | None,
    *,
    selection: bool = False,
    facts: TableFacts | None = None,
) -> bool:
    """Check a table's merge rules, and, given ``facts``, check them against its data.

    Anything the config leaves unclear is an error: a setting left out, an
    unknown key, a column with no rule or with rules that conflict, or a
    strategy that does not exist. Without ``facts``, only the rules are
    checked, and a strategy may compare any column that the rules name. With
    ``facts``, the data must have the columns the rules name, and every value
    must be one its strategy can compare.

    Return whether the settings have the right form, with a primary key. If
    not, the rules themselves are not checked.

    Parameters
    ----------
    ctx : ValidationContext
        Collects the results.
    table_name : str
        Table name for error messages.
    table_config : dict
        Table configuration dict.
    id_column : str or None
        The id column, which every primary key includes, or None if the
        project has no usable one.
    selection : bool
        Whether the settings include SELECTION_KEYS, as project.yml's do.
        Their values are not checked here.
    facts : TableFacts, optional
        What every site's rows hold, with SITE_COLUMN, and with their
        study_ids as id_column.
    """
    if not _check_form(ctx, table_name, table_config, id_column, selection=selection):
        return False
    table_config = cast("dict", table_config)
    label = Label.TABLE(table=table_name)
    primary_key = table_config["primary_key"]
    if facts is not None:
        missing = [c for c in primary_key if c != id_column and c not in facts.columns]
        if missing:
            ctx.fail(
                label, msg.PRIMARY_KEY_NOT_IN_DATA(table=table_name, columns=missing)
            )
            return True

    columns = table_columns(table_config) if facts is None else facts.columns
    if "columns" in table_config:
        _check_columns(
            ctx,
            table_name,
            table_name,
            table_config["columns"],
            primary_key,
            columns=columns,
            part=None if facts is None else facts.whole(),
            id_column=id_column,
        )
        return True
    partition_by = table_config["partition_by"]
    if partition_by not in primary_key:
        ctx.fail(
            label,
            msg.PARTITION_BY_NOT_IN_KEY(
                table=table_name, column=_wording.shown(partition_by)
            ),
        )
        return True
    _check_partitions(
        ctx, table_name, table_config, columns, facts=facts, id_column=id_column
    )
    return True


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
    id_column: str | None,
) -> None:
    """Check the column declarations, and, given ``part``, check them against the data.

    ``part_name`` names the table, or the table and partition, for messages.
    A strategy may compare any of ``columns``.
    """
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


def _check_declared(
    ctx: ValidationContext,
    part_name: str,
    column_config: dict,
    primary_key: list[str],
    *,
    part: _PartFacts,
    id_column: str | None,
) -> None:
    """Check that the data has a rule for each column, and a column for each rule."""
    label = Label.TABLE(table=part_name)
    internal_cols = {SITE_COLUMN, GROUP_COLUMN}
    data_cols = set(part.columns) - set(primary_key) - internal_cols
    data_cols -= {id_column}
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
    column: str,
    rule: dict,
    column_config: dict,
    *,
    columns: list[str],
    part: _PartFacts | None,
    table_name: str,
) -> None:
    """Check each setting in a column's ``rule``, in a table's ``column_config``."""
    if "prefer" in rule:
        _check_prefer(
            ctx,
            label,
            column,
            rule["prefer"],
            columns=columns,
            part=part,
            table_name=table_name,
        )
    if "same_row_as" in rule:
        lead = rule["same_row_as"]
        if not isinstance(lead, str) or lead not in column_config:
            ctx.fail(
                label, msg.SAME_ROW_UNKNOWN(column=column, target=_wording.shown(lead))
            )
        elif "prefer" not in column_config[lead]:
            ctx.fail(label, msg.SAME_ROW_NO_PREFER(column=column, target=lead))
    if "drop" in rule and rule["drop"] is not True:
        ctx.fail(
            label,
            msg.COLUMN_BAD_DROP(column=column, value=_wording.shown(rule["drop"])),
        )


def _check_prefer(
    ctx: ValidationContext,
    label: str,
    column: str,
    prefer: object,
    *,
    columns: list[str],
    part: _PartFacts | None,
    table_name: str,
) -> None:
    """Check each strategy in a column's ``prefer``.

    A strategy may compare any of ``columns``. Given ``part``, every value
    it compares there must be one it can compare.
    """
    if not isinstance(prefer, list) or not prefer:
        ctx.fail(label, msg.PREFER_NOT_LIST(column=column))
        return
    for position, item in enumerate(prefer, start=1):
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


def _check_partitions(
    ctx: ValidationContext,
    table_name: str,
    table_config: dict,
    columns: list[str],
    *,
    facts: TableFacts | None,
    id_column: str | None,
) -> None:
    """Check the partitions' rules, and, given ``facts``, check them against the data.

    A strategy may compare any of ``columns``. Given ``facts``, a partition
    with no rows is not checked further.
    """
    label = Label.TABLE(table=table_name)
    partition_by = table_config["partition_by"]
    primary_key = table_config["primary_key"]

    if twice := repeated(str(value) for value in table_config["partitions"]):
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
        part = None
        if facts is not None:
            part = facts.part(partition_value)
            if part is None:  # No rows to merge
                continue
        _check_columns(
            ctx,
            table_name,
            part_label,
            partition_spec["columns"],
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
