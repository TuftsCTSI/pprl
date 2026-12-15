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
If it finds none, or the search takes more than STEPS, it treats the count as
one that can be worked out, even if values further away would do. Either way
it hides more counts than it might need to, never fewer. A count found safe
stays safe as more counts are hidden, so it isn't searched again. While some
small count can be worked out,
``mask`` hides the smallest count shown, other than 0, of the relations that
hold it. Once every one of those is hidden, nothing more can be done for the
small count, and it is left as it is.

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

# How many times, at most, ``mask`` narrows the ranges of the counts the reader
# doesn't see, while it searches for another value of one small count.
STEPS = 1000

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
    done: set[Name] = set()
    while found := _found(counts, relations, small, derived, unseen, done=done):
        hidden = _next_hidden(counts, relations, small | derived | unseen, found)
        if hidden is None:
            done.add(found)
        else:
            derived.add(hidden)
    return Masked(dict(counts), frozenset(small), frozenset(derived), unseen)


def _found(
    counts: Counts,
    relations: list[Relation],
    small: set[Name],
    derived: set[Name],
    unseen: frozenset,
    *,
    done: set[Name],
) -> Name | None:
    """Return a small count with no other value that meets every relation, or None.

    Each small count found to have another value is added to ``done``, and
    the counts already in it aren't searched again.
    """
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
        ranges[name] = (max(low, count - WINDOW), int(min(high, count + WINDOW)))
    for name in sorted(small - done, key=repr):
        low, high = ranges[name]
        count = counts[name]
        steps = [STEPS]
        try:
            possible = any(
                _possible(counts, relations, ranges | {name: other}, name, steps)
                for other in ((low, count - 1), (count + 1, high))
                if other[0] <= other[1]
            )
        except _OutOfStepsError:
            possible = False
        if not possible:
            return name
        done.add(name)
    return None


class _OutOfStepsError(Exception):
    """The search for another value took more than STEPS."""


def _possible(
    counts: Counts,
    relations: list[Relation],
    ranges: dict,
    name: Name,
    steps: list[int],
) -> bool:
    """Whether values in ``ranges`` meet every relation that ``name`` reaches.

    ``ranges`` gives the lowest and highest value of each count the reader
    doesn't see. A relation holding ``name`` reaches it, and so does each
    relation that shares a count in ``ranges`` with a relation that reaches
    it. Every other count has its true value. ``steps`` holds how many more
    times the ranges can be narrowed.
    """
    reached, near, held = {name}, [name], []
    while near:
        found = [
            r for r in relations if r not in held and any(n in r.terms for n in near)
        ]
        held += found
        near = [n for r in found for n in r.terms if n in ranges and n not in reached]
        reached.update(near)
    bounds = {n: ranges.get(n, (counts[n], counts[n])) for r in held for n in r.terms}
    return _search(held, bounds, steps)


def _search(
    relations: list[Relation],
    bounds: dict,
    steps: list[int],
    changed: Name | None = None,
) -> bool:
    """Whether values within ``bounds`` meet every relation.

    The ranges are first narrowed to the values the relations allow (see
    _narrowed for ``changed``). Then the count with the narrowest range left
    is tried with each half of it.
    """
    narrowed = _narrowed(relations, bounds, steps, changed)
    if narrowed is None:
        return False
    open_ = [name for name, (low, high) in narrowed.items() if low < high]
    if not open_:
        return True
    name = min(open_, key=lambda n: (narrowed[n][1] - narrowed[n][0], repr(n)))
    low, high = narrowed[name]
    middle = (low + high) // 2
    return any(
        _search(relations, narrowed | {name: half}, steps, name)
        for half in ((low, middle), (middle + 1, high))
    )


def _narrowed(
    relations: list[Relation],
    bounds: dict,
    steps: list[int],
    changed: Name | None = None,
) -> dict | None:
    """Narrow each count's range to the values every relation still allows.

    Repeat until no range changes, and return the ranges, or None if some
    relation can't hold. A count whose range is one value is set to it, so
    when every range is one value, those values meet every relation.

    A relation is looked at again only once the range of one of its counts
    has changed. With ``changed``, ``bounds`` were already narrowed, and only
    that count's range has changed since.

    Raise _OutOfStepsError if the ranges are narrowed more than ``steps`` allows
    in all.

    >>> _narrowed([adds_up("total", ["a", "b"])],
    ...           {"total": (20, 20), "a": (0, 30), "b": (15, 15)}, [10])
    {'total': (20, 20), 'a': (5, 5), 'b': (15, 15)}
    """
    bounds = dict(bounds)
    holding: dict[Name, list[int]] = {}
    for i, relation in enumerate(relations):
        for name in relation.terms:
            holding.setdefault(name, []).append(i)
    # The relations to look at, by their place in ``relations``.
    due = set(range(len(relations)) if changed is None else holding[changed])
    while due:
        steps[0] -= 1
        if steps[0] < 0:
            raise _OutOfStepsError
        for i, relation in enumerate(relations):
            if i not in due:
                continue
            due.remove(i)
            narrower = _allowed(relation, bounds)
            if narrower is None:
                return None
            bounds |= narrower
            due.update(*(holding[name] for name in narrower))
    return bounds


def _allowed(relation: Relation, bounds: dict) -> dict | None:
    """Return the ranges in ``bounds`` that ``relation`` narrows, narrowed.

    Return None if the relation can't hold within ``bounds``.

    >>> _allowed(at_most("weak", "linked"), {"weak": (0, 30), "linked": (5, 9)})
    {'weak': (0, 9)}
    """
    ends = {}
    low = high = 0
    for name, weight in relation.terms.items():
        first, last = bounds[name]
        if weight < 0:
            first, last = last, first
        ends[name] = (weight * first, weight * last)
        low += ends[name][0]
        high += ends[name][1]
    if high < 0 or (not relation.at_least and low > 0):
        return None
    narrower = {}
    for name, weight in relation.terms.items():
        # weight * count is at least ``least``, and at most ``most``.
        least = ends[name][1] - high
        most = None if relation.at_least else ends[name][0] - low
        old_low, old_high = bounds[name]
        if weight > 0:
            new_low = max(old_low, -(-least // weight))
            new_high = old_high if most is None else min(old_high, most // weight)
        else:
            new_high = min(old_high, least // weight)
            new_low = old_low if most is None else max(old_low, -(-most // weight))
        if new_low > new_high:
            return None
        if (new_low, new_high) != (old_low, old_high):
            narrower[name] = (new_low, new_high)
    return narrower


def _next_hidden(
    counts: Counts,
    relations: list[Relation],
    unknown: set[Name],
    found: Name,
) -> Name | None:
    """Choose the count to hide so that ``found`` can't be worked out.

    It is the smallest count shown, other than 0, in the relations that
    hold ``found``, starting with those with the fewest counts not shown. If
    they have none, the relations that share a count not shown with them are
    next. Return None if no relation reached this way has such a count.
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
    return None
