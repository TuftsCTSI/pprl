"""Measure how strong a linkage is.

Link writes these measures to the link agent's log only, as the
linkage summary, and the receipt carries them to the coordinator. They are
aggregates: counts and shares, never a record.

Only ``threshold`` decides which records link. The review band extends
REVIEW_BAND on either side of the threshold (see ``band``). For each pair
of sites, the summary holds what falls around the threshold:

* Weak pairs: linked pairs that score between the threshold and the top of
  the band. Raising the threshold to the top would split them. They are
  counted exactly.
* Near misses: records not linked to the other site whose best score there
  is between the bottom of the band and the threshold. Lowering the
  threshold to the bottom would link them. They are estimated from a sample
  of each site's records, because finding every
  record's best score would double link's comparisons.
* A rough estimate of false pairs, based on the records with several
  candidates (see ``false_pairs``). Missed pairs are left for the
  coordinator to judge from the overlap the study expects.
* The same-secret check: whether the sites' hashes look made with one secret
  (see ``bit_correlations``).
* Findings: a pair of sites whose hashes do not look made with one secret,
  or that links no records, links nearly every record of the smaller site,
  has many false pairs, or has mostly weak pairs. They are for the
  coordinator to review against the project settings.

Across every site, the summary also counts the rare combinations of sites:
those that SMALL or fewer linked groups have records at (see _masking and
``rare_combinations``). Whoever sees which sites each person key has rows
from could tie a person key to a group at a rare combination, so the
summary says how many there are.
It also counts the patients at each number of sites (see
``groups_by_sites``).

The sample's best scores are kept as a single histogram with bins of
width BIN, combining all sites, which link also draws (see _histogram).

The summary is a checklist (see ``show_checklist``), for the coordinator to
judge whether the linkage is plausible. It decides nothing itself.
"""

import itertools
import math
from collections import Counter
from typing import TYPE_CHECKING

import numpy as np

from . import _messages as msg
from ._masking import SMALL
from ._ui import info_block, note_user, ok_user, warn_user

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from bitarray import bitarray

BIN = 0.01  # The width of each bin in a histogram of scores
REVIEW_BAND = 0.05  # How far on either side of the threshold link reports on
SAMPLE = 20_000  # How many records per site get their best score found
# A share above one of these limits is a finding (see findings).
MOST_LINKED = 0.95
MANY_FALSE = 0.10
MOSTLY_WEAK = 0.5
# Below this correlation, two sites' hashes do not look made with one secret
# (see bit_correlations).
SAME_SECRET = 0.3
# With fewer records than this at a site, its bits say too little to check.
SAME_SECRET_RECORDS = 1000
# How many hashes bit_correlations counts at a time.
_BIT_CHUNK = 10_000
# How many steps false_pairs uses when searching for its answer.
_FALSE_STEPS = 4_000


def band(threshold: float) -> tuple:
    """Return the range of scores around ``threshold`` that link reports on.

    The range extends REVIEW_BAND on either side, limited to 0 to 1.

    >>> band(0.85), band(0.98)
    ((0.8, 0.9), (0.93, 1.0))
    """
    return (
        round(max(threshold - REVIEW_BAND, 0.0), 6),
        round(min(threshold + REVIEW_BAND, 1.0), 6),
    )


def histogram(scores: np.ndarray) -> list:
    """Count how many ``scores`` fall in each bin of width BIN, from 0 to 1.

    A score of 1 goes in the last bin.

    >>> found = histogram([0.0, 0.805, 0.8099, 1.0])
    >>> found[0], found[80], found[99], sum(found)
    (1, 2, 1, 4)
    """
    bins = round(1 / BIN)
    places = np.floor(np.asarray(scores, dtype=float) / BIN + 1e-9)
    places = np.clip(places.astype(int), 0, bins - 1)
    return np.bincount(places, minlength=bins).tolist()


def _bit_shares(hashes: list[bitarray]) -> np.ndarray:
    """Return the share of a site's ``hashes`` that set each bit."""
    counts = 0
    for chunk in itertools.batched(hashes, _BIT_CHUNK, strict=False):
        rows = np.frombuffer(b"".join(chunk), np.uint8).reshape(len(chunk), -1)
        counts = counts + np.unpackbits(rows, axis=1).sum(axis=0, dtype=np.int64)
    return np.asarray(counts / len(hashes))


def bit_correlations(hashes: list[list[bitarray]]) -> dict:
    """Correlate the bits set at each pair of sites, keyed by position in ``hashes``.

    For each pair, this is the correlation between how often each bit is set
    at one site and how often it is set at the other, rounded. It is None if
    a site has too few records, or if a site's bit shares never vary.

    A common bigram sets the same bits at every site that hashes with the
    same secret. So two such sites agree, whoever their patients are. With
    different secrets, the sites' bits are unrelated. The link agent
    could compute this from the hashes it already holds, so the check
    reveals nothing new.

    A high correlation shows one secret, but a low one does not prove two. A
    `record_salt` with many values spreads each bigram over different bits,
    and folding a very full hash leaves every bit set about equally often.
    Either can hide the agreement between sites that share a secret.
    """
    shares = [_bit_shares(h) if len(h) >= SAME_SECRET_RECORDS else None for h in hashes]
    found = {}
    for i, j in itertools.combinations(range(len(hashes)), 2):
        first, second = shares[i], shares[j]
        apart = first is None or second is None or not (first.std() and second.std())
        found[(i, j)] = (
            None if apart else round(float(np.corrcoef(first, second)[0, 1]), 3)
        )
    return found


def same_secret(correlation: float | None) -> bool:
    """Tell whether a pair of sites' hashes look made with one secret.

    See ``bit_correlations``. A correlation of None shows nothing, so it is
    not held against them.
    """
    return correlation is None or correlation >= SAME_SECRET


def datasets_in(group: Iterable[tuple[int, int]]) -> set:
    """List the datasets that a linked group of (dataset, record) pairs draws on.

    >>> datasets_in([(0, 12), (2, 5)])
    {0, 2}
    """
    return {dataset for dataset, _ in group}


def group_members(groups: list) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Lay out every record of ``groups`` as (group number, dataset, record).

    ``groups`` holds each group's (dataset, record) pairs. Each of the three
    arrays has one entry per record, group after group.

    >>> [a.tolist() for a in group_members([((0, 12), (2, 5)), ((1, 3),)])]
    [[0, 0, 1], [0, 2, 1], [12, 5, 3]]
    """
    lengths = np.fromiter(map(len, groups), np.int64, len(groups))
    flat = np.fromiter(
        itertools.chain.from_iterable(itertools.chain.from_iterable(groups)),
        np.int64,
        2 * int(lengths.sum()),
    )
    return np.repeat(np.arange(len(groups)), lengths), flat[0::2], flat[1::2]


def linked_between(groups: list, count: int) -> np.ndarray:
    """Count, for each pair of ``count`` datasets, the groups that link them.

    ``groups`` holds each group's (dataset, record) pairs. Entry [i, j] of
    the result is the number of groups with records at both datasets i and
    j, and entry [i, i] the number with records at dataset i.

    >>> linked_between([((0, 12), (2, 5)), ((1, 3),), ((0, 1), (1, 4), (2, 2))], 3)
    array([[2, 1, 2],
           [1, 2, 1],
           [2, 1, 2]])
    """
    numbers, datasets, _ = group_members(groups)
    at = np.zeros((len(groups), count), dtype=np.int64)
    at[numbers, datasets] = 1
    return at.T @ at


def rare_combinations(linked: list[set[int]]) -> dict:
    """Count the rare combinations of sites, and the groups at them.

    ``linked`` gives each group's datasets (see ``datasets_in``). Each group
    with records at two or more sites counts toward the combination of
    exactly those sites. A combination is rare if SMALL or fewer groups
    have it. A group at one site matches no other site's records, so it is
    not counted. Only the counts are returned, never a combination or a
    group.

    >>> rare_combinations([{0, 1}] * 12 + [{0, 2}] * 3 + [{0, 1, 2}] + [{1}])
    {'combinations': 2, 'groups': 4}
    """
    counts = Counter(frozenset(sites) for sites in linked if len(sites) > 1)
    rare = [count for count in counts.values() if count <= SMALL]
    return {"combinations": len(rare), "groups": sum(rare)}


def groups_by_sites(linked: list[set[int]], sizes: list[int]) -> dict:
    """Count the patients that link found at each number of sites.

    ``linked`` gives each group's datasets (see ``datasets_in``), and
    ``sizes`` each dataset's records. Each group is one patient, and so is
    each record in no group. A group holds at most one record from each
    site. Return the count for each number of sites, from 1 to every site,
    keyed by that number as text.

    >>> groups_by_sites([{0, 2}, {1, 2}, {0, 1, 2}], [3, 3, 3])
    {'1': 2, '2': 2, '3': 1}
    """
    found = np.bincount(
        np.fromiter(map(len, linked), np.int64, len(linked)),
        minlength=len(sizes) + 1,
    )
    found[1] = sum(sizes) - sum(map(len, linked))
    return {str(count): int(found[count]) for count in range(1, len(sizes) + 1)}


def group_strengths(pairs: tuple, groups: list, sizes: list[int]) -> tuple:
    """Find each group's strength, which is the score of its weakest pair.

    A group's strength is the lowest score among the candidate ``pairs``
    between its records. ``pairs`` are (scores, datasets, records).
    Return the strengths by group, and the pairs within groups as (scores,
    first dataset, second dataset).
    """
    scores, (d0, d1), (r0, r1) = (np.asarray(pairs[0]), *pairs[1:])
    d0, d1, r0, r1 = (np.asarray(a, dtype=np.int64) for a in (d0, d1, r0, r1))
    width = max(sizes, default=0) + 1
    group_of = np.full(len(sizes) * width, -1, dtype=np.int64)
    numbers, datasets, records = group_members(groups)
    group_of[datasets * width + records] = numbers
    first, second = group_of[d0 * width + r0], group_of[d1 * width + r1]
    within = (first >= 0) & (first == second)
    strengths = np.full(len(groups), np.inf)
    np.minimum.at(strengths, first[within], scores[within])
    return strengths, (scores[within], d0[within], d1[within])


def false_pairs(
    candidates: Sequence[float], without: Sequence[float], several: float
) -> int | None:
    """Estimate how many false pairs a pair of sites has.

    Return None if so many records have several candidates that no number of
    false pairs can explain it.

    For each of the two sites, ``candidates`` records have a candidate at the
    other site, and ``without`` records have none. ``several`` records, across
    both sites, have two or more candidates.

    Suppose F false pairs fall on records that have no true counterpart.
    Then a share p = F / (without + F) of records finds a false candidate.
    Records that do have a counterpart and also find a false candidate make
    up ``several``, so ``several`` is the sum of (candidates - F) * p. This
    assumes that records with a counterpart find false candidates as often as
    records without one.

    >>> false_pairs([4_500, 4_500], [95_500, 95_500], 34)
    398
    >>> false_pairs([4_500, 4_500], [95_500, 95_500], 2_000) is None
    True
    """
    if not several:
        return 0
    grid = np.linspace(0, min(candidates), _FALSE_STEPS + 1)
    implied = sum(
        (found - grid) * grid / np.maximum(none + grid, 1)
        for found, none in zip(candidates, without, strict=True)
    )
    enough = np.nonzero(implied >= several)[0]
    return round(float(grid[enough[0]])) if len(enough) else None


def _count_interval(count: float, z: float = 1.96) -> tuple:
    """Return a 95% interval for a ``count`` of rare events.

    This uses Wilson and Hilferty's approximation to the Poisson distribution.

    >>> [round(value, 1) for value in _count_interval(25)]
    [16.2, 36.9]
    """

    def edge(value: float, sign: int) -> float:
        return value * (1 - 1 / (9 * value) + sign * z / (3 * math.sqrt(value))) ** 3

    return (edge(count, -1) if count else 0.0, edge(count + 1, 1))


def false_estimate(
    candidates: Sequence[float], without: Sequence[float], several: float
) -> dict:
    """Return ``false_pairs`` with an interval based on the count ``several``.

    A value that cannot be found is None. The interval reflects only the
    uncertainty in that count, not in the estimate's assumption.
    """
    low, high = _count_interval(several)
    return {
        "estimate": false_pairs(candidates, without, several),
        "low": false_pairs(candidates, without, low),
        "high": false_pairs(candidates, without, high),
    }


def summary(
    sites: list[str],
    sizes: list[int],
    threshold: float,
    pairs: tuple,
    groups: list,
    *,
    linked: list[set[int]],
    best: dict,
    correlations: dict,
    expected_overlap: float | None = None,
) -> dict:
    """Summarize what link found, as the ``quality`` that the linkage summary shows.

    - ``linked``: for each group, the datasets it has records from (see
      ``datasets_in``).
    - ``pairs``: the candidate pairs, as (scores, datasets, records).
    - ``best``: for each (dataset, other dataset), the sampled records'
      indices, their best scores at the other dataset, and whether each is
      linked to a record there.
    - ``correlations``: for each pair of datasets, the result of
      ``bit_correlations``.
    - ``expected_overlap``: the coordinator's guess at the share of the
      smaller site's records that link, for the coordinator to compare.
    """
    low, high = band(threshold)
    _, (within, w0, w1) = group_strengths(pairs, groups, sizes)
    _, (d0, d1), (r0, r1) = pairs
    d0, d1, r0, r1 = (np.asarray(a, dtype=np.int64) for a in (d0, d1, r0, r1))
    together = linked_between(groups, len(sites))
    found = []
    for i, j in itertools.combinations(range(len(sites)), 2):
        between = ((w0 == i) & (w1 == j)) | ((w0 == j) & (w1 == i))
        scores = within[between]
        pair = {
            "sites": [sites[i], sites[j]],
            "linked": int(together[i, j]),
            "linked_pairs": int(between.sum()),
            "weak": int((scores < high).sum()),
            "bit_correlation": correlations[i, j],
            "records": {sites[i]: sizes[i], sites[j]: sizes[j]},
            "candidates": {},
            "ambiguous": {},
            "near": {},
        }
        for a, b in ((i, j), (j, i)):
            at = ((d0 == a) & (d1 == b), r0), ((d0 == b) & (d1 == a), r1)
            records = np.concatenate([index[mask] for mask, index in at])
            counts = np.bincount(records, minlength=sizes[a]) if len(records) else []
            pair["candidates"][sites[a]] = int((np.asarray(counts) >= 1).sum())
            pair["ambiguous"][sites[a]] = int((np.asarray(counts) > 1).sum())
            sampled, scores_at, is_linked = best[(a, b)]
            near = (~is_linked) & (scores_at >= low) & (scores_at < threshold)
            share = sizes[a] / len(sampled) if len(sampled) else 0
            pair["near"][sites[a]] = {
                "sample": len(sampled),
                "in_sample": int(near.sum()),
                "estimate": round(int(near.sum()) * share),
            }
        with_one = [pair["candidates"][site] for site in pair["sites"]]
        pair["false"] = false_estimate(
            with_one,
            [
                pair["records"][site] - found_at
                for site, found_at in zip(pair["sites"], with_one, strict=True)
            ],
            sum(pair["ambiguous"].values()),
        )
        found.append(pair)
    quality = {
        "threshold": threshold,
        "review_band": [low, high],
        "expected_overlap": expected_overlap,
        "pairs": found,
        "rare_combinations": rare_combinations(linked),
        "groups_by_sites": groups_by_sites(linked, sizes),
        "best": np.sum(
            [histogram(scores_at) for _, scores_at, _ in best.values()], axis=0
        ).tolist(),
    }
    quality["findings"] = findings(quality)
    return quality


def findings(quality: dict) -> list:
    """List the findings that a linkage's ``quality`` calls for, as messages."""
    shown = []
    for pair in quality["pairs"]:
        first, second = pair["sites"]
        sizes_by_site = pair["records"]
        smaller = min(pair["sites"], key=lambda s: sizes_by_site[s])
        correlation = pair["bit_correlation"]
        if not same_secret(correlation):
            shown.append(
                msg.LINK_SECRET_UNCONFIRMED(
                    first=first, second=second, correlation=correlation
                )
            )
        if not pair["linked"]:
            shown.append(msg.NOTHING_LINKED_PAIR(first=first, second=second))
        if pair["linked"] and pair["linked"] > MOST_LINKED * sizes_by_site[smaller]:
            share = pair["linked"] / sizes_by_site[smaller]
            shown.append(
                msg.LINK_MOST(first=first, second=second, share=share, smaller=smaller)
            )
        false = pair["false"]["estimate"]
        if false is None:
            shown.append(msg.LINK_MOSTLY_FALSE(first=first, second=second))
        elif pair["linked_pairs"] and false > MANY_FALSE * pair["linked_pairs"]:
            shown.append(
                msg.LINK_MANY_FALSE(
                    first=first, second=second, share=false / pair["linked_pairs"]
                )
            )
        if pair["linked_pairs"] and pair["weak"] > MOSTLY_WEAK * pair["linked_pairs"]:
            shown.append(
                msg.LINK_MOSTLY_WEAK(
                    first=first,
                    second=second,
                    share=pair["weak"] / pair["linked_pairs"],
                )
            )
    return shown


def show_checklist(quality: dict) -> None:
    """Show the linkage summary's checklist, in the coordinator's guide's order.

    Link shows it inside ``logged_only``, so that it is written to the log
    only. Each finding is a [WARN] line with no fix: it may show a problem, but
    stops nothing.
    """
    for pair in quality["pairs"]:
        _show_secret(pair)
    expected = quality.get("expected_overlap")
    for pair in quality["pairs"]:
        first, second = pair["sites"]
        linked = pair["linked"]
        first_records = pair["records"][first]
        second_records = pair["records"][second]
        shares = {
            "first": first,
            "second": second,
            "linked": linked,
            "first_share": linked / first_records if first_records else 0,
            "second_share": linked / second_records if second_records else 0,
        }
        if expected is None:
            note_user(msg.REPORT_PAIR(**shares))
        else:
            note_user(msg.REPORT_PAIR_EXPECTED(**shares, expected=float(expected)))
    heading, rows = _best_scores(quality)
    note_user(heading)
    info_block(rows)
    for pair in quality["pairs"]:
        _show_false(pair)
    for finding in quality["findings"]:
        warn_user(msg.REPORT_FINDING(text=finding))
    if not quality["findings"]:
        ok_user(msg.REPORT_NO_FINDINGS)
    rare = quality["rare_combinations"]
    note_user(
        msg.REPORT_RARE(
            limit=SMALL,
            combinations=int(rare["combinations"]),
            groups=int(rare["groups"]),
        )
    )


def _show_secret(pair: dict) -> None:
    """Show what the same-secret check found for a pair of sites."""
    first, second = pair["sites"]
    correlation = pair["bit_correlation"]
    if correlation is None:
        note_user(msg.REPORT_SECRET_UNCHECKED(first=first, second=second))
    elif not same_secret(correlation):
        note_user(
            msg.REPORT_SECRET_UNCONFIRMED(
                first=first, second=second, correlation=float(correlation)
            )
        )
    else:
        ok_user(
            msg.REPORT_SAME_SECRET(
                first=first, second=second, correlation=float(correlation)
            )
        )


def _show_false(pair: dict) -> None:
    """Show the estimate of false pairs for a pair of sites, with its 95% range."""
    first, second = pair["sites"]
    false = pair["false"]
    if false["estimate"] is None:
        note_user(msg.REPORT_MOSTLY_FALSE(first=first, second=second))
        return
    shown = msg.REPORT_FALSE if false["high"] is not None else msg.REPORT_FALSE_OPEN
    note_user(
        shown(
            first=first,
            second=second,
            false=false["estimate"],
            low=false["low"],
            high=false["high"],
        )
    )


def _best_scores(quality: dict) -> tuple[str, list[tuple[str, str]]]:
    """Return the heading and rows of a table of best scores around the review band.

    Each row gives a range of scores, its count and its share. The "and up"
    row is left out when the review band reaches 1, since it would always be
    empty.
    """
    counts = quality["best"]
    low, high = quality["review_band"]
    threshold = quality["threshold"]
    total = sum(counts)
    edges = [0, _bin(low), _bin(threshold), _bin(high), len(counts)]
    labels = [
        msg.REPORT_BELOW(low=low),
        msg.REPORT_NEAR(low=low, threshold=threshold),
        msg.REPORT_WEAK(threshold=threshold, high=high),
        msg.REPORT_ABOVE(high=high),
    ]
    rows = []
    for label, (start, end) in zip(labels, itertools.pairwise(edges), strict=True):
        count = sum(counts[start:end])
        rows.append((label, f"{count:>7,}  {count / (total or 1):>6.1%}"))
    if high >= 1.0:
        rows.pop()
    every = all(
        near["sample"] == pair["records"][site]
        for pair in quality["pairs"]
        for site, near in pair["near"].items()
    )
    scope = msg.REPORT_ALL if every else msg.REPORT_SAMPLED(sample=SAMPLE)
    return msg.REPORT_BEST(count=total, scope=scope), rows


def _bin(score: float) -> int:
    """Return the bin a score falls in. A score of 1 returns the last bin's end.

    >>> _bin(0.75), _bin(1.0)
    (75, 100)
    """
    return math.floor(score / BIN + 1e-9)
