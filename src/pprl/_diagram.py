"""Draw the steps of a project, from process.yml, as an SVG diagram.

process.yml lists the steps of a project in order, and a step's number is
its place in the list. The diagram has one lane for each role (the
coordinator, each site participant, the link agent, the merge agent and the
recipient) and one row for each step, read from top to bottom:

- a pprl command is a pill with a dashed outline in each lane that runs it,
  and any other action a pill with a solid one;
- a transfer is an arrow from each role that sends to each role that
  receives, thick for a secure channel and thin for encrypted email, each
  in its own colour, with its text on the arrow, in a gap left in the line.
  A step with several arrows has one label, on all their lines, at the
  senders' end of the stretch they share. An arrow hops over each lane it
  passes that has no part in its step.

The README shows the diagram as a file of its own for each colour scheme,
``docs/process.svg`` (light) and ``docs/process-dark.svg``, and picks the
one for the reader's theme. A guide shows it inline, with its own role's
lane highlighted and every row that doesn't involve that role faded.
"""

import html
import re
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

from ._io import load_yaml

if TYPE_CHECKING:
    from collections.abc import Sequence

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

# The layout, in the view box's units.
WIDTH = 950
LANE_X = {"coordinator": 140, "site": 318, "link": 496, "merge": 674, "recipient": 852}
# The widest that any pill or label may be: the distance between two lanes.
LANE_WIDTH = 178
HEADER_WIDTH, HEADER_HEIGHT = 160, 32
HEADER_TOP = 2
ROWS_TOP = 42
ROW = 30
PILL_HEIGHT = 18
PILL_PADDING = 8
# The centre of the column of step numbers, under its heading
NUMBER_X = 28
KEY_HEIGHT = 38
FONT_SIZE = 11
# An estimate of the width of a character at FONT_SIZE, on the wide side.
CHAR_WIDTH = 0.6 * FONT_SIZE
# How far an arrow's line stops short of a lane, how far a shared label is
# from the senders' end of the arrows, and how far the arrows of a step
# with several keep from the top and bottom of its row.
ARROW_INSET = 3
LABEL_OFFSET = 14
LABEL_PADDING = 5
ARROWS_MARGIN = 5
# The length and half width of an arrowhead, the line's width, and the half
# width and height of the hop it makes over a lane it passes.
HEADS = {"email": (9, 3.5), "channel": (14, 8.5)}
STROKES = {"email": 2.25, "channel": 6.5}
HOPS = {"email": (7, 5), "channel": (12, 8)}
# The diagram's colours, light and dark. A guide's page defines them, and
# follows the reader's light or dark setting. A diagram that stands alone,
# as the README's do, is in one scheme, on a background of its own.
COLOURS = {
    "light": {
        "--text": "#1d1d1f",
        "--muted": "#5c5c66",
        "--background": "#ffffff",
        "--accent": "#2b5a9e",
        "--transfer": "#1f6aa5",
        "--email": "#2a7f62",
        "--command": "#7a3d99",
        "--command-fill": "#f3e9f8",
        "--shade": "#f0f0f4",
    },
    "dark": {
        "--text": "#e8e8ed",
        "--muted": "#a5a5b0",
        "--background": "#17171a",
        "--accent": "#8fb4ec",
        "--transfer": "#7fb2ea",
        "--email": "#72cfa9",
        "--command": "#d3a4f0",
        "--command-fill": "#33253d",
        "--shade": "#232329",
    },
}
_RULES = """\
.pprl-process { width: 100%; height: auto; max-width: 950px; }
.pprl-process text { font: 11px system-ui, sans-serif; fill: var(--text); }
.pprl-process .band.shaded { fill: var(--shade); }
.pprl-process .band { fill: none; }
.pprl-process .number, .pprl-process .number-heading {
  font-size: 12px; font-weight: 600; text-anchor: middle;
}
.pprl-process .lane rect { fill: none; stroke: var(--text); stroke-width: 1; }
.pprl-process .lane text { font-size: 12px; font-weight: 600; text-anchor: middle; }
.pprl-process .lane.own rect { fill: var(--accent); stroke-width: 3; }
.pprl-process .lane.own text { fill: var(--background); }
.pprl-process .lifeline { stroke: var(--muted); stroke-width: 1; }
.pprl-process .lifeline.own { stroke: var(--text); stroke-width: 3; }
.pprl-process .pill rect { fill: var(--background); stroke: var(--command); }
.pprl-process .pill rect { stroke-width: 1.5; }
.pprl-process .pill.command rect { fill: var(--command-fill); stroke-dasharray: 4 3; }
.pprl-process .pill text, .pprl-process .label { text-anchor: middle; }
.pprl-process .arrow line, .pprl-process .arrow path { stroke: var(--transfer); }
.pprl-process .arrow path { fill: none; }
.pprl-process .arrow polygon { fill: var(--transfer); }
.pprl-process .email line, .pprl-process .email path { stroke: var(--email); }
.pprl-process .email polygon { fill: var(--email); }
.pprl-process .faded { opacity: 0.2; }"""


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
    """Return the width of the gap that a transfer's label leaves in its lines."""
    return text_width(text) + 2 * LABEL_PADDING


def _e(value: object) -> str:
    return html.escape(str(value), quote=True)


def _n(value: float) -> str:
    """Format a coordinate, with no needless decimals."""
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _row_top(index: int) -> float:
    return ROWS_TOP + index * ROW


def _lanes_used(step: dict) -> set[str]:
    """Return the lanes that a step draws in or across."""
    if step["kind"] != "transfer":
        return set(step["roles"])
    xs = [LANE_X[r] for r in step["from"] + step["to"]]
    return {r for r, x in LANE_X.items() if min(xs) <= x <= max(xs)}


def passed_lanes(step: dict, sender: str, receiver: str) -> list[str]:
    """List the lanes that an arrow passes over, which have no part in its step.

    >>> tables = next(s for s in steps() if s["name"] == "tables")
    >>> passed_lanes(tables, "site", "merge")
    ['link']
    """
    low, high = sorted((LANE_X[sender], LANE_X[receiver]))
    return [
        role
        for role in ROLES
        if low < LANE_X[role] < high and role not in step_roles(step)
    ]


def _line(low: float, high: float, y: float, hops: Sequence[float], size: tuple) -> str:
    """Return the path of a line from ``low`` to ``high``, with a hop over each lane.

    A hop is a smooth hump, level where it meets the line, so that a thick
    line hops as cleanly as a thin one.
    """
    half, height = size
    top, quarter = y - height, half / 2

    def point(x: float, at: float) -> str:
        return f"{_n(x)} {_n(at)}"

    d = [f"M {point(low, y)}"]
    for x in sorted(h for h in hops if low < h < high):
        d += [
            f"L {point(x - half, y)}",
            f"C {point(x - quarter, y)} {point(x - quarter, top)} {point(x, top)}",
            f"C {point(x + quarter, top)} {point(x + quarter, y)} {point(x + half, y)}",
        ]
    d.append(f"L {point(high, y)}")
    return " ".join(d)


def _pill(role: str, text: str, kind: str, top: float) -> str:
    width = pill_width(text)
    x = LANE_X[role]
    return (
        f'<g class="pill {kind}" data-role="{role}">'
        f'<rect x="{_n(x - width / 2)}" y="{_n(top + (ROW - PILL_HEIGHT) / 2)}" '
        f'width="{_n(width)}" height="{PILL_HEIGHT}" rx="{PILL_HEIGHT / 2:g}"/>'
        f'<text x="{x}" y="{_n(top + ROW / 2 + 4)}">{_e(text)}</text></g>'
    )


def _transfer(step: dict, top: float, highlight: str | None = None) -> list[str]:
    """Draw a transfer's arrows and its one label.

    With ``highlight``, each arrow that neither starts nor ends at its lane
    is faded.

    The arrows are spread evenly down the row, with the arrow at the
    rightmost lane on top when they run right to left, and at the leftmost
    when they run left to right. A single arrow's label is in
    the gap next to its receiver's lane, even if the arrow passes over
    other lanes.
    """
    method = step["method"]
    pairs = sorted(
        ((f, t) for f in step["from"] for t in step["to"]),
        key=lambda pair: abs(LANE_X[pair[1]] - LANE_X[pair[0]]),
    )
    if LANE_X[pairs[0][1]] < LANE_X[pairs[0][0]]:
        pairs.reverse()
    if len(pairs) == 1:
        ys = [top + ROW / 2]
    else:
        first, last = top + ARROWS_MARGIN, top + ROW - ARROWS_MARGIN
        spacing = (last - first) / (len(pairs) - 1)
        ys = [first + n * spacing for n in range(len(pairs))]
    direction = 1 if LANE_X[pairs[0][1]] > LANE_X[pairs[0][0]] else -1
    half = label_gap(step["text"]) / 2
    if len(pairs) == 1:
        middle = LANE_X[pairs[0][1]] - direction * LANE_WIDTH / 2
    else:
        spans = [sorted((LANE_X[f], LANE_X[t])) for f, t in pairs]
        shared = (max(s[0] for s in spans), min(s[1] for s in spans))
        start = shared[0] if direction == 1 else shared[1]
        middle = start + direction * (LABEL_OFFSET + half)
    length, width = HEADS[method]
    stroke = STROKES[method]
    parts = []
    for (sender, receiver), y in zip(pairs, ys, strict=True):
        start = LANE_X[sender] + direction * ARROW_INSET
        tip = LANE_X[receiver] - direction * ARROW_INSET
        end = tip - direction * length
        low, high = sorted((start, end))
        hops = [LANE_X[role] for role in passed_lanes(step, sender, receiver)]
        paths = "".join(
            f'<path d="{_line(a, b, y, hops, HOPS[method])}" '
            f'stroke-width="{stroke:g}"/>'
            for a, b in ((low, middle - half), (middle + half, high))
        )
        head = f"{_n(tip)},{_n(y)} {_n(end)},{_n(y - width)} {_n(end)},{_n(y + width)}"
        fade = " faded" if highlight and highlight not in (sender, receiver) else ""
        parts.append(
            f'<g class="arrow {method}{fade}" data-from="{sender}" '
            f'data-to="{receiver}">{paths}<polygon points="{head}"/></g>'
        )
    label = f'x="{_n(middle)}" y="{_n(top + ROW / 2 + 4)}"'
    parts.append(f'<text class="label" {label}>{_e(step["text"])}</text>')
    return parts


def _description(number: int, step: dict) -> str:
    """Describe a step in words, numbered as drawn."""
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
    return f"{number}. {text}."


def _lifelines(highlight: str | None, rows_bottom: float) -> list[str]:
    """Draw each lane's line down, broken where a pill sits on it."""
    parts = []
    for role, x in LANE_X.items():
        own = " own" if role == highlight else ""
        top = HEADER_TOP + HEADER_HEIGHT
        for index, step in enumerate(steps()):
            if step["kind"] != "transfer" and role in step["roles"]:
                row_top = _row_top(index)
                bottom = row_top + (ROW - PILL_HEIGHT) / 2
                parts.append(
                    f'<line class="lifeline{own}" data-role="{role}" x1="{x}" '
                    f'y1="{_n(top)}" x2="{x}" y2="{_n(bottom)}"/>'
                )
                top = bottom + PILL_HEIGHT
        parts.append(
            f'<line class="lifeline{own}" data-role="{role}" x1="{x}" '
            f'y1="{_n(top)}" x2="{x}" y2="{_n(rows_bottom)}"/>'
        )
    return parts


def _key(top: float) -> list[str]:
    """Draw the key: secure channel, encrypted email, pprl command and other action."""
    y = top + KEY_HEIGHT / 2
    parts = []
    for n, (kind, name) in enumerate(
        (
            ("channel", "Secure channel"),
            ("email", "Encrypted email"),
            ("command", "pprl command"),
            ("action", "Other action"),
        )
    ):
        x = 40 + n * 160
        if kind in METHODS:
            sample = (
                f'<g class="arrow {kind}"><line x1="{x}" y1="{_n(y)}" x2="{x + 28}" '
                f'y2="{_n(y)}" stroke-width="{STROKES[kind]:g}"/></g>'
            )
        else:
            sample = (
                f'<g class="pill {kind}"><rect x="{x}" y="{_n(y - 7)}" width="28" '
                f'height="14" rx="7"/></g>'
            )
        parts.append(f'{sample}<text x="{x + 36}" y="{_n(y + 4)}">{_e(name)}</text>')
    return ['<g class="key">', *parts, "</g>"]


def _style(scheme: str | None) -> str:
    """Return the diagram's style, in ``scheme``'s colours if it stands alone.

    A diagram that stands alone has each colour written in place of its
    variable, since some viewers, such as those built on librsvg, don't
    read CSS variables. A guide's diagram (``scheme`` None) uses the
    variables, which its page defines.
    """
    if scheme is None:
        return _RULES
    rules = ".pprl-process .backdrop { fill: var(--background); }\n" + _RULES
    colours = COLOURS[scheme]
    return re.sub(r"var\((--[a-z-]+)\)", lambda m: colours[m.group(1)], rules)


def faded_steps(highlight: str | None) -> set[int]:
    """Return the numbers of the steps a role's diagram fades.

    These are the steps that don't involve the role. In a step that does,
    ``draw`` fades the arrows that don't.

    >>> sorted(faded_steps("coordinator"))[:4]
    [5, 10, 11, 12]
    >>> faded_steps(None)
    set()
    """
    if highlight is None:
        return set()
    return {
        number
        for number, step in enumerate(steps(), 1)
        if highlight not in step_roles(step)
    }


def draw(
    highlight: str | None = None, *, standalone: bool = False, scheme: str = "light"
) -> str:
    """Draw the process as SVG, with ``highlight``'s lane highlighted.

    A ``standalone`` diagram is a file of its own, in the colours of
    ``scheme`` (light or dark), on a background of its own.
    """
    all_steps = steps()
    faded = faded_steps(highlight)
    rows_bottom = _row_top(len(all_steps))
    height = rows_bottom + KEY_HEIGHT
    size = f' width="{WIDTH}" height="{_n(height)}"' if standalone else ""
    title = "The steps of a project"
    if highlight:
        title += f", with the {LANE_NAMES[highlight].lower()}'s steps highlighted"
    desc = "\n".join(_description(n, s) for n, s in enumerate(all_steps, 1))
    parts = [
        (
            '<svg xmlns="http://www.w3.org/2000/svg" class="pprl-process" role="img" '
            f'viewBox="0 0 {WIDTH} {_n(height)}"{size} '
            'aria-labelledby="process-title process-desc">'
        ),
        f'<title id="process-title">{_e(title)}</title>',
        f'<desc id="process-desc">{_e(desc)}</desc>',
        f"<style>\n{_style(scheme if standalone else None)}\n</style>",
    ]
    if standalone:
        parts.append(
            f'<rect class="backdrop" x="0" y="0" width="{WIDTH}" '
            f'height="{_n(height)}"/>'
        )
    parts.append(
        f'<text class="number-heading" x="{NUMBER_X}" '
        f'y="{HEADER_TOP + HEADER_HEIGHT // 2 + 4}">Step</text>'
    )
    for role, x in LANE_X.items():
        own = " own" if role == highlight else ""
        parts.append(
            f'<g class="lane{own}" data-role="{role}">'
            f'<rect x="{x - HEADER_WIDTH // 2}" y="{HEADER_TOP}" '
            f'width="{HEADER_WIDTH}" height="{HEADER_HEIGHT}" rx="4"/>'
            f'<text x="{x}" y="{HEADER_TOP + HEADER_HEIGHT // 2 + 4}">'
            f"{_e(LANE_NAMES[role])}</text></g>"
        )
    parts.append('<g class="bands">')
    for index in range(len(all_steps)):
        shaded = " shaded" if index % 2 else ""
        parts.append(
            f'<rect class="band{shaded}" data-step="{index + 1}" x="0" '
            f'y="{_n(_row_top(index))}" width="{WIDTH}" height="{ROW}"/>'
        )
    parts.append("</g>")
    parts += _lifelines(highlight, rows_bottom)
    for index, step in enumerate(all_steps):
        number = index + 1
        top = _row_top(index)
        fade = " faded" if number in faded else ""
        parts.append(f'<g class="row{fade}" data-step="{number}">')
        parts.append(
            f'<text class="number" x="{NUMBER_X}" y="{_n(top + ROW / 2 + 4)}">'
            f"{number}</text>"
        )
        if step["kind"] == "transfer":
            parts += _transfer(step, top, None if fade else highlight)
        else:
            parts += [_pill(r, step["text"], step["kind"], top) for r in step["roles"]]
        parts.append("</g>")
    parts += _key(rows_bottom)
    parts.append("</svg>")
    return "\n".join(parts) + "\n"
