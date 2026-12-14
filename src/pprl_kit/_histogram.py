"""Draw the histogram of a linkage's best scores, as text and as SVG.

The histogram shows the best scores of up to _quality.SAMPLE records per
site, all sites together, on a log scale. It is drawn from the linkage's
best scores alone, so it holds counts only.

pprl link writes it to the link agent's log, after the linkage
summary, and the receipt carries it to the coordinator (see
``histogram_text``). Each row is a range of scores, drawn as a bar of
Unicode block characters, with its count. The rows around the review band
are one bin wide, and the rest _COARSE bins wide.

pprl report draws it as SVG for the coordinator's report, from the link
agent's receipt (see ``histogram_svg``). The threshold is drawn as a line,
and the review band is shaded. A bin whose count the report masks is drawn
as a dotted outline, as tall as a count of _masking.SMALL. pprl writes the
SVG itself from a few rectangles, lines and labels, so it needs no plotting
library.
"""

import math
from typing import TYPE_CHECKING

from . import _messages as msg
from . import _quality
from ._masking import SMALL

if TYPE_CHECKING:
    from collections.abc import Collection

# The figure's size and the margins around its axes, in pixels.
WIDTH, HEIGHT = 720, 300
LEFT, RIGHT, TOP, BOTTOM = 64, 20, 12, 48
# Colors for the bars, the review band, the threshold, and the text and axes.
BAR_COLOR, BAND_COLOR, THRESHOLD_COLOR, INK = (
    "#2b5a9e",
    "#f0b46a",
    "#8a4b00",
    "#1d1d1f",
)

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


def histogram_svg(quality: dict, hidden: Collection[int] = ()) -> str:
    """Draw an SVG histogram of a linkage's best scores, from its ``quality``.

    The bins in ``hidden``, by position, are drawn as dotted outlines as
    tall as a count of SMALL, whatever their counts.
    """
    counts = [int(count) for count in quality["best"]]
    band_low, band_high = (float(edge) for edge in quality["review_band"])
    threshold = float(quality["threshold"])
    low = _lowest(band_low, counts)
    left, top = LEFT, TOP
    width, height = WIDTH - LEFT - RIGHT, HEIGHT - TOP - BOTTOM
    # The scale comes from the counts shown, so it gives none of the others away.
    decades = _decades([c for i, c in enumerate(counts) if i not in hidden])

    def x(score: float) -> float:
        return left + width * (score - low) / (1.0 - low)

    def y(count: int) -> float:
        share = (math.log10(count) - math.log10(FLOOR)) / (decades - math.log10(FLOOR))
        return top + height * (1 - share)

    def label(text_x: float, text_y: float, text: str, extra: str = "") -> str:
        return (
            f'<text x="{text_x:.1f}" y="{text_y:.1f}" fill="{INK}"{extra}>{text}</text>'
        )

    bottom = top + height
    parts = [
        (
            f'<rect x="{x(band_low):.1f}" y="{top}" '
            f'width="{x(band_high) - x(band_low):.1f}" height="{height}" '
            f'fill="{BAND_COLOR}" fill-opacity="0.3"/>'
        ),
    ]
    for i, count in enumerate(counts):
        edge = i * _quality.BIN
        if edge < low - _quality.BIN / 2:
            continue
        wide = x(edge + _quality.BIN) - x(edge) - 1
        bar = f'x="{x(edge) + 0.5:.1f}" width="{wide:.1f}"'
        if i in hidden:
            parts.append(
                f'<rect {bar} y="{y(SMALL):.1f}" height="{bottom - y(SMALL):.1f}" '
                f'fill="none" stroke="{INK}" stroke-width="0.8" '
                'stroke-dasharray="1.5 1.5"/>'
            )
        elif count:
            parts.append(
                f'<rect {bar} y="{y(count):.1f}" height="{bottom - y(count):.1f}" '
                f'fill="{BAR_COLOR}"/>'
            )
    parts += [
        (
            f'<line x1="{x(threshold):.1f}" y1="{top}" x2="{x(threshold):.1f}" '
            f'y2="{bottom}" stroke="{THRESHOLD_COLOR}" stroke-width="1.5"/>'
        ),
        (
            f'<path d="M{left},{top} V{bottom} H{left + width}" fill="none" '
            f'stroke="{INK}"/>'
        ),
        label(
            left + width / 2,
            bottom + 38,
            msg.HISTOGRAM_SCORE,
            ' text-anchor="middle"',
        ),
        (
            f'<text transform="translate(16,{top + height / 2:.1f}) rotate(-90)" '
            f'text-anchor="middle" fill="{INK}">'
            f"{msg.HISTOGRAM_RECORDS(sample=_quality.SAMPLE)}</text>"
        ),
    ]
    for tick in _ticks(low):
        parts.append(
            label(x(tick), bottom + 18, f"{tick:.2f}", ' text-anchor="middle"')
        )
    for decade in range(decades + 1):
        parts.append(
            label(left - 6, y(10**decade) + 4, f"{10**decade:,}", ' text-anchor="end"')
        )
    return "\n".join(
        [
            (
                f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" '
                f'height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" '
                'font-family="system-ui, sans-serif" font-size="11">'
            ),
            f'<rect width="{WIDTH}" height="{HEIGHT}" fill="white"/>',
            *parts,
            "</svg>",
            "",
        ]
    )


def _lowest(band_low: float, counts: list[int]) -> float:
    """Return where the axis starts.

    The axis starts just below the lowest score found, or at the review band,
    whichever is lower.

    >>> _lowest(0.75, [0] * 60 + [3] + [0] * 39)
    0.58
    """
    first = next((i for i, count in enumerate(counts) if count), 100)
    return max(0.0, round(min(band_low, first * _quality.BIN) - 0.02, 2))


# Axes up to this length (in score units) get a tick every 0.05. Longer axes
# get a tick every 0.1.
_SHORT_AXIS = 0.3


def _ticks(low: float) -> list:
    """Return the tick marks for an axis from ``low`` to 1.

    Ticks are every 0.05, or every 0.1 on a long axis.

    >>> _ticks(0.78)
    [0.8, 0.85, 0.9, 0.95, 1.0]
    """
    step = 5 if 1.0 - low <= _SHORT_AXIS else 10
    return [n / 100 for n in range(0, 101, step) if n / 100 >= low - 1e-9]
