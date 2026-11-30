"""Draw the histogram of a linkage's best scores, as text.

The histogram shows the best scores of up to _quality.SAMPLE records per
site, all sites together, on a log scale. It is drawn from the linkage's
best scores alone, so it holds counts only.

pprl link writes it to the integration agent's log, after the linkage
summary, and the receipt carries it to the coordinator (see
``histogram_text``). Each row is a range of scores, drawn as a bar of
Unicode block characters, with its count. The rows around the review band
are one bin wide, and the rest _COARSE bins wide.
"""

import math

from . import _messages as msg
from . import _quality

# The bottom of the log scale. It is below 1, so a bin with one record still
# gets a visible bar.
FLOOR = 0.5
# The text histogram's longest bar, in columns.
TEXT_WIDTH = 40
# A bar's last column, by the eighths of a column it fills.
_EIGHTHS = " ▏▎▍▌▋▊▉"
# How many bins each row of the text histogram holds, outside the review band
# and this many bins on either side of it.
_COARSE = 5
# The text histogram's markers, for the threshold's row and the review band's.
THRESHOLD_MARK, BAND_MARK = "»", "·"


def histogram_text(quality: dict) -> str:
    """Draw a text histogram of a linkage's best scores, from its ``quality``.

    Each row gives its lowest score, a marker, the bar and the count. The
    threshold's row is marked with THRESHOLD_MARK, and the review band's
    other rows with BAND_MARK. A key to the markers follows the rows.
    """
    counts = [int(count) for count in quality["best"]]
    band_low, band_high = (float(edge) for edge in quality["review_band"])
    threshold = float(quality["threshold"])
    band = range(_index(band_low), _index(band_high))
    at_threshold = min(_index(threshold), len(counts) - 1)
    ranges = _ranges(counts, band)
    totals = [sum(counts[start:end]) for start, end in ranges]
    decades = _decades(totals)
    rows = []
    for (start, end), count in zip(ranges, totals, strict=True):
        if start <= at_threshold < end:
            mark = THRESHOLD_MARK
        elif start in band:
            mark = BAND_MARK
        else:
            mark = " "
        bar = _bar(count, decades)
        rows.append(
            f"{start * _quality.BIN:.2f}  {mark} {bar:<{TEXT_WIDTH}} {count:>9,}"
        )
    key = msg.HISTOGRAM_TEXT_KEY(
        threshold_mark=THRESHOLD_MARK,
        threshold=threshold,
        band_mark=BAND_MARK,
        low=band_low,
        high=band_high,
    )
    return "\n".join([*rows, key])


def _index(score: float) -> int:
    """Return the bin that ``score`` starts.

    >>> _index(0.85), _index(1.0)
    (85, 100)
    """
    return math.floor(score / _quality.BIN + 1e-9)


def _ranges(counts: list[int], band: range) -> list[tuple[int, int]]:
    """Return each row's (first bin, bin after its last), for the text histogram.

    The rows from _COARSE bins below the review ``band`` to _COARSE bins above
    it hold one bin each. Below them, rows of _COARSE bins reach down to the
    lowest score found; above them, they reach up to 1.

    >>> rows = _ranges([0] * 68 + [1] * 32, range(80, 90))
    >>> rows[:3], rows[-2:], len(rows)
    ([(65, 70), (70, 75), (75, 76)], [(94, 95), (95, 100)], 23)
    """
    bins = len(counts)
    low = max(0, band.start - _COARSE)
    high = min(bins, band.stop + _COARSE)
    lowest = next((i for i, count in enumerate(counts) if count), bins)
    below = []
    start = low
    while start > lowest:
        below.insert(0, (max(0, start - _COARSE), start))
        start -= _COARSE
    above = [(i, min(i + _COARSE, bins)) for i in range(high, bins, _COARSE)]
    return [*below, *((i, i + 1) for i in range(low, high)), *above]


def _decades(counts: list[int]) -> int:
    """Return how many powers of ten the log scale spans, at least 1."""
    return max(1, math.ceil(math.log10(max(counts, default=1) or 1)))


def _bar(count: int, decades: int) -> str:
    """Draw the bar for ``count``, on a log scale up to 10 ** ``decades``.

    It is up to TEXT_WIDTH columns long, in eighths of a column. A count of
    one or more always gets a visible bar, and a count of 0 none.

    >>> _bar(0, 2), _bar(1, 2), _bar(100, 2) == "█" * TEXT_WIDTH
    ('', '█████▎', True)
    """
    if not count:
        return ""
    share = (math.log10(count) - math.log10(FLOOR)) / (decades - math.log10(FLOOR))
    eighths = max(1, round(TEXT_WIDTH * 8 * share))
    return "█" * (eighths // 8) + _EIGHTHS[eighths % 8].strip()
