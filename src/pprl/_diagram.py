"""Draw the steps of a project, from process.yml, as an SVG diagram.

process.yml lists the steps of a project in order, and a step's number is
its place in the list. The diagram has one lane for each role (the
coordinator, each site participant and the integration agent) and one row
for each step, read from top to bottom:

- a pprl command is a pill with a dashed outline in each lane that runs it,
  and any other action a pill with a solid one;
- a transfer is an arrow from each role that sends to each role that
  receives, thick for a channel and thin for email, with its text on the
  arrow, in a gap left in the line. A step with two arrows has one label,
  on both lines, at the senders' end of the stretch they share.

The README shows the diagram as a file of its own, ``docs/process.svg``. A
guide shows it inline, with its own role's lane highlighted and every row
that doesn't involve that role faded.
"""

import html
from functools import cache
from pathlib import Path

from ._io import load_yaml

PROCESS_FILE = Path(__file__).parent / "process.yml"
ROLES = ("coordinator", "site", "integration")
KINDS = ("command", "action", "transfer")
METHODS = ("email", "channel")
# How each lane is headed, and how a step's description names its role.
LANE_NAMES = {
    "coordinator": "Coordinator",
    "site": "Site participant",
    "integration": "Integration agent",
}
ROLE_WORDS = {
    "coordinator": "the coordinator",
    "site": "each site participant",
    "integration": "the integration agent",
}
METHOD_WORDS = {"email": "by email", "channel": "through the pair's channel"}

# The layout, in the view box's units.
WIDTH = 680
LANE_X = {"coordinator": 110, "site": 340, "integration": 570}
# The widest that any pill or label may be: the distance between two lanes.
LANE_WIDTH = 230
HEADER_WIDTH, HEADER_HEIGHT = 160, 32
HEADER_TOP = 2
ROWS_TOP = 42
ROW = 24
PILL_HEIGHT = 18
PILL_PADDING = 8
NUMBER_X = 20
BRACKET_LEFT = 26
KEY_HEIGHT = 38
FONT_SIZE = 11
# An estimate of the width of a character at FONT_SIZE, on the wide side.
CHAR_WIDTH = 0.6 * FONT_SIZE
# How far an arrow's line stops short of a lane, and how far a shared label
# is from the senders' end of the arrows.
ARROW_INSET = 3
LABEL_OFFSET = 14
LABEL_PADDING = 5
# The length and half width of an arrowhead, and the line's width.
HEADS = {"email": (8, 4), "channel": (11, 6.5)}
STROKES = {"email": 1.5, "channel": 4}
# The diagram's colours, light and dark. A guide's page defines them, and
# the README's file defines them for itself.
COLOURS = {
    "light": {
        "--text": "#1d1d1f",
        "--muted": "#5c5c66",
        "--background": "#ffffff",
        "--accent": "#2b5a9e",
        "--transfer": "#1f6aa5",
        "--command": "#7a3d99",
        "--shade": "#f0f0f4",
    },
    "dark": {
        "--text": "#e8e8ed",
        "--muted": "#a5a5b0",
        "--background": "#17171a",
        "--accent": "#8fb4ec",
        "--transfer": "#7fb2ea",
        "--command": "#d3a4f0",
        "--shade": "#232329",
    },
}
_RULES = """\
.pprl-process { width: 100%; height: auto; max-width: 680px; }
.pprl-process text { font: 11px system-ui, sans-serif; fill: var(--text); }
.pprl-process .band.shaded { fill: var(--shade); }
.pprl-process .band { fill: none; }
.pprl-process .number { fill: var(--muted); text-anchor: end; }
.pprl-process .bracket-name { fill: var(--muted); font-style: italic; }
.pprl-process .lane rect { fill: none; stroke: var(--text); stroke-width: 1; }
.pprl-process .lane text { font-size: 12px; font-weight: 600; text-anchor: middle; }
.pprl-process .lane.own rect { fill: var(--accent); stroke-width: 3; }
.pprl-process .lane.own text { fill: var(--background); }
.pprl-process .lifeline { stroke: var(--muted); stroke-width: 1; }
.pprl-process .lifeline.own { stroke: var(--text); stroke-width: 3; }
.pprl-process .pill rect { fill: none; stroke: var(--command); stroke-width: 1.5; }
.pprl-process .pill.command rect { stroke-dasharray: 4 3; }
.pprl-process .pill text, .pprl-process .label, .pprl-process .bracket-name {
  text-anchor: middle;
}
.pprl-process .arrow line { stroke: var(--transfer); }
.pprl-process .arrow polygon { fill: var(--transfer); }
.pprl-process .bracket {
  fill: none; stroke: var(--muted); stroke-width: 1; stroke-dasharray: 6 4;
}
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
    ['coordinator', 'site', 'integration']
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


def _pill(role: str, text: str, kind: str, top: float) -> str:
    width = pill_width(text)
    x = LANE_X[role]
    return (
        f'<g class="pill {kind}" data-role="{role}">'
        f'<rect x="{_n(x - width / 2)}" y="{_n(top + (ROW - PILL_HEIGHT) / 2)}" '
        f'width="{_n(width)}" height="{PILL_HEIGHT}" rx="{PILL_HEIGHT / 2:g}"/>'
        f'<text x="{x}" y="{_n(top + ROW / 2 + 4)}">{_e(text)}</text></g>'
    )


def _transfer(step: dict, top: float) -> list[str]:
    """Draw a transfer's arrows, shortest first, and its one label."""
    method = step["method"]
    pairs = sorted(
        ((f, t) for f in step["from"] for t in step["to"]),
        key=lambda pair: abs(LANE_X[pair[1]] - LANE_X[pair[0]]),
    )
    ys = [top + ROW / 2] if len(pairs) == 1 else [top + 7, top + ROW - 7]
    spans = [sorted((LANE_X[f], LANE_X[t])) for f, t in pairs]
    shared = (max(s[0] for s in spans), min(s[1] for s in spans))
    direction = 1 if LANE_X[pairs[0][1]] > LANE_X[pairs[0][0]] else -1
    half = label_gap(step["text"]) / 2
    if len(pairs) == 1:
        if shared[1] - shared[0] > LANE_WIDTH:
            # Across the site's lane: over the gap between the site and the agent
            middle = (LANE_X["site"] + LANE_X["integration"]) / 2
        else:
            middle = sum(shared) / 2
    else:
        start = shared[0] if direction == 1 else shared[1]
        middle = start + direction * (LABEL_OFFSET + half)
    gap = (middle - half, middle + half)
    length, width = HEADS[method]
    parts = []
    for (sender, receiver), y in zip(pairs, ys, strict=True):
        start = LANE_X[sender] + direction * ARROW_INSET
        tip = LANE_X[receiver] - direction * ARROW_INSET
        end = tip - direction * length
        low, high = sorted((start, end))
        lines = "".join(
            f'<line x1="{_n(a)}" y1="{_n(y)}" x2="{_n(b)}" y2="{_n(y)}" '
            f'stroke-width="{STROKES[method]:g}"/>'
            for a, b in ((low, gap[0]), (gap[1], high))
        )
        head = f"{_n(tip)},{_n(y)} {_n(end)},{_n(y - width)} {_n(end)},{_n(y + width)}"
        parts.append(
            f'<g class="arrow {method}" data-from="{sender}" data-to="{receiver}">'
            f'{lines}<polygon points="{head}"/></g>'
        )
    parts.append(
        f'<text class="label" x="{_n(middle)}" y="{_n(top + ROW / 2 + 4)}">'
        f"{_e(step['text'])}</text>"
    )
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
    if step.get("recipients_only"):
        text += " (recipient sites only)"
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


def _bracket(faded: set[int]) -> list[str]:
    """Draw the dashed box around the recipient-only steps, named in the agent's lane.

    The name goes on the first of its rows after the first where the
    agent's lane is empty.
    """
    rows = [i for i, s in enumerate(steps()) if s.get("recipients_only")]
    if not rows:
        return []
    top, bottom = _row_top(rows[0]), _row_top(rows[-1]) + ROW
    named = next(i for i in rows[1:] if "integration" not in _lanes_used(steps()[i]))
    fade = ' class="faded"' if set(rows) <= faded else ""
    return [
        (
            f"<g{fade}>"
            f'<rect class="bracket" x="{BRACKET_LEFT}" y="{_n(top + 1)}" '
            f'width="{WIDTH - BRACKET_LEFT - 4}" height="{_n(bottom - top - 2)}" '
            'rx="6"/>'
            f'<text class="bracket-name" x="{LANE_X["integration"]}" '
            f'y="{_n(_row_top(named) + ROW / 2 + 4)}">Recipient sites only</text></g>'
        )
    ]


def _key(top: float) -> list[str]:
    """Draw the key: channel, email, pprl command and other action."""
    y = top + KEY_HEIGHT / 2
    parts = []
    for n, (kind, name) in enumerate(
        (
            ("channel", "Channel"),
            ("email", "Email"),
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


def _style(*, standalone: bool) -> str:
    """Return the diagram's style, with its colours if it stands alone."""
    if not standalone:
        return _RULES

    def variables(scheme: str) -> str:
        return " ".join(f"{k}: {v};" for k, v in COLOURS[scheme].items())

    return (
        f"svg {{ {variables('light')} }}\n"
        "@media (prefers-color-scheme: dark) {\n"
        f"  svg {{ {variables('dark')} }}\n"
        "}\n" + _RULES
    )


def faded_steps(highlight: str | None, *, recipient: bool = True) -> set[int]:
    """Return the numbers of the steps a role's diagram fades.

    These are the steps that don't involve the role, and in a site that
    isn't a recipient, the recipient-only steps too.

    >>> sorted(faded_steps("coordinator"))[:4]
    [5, 9, 10, 11]
    >>> faded_steps(None)
    set()
    """
    if highlight is None:
        return set()
    return {
        number
        for number, step in enumerate(steps(), 1)
        if highlight not in step_roles(step)
        or (highlight == "site" and not recipient and step.get("recipients_only"))
    }


def draw(
    highlight: str | None = None, *, recipient: bool = True, standalone: bool = False
) -> str:
    """Draw the process as SVG, with ``highlight``'s lane highlighted.

    ``recipient`` says whether a site is a recipient: if not, a site's
    diagram fades the recipient-only steps too. A ``standalone`` diagram is
    a file of its own, with its colours, light and dark.
    """
    all_steps = steps()
    faded = faded_steps(highlight, recipient=recipient)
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
        f"<style>\n{_style(standalone=standalone)}\n</style>",
    ]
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
    parts += _bracket({n - 1 for n in faded})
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
            parts += _transfer(step, top)
        else:
            parts += [_pill(r, step["text"], step["kind"], top) for r in step["roles"]]
        parts.append("</g>")
    parts += _key(rows_bottom)
    parts.append("</svg>")
    return "\n".join(parts) + "\n"
