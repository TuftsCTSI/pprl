"""Draw the steps of a project, from process.yml, as SVG diagrams.

process.yml lists the steps of a project in order, and a step's number is
its place in the list. A diagram has one lane for each role (the
coordinator, each site participant, the link agent, the merge agent and the
recipient) and one row for each step, read from top to bottom. A pprl
command is a pill with a solid outline in each lane that runs it, and any
other action a pill with a dashed one. A transfer is an arrow from each role
that sends to each role that receives: for a secure channel, a wide one with
its text inside, and for encrypted email, thin ones with one text on them
all, at the senders' end.

Each guide's diagram is for one role. Its lane is highlighted, every row
that doesn't involve it is faded, and in the other rows, so are every other
role's arrows and pills.

The README's is for developers and reviewers. It highlights no role, and
adds each potentially sensitive item as a coloured line, like a line on a
metro map:

- a line starts at a ring, under the pill of the step that makes the item,
  and beside it is the item's name;
- it runs down the lane of each role that can read the item, behind the
  pills of that role's steps;
- it crosses to another lane with the file that carries it, on the file's
  arrow, or just under it if the arrow is thin. If the sender can still read
  the item, the line also runs on down the sender's lane. If not, as when
  the file is locked to its receiver and the sender has no other copy, the
  line leaves that lane;
- it ends at a bar, on the pill of the step that deletes it.

It is a file of its own for each colour scheme, ``docs/process.svg`` (light)
and ``docs/process-dark.svg``, and the README picks the one for the reader's
theme.
"""

import html
import re
from dataclasses import dataclass
from functools import cache
from itertools import batched, pairwise
from pathlib import Path
from typing import TYPE_CHECKING

from ._io import load_yaml

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

PROCESS_FILE = Path(__file__).parent / "process.yml"
ROLES = ("coordinator", "site", "link", "merge", "recipient")
KINDS = ("command", "action", "transfer")
METHODS = ("email", "channel")
# How each lane is headed, and how a step's description names its role.
LANE_NAMES = {
    "coordinator": "Coordinator",
    "site": "Site participant",
    "link": "Link agent",
    "merge": "Merge agent",
    "recipient": "Recipient",
}
ROLE_WORDS = {
    "coordinator": "the coordinator",
    "site": "each site participant",
    "link": "the link agent",
    "merge": "the merge agent",
    "recipient": "the recipient",
}
METHOD_WORDS = {
    "email": "by encrypted email",
    "channel": "through the pair's secure channel",
}


@dataclass(frozen=True)
class Item:
    """A potentially sensitive item, and its way through the process.

    ``made`` is the step that makes it, and ``sent`` the step that sends it,
    if any, with its receiver. ``kept`` says whether its sender can still read
    it. ``ends`` is the step that deletes it, if not pprl destroy.
    ``lanes`` is how far right of each lane's middle its line runs.
    """

    made: str
    lanes: dict[str, int]
    sent: tuple[str, str] | None = None
    kept: bool = False
    ends: str | None = None


# Every item, by name: the data itself, and not the file that carries it, which
# has its step's name.
ITEMS = {
    "secret": Item(
        made="bundles",
        lanes={"coordinator": 0, "site": -8},
        sent=("send_bundles", "site"),
    ),
    "clinical rows": Item(
        made="export_tables",
        lanes={"site": 8, "merge": -8},
        sent=("tables", "merge"),
        kept=True,
    ),
    "identifiers": Item(
        made="export_patients",
        lanes={"site": 0},
    ),
    "hashes": Item(
        made="hash",
        lanes={"site": 24, "link": 0},
        sent=("hashes", "link"),
        ends="link",
    ),
    "group ids": Item(
        made="link",
        lanes={"link": 0, "site": 16},
        sent=("linkage", "site"),
    ),
    "person keys": Item(
        made="pack",
        lanes={"site": 24, "merge": 0},
        sent=("tables", "merge"),
    ),
    "merged tables": Item(
        made="merge",
        lanes={"merge": 16, "recipient": 0},
        sent=("merged", "recipient"),
    ),
}


# The layout, in the view box's units.
WIDTH = 950
LANE_X = {"coordinator": 140, "site": 318, "link": 496, "merge": 674, "recipient": 852}
HEADER_WIDTH, HEADER_HEIGHT = 160, 32
HEADER_TOP = 2
ROWS_TOP = 42
ROW = 40
KEY_HEIGHT = 40
PILL_HEIGHT = 18
PILL_PADDING = 8
# The centre of the column of step numbers, under its heading
NUMBER_X = 28
FONT_SIZE = 11
# An estimate of the width of a character at FONT_SIZE, on the wide side.
CHAR_WIDTH = 0.6 * FONT_SIZE
LABEL_PADDING = 5
# How far below the middle of a line of text its baseline is
BASELINE = 4

# How far a lane, or its outermost line, is from a wide arrow beside it, and
# from a thin one
WIDE_MARGIN = 8
THIN_MARGIN = 4
ARROW_HEIGHT = 30
# In a wide arrow, how far above the row's middle its label is, how far below
# it the items' lines are, and how far apart they are
LABEL_RISE = 7
LINES_DROP = 6
ITEM_GAP = 5
# How far apart the thin arrows of a row are, how wide they are, and how far
# below one an item's line is
THIN_GAP = 10
THIN = 3
UNDER = 6
# The length of an arrowhead, and how far it sticks out on each side
WIDE_HEAD = (13, 5)
THIN_HEAD = (10, 4.5)
# How far a label on thin arrows is from their senders' end
LABEL_OFFSET = 6
CORNER = 5
RING_RADIUS = 4
RING_DROP = 2.5

# The colours in each scheme, with each item's after the rest. Items
# made from identifiers are in warm colours, health data in greens, and the
# ids that link records in violets.
COLOURS = {
    "light": {
        "--text": "#1d1d1f",
        "--muted": "#b0b0ba",
        "--background": "#ffffff",
        "--transfer": "#1f6aa5",
        "--email": "#2a7f62",
        "--command": "#6e6e7a",
        "--command-fill": "#f6f6f9",
        "--shade": "#f0f0f4",
        "--secret": "#1d1d1f",
        "--clinical-rows": "#0b7a75",
        "--identifiers": "#d1420f",
        "--hashes": "#c2185b",
        "--group-ids": "#4a3fd1",
        "--person-keys": "#8e3fb5",
        "--merged-tables": "#2e7d32",
    },
    "dark": {
        "--text": "#e8e8ed",
        "--muted": "#55555f",
        "--background": "#17171a",
        "--transfer": "#7fb2ea",
        "--email": "#72cfa9",
        "--command": "#a5a5b0",
        "--command-fill": "#2a2a31",
        "--shade": "#232329",
        "--secret": "#ffffff",
        "--clinical-rows": "#3fc9c1",
        "--identifiers": "#ff8a5c",
        "--hashes": "#ff7aac",
        "--group-ids": "#a99cff",
        "--person-keys": "#dc9cf5",
        "--merged-tables": "#7bd07f",
    },
}
RULES = """\
.pprl-process .backdrop { fill: var(--background); }
.pprl-process { width: 100%; height: auto; max-width: 950px; }
.pprl-process text { font: 11px system-ui, sans-serif; fill: var(--text); }
.pprl-process .band.shaded { fill: var(--shade); }
.pprl-process .band { fill: none; }
.pprl-process .number, .pprl-process .number-heading {
  font-size: 12px; font-weight: 600; text-anchor: middle;
}
.pprl-process .lane rect { fill: none; stroke: var(--text); stroke-width: 1; }
.pprl-process .lane text { font-size: 12px; font-weight: 600; text-anchor: middle; }
.pprl-process .lane.own rect { fill: var(--text); stroke-width: 3; }
.pprl-process .lane.own text { fill: var(--background); }
.pprl-process .lifeline { stroke: var(--muted); stroke-width: 1; }
.pprl-process .lifeline.own { stroke: var(--text); stroke-width: 3; }
.pprl-process .pill rect { fill: var(--background); stroke: var(--command); }
.pprl-process .pill rect { stroke-width: 1.5; }
.pprl-process .pill.command rect { fill: var(--command-fill); }
.pprl-process .pill.action rect { stroke-dasharray: 4 3; }
.pprl-process .pill text, .pprl-process .label { text-anchor: middle; }
.pprl-process .email line { stroke: var(--email); stroke-width: 3; }
.pprl-process .email polygon { fill: var(--email); }
.pprl-process .channel polygon { fill: var(--transfer); }
.pprl-process .channel text { font-size: 12px; font-weight: 700; }
.pprl-process .channel text { fill: var(--background); }
.pprl-process .label-back { fill: var(--background); }
.pprl-process .label-back.shaded { fill: var(--shade); }
.pprl-process .faded { opacity: 0.2; }
.pprl-process .item path, .pprl-process .item line { fill: none; stroke-width: 3; }
.pprl-process .item .back { stroke: var(--shade); stroke-width: 6; }
.pprl-process .item .edge { stroke: var(--background); stroke-width: 7; }
.pprl-process .item circle { fill: var(--background); stroke-width: 2.5; }
.pprl-process .item text { font-weight: 700; }"""


@cache
def _process() -> dict:
    process = load_yaml(PROCESS_FILE)
    if not isinstance(process, dict):  # Never: process.yml is part of pprl.
        raise TypeError(PROCESS_FILE)
    return process


def steps() -> list[dict]:
    """Return the steps of a project, in order: step N is ``steps()[N - 1]``."""
    return _process()["steps"]


def before() -> str:
    """Return the sentence that comes before the diagram: what precedes step 1."""
    return _process()["before"]


def step_roles(step: dict) -> list[str]:
    """List every role that runs a step, sends in it or receives in it.

    >>> step_roles(steps()[3])
    ['coordinator', 'site', 'link', 'merge', 'recipient']
    """
    named = step.get("roles", []) + step.get("from", []) + step.get("to", [])
    return [role for role in ROLES if role in named]


def text_width(text: str) -> float:
    """Estimate how wide a text is drawn, at the diagram's font size."""
    return len(text) * CHAR_WIDTH


def pill_width(text: str) -> float:
    """Return the width of the pill that holds ``text``."""
    return text_width(text) + 2 * PILL_PADDING


def label_gap(text: str) -> float:
    """Return the width of the background that a transfer's label has."""
    return text_width(text) + 2 * LABEL_PADDING


def description(step: dict) -> str:
    """Describe a step in words."""
    if step["kind"] == "transfer":
        senders = " and ".join(ROLE_WORDS[r] for r in step["from"])
        receivers = " and ".join(ROLE_WORDS[r] for r in step["to"])
        text = (
            f"{step['text']}, {METHOD_WORDS[step['method']]}, "
            f"from {senders} to {receivers}"
        )
    else:
        who = " and ".join(ROLE_WORDS[r] for r in step["roles"])
        text = f"{who[0].upper()}{who[1:]}: {step['text']}"
    return f"{text}."


def faded_steps(highlight: str) -> set[int]:
    """Return the numbers of the steps a role's diagram fades.

    These are the steps that don't involve the role. In a step that does,
    ``draw`` fades the arrows and pills of every other role.

    >>> sorted(faded_steps("coordinator"))[:4]
    [5, 9, 10, 11]
    """
    return {n for n, step in enumerate(steps(), 1) if highlight not in step_roles(step)}


def _escaped(value: object) -> str:
    return html.escape(str(value), quote=True)


def _n(value: float) -> str:
    """Format a coordinate, with no needless decimals."""
    return f"{value:.2f}".rstrip("0").rstrip(".")


def row_top(n: int) -> float:
    """Return the top of step ``n``'s row."""
    return ROWS_TOP + (n - 1) * ROW


def _direction(sender: str, receiver: str) -> int:
    """Return 1 for an arrow that runs right, or -1 for one that runs left."""
    return 1 if LANE_X[receiver] > LANE_X[sender] else -1


def _text(x: float, y: float, text: str, *, kind: str = "", colour: str = "") -> str:
    """Draw a text whose middle is ``y`` down, of a class and in a colour if given."""
    kind = f'class="{kind}" ' if kind else ""
    style = f' style="fill: {colour}"' if colour else ""
    return (
        f'<text {kind}x="{_n(x)}" y="{_n(y + BASELINE)}"{style}>{_escaped(text)}</text>'
    )


def _polygon(*points: tuple[float, float]) -> str:
    return f'<polygon points="{" ".join(f"{_n(x)},{_n(y)}" for x, y in points)}"/>'


def _thin(start: float, tip: float, y: float) -> str:
    """Draw a thin arrow."""
    length, half = THIN_HEAD
    neck = tip - length if tip > start else tip + length
    return (
        f'<line x1="{_n(start)}" y1="{_n(y)}" x2="{_n(neck)}" y2="{_n(y)}"/>'
        f"{_polygon((tip, y), (neck, y - half), (neck, y + half))}"
    )


def _wide(start: float, tip: float, y: float, height: float) -> str:
    """Draw a wide arrow ``height`` high."""
    length, flare = WIDE_HEAD
    neck = tip - length if tip > start else tip + length
    half = height / 2
    return _polygon(
        (start, y - half),
        (neck, y - half),
        (neck, y - half - flare),
        (tip, y),
        (neck, y + half + flare),
        (neck, y + half),
        (start, y + half),
    )


def _fade(step: dict, highlight: str | None, *roles: str) -> str:
    """Return the class that fades a mark of ``roles``, if it is to be faded.

    It is if the highlighted role has a part in the step, but not in the
    mark. If the role has no part in the step, the whole row is faded.
    """
    own = highlight in step_roles(step) and highlight not in roles
    return " faded" if own else ""


def _pill(role: str, step: dict, middle: float, highlight: str | None) -> str:
    """Draw a step's pill in ``role``'s lane."""
    width = pill_width(step["text"])
    x = LANE_X[role]
    return (
        f'<g class="pill {step["kind"]}{_fade(step, highlight, role)}" '
        f'data-role="{role}">'
        f'<rect x="{_n(x - width / 2)}" y="{_n(middle - PILL_HEIGHT / 2)}" '
        f'width="{_n(width)}" height="{PILL_HEIGHT}" rx="{PILL_HEIGHT / 2:g}"/>'
        f"{_text(x, middle, step['text'])}</g>"
    )


def _pill_sample(kind: str, x: float, y: float) -> str:
    """Draw the key's pill for a kind of step."""
    return (
        f'<g class="pill {kind}"><rect x="{x}" y="{_n(y - 7)}" width="28" '
        f'height="14" rx="7"/></g>'
    )


def _covered(role: str, step: dict) -> int:
    """Return how much of ``role``'s lane a pill or wide arrow covers in a row."""
    if step["kind"] != "transfer":
        return PILL_HEIGHT if role in step["roles"] else 0
    low, high = sorted(LANE_X[r] for r in (step["from"][0], step["to"][0]))
    wide = step["method"] == "channel"
    return ARROW_HEIGHT if wide and low < LANE_X[role] < high else 0


def _lifelines(highlight: str | None) -> list[str]:
    """Draw each lane's line down, broken where a pill or wide arrow covers it.

    A line would show through one that is faded.
    """
    parts = []
    for role, x in LANE_X.items():
        own = " own" if role == highlight else ""
        ends: list[float] = [HEADER_TOP + HEADER_HEIGHT]
        for n, step in enumerate(steps(), 1):
            covered = _covered(role, step)
            if covered:
                above = row_top(n) + (ROW - covered) / 2
                ends += [above, above + covered]
        ends.append(row_top(len(steps()) + 1))
        parts += [
            f'<line class="lifeline{own}" data-role="{role}" x1="{x}" '
            f'y1="{_n(top)}" x2="{x}" y2="{_n(bottom)}"/>'
            for top, bottom in batched(ends, 2, strict=True)
        ]
    return parts


@cache
def _numbers() -> dict[str, int]:
    """Return each step's number, by the step's name."""
    return {step["name"]: n for n, step in enumerate(steps(), 1)}


def _middle(name: str) -> float:
    """Return the middle of a step's row."""
    return row_top(_numbers()[name]) + ROW / 2


def _step(name: str) -> dict:
    return steps()[_numbers()[name] - 1]


def holds(step: str, receiver: str) -> list[str]:
    """List the items in the file that a step sends ``receiver``, rightmost line first.

    >>> holds("tables", "merge")
    ['person keys', 'clinical rows']
    >>> holds("send_bundles", "link")
    []
    """
    found = [name for name, item in ITEMS.items() if item.sent == (step, receiver)]
    return sorted(found, key=lambda name: -ITEMS[name].lanes[receiver])


def _edge(role: str, side: int, around: Iterable[str], margin: float) -> float:
    """Return where an arrow meets ``role``'s lane, on its right (1) or left (-1).

    It stops ``margin`` short of the lane's outermost line on that side, of
    the items in ``around``.
    """
    furthest = max([0, *(side * ITEMS[name].lanes[role] for name in around)])
    return LANE_X[role] + side * (furthest + margin)


def _in_lane(role: str, step: int) -> list[str]:
    """List the items whose lines run through ``role``'s lane in row ``step``."""
    top = row_top(step)
    return [
        name
        for name, item in ITEMS.items()
        if role in item.lanes
        for points in lines(name)
        for (x1, y1), (x2, y2) in pairwise(points)
        if x1 == x2 == LANE_X[role] + item.lanes[role] and y1 < top + ROW and y2 > top
    ]


def _arrows(step: dict) -> list[tuple[str, str, float]]:
    """Return each arrow of a transfer: its sender, its receiver, and how far down.

    The longest is on top if they run right, so that no item's line under one
    crosses another, and at the bottom if they run left.
    """
    pairs = sorted(
        ((f, t) for f in step["from"] for t in step["to"]),
        key=lambda pair: LANE_X[pair[0]] - LANE_X[pair[1]],
    )
    top = _middle(step["name"]) - (len(pairs) - 1) * THIN_GAP / 2
    return [(*pair, top + n * THIN_GAP) for n, pair in enumerate(pairs)]


def _line_ys(step: str, receiver: str) -> dict[str, float]:
    """Return how far down each item's line crosses, in the file for ``receiver``."""
    found = _step(step)
    [y] = [y for _, to, y in _arrows(found) if to == receiver]
    y += LINES_DROP if found["method"] == "channel" else UNDER
    names = holds(step, receiver)
    top = y - (len(names) - 1) * ITEM_GAP / 2
    return {name: top + n * ITEM_GAP for n, name in enumerate(names)}


def lines(name: str) -> list[list[tuple[float, float]]]:
    """Return the corners of each of an item's lines, from its ring to a bar.

    There is one line for each role that can read the item in the end.
    """
    item = ITEMS[name]
    [maker] = _step(item.made)["roles"]

    def ending(role: str) -> float:
        own = [s["name"] for s in steps() if role in s.get("roles", [])]
        return _middle(item.ends or own[-1]) - PILL_HEIGHT / 2

    start = (
        LANE_X[maker] + item.lanes[maker],
        _middle(item.made) + PILL_HEIGHT / 2 + RING_DROP,
    )
    found: list[list[tuple[float, float]]] = []
    if item.sent:
        step, receiver = item.sent
        y = _line_ys(step, receiver)[name]
        x = LANE_X[receiver] + item.lanes[receiver]
        found.append([start, (start[0], y), (x, y), (x, ending(receiver))])
    if item.kept or not item.sent:
        found.append([start, (start[0], ending(maker))])
    return found


def _path(points: list[tuple[float, float]]) -> str:
    """Return the path through ``points``, with each corner rounded."""
    d = [f"M {_n(points[0][0])} {_n(points[0][1])}"]
    for before, at, after in zip(points, points[1:], points[2:], strict=False):
        near = []
        for end in (before, after):
            dx, dy = end[0] - at[0], end[1] - at[1]
            length = abs(dx) + abs(dy)  # Every stretch is level or upright.
            part = min(CORNER, length / 2) / length
            near.append(
                f"{_n(at[0] + dx * part)} {_n(at[1] + dy * part)}",
            )
        d.append(f"L {near[0]} Q {_n(at[0])} {_n(at[1])} {near[1]}")
    d.append(f"L {_n(points[-1][0])} {_n(points[-1][1])}")
    return " ".join(d)


def _colour(item: str) -> str:
    """Return the variable for an item's colour (see COLOURS)."""
    return f"var(--{item.replace(' ', '-')})"


def _arrow(
    step: dict, sender: str, receiver: str, highlight: str | None, parts: Iterable[str]
) -> str:
    """Draw an arrow made of ``parts``."""
    fade = _fade(step, highlight, sender, receiver)
    return (
        f'<g class="arrow {step["method"]}{fade}" '
        f'data-from="{sender}" data-to="{receiver}">{"".join(parts)}</g>'
    )


def _transfer(n: int, step: dict, highlight: str | None) -> list[str]:
    """Draw a transfer's arrows and its one label.

    A wide arrow holds its label, and if no role is highlighted, the lines of
    its file's items under that, each with an edge to stand out from the
    arrow. Thin arrows have their label on them all, near the senders' end.
    """
    arrows = _arrows(step)
    direction = _direction(*arrows[0][:2])
    by_channel = step["method"] == "channel"
    margin = WIDE_MARGIN if by_channel else THIN_MARGIN

    def edge(role: str, side: int) -> float:
        return _edge(role, side, [] if highlight else _in_lane(role, n), margin)

    ends = [(edge(f, direction), edge(t, -direction)) for f, t, _ in arrows]
    if by_channel:
        [(sender, receiver, y)], [(start, tip)] = arrows, ends
        x = (start + tip - direction * WIDE_HEAD[0]) / 2
        rise = 0 if highlight else LABEL_RISE
        parts = [
            _wide(start, tip, y, ARROW_HEIGHT),
            _text(x, y - rise, step["text"], kind="label"),
        ]
        if not highlight:
            for item, at in _line_ys(step["name"], receiver).items():
                across = f"M {_n(start)} {_n(at)} H {_n(tip)}"
                parts.append(
                    f'<g class="item" data-item="{item}">'
                    f'<path class="edge" d="{across}"/>'
                    f'<path d="{across}" style="stroke: {_colour(item)}"/></g>'
                )
        return [_arrow(step, sender, receiver, highlight, parts)]
    drawn = [
        _arrow(step, sender, receiver, highlight, [_thin(start, tip, y)])
        for (sender, receiver, y), (start, tip) in zip(arrows, ends, strict=True)
    ]
    width = label_gap(step["text"])
    starts = [start for start, _ in ends]
    nearest = max(starts) if direction == 1 else min(starts)
    x = nearest + direction * (LABEL_OFFSET + width / 2)
    shaded = "" if n % 2 else " shaded"
    top, bottom = arrows[0][2] - THIN, arrows[-1][2] + THIN
    return [
        *drawn,
        (
            f'<rect class="label-back{shaded}" x="{_n(x - width / 2)}" '
            f'y="{_n(top)}" width="{_n(width)}" height="{_n(bottom - top)}"/>'
        ),
        _text(x, _middle(step["name"]), step["text"], kind="label"),
    ]


def _ring(x: float, y: float, colour: str) -> str:
    return (
        f'<circle cx="{_n(x)}" cy="{_n(y)}" r="{RING_RADIUS}" '
        f'style="stroke: {colour}"/>'
    )


def _bar(x: float, y: float, colour: str) -> str:
    return (
        f'<line class="bar" x1="{_n(x - 3.5)}" y1="{_n(y - 1.5)}" '
        f'x2="{_n(x + 3.5)}" y2="{_n(y - 1.5)}" style="stroke: {colour}"/>'
    )


def _item_lines() -> list[str]:
    """Draw every item's lines, which the rows go on top of.

    Only a line that branches off, where the sender keeps the item, crosses
    another. A gap shows the other passing under it, which needs the reverse
    of the order of ITEMS, so that the line on top is the later.
    """
    parts = []
    for name, item in reversed(ITEMS.items()):
        found = lines(name)
        d = " ".join(_path(points) for points in found)
        gaps = " ".join(
            f"M {_n(x1)} {_n(y1)} H {_n(x2)}"
            for points in found
            for (x1, y1), (x2, y2) in pairwise(points)
            if item.kept and y1 == y2
        )
        parts.append(
            f'<g class="item" data-item="{name}">'
            + (f'<path class="back" d="{gaps}"/>' if gaps else "")
            + f'<path d="{d}" style="stroke: {_colour(name)}"/></g>'
        )
    return parts


def _item_marks() -> list[str]:
    """Draw each item's ring, name and bars, which go on top of the rows."""
    parts = []
    for name, item in ITEMS.items():
        colour = _colour(name)
        found = lines(name)
        made = _step(item.made)
        [maker] = made["roles"]
        x = LANE_X[maker] + pill_width(made["text"]) / 2 + 7
        y = _middle(item.made)
        parts += [
            f'<g class="item" data-item="{name}">',
            _ring(*found[0][0], colour),
            *(_bar(*points[-1], colour) for points in found),
            _text(x, y, name, colour=colour) + "</g>",
        ]
    return parts


def _key(highlight: str | None) -> list[str]:
    """Draw the key, with the items' marks if no role is highlighted."""
    y = row_top(len(steps()) + 1) + KEY_HEIGHT / 2
    parts = [
        f'<g class="arrow channel">{_wide(40, 72, y, 10)}</g>',
        _text(80, y, "Secure channel"),
        f'<g class="arrow email">{_thin(190, 222, y)}</g>',
        _text(230, y, "Encrypted email"),
        _pill_sample("command", 345, y),
        _text(381, y, "pprl command"),
        _pill_sample("action", 485, y),
        _text(521, y, "Other action"),
    ]
    if not highlight:
        colour = _colour("hashes")
        parts += [
            (
                f'<g class="item"><path d="M 620 {_n(y)} H 640" '
                f'style="stroke: {colour}"/>{_ring(620, y, colour)}</g>'
            ),
            _text(648, y, "Sensitive item made"),
            (
                f'<g class="item"><path d="M 790 {_n(y)} H 810 M 810 {_n(y - 5)} '
                f'V {_n(y + 5)}" style="stroke: {colour}"/></g>'
            ),
            _text(820, y, "Deleted"),
        ]
    return ['<g class="key">', *parts, "</g>"]


def _described(step: dict) -> str:
    """Describe a step in words, with the items it makes, or that its files hold."""
    sentences = [description(step)]
    sentences += [
        f"Makes the {name}."
        for name, item in ITEMS.items()
        if item.made == step["name"]
    ]
    for receiver in step.get("to", []):
        items = holds(step["name"], receiver)
        if items:
            sentences.append(f"To {ROLE_WORDS[receiver]}: the {', the '.join(items)}.")
    return " ".join(sentences)


def _coloured(svg: str, colours: Mapping[str, str]) -> str:
    """Write each colour in place of its variable in ``svg``.

    Some viewers, such as those built on librsvg, don't read CSS variables.
    """
    return re.sub(r"var\((--[a-z-]+)\)", lambda m: colours[m.group(1)], svg)


def draw(highlight: str | None = None, scheme: str = "light") -> str:
    """Draw the process as SVG, in ``scheme``, light or dark.

    With a role to highlight, it is that role's guide's diagram, and with
    none, the README's, which adds the items.
    """
    if highlight:
        title = f"with the {LANE_NAMES[highlight].lower()}'s steps highlighted"
    else:
        title = "with what each file holds"
    describe = description if highlight else _described
    height = _n(row_top(len(steps()) + 1) + KEY_HEIGHT)
    desc = "\n".join(f"{n}. {describe(step)}" for n, step in enumerate(steps(), 1))
    heading = HEADER_TOP + HEADER_HEIGHT // 2
    parts = [
        (
            '<svg xmlns="http://www.w3.org/2000/svg" class="pprl-process" role="img" '
            f'viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" height="{height}" '
            'aria-labelledby="process-title process-desc">'
        ),
        f'<title id="process-title">The steps of a project, {_escaped(title)}</title>',
        f'<desc id="process-desc">{_escaped(desc)}</desc>',
        f"<style>\n{RULES}\n</style>",
        f'<rect class="backdrop" x="0" y="0" width="{WIDTH}" height="{height}"/>',
        _text(NUMBER_X, heading, "Step", kind="number-heading"),
    ]
    for role, x in LANE_X.items():
        own = " own" if role == highlight else ""
        parts.append(
            f'<g class="lane{own}" data-role="{role}">'
            f'<rect x="{x - HEADER_WIDTH // 2}" y="{HEADER_TOP}" '
            f'width="{HEADER_WIDTH}" height="{HEADER_HEIGHT}" rx="4"/>'
            f"{_text(x, heading, LANE_NAMES[role])}</g>"
        )
    parts.append('<g class="bands">')
    for n in range(1, len(steps()) + 1):
        shaded = "" if n % 2 else " shaded"
        parts.append(
            f'<rect class="band{shaded}" data-step="{n}" x="0" '
            f'y="{_n(row_top(n))}" width="{WIDTH}" height="{ROW}"/>'
        )
    parts += ["</g>", *_lifelines(highlight)]
    if not highlight:
        parts += _item_lines()
    faded = faded_steps(highlight) if highlight else set()
    for n, step in enumerate(steps(), 1):
        middle = row_top(n) + ROW / 2
        fade = " faded" if n in faded else ""
        parts += [
            f'<g class="row{fade}" data-step="{n}">',
            _text(NUMBER_X, middle, str(n), kind="number"),
        ]
        if step["kind"] == "transfer":
            parts += _transfer(n, step, highlight)
        else:
            parts += [_pill(role, step, middle, highlight) for role in step["roles"]]
        parts.append("</g>")
    if not highlight:
        parts += _item_marks()
    parts += [*_key(highlight), "</svg>"]
    return _coloured("\n".join(parts) + "\n", COLOURS[scheme])
