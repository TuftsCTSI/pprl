"""Test the masking of small counts.

No count from 1 to SMALL can be shown, or worked out from the counts that
masking leaves shown and the relations declared between them. Each test
checks this by searching every value a reader would allow each hidden
count.
"""

import random
from typing import TYPE_CHECKING

import pytest

from pprl_kit._masking import SMALL, Masked, Relation, adds_up, at_most, mask

if TYPE_CHECKING:
    from collections.abc import Hashable

pytestmark = pytest.mark.security


def _domain(masked: Masked, name: object, top: int) -> range:
    """Return the values a reader would allow the count ``name``, up to ``top``.

    A count from 1 to SMALL is hidden, a count hidden by subtraction is more
    than SMALL, and an unseen count is 0 or more. Any other count is shown.
    """
    if name in masked.small:
        return range(1, SMALL + 1)
    if name in masked.derived:
        return range(SMALL + 1, top + 1)
    if name in masked.unseen:
        return range(top + 1)
    return range(masked.counts[name], masked.counts[name] + 1)


def _possible(masked: Masked, relations: list[Relation], fixed: dict, top: int) -> bool:
    """Whether values within each count's domain can meet every relation.

    ``fixed`` gives some counts a value of their own. Every count is
    searched up to ``top``, so a count that could be larger is treated as
    though it couldn't.
    """
    names = {name for r in relations for name in r.terms}
    domains = {name: _domain(masked, name, top) for name in names} | {
        name: range(value, value + 1) for name, value in fixed.items()
    }
    return _search(
        relations, domains, {n: d[0] for n, d in domains.items() if len(d) == 1}
    )


def _search(relations: list[Relation], domains: dict, values: dict) -> bool:
    """Whether ``values``, with values for the other counts, meet every relation."""
    if not _feasible(relations, domains, values):
        return False
    for relation in relations:
        unset = [name for name in relation.terms if name not in values]
        if len(unset) == 1 and not relation.at_least:
            # The relation fixes its one count without a value.
            [name] = unset
            weight = relation.terms[name]
            rest = sum(w * values[n] for n, w in relation.terms.items() if n != name)
            if rest % weight or -rest // weight not in domains[name]:
                return False
            return _search(relations, domains, values | {name: -rest // weight})
    rest = [name for name in domains if name not in values]
    if not rest:
        return True
    name = min(rest, key=lambda name: (len(domains[name]), repr(name)))
    return any(
        _search(relations, domains, values | {name: value}) for value in domains[name]
    )


def _feasible(relations: list[Relation], domains: dict, values: dict) -> bool:
    """Whether each relation can still be met, given each count's domain."""
    for relation in relations:
        low = high = 0
        for name, weight in relation.terms.items():
            if name in values:
                low += weight * values[name]
                high += weight * values[name]
            else:
                ends = (weight * domains[name][0], weight * domains[name][-1])
                low, high = low + min(ends), high + max(ends)
        if high < 0 or (not relation.at_least and low > 0):
            return False
    return True


def _worked_out(masked: Masked, relations: list[Relation]) -> list:
    """List the hidden counts from 1 to SMALL that the relations leave one value."""
    top = 2 * max(masked.counts.values(), default=0) + SMALL + 1
    return [
        name
        for name in masked.small
        if not any(
            _possible(masked, relations, {name: value}, top)
            for value in range(1, SMALL + 1)
            if value != masked.counts[name]
        )
    ]


def _table(rng: random.Random) -> tuple[dict, list[Relation], list]:
    """Make a table of counts with each row's and column's totals, and a grand total.

    Some counts are 0, some are from 1 to SMALL, and the rest are larger.
    Sometimes the reader doesn't see the grand total, sometimes a weighted
    total counts each column by its position, and sometimes a count is
    declared no more than another. Return the counts, their relations, and
    the counts the reader doesn't see.
    """
    rows, columns = rng.randint(1, 3), rng.randint(1, 3)
    counts: dict[Hashable, int] = {
        ("cell", i, j): rng.choice([0, rng.randint(1, SMALL), rng.randint(11, 30)])
        for i in range(rows)
        for j in range(columns)
    }
    relations = []
    for i in range(rows):
        cells = [("cell", i, j) for j in range(columns)]
        counts["row", i] = sum(counts[cell] for cell in cells)
        relations.append(adds_up(("row", i), cells))
    for j in range(columns):
        cells = [("cell", i, j) for i in range(rows)]
        counts["column", j] = sum(counts[cell] for cell in cells)
        relations.append(adds_up(("column", j), cells))
    relations.append(adds_up("total", [("row", i) for i in range(rows)]))
    counts["total"] = sum(counts["row", i] for i in range(rows))
    unseen = ["total"] if rng.random() < 0.3 else []
    if rng.random() < 0.3:
        weights = {("column", j): j + 1 for j in range(columns)}
        counts["weighted"] = sum(w * counts[n] for n, w in weights.items())
        relations.append(adds_up("weighted", weights))
    if rng.random() < 0.3:
        relations.append(at_most(("cell", 0, 0), ("row", 0)))
    return counts, relations, unseen


class TestMasking:
    """Small counts can't be shown, or worked out from the counts shown."""

    def test_small_counts_hidden(self) -> None:
        """Counts from 1 to SMALL are hidden, and 0 and larger counts are shown."""
        masked = mask({"none": 0, "one": 1, "small": SMALL, "large": SMALL + 1}, [])
        assert masked.small == {"one", "small"}
        assert (masked.shown("none"), masked.shown("large")) == (0, SMALL + 1)
        assert not masked.derived

    def test_subtraction(self) -> None:
        """A small part of a total shown is hidden with the next smallest part.

        The part of 0 stays shown, and so do the larger parts.
        """
        counts = {"rows": 640, "kept": 520, "rule 1": 0, "rule 2": 7, "rule 3": 113}
        relations = [adds_up("rows", ["kept", "rule 1", "rule 2", "rule 3"])]
        masked = mask(counts, relations)
        assert masked.small == {"rule 2"}
        assert masked.derived == {"rule 3"}
        assert not _worked_out(masked, relations)

    def test_bounds(self) -> None:
        """Small parts are hidden further when their bounds leave each one value.

        Two parts that add up to 2 * SMALL can only be SMALL each, and a part
        whose other part is more than SMALL can only be 1.
        """
        counts = {"rows": 2 * SMALL + 40, "kept": 40, "a": SMALL, "b": SMALL}
        relations = [adds_up("rows", ["kept", "a", "b"])]
        masked = mask(counts, relations)
        assert masked.derived == {"kept"}
        assert not _worked_out(masked, relations)
        counts = {"total": SMALL + 2, "a": 1, "b": SMALL + 1}
        relations = [adds_up("total", ["a", "b"])]
        masked = mask(counts, relations)
        assert masked.derived == {"b", "total"}
        assert not _worked_out(masked, relations)

    def test_relations_together(self) -> None:
        """A small count fixed by several relations together is hidden further.

        In a table with its rows' and columns' totals, hiding the rest of a
        small count's row leaves it fixed by its column.
        """
        cells = {(0, 0): 4, (0, 1): 80, (1, 0): 50, (1, 1): 60}
        counts: dict[Hashable, int] = {
            ("cell", *at): count for at, count in cells.items()
        }
        relations = []
        for i in (0, 1):
            counts["row", i] = cells[i, 0] + cells[i, 1]
            counts["column", i] = cells[0, i] + cells[1, i]
            relations += [
                adds_up(("row", i), [("cell", i, 0), ("cell", i, 1)]),
                adds_up(("column", i), [("cell", 0, i), ("cell", 1, i)]),
            ]
        masked = mask(counts, relations)
        assert len(masked.derived) >= 3, masked
        assert not _worked_out(masked, relations)

    def test_unseen_count(self) -> None:
        """A count the reader doesn't see keeps a small count from being worked out."""
        relations = [adds_up("rows", ["kept", "left out"])]
        counts = {"rows": 300, "kept": 297, "left out": 3}
        masked = mask(counts, relations, unseen=["kept"])
        assert not masked.derived
        assert masked.shown("kept") is None
        assert not _worked_out(masked, relations)

    @pytest.mark.parametrize(
        ("counts", "relations", "unseen"),
        [
            pytest.param(
                {"part": 1, "whole": 6},
                [adds_up("whole", {"part": 6})],
                [],
                id="one value",
            ),
            pytest.param(
                {"a": 969, "b": 967, "c": 124, "d": 2, "e": 231, "f": 33, "g": 703},
                [
                    adds_up("a", ["d", "f", "g", "e"]),
                    adds_up("b", ["g", "e", "f"]),
                    at_most("d", "c"),
                ],
                ["e"],
                id="long search",
            ),
        ],
    )
    def test_nothing_left_to_hide(
        self, counts: dict, relations: list[Relation], unseen: list
    ) -> None:
        """Masking ends with every related count hidden if it can do no more.

        Either the relations leave a small count one value whatever is hidden,
        or the search for another value gives up.
        """
        masked = mask(counts, relations, unseen)
        assert all(masked.shown(name) is None for name in counts), masked

    def test_relation_needs_counts(self) -> None:
        """A relation that names a count not given is refused."""
        with pytest.raises(ValueError, match="kept"):
            mask({"rows": 300, "left out": 3}, [adds_up("rows", ["kept", "left out"])])

    def test_shares(self) -> None:
        """A share of a hidden count, or of a hidden whole, is hidden."""
        masked = mask({"part": 4, "whole": 200, "other": 196}, [])
        assert masked.share("part", "whole") is None
        assert masked.share("whole", "part") is None
        assert masked.share("other", "whole") == 196 / 200

    def test_broken_relation(self) -> None:
        """Counts that break a relation are refused."""
        with pytest.raises(ValueError, match="rows"):
            mask({"rows": 50, "kept": 30, "a": 5}, [adds_up("rows", ["kept", "a"])])

    def test_tables(self) -> None:
        """In tables of random counts, no small count can be worked out."""
        rng = random.Random(33)
        for _ in range(300):
            counts, relations, unseen = _table(rng)
            masked = mask(counts, relations, unseen)
            small = {n for n, c in counts.items() if 1 <= c <= SMALL} - set(unseen)
            assert masked.small == small, counts
            assert all(counts[name] > SMALL for name in masked.derived), counts
            assert not _worked_out(masked, relations), (counts, masked)
