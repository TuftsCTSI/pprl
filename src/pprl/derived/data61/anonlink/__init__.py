"""Split a linkage into chunks, and group candidate pairs into matched records.

Adapted from anonlink, Copyright 2017 CSIRO (Data61), licensed under the
Apache License, Version 2.0.

A record is (dataset, record number). Candidate pairs are given as
(similarities, (datasets, datasets), (records, records)), sorted by
similarity, highest first.
"""

import math
from collections import Counter, defaultdict
from itertools import combinations, product, repeat
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

type Record = tuple[int, int]


def _split_points(size: int, chunks: int) -> Iterator[int]:
    chunk_size = size / chunks
    for i in range(chunks):
        yield round(i * chunk_size)
    yield size


def _chunks_1d(size: int, chunks: int) -> Iterator[tuple[int, int]]:
    points = _split_points(size, chunks)
    start = next(points)
    for end in points:
        yield start, end
        start = end


def split_to_chunks(
    chunk_size_aim: float, dataset_sizes: list[int]
) -> Iterator[tuple[int, int, int, int, int, int]]:
    """Split the comparison of every pair of datasets into chunks.

    Each chunk compares records a0 to a1 of dataset ``first`` with records b0
    to b1 of dataset ``second``, and is (first, a0, a1, second, b0, b1).
    Each chunk has about ``chunk_size_aim`` comparisons. Datasets with no
    records give no chunks.

    >>> list(split_to_chunks(4, [4, 2, 0]))
    [(0, 0, 2, 1, 0, 2), (0, 2, 4, 1, 0, 2)]
    """
    aim = float(chunk_size_aim)
    for (first, size0), (second, size1) in combinations(
        enumerate(map(int, dataset_sizes)), 2
    ):
        if not size0 or not size1:
            continue
        chunks0 = round(size0 / math.sqrt(aim)) or 1
        # The chunk size is unlikely to be exactly sqrt(aim), so the second
        # dataset's chunks make up the difference.
        chunks1 = round(size1 * (size0 / chunks0) / aim) or 1
        for (a0, a1), (b0, b1) in product(
            _chunks_1d(size0, chunks0), _chunks_1d(size1, chunks1)
        ):
            yield first, a0, a1, second, b0, b1


class _Grouping:
    """The groups that probabilistic_greedy_solve has made so far.

    Each record maps to its group. A group is a list, and the records of one
    group share the same list. For two groups (by id), ``matchable`` counts
    their pairs seen so far that did not merge them.
    """

    def __init__(self, merge_threshold: float, *, deduplicated: bool) -> None:
        self.merge_threshold = merge_threshold
        self.deduplicated = deduplicated
        self.matches: dict[Record, list[Record]] = {}
        self.matchable: defaultdict[int, Counter[int]] = defaultdict(Counter)

    def add(self, i0: Record, i1: Record) -> None:
        """Take the candidate pair of ``i0`` and ``i1`` into account."""
        if i0 == i1:
            return
        if i0 in self.matches and i1 in self.matches:
            self._join_groups(self.matches[i0], self.matches[i1])
            return
        if i0 not in self.matches and i1 in self.matches:
            i0, i1 = i1, i0
        if i0 in self.matches:
            self._join_record(self.matches[i0], i1)
        elif not self.deduplicated or i0[0] != i1[0]:
            self.matches[i0] = self.matches[i1] = [i0, i1]

    def _join_groups(self, group0: list[Record], group1: list[Record]) -> None:
        """Merge two records' groups, if enough of their pairs agree."""
        matchable = self.matchable
        id0, id1 = id(group0), id(group1)
        if id0 == id1:
            return
        overlap = matchable[id0][id1] + 1
        total = len(group0) * len(group1)
        separate = not self.deduplicated or all(
            m0 != m1 for m0, _ in group0 for m1, _ in group1
        )
        if overlap < self.merge_threshold * total or not separate:
            matchable[id0][id1] += 1
            matchable[id1][id0] += 1
            return
        # Extend the bigger group.
        if len(group0) < len(group1):
            id0, id1 = id1, id0
            group0, group1 = group1, group0
        group0.extend(group1)
        self.matches.update(zip(group1, repeat(group0)))
        del matchable[id0][id1]
        del matchable[id1][id0]
        for other, count in matchable[id1].items():
            matchable[id0][other] += count
            matchable[other][id0] += count
            del matchable[other][id1]
        del matchable[id1]
        if not matchable[id0]:
            del matchable[id0]

    def _join_record(self, group0: list[Record], i1: Record) -> None:
        """Add ``i1``, which is in no group, to ``group0`` if it may join it."""
        separate = not self.deduplicated or all(m0 != i1[0] for m0, _ in group0)
        if self.merge_threshold * len(group0) <= 1 and separate:
            group0.append(i1)
            self.matches[i1] = group0
            return
        # i1 is seen for the first time, so this is its only pair with group0.
        group1 = [i1]
        self.matches[i1] = group1
        self.matchable[id(group1)][id(group0)] = 1
        self.matchable[id(group0)][id(group1)] = 1

    def groups(self) -> tuple[tuple[Record, ...], ...]:
        """Return each group of two or more records."""
        found = {id(group): group for group in self.matches.values() if len(group) > 1}
        return tuple(map(tuple, found.values()))


def probabilistic_greedy_solve(
    candidates: tuple, *, merge_threshold: float = 0.5, deduplicated: bool = True
) -> tuple[tuple[Record, ...], ...]:
    """Group records using the probabilistic greedy algorithm.

    Each record joins at most one group of records, all of which match.
    The candidate pairs are taken in order, most similar first. When a pair's
    records are in different groups, the groups merge if at least
    ``merge_threshold`` of all the pairs between them are candidate pairs
    seen so far, this one included. With ``deduplicated``, a group never
    holds two records of the same dataset.

    Return each group of two or more records.

    >>> candidates = (
    ...     [0.9, 0.8, 0.7],
    ...     ([0, 1, 0], [1, 2, 2]),
    ...     ([0, 0, 1], [0, 0, 0]),
    ... )
    >>> sorted(map(sorted, probabilistic_greedy_solve(candidates)))
    [[(0, 0), (1, 0), (2, 0)]]
    """
    if not 0 <= merge_threshold <= 1:
        msg = f"merge_threshold must be between 0 and 1, not {merge_threshold}."
        raise ValueError(msg)
    _, (datasets0, datasets1), (records0, records1) = candidates
    grouping = _Grouping(merge_threshold, deduplicated=deduplicated)
    for d0, d1, r0, r1 in zip(datasets0, datasets1, records0, records1, strict=True):
        grouping.add((int(d0), int(r0)), (int(d1), int(r1)))
    return grouping.groups()
