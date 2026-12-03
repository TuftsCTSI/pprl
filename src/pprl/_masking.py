"""Mask the small counts in what pprl shows to readers outside a project.

Every count from 1 to SMALL shows as "≤SMALL". A count of 0 is shown. Each
count can be declared with the counts it is related to (see Relation): a
total and the parts that add up to it, or a count that is no more than
another. A reader who knows the relations could work a small count out from
the counts shown, so ``mask`` hides more counts until none can be. What the
reader knows of each count it doesn't see:

- A small count is from 1 to SMALL.
- A count hidden by subtraction is hidden only so that no small count can be
  worked out. Since every count from 1 to SMALL is already hidden and 0 is
  shown, it is more than SMALL.
- A count that isn't shown at all (``unseen``) is 0 or more.

A small count is safe when some other value of it, with some values of the
other counts the reader doesn't see, meets every relation, just as the true
values do. ``mask`` searches for such values within WINDOW of the true ones.
If it finds none, it treats the count as one that can be worked out, even if
values further away would do. While some small count can be worked out,
``mask`` hides the smallest count shown, other than 0, of the relations that
hold it.

The logs hold the exact counts. Only what is shown from them is masked.
"""

import math
from collections.abc import Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

# Counts from 1 to SMALL are never shown, and show as "≤SMALL".
SMALL = 10

# How far from its true value ``mask`` moves a count that the reader doesn't
# see, when it searches for other values that meet every relation.
WINDOW = 2 * SMALL

type Name = Hashable
# Counts by name. Its key is Any, so that a mapping with keys of any kind of
# name (text, or tuples) can be given.
type Counts = Mapping[Any, int]


@dataclass(frozen=True)
class Relation:
    """A relation between counts, which a reader could use to work one out.

    The sum of each count in ``terms`` times its weight is 0, or with
    ``at_least``, is 0 or more. ``adds_up`` and ``at_most`` make the usual
    relations.
    """

    terms: Mapping[Name, int]
    at_least: bool = False

    def holds(self, counts: Counts) -> bool:
        """Whether ``counts`` meet the relation.

        >>> at_most("weak", "linked").holds({"weak": 3, "linked": 2})
        False
        """
        total = sum(weight * counts[name] for name, weight in self.terms.items())
        return total >= 0 if self.at_least else total == 0


def adds_up(total: Name, parts: Mapping[Name, int] | Iterable[Name]) -> Relation:
    """Relate ``total`` to the ``parts`` it is the sum of.

    ``parts`` gives each part's weight, or lists parts of weight 1. A
    count that is both the total and a part cancels out.

    >>> adds_up("rows", ["kept", "left_out"]).terms
    {'rows': -1, 'kept': 1, 'left_out': 1}
    """
    weights = parts if isinstance(parts, Mapping) else dict.fromkeys(parts, 1)
    terms = {total: -1}
    for name, weight in weights.items():
        terms[name] = terms.get(name, 0) + weight
    return Relation({name: w for name, w in terms.items() if w})


def at_most(smaller: Name, larger: Name | Sequence[Name]) -> Relation:
    """Relate ``smaller`` to the count it is no more than, or to a list of several.

    >>> at_most("weak", "linked_pairs")
    Relation(terms={'weak': -1, 'linked_pairs': 1}, at_least=True)
    """
    names = larger if isinstance(larger, list) else [larger]
    return Relation(adds_up(smaller, names).terms, at_least=True)


@dataclass(frozen=True)
class Masked:
    """The counts, and which of them are hidden (see ``mask``).

    - ``small``: the counts from 1 to SMALL.
    - ``derived``: the counts hidden by subtraction.
    - ``unseen``: the counts that aren't shown at all.
    """

    counts: Counts
    small: frozenset = field(default_factory=frozenset)
    derived: frozenset = field(default_factory=frozenset)
    unseen: frozenset = field(default_factory=frozenset)

    def hidden(self, name: Name) -> bool:
        """Whether the count ``name`` is shown masked."""
        return name in self.small or name in self.derived

    def shown(self, name: Name) -> int | None:
        """Return the count ``name``, or None if it is hidden or unseen."""
        if self.hidden(name) or name in self.unseen:
            return None
        return self.counts[name]

    def share(self, part: Name, whole: Name) -> float | None:
        """Return ``part`` as a share of ``whole``, or None if either is hidden.

        A share of a whole of 0 is None too.

        >>> masked = mask({"a": 5, "b": 40, "c": 60}, [])
        >>> masked.share("a", "c"), masked.share("b", "c")
        (None, 0.6666666666666666)
        """
        found, out_of = self.shown(part), self.shown(whole)
        if found is None or not out_of:
            return None
        return found / out_of


def mask(
    counts: Counts,
    relations: Iterable[Relation],
    unseen: Iterable[Name] = (),
) -> Masked:
    """Hide each small count in ``counts``, and enough others to keep it hidden.

    ``counts`` holds every count, by name, and the counts in ``unseen`` are
    not shown at all. Every count that a relation names must be in
    ``counts``.

    >>> masked = mask(
    ...     {"rows": 520, "kept": 450, "rule 1": 63, "rule 2": 7},
    ...     [adds_up("rows", ["kept", "rule 1", "rule 2"])],
    ... )
    >>> sorted(masked.small), sorted(masked.derived)
    (['rule 2'], ['rule 1'])

    Raise ValueError if a relation names a count not in ``counts``, or if
    the counts break it.
    """
    relations = list(relations)
    for relation in relations:
        if not set(relation.terms) <= set(counts) or not relation.holds(counts):
            raise ValueError(relation)
    unseen = frozenset(unseen)
    small = {
        name
        for name, count in counts.items()
        if name not in unseen and 1 <= count <= SMALL
    }
    derived: set[Name] = set()
    while found := _found(counts, relations, small, derived, unseen):
        derived.add(_next_hidden(counts, relations, small | derived | unseen, found))
    return Masked(dict(counts), frozenset(small), frozenset(derived), unseen)


def _found(
    counts: Counts,
    relations: list[Relation],
    small: set[Name],
    derived: set[Name],
    unseen: frozenset,
) -> Name | None:
    """Return a small count with no other value that meets every relation, or None."""
    ranges = {}
    for name in small | derived | unseen:
        low, high = (
            (1, SMALL)
            if name in small
            else (SMALL + 1, math.inf)
            if name in derived
            else (0, math.inf)
        )
        count = counts[name]
        ranges[name] = range(
            max(low, count - WINDOW), int(min(high, count + WINDOW)) + 1
        )
    for name in sorted(small, key=repr):
        others = [value for value in ranges[name] if value != counts[name]]
        if not _possible(counts, relations, ranges | {name: others}, name):
            return name
    return None


def _possible(
    counts: Counts,
    relations: list[Relation],
    ranges: dict,
    name: Name,
) -> bool:
    """Whether values in ``ranges`` meet every relation that ``name`` reaches.

    A relation holding ``name`` reaches it, and so does each relation that
    shares a count in ``ranges`` with a relation that reaches it. Every
    other count has its true value.
    """
    reached, near, held = {name}, [name], []
    while near:
        found = [
            r for r in relations if r not in held and any(n in r.terms for n in near)
        ]
        held += found
        near = [n for r in found for n in r.terms if n in ranges and n not in reached]
        reached.update(near)
    domains = {
        n: (ranges[n] if n in ranges else [counts[n]]) for r in held for n in r.terms
    }
    values = {n: domain[0] for n, domain in domains.items() if len(domain) == 1}
    return all(domains.values()) and _search(held, domains, values)


def _search(relations: list[Relation], domains: dict, values: dict) -> bool:
    """Whether ``values``, and values from ``domains`` for the rest, meet them all.

    A relation with one count left to set fixes its value. Otherwise the
    count with the fewest values left is tried with each.
    """
    if not _feasible(relations, domains, values):
        return False
    for relation in relations:
        unset = [name for name in relation.terms if name not in values]
        if len(unset) == 1 and not relation.at_least:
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
    """Whether each relation can still hold, given each unset count's domain."""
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


def _next_hidden(
    counts: Counts,
    relations: list[Relation],
    unknown: set[Name],
    found: Name,
) -> Name:
    """Choose the count to hide so that ``found`` can't be worked out.

    It is the smallest count shown, other than 0, in the relations that
    hold ``found``, starting with those with the fewest counts not shown. If
    they have none, the relations that share a count not shown with them are
    next.
    """
    reached, near = {found}, [found]
    while near:
        holding = [r for r in relations if any(name in r.terms for name in near)]
        holding.sort(key=lambda r: sum(name in unknown for name in r.terms))
        for relation in holding:
            shown = [n for n in relation.terms if n not in unknown and counts[n]]
            if shown:
                return min(shown, key=lambda name: (counts[name], repr(name)))
        near = [
            name
            for relation in holding
            for name in relation.terms
            if name not in reached and name in unknown
        ]
        reached.update(near)
    raise ValueError(found)
