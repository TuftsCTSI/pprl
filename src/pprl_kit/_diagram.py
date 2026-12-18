"""Draw the steps of a project as SVG diagrams.

A project's protocol lists its steps in order, and a step's number is
its place in the list. A diagram has one lane for each participant and one
row for each step, read from top to bottom. The coordinator's lane comes
first, then each site's, then the link agent's, the merge agent's and the
recipient's. Each site's lane is headed by the site's name, on a card of a
stack that shows every name, under one heading for them all. A participant
who holds several roles has one lane, in the place of the first, headed
with each of their roles. A site whose participant is the coordinator is in
the coordinator's lane, and not in the stack. A heading too long for its box
is set on two lines, and the box is widened if a line is still too long.

A pprl command is a pill with a solid outline in each lane that runs it, and
any other action a pill with a dashed one. A step that every site does is
one pill across the sites' lanes, since nothing passes between them. A
transfer is an arrow from each participant who sends to each who receives,
and no two share an arrow: for a secure channel, wide ones stacked as one,
with one text inside, and for encrypted email, thin ones with one text on
them all, at the senders' end. Wherever an arrow passes over a lane, the
lane's line is broken. Every row is as tall as the others.

Each guide's diagram is for one participant, its reader. Their lane is
highlighted, every row they take no part in is faded, and in the other rows,
so is every other participant's arrow and pill, except the one pill of the
sites for a site's reader.

The README's is for developers and reviewers. It highlights no one, and
adds each potentially sensitive item as a coloured line, like a line on a
metro map. The lines are drawn for the first site alone, since every site's
are the same, and all of them would be too many to follow:

- a line starts at a ring, under the pill of the step that makes the item,
  and beside it is the item's name;
- it runs down the lane of each participant who can read the item, behind
  the pills of their steps;
- it crosses to another lane with the file that carries it, along the
  file's arrow, or just under it if the arrow is thin. If the sender can still read
  the item, the line also runs on down the sender's lane. If not, as when
  the file is locked to its receiver and the sender has no other copy, the
  line leaves that lane;
- it ends at a bar, on the pill of the step that deletes it.

It is drawn once for each colour scheme, light and dark, and the README picks
the one for the reader's theme.
"""

import html
import re
from functools import cached_property
from itertools import pairwise
from typing import TYPE_CHECKING

from ._shared import Role, ordered_roles

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from ._process import Protocol, Step

# How each lane but a site's is headed, the heading over the sites' lanes, and
# how a step's description names each role.
LANE_NAMES = {
    "coordinator": "Coordinator",
    "link": "Link agent",
    "merge": "Merge agent",
    "recipient": "Recipient",
}
SITES_HEADING = "Site participants"
# The words that end an agent's lane name, said once for agents side by side.
_AGENT = " agent"


def lane_label(roles: Iterable[str], site: str | None = None) -> str:
    """Name the lane of a participant who holds ``roles``, as the diagram heads it.

    Each role is named in Role's order, a site's by the site's name.

    >>> lane_label(["recipient", "merge"]), lane_label(["coordinator", "site"], "a")
    ('Merge agent / Recipient', 'Coordinator / a')
    >>> lane_label(["link", "merge"]), lane_label(["site"], "site_a")
    ('Link / Merge agent', 'site_a')
    """
    names = [
        str(site) if role == Role.SITE else LANE_NAMES[role]
        for role in ordered_roles(roles)
    ]
    shortened = [
        name.removesuffix(_AGENT) if after.endswith(_AGENT) else name
        for name, after in pairwise([*names, ""])
    ]
    return " / ".join(shortened)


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


# How far right of the middle of each lane a sensitive item's line runs, in the
# lanes of the roles that can read it. The items are the data itself, and not
# the files that carry it, which have their steps' names.
ITEM_LANES: dict[str, dict[str, int]] = {
    "secret": {"coordinator": 0, "site": -6},
    "clinical rows": {"site": 6, "merge": -6},
    "identifiers": {"site": 0},
    "hashes": {"site": 18, "link": 0},
    "group ids": {"link": 0, "site": 12},
    "person keys": {"site": 18, "merge": 0},
    "merged tables": {"merge": 12, "recipient": 0},
}
# The furthest that an item's line is from the middle of a lane
ITEM_REACH = max(abs(x) for lanes in ITEM_LANES.values() for x in lanes.values())


# The layout, in the view box's units.
# The least width, which the key needs
KEY_WIDTH = 950
# The middle of the first lane, and the least distance between the middles of
# two lanes, unless both are sites', and between their headers
FIRST_LANE = 140
LANE_GAP = 178
HEADER_GAP = 18
# How far apart the sites' lanes are, and how far down each site's card is
# from the one before, which leaves its name showing
SITE_GAP = 32
STAGGER = 14
HEADER_WIDTH, HEADER_HEIGHT = 160, 32
SITE_CARD_HEIGHT = 24
HEADER_TOP = 2
# The height of the sites' heading, above their cards
HEADING_HEIGHT = 16
# How far a header's text is from its card's sides, at least, and how far
# apart the middles of a header's two lines are
CARD_PADDING = 10
HEADER_LEADING = 13
# How far the rows start below the headers
ROWS_GAP = 8
# The height of every row, unless a project has so many sites that its arrows
# need more
ROW = 40
KEY_HEIGHT = 40
PILL_HEIGHT = 18
PILL_PADDING = 8
# How far a pill across the sites' lanes reaches past the outer two
PILL_REACH = 20
# The centre of the column of step numbers, under its heading
NUMBER_X = 28
FONT_SIZE = 11
# An estimate of the width of a character at FONT_SIZE, on the wide side, and
# of one in the bold text of headers and wide arrows.
CHAR_WIDTH = 0.6 * FONT_SIZE
BOLD_CHAR_WIDTH = 0.66 * 12
LABEL_PADDING = 5
# How far below the middle of a line of text its baseline is
BASELINE = 4

# How far a lane, or its outermost line, is from a wide arrow beside it, and
# from a thin one
WIDE_MARGIN = 8
THIN_MARGIN = 4
ARROW_HEIGHT = 30
# How far above the one in front each wide arrow of a stack is
STACK_STEP = 4
# In a wide arrow, how far above its middle its label is, how far below it the
# items' lines are, and how far apart they are
LABEL_RISE = 7
LINES_DROP = 6
ITEM_GAP = 5
# How far apart the thin arrows of a row are, at most and at least, how far
# the top one is from the bottom one at most, if there are no more than fit,
# how wide they are, and how far below one an item's line is
THIN_GAP = 10
MIN_THIN_GAP = 5
THIN_SPAN = 26
THIN = 3
UNDER = 6
# The length of an arrowhead, and how far it sticks out on each side
WIDE_HEAD = (13, 5)
THIN_HEAD = (10, 4.5)
# How far a lane's line is broken above and below a thin arrow that passes it
THIN_BREAK = 5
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
.pprl-process { width: 100%; height: auto; }
.pprl-process text { font: 11px system-ui, sans-serif; fill: var(--text); }
.pprl-process .band.shaded { fill: var(--shade); }
.pprl-process .band { fill: none; }
.pprl-process .number, .pprl-process .number-heading {
  font-size: 12px; font-weight: 600; text-anchor: middle;
}
.pprl-process .sites-heading {
  font-size: 12px; font-weight: 600; text-anchor: middle;
}
.pprl-process .lane rect {
  fill: var(--background); stroke: var(--text); stroke-width: 1;
}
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
.pprl-process .channel polygon {
  fill: var(--transfer); stroke: var(--background); stroke-width: 1.5;
}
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


def header_lines(label: str) -> list[str]:
    """Split a lane's heading into the lines that its box shows: one, or two.

    A heading too wide for HEADER_WIDTH is split after the " /" that leaves
    the longer of its two lines shortest.

    >>> header_lines("Recipient"), header_lines("Merge agent / Recipient")
    (['Recipient'], ['Merge agent /', 'Recipient'])
    """
    if bold_width(label) + 2 * CARD_PADDING <= HEADER_WIDTH or " / " not in label:
        return [label]
    parts = label.split(" / ")
    splits = [
        [" / ".join(parts[:n]) + " /", " / ".join(parts[n:])]
        for n in range(1, len(parts))
    ]
    return min(splits, key=lambda lines: max(map(len, lines)))


def header_width(label: str) -> float:
    """Return the width of the box that holds a lane's heading, ``label``."""
    widest = max(bold_width(line) for line in header_lines(label))
    return max(HEADER_WIDTH, widest + 2 * CARD_PADDING)


def text_width(text: str) -> float:
    """Estimate how wide a text is drawn, at the diagram's font size."""
    return len(text) * CHAR_WIDTH


def bold_width(text: str) -> float:
    """Estimate how wide a header's or a wide arrow's text is drawn."""
    return len(text) * BOLD_CHAR_WIDTH


def pill_width(text: str) -> float:
    """Return the width of the pill that holds ``text``."""
    return text_width(text) + 2 * PILL_PADDING


def label_gap(text: str) -> float:
    """Return the width of the background that a transfer's label has."""
    return text_width(text) + 2 * LABEL_PADDING


def wide_length(text: str) -> float:
    """Return how far apart two lanes must be for a wide arrow labelled ``text``.

    The label fits between the head and the lanes' lines.
    """
    return (
        bold_width(text)
        + 2 * LABEL_PADDING
        + WIDE_HEAD[0]
        + 2 * (WIDE_MARGIN + ITEM_REACH)
    )


def description(step: Step) -> str:
    """Describe a step in words."""
    if step.method:
        senders = " and ".join(ROLE_WORDS[r] for r in step.senders)
        receivers = " and ".join(ROLE_WORDS[r] for r in step.receivers)
        text = (
            f"{step.text}, {METHOD_WORDS[step.method]}, from {senders} to {receivers}"
        )
    else:
        who = " and ".join(ROLE_WORDS[r] for r in step.roles)
        text = f"{who[0].upper()}{who[1:]}: {step.text}"
    return f"{text}."


def _escaped(value: object) -> str:
    return html.escape(str(value), quote=True)


def _n(value: float) -> str:
    """Format a coordinate, with no needless decimals."""
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _text(x: float, y: float, text: str, *, kind: str = "", colour: str = "") -> str:
    """Draw a text whose middle is ``y`` down, of a class and in a colour if given."""
    kind = f'class="{kind}" ' if kind else ""
    style = f' style="fill: {colour}"' if colour else ""
    return (
        f'<text {kind}x="{_n(x)}" y="{_n(y + BASELINE)}"{style}>{_escaped(text)}</text>'
    )


def _polygon(*points: tuple[float, float]) -> str:
    return f'<polygon points="{" ".join(f"{_n(x)},{_n(y)}" for x, y in points)}"/>'


def _thin(start: float, tip: float, y: float, half: float = THIN_HEAD[1]) -> str:
    """Draw a thin arrow, with a head ``half`` as high on each side."""
    length = THIN_HEAD[0]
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


def _pill_sample(kind: str, x: float, y: float) -> str:
    """Draw the key's pill for a kind of step."""
    return (
        f'<g class="pill {kind}"><rect x="{x}" y="{_n(y - 7)}" width="28" '
        f'height="14" rx="7"/></g>'
    )


def _thin_gap(step: Step) -> float:
    """Return how far apart a transfer's thin arrows are."""
    more = len(step.sends) - 1
    return max(MIN_THIN_GAP, min(THIN_GAP, THIN_SPAN / more)) if more else 0


def _row_height(protocol: Protocol) -> float:
    """Return the height of every row: enough for the arrows of each."""
    needed = [ROW]
    for step in protocol.steps:
        if step.method == "channel":
            needed.append(ROW + (len(step.sends) - 1) * STACK_STEP)
        elif step.method == "email":
            span = (len(step.sends) - 1) * _thin_gap(step)
            needed.append(span + ROW - THIN_SPAN)
    return max(needed)


def _holds(step: Step, receiver: str) -> list[str]:
    """List the items that a step sends ``receiver``'s role, rightmost line first."""
    items = step.carries.get(receiver, ())
    return sorted(items, key=lambda name: -ITEM_LANES[name][receiver])


def _made(protocol: Protocol, name: str) -> Step:
    """Return the step that makes an item."""
    [made] = [step for step in protocol.steps if name in step.makes]
    return made


def _kept(protocol: Protocol, name: str) -> bool:
    """Tell whether an item is sent to someone and its sender can still read it."""
    return any(name in step.keeps for step in protocol.steps)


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


def _described(step: Step) -> str:
    """Describe a step in words, with the items it makes, or that its files hold."""
    sentences = [description(step), *(f"Makes the {name}." for name in step.makes)]
    for receiver in step.carries:
        items = ", the ".join(_holds(step, receiver))
        sentences.append(f"To {ROLE_WORDS[receiver]}: the {items}.")
    return " ".join(sentences)


def _coloured(svg: str, colours: Mapping[str, str]) -> str:
    """Write each colour in place of its variable in ``svg``.

    Some viewers, such as those built on librsvg, don't read CSS variables.
    """
    return re.sub(r"var\((--[a-z-]+)\)", lambda m: colours[m.group(1)], svg)


# An arrow of a transfer: its sender, its receiver, and how far down it is
Arrow = tuple[str, str, float]


class _Drawing:
    """The diagram of a protocol: where each of its parts goes, and how it is drawn.

    Lanes are the participants', by what the protocol calls them, and so is
    ``highlight``, the reader's, if any.
    """

    def __init__(self, protocol: Protocol, highlight: str | None) -> None:
        self.protocol = protocol
        self.highlight = highlight
        # The sites in the stack of cards: all but the coordinator's
        self.sites = [
            person
            for person, who in protocol.participants.items()
            if Role.SITE in who.roles and Role.COORDINATOR not in who.roles
        ]
        self.labels = {
            person: lane_label(who.roles, who.site)
            for person, who in protocol.participants.items()
        }
        self.card_width = max(
            2 * SITE_GAP, *(bold_width(s) + 2 * CARD_PADDING for s in self.sites)
        )
        self.x = self._lanes()
        self.width = max(
            KEY_WIDTH,
            *(x + self._half(person) + HEADER_GAP for person, x in self.x.items()),
        )
        self.cards_top = HEADER_TOP + HEADING_HEIGHT
        cards_bottom = (
            self.cards_top + (len(self.sites) - 1) * STAGGER + SITE_CARD_HEIGHT
        )
        self.headers_top = max(HEADER_TOP, cards_bottom - HEADER_HEIGHT)
        self.rows_top = self.headers_top + HEADER_HEIGHT + ROWS_GAP
        self.row = _row_height(protocol)
        self.bottom = self.rows_top + len(protocol.steps) * self.row
        self.arrows = {
            step.number: self._place_arrows(step)
            for step in protocol.steps
            if step.method
        }

    # The layout

    def _half(self, person: str) -> float:
        """Return half the width of a participant's header."""
        if person in self.sites:
            return self.card_width / 2
        return header_width(self.labels[person]) / 2

    def _lanes(self) -> dict[str, float]:
        """Place each lane's middle, from left to right.

        Lanes are far enough apart for their headers, and for the label of
        every wide arrow between them.
        """
        wide = [
            (sender, receiver, step.text)
            for step in self.protocol.steps
            if step.method == "channel"
            for sender, receiver in step.sends
        ]
        placed: dict[str, float] = {}
        before = None
        for person in self.protocol.participants:
            if before is None:
                x = FIRST_LANE
            elif person in self.sites and before in self.sites:
                x = placed[before] + SITE_GAP
            else:
                apart = self._half(before) + HEADER_GAP + self._half(person)
                x = placed[before] + max(LANE_GAP, apart)
            for sender, receiver, text in wide:
                other = {sender: receiver, receiver: sender}.get(person)
                if other in placed:
                    x = max(x, placed[other] + wide_length(text))
            placed[person], before = x, person
        return placed

    def _top(self, step: Step) -> float:
        """Return the top of a step's row."""
        return self.rows_top + (step.number - 1) * self.row

    def _middle(self, step: Step) -> float:
        """Return the middle of a step's row."""
        return self._top(step) + self.row / 2

    def _place_arrows(self, step: Step) -> list[Arrow]:
        """Return each arrow of a transfer, from the top of its row down.

        Wide arrows are stacked like cards, each a little above the one in
        front, and the longest, which carries any items, in front at the
        bottom. Thin ones have the longest on top if they run right, and at
        the bottom if they run left, so that no item's line under one crosses
        another. Either way, every lane that arrows pass over has them
        together, on the far side of its own.
        """
        if step.method == "channel":
            pairs = sorted(
                step.sends, key=lambda pair: abs(self.x[pair[0]] - self.x[pair[1]])
            )
            gap = STACK_STEP
        else:
            pairs = sorted(
                step.sends, key=lambda pair: self.x[pair[0]] - self.x[pair[1]]
            )
            gap = _thin_gap(step)
        top = self._middle(step) - (len(pairs) - 1) * gap / 2
        return [(*pair, top + n * gap) for n, pair in enumerate(pairs)]

    def _person(self, role: str) -> str:
        """Return whose lane holds ``role``'s items' lines: for a site, the first's."""
        return self.sites[0] if role == Role.SITE else self.protocol.holder(role)

    def _item_x(self, name: str, role: str) -> float:
        """Return where an item's line runs down the lane of ``role``'s holder."""
        return self.x[self._person(role)] + ITEM_LANES[name][role]

    def _groups(self, step: Step) -> list[list[str]]:
        """List the pills of a command or action, each with whose lanes it covers.

        The sites who take part share one.
        """
        doing = [person for person in self.x if person in step.people]
        sites = [person for person in doing if person in self.sites]
        return [
            sites if person in sites else [person]
            for person in doing
            if person not in sites[1:]
        ]

    def _pill_span(self, step: Step, group: list[str]) -> tuple[float, float]:
        """Return the middle and the width of the pill that covers ``group``."""
        left, right = self.x[group[0]], self.x[group[-1]]
        width = max(pill_width(step.text), right - left + 2 * PILL_REACH)
        return (left + right) / 2, width

    def _carrier(self, step: Step, role: str) -> Arrow:
        """Return the arrow whose file carries items to ``role``, among the lines."""
        senders = {self._person(r) for r in step.senders}
        receiver = self._person(role)
        [found] = [
            arrow
            for arrow in self.arrows[step.number]
            if arrow[1] == receiver and arrow[0] in senders
        ]
        return found

    def _line_ys(self, step: Step, role: str) -> dict[str, float]:
        """Return how far down each item's line crosses, in the file for ``role``.

        It runs under the label of a wide arrow, and just under a thin one.
        """
        drop = LINES_DROP if step.method == "channel" else UNDER
        y = self._carrier(step, role)[2] + drop
        names = _holds(step, role)
        top = y - (len(names) - 1) * ITEM_GAP / 2
        return {name: top + n * ITEM_GAP for n, name in enumerate(names)}

    def _find_lines(self, name: str) -> list[list[tuple[float, float]]]:
        """Return the corners of each of an item's lines, from its ring to a bar.

        There is one line for each role that can read the item in the end.
        """
        made = _made(self.protocol, name)
        [maker] = made.roles

        def ending(role: str) -> float:
            """Return where the line of ``role`` ends: where it first deletes."""
            end = next(
                s for s in self.protocol.steps if name in s.deletes and role in s.roles
            )
            return self._middle(end) - PILL_HEIGHT / 2

        start = (
            self._item_x(name, maker),
            self._middle(made) + PILL_HEIGHT / 2 + RING_DROP,
        )
        found: list[list[tuple[float, float]]] = []
        for step in self.protocol.steps:
            for role, items in step.carries.items():
                if name in items:
                    y = self._line_ys(step, role)[name]
                    x = self._item_x(name, role)
                    found.append([start, (start[0], y), (x, y), (x, ending(role))])
        if not found or _kept(self.protocol, name):
            found.append([start, (start[0], ending(maker))])
        return found

    @cached_property
    def lines(self) -> dict[str, list[list[tuple[float, float]]]]:
        """Return the corners of the lines of every item the protocol makes, by item.

        They are in the order of ITEM_LANES.
        """
        made = {item for step in self.protocol.steps for item in step.makes}
        return {name: self._find_lines(name) for name in ITEM_LANES if name in made}

    def _in_lane(self, person: str, step: Step) -> list[int]:
        """List where the item lines in ``person``'s lane run, in a step's row.

        Each is how far right of the lane's middle the line is.
        """
        top = self._top(step)
        bottom = top + self.row
        return [
            offset
            for name, found in self.lines.items()
            for role, offset in ITEM_LANES[name].items()
            if self._person(role) == person
            for points in found
            for (x1, y1), (x2, y2) in pairwise(points)
            if x1 == x2 == self._item_x(name, role) and y1 < bottom and y2 > top
        ]

    def _edge(self, step: Step, person: str, side: int) -> float:
        """Return where an arrow meets ``person``'s lane, on its right (1) or left (-1).

        It stops short of the lane, or of the lane's outermost item line on
        that side, if items are drawn.
        """
        margin = WIDE_MARGIN if step.method == "channel" else THIN_MARGIN
        around = [] if self.highlight else self._in_lane(person, step)
        furthest = max([0, *(side * offset for offset in around)])
        return self.x[person] + side * (furthest + margin)

    def _breaks(self, person: str) -> list[tuple[float, float]]:
        """Return where a pill or an arrow covers ``person``'s lane, top to bottom.

        Its line is broken there. It would show through a faded pill, and an
        arrow that passes over it might seem to end at it.
        """
        x = self.x[person]
        found = []
        for step in self.protocol.steps:
            middle = self._middle(step)
            if not step.method:
                if person in step.people:
                    found.append((middle - PILL_HEIGHT / 2, middle + PILL_HEIGHT / 2))
                continue
            half = ARROW_HEIGHT / 2 if step.method == "channel" else THIN_BREAK
            for sender, receiver, y in self.arrows[step.number]:
                low, high = sorted((self.x[sender], self.x[receiver]))
                if low < x < high:
                    found.append((y - half, y + half))
        merged: list[tuple[float, float]] = []
        for top, bottom in sorted(found):
            if merged and top <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(bottom, merged[-1][1]))
            else:
                merged.append((top, bottom))
        return merged

    def _lane_top(self, person: str) -> float:
        """Return where a lane's line starts: under the lowest card that covers it."""
        if person not in self.sites:
            return self.headers_top + HEADER_HEIGHT
        x = self.x[person]
        n = max(
            n
            for n, site in enumerate(self.sites)
            if abs(self.x[site] - x) < self.card_width / 2
        )
        return self.cards_top + n * STAGGER + SITE_CARD_HEIGHT

    # The parts

    def _fade(self, step: Step, *people: str) -> str:
        """Return the class that fades a mark of ``people``, if it is to be faded.

        It is if the reader has a part in the step, but not in the mark. If
        they have no part in the step, the whole row is faded.
        """
        reader = self.highlight
        own = reader in step.people and reader not in people
        return " faded" if own else ""

    def _own(self, person: str) -> str:
        return " own" if person == self.highlight else ""

    def _headers(self) -> list[str]:
        """Draw the lanes' headers, the sites' as a stack of cards under a heading."""
        middle = self.headers_top + HEADER_HEIGHT / 2
        parts = [_text(NUMBER_X, middle, "Step", kind="number-heading")]
        for person, x in self.x.items():
            if person in self.sites:
                continue
            lines = header_lines(self.labels[person])
            width = header_width(self.labels[person])
            first = middle - (len(lines) - 1) * HEADER_LEADING / 2
            texts = "".join(
                _text(x, first + n * HEADER_LEADING, line)
                for n, line in enumerate(lines)
            )
            parts.append(
                f'<g class="lane{self._own(person)}" data-lane="{_escaped(person)}">'
                f'<rect x="{_n(x - width / 2)}" y="{_n(self.headers_top)}" '
                f'width="{_n(width)}" height="{HEADER_HEIGHT}" rx="4"/>'
                f"{texts}</g>"
            )
        left, right = self.x[self.sites[0]], self.x[self.sites[-1]]
        parts.append(
            _text(
                (left + right) / 2,
                HEADER_TOP + HEADING_HEIGHT / 2 - 1,
                SITES_HEADING,
                kind="sites-heading",
            )
        )
        for n, site in enumerate(self.sites):
            top = self.cards_top + n * STAGGER
            front = n == len(self.sites) - 1
            shows = SITE_CARD_HEIGHT if front else STAGGER
            x = self.x[site]
            parts.append(
                f'<g class="lane{self._own(site)}" data-lane="{_escaped(site)}">'
                f'<rect x="{_n(x - self.card_width / 2)}" y="{_n(top)}" '
                f'width="{_n(self.card_width)}" height="{SITE_CARD_HEIGHT}" rx="4"/>'
                f"{_text(x, top + shows / 2, site)}</g>"
            )
        return parts

    def _lifelines(self) -> list[str]:
        """Draw each lane's line down, broken where a pill or an arrow covers it."""
        parts = []
        for person, x in self.x.items():
            ends = [self._lane_top(person)]
            for top, bottom in self._breaks(person):
                ends += [top, bottom]
            ends.append(self.bottom)
            parts += [
                f'<line class="lifeline{self._own(person)}" '
                f'data-lane="{_escaped(person)}" x1="{_n(x)}" '
                f'y1="{_n(top)}" x2="{_n(x)}" y2="{_n(bottom)}"/>'
                for top, bottom in zip(ends[::2], ends[1::2], strict=True)
            ]
        return parts

    def _pills(self, step: Step) -> list[str]:
        """Draw a command's or action's pills, one across the sites' lanes."""
        parts = []
        middle = self._middle(step)
        for group in self._groups(step):
            x, width = self._pill_span(step, group)
            fade = self._fade(step, *group)
            parts.append(
                f'<g class="pill {step.kind}{fade}" '
                f'data-lanes="{_escaped(" ".join(group))}">'
                f'<rect x="{_n(x - width / 2)}" y="{_n(middle - PILL_HEIGHT / 2)}" '
                f'width="{_n(width)}" height="{PILL_HEIGHT}" '
                f'rx="{PILL_HEIGHT / 2:g}"/>'
                f"{_text(x, middle, step.text)}</g>"
            )
        return parts

    def _arrow(
        self, step: Step, sender: str, receiver: str, parts: Iterable[str]
    ) -> str:
        """Draw an arrow made of ``parts``."""
        fade = self._fade(step, sender, receiver)
        return (
            f'<g class="arrow {step.method}{fade}" data-from="{_escaped(sender)}" '
            f'data-to="{_escaped(receiver)}">{"".join(parts)}</g>'
        )

    def _transfer(self, step: Step) -> list[str]:
        """Draw a transfer's arrows, with their one label.

        Wide arrows are stacked as one, which holds the label, and if items
        are drawn and a file carries some, their lines under that, each with
        an edge to stand out from the arrows. Thin arrows have the label on
        them all, near the senders' end.
        """
        arrows = self.arrows[step.number]
        ends = []
        for sender, receiver, _ in arrows:
            side = 1 if self.x[receiver] > self.x[sender] else -1
            ends.append(
                (self._edge(step, sender, side), self._edge(step, receiver, -side))
            )
        if step.method == "channel":
            return self._channel(step, ends)
        half = min(THIN_HEAD[1], _thin_gap(step) / 2) if len(arrows) > 1 else None
        drawn = [
            self._arrow(
                step,
                sender,
                receiver,
                [_thin(start, tip, y) if half is None else _thin(start, tip, y, half)],
            )
            for (sender, receiver, y), (start, tip) in zip(arrows, ends, strict=True)
        ]
        width = label_gap(step.text)
        starts = [start for start, _ in ends]
        direction = 1 if ends[0][1] > ends[0][0] else -1
        nearest = max(starts) if direction == 1 else min(starts)
        x = nearest + direction * (LABEL_OFFSET + width / 2)
        shaded = "" if step.number % 2 else " shaded"
        top, bottom = arrows[0][2] - THIN, arrows[-1][2] + THIN
        return [
            *drawn,
            (
                f'<rect class="label-back{shaded}" x="{_n(x - width / 2)}" '
                f'y="{_n(top)}" width="{_n(width)}" height="{_n(bottom - top)}"/>'
            ),
            _text(x, self._middle(step), step.text, kind="label"),
        ]

    def _channel(self, step: Step, ends: list[tuple[float, float]]) -> list[str]:
        """Draw a stack of wide arrows, its label, and the lines of the items carried.

        The arrow in front is the longest, or else the reader's, which is
        drawn in front of the others where it is. It holds the label, in the
        middle of the stretch that every arrow covers, and under that the
        items' lines, each with an edge to stand out from the arrow.
        """
        arrows = self.arrows[step.number]
        drawn = {
            arrow[:2]: self._arrow(
                step, *arrow[:2], [_wide(start, tip, arrow[2], ARROW_HEIGHT)]
            )
            for arrow, (start, tip) in zip(arrows, ends, strict=True)
        }
        order = sorted(drawn, key=lambda pair: self.highlight in pair)
        starts, tips = [start for start, _ in ends], [tip for _, tip in ends]
        if tips[0] > starts[0]:
            left, right = max(starts), min(tips) - WIDE_HEAD[0]
        else:
            left, right = max(tips) + WIDE_HEAD[0], min(starts)
        crossing = []
        if not self.highlight:
            for role in step.carries:
                arrow = self._carrier(step, role)
                start, tip = ends[arrows.index(arrow)]
                crossing += [
                    (item, at, start, tip)
                    for item, at in self._line_ys(step, role).items()
                ]
        [front] = [arrow for arrow in arrows if arrow[:2] == order[-1]]
        y = front[2] - (LABEL_RISE if crossing else 0)
        label = _text((left + right) / 2, y, step.text, kind="label")
        parts = [*(drawn[pair] for pair in order), f'<g class="channel">{label}</g>']
        for item, at, start, tip in crossing:
            across = f"M {_n(start)} {_n(at)} H {_n(tip)}"
            parts.append(
                f'<g class="item" data-item="{item}">'
                f'<path class="edge" d="{across}"/>'
                f'<path d="{across}" style="stroke: {_colour(item)}"/></g>'
            )
        return parts

    def _item_lines(self) -> list[str]:
        """Draw every item's lines, which the rows go on top of.

        Only a line that branches off, where the sender keeps the item, crosses
        another. A gap shows the other passing under it, which needs the reverse
        of the order of ITEM_LANES, so that the line on top is the later.
        """
        parts = []
        for name, found in reversed(self.lines.items()):
            kept = _kept(self.protocol, name)
            d = " ".join(_path(points) for points in found)
            gaps = " ".join(
                f"M {_n(x1)} {_n(y1)} H {_n(x2)}"
                for points in found
                for (x1, y1), (x2, y2) in pairwise(points)
                if kept and y1 == y2
            )
            parts.append(
                f'<g class="item" data-item="{name}">'
                + (f'<path class="back" d="{gaps}"/>' if gaps else "")
                + f'<path d="{d}" style="stroke: {_colour(name)}"/></g>'
            )
        return parts

    def _item_marks(self) -> list[str]:
        """Draw each item's ring, name and bars, which go on top of the rows."""
        parts = []
        for name, found in self.lines.items():
            colour = _colour(name)
            made = _made(self.protocol, name)
            [maker] = made.roles
            person = self._person(maker)
            [group] = [g for g in self._groups(made) if person in g]
            middle, width = self._pill_span(made, group)
            x = middle + width / 2 + 7
            parts += [
                f'<g class="item" data-item="{name}">',
                _ring(*found[0][0], colour),
                *(_bar(*points[-1], colour) for points in found),
                _text(x, self._middle(made), name, colour=colour) + "</g>",
            ]
        return parts

    def _key(self) -> list[str]:
        """Draw the key, under the rows, with the items' marks if they are drawn."""
        y = self.bottom + KEY_HEIGHT / 2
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
        if not self.highlight:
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

    def _title(self) -> str:
        if not self.highlight:
            return "with what each file holds"
        who = self.protocol.participants[self.highlight]
        names = [
            str(who.site) if role == Role.SITE else ROLE_WORDS[role]
            for role in who.roles
        ]
        return f"with the steps of {' and '.join(names)} highlighted"

    def svg(self) -> str:
        """Draw the whole diagram, with CSS variables for its colours."""
        height = _n(self.bottom + KEY_HEIGHT)
        width = _n(self.width)
        describe = description if self.highlight else _described
        desc = "\n".join(
            f"{step.number}. {describe(step)}" for step in self.protocol.steps
        )
        parts = [
            (
                '<svg xmlns="http://www.w3.org/2000/svg" class="pprl-process" '
                f'role="img" viewBox="0 0 {width} {height}" width="{width}" '
                f'height="{height}" aria-labelledby="process-title process-desc">'
            ),
            (
                '<title id="process-title">The steps of a project, '
                f"{_escaped(self._title())}</title>"
            ),
            f'<desc id="process-desc">{_escaped(desc)}</desc>',
            f"<style>\n{RULES}\n.pprl-process {{ max-width: {width}px; }}\n</style>",
            f'<rect class="backdrop" x="0" y="0" width="{width}" height="{height}"/>',
            *self._headers(),
            '<g class="bands">',
        ]
        for step in self.protocol.steps:
            shaded = "" if step.number % 2 else " shaded"
            parts.append(
                f'<rect class="band{shaded}" data-step="{step.number}" x="0" '
                f'y="{_n(self._top(step))}" width="{width}" '
                f'height="{_n(self.row)}"/>'
            )
        parts += ["</g>", *self._lifelines()]
        if not self.highlight:
            parts += self._item_lines()
        for step in self.protocol.steps:
            outside = self.highlight and self.highlight not in step.people
            fade = " faded" if outside else ""
            parts += [
                f'<g class="row{fade}" data-step="{step.number}">',
                _text(NUMBER_X, self._middle(step), str(step.number), kind="number"),
                *(self._transfer(step) if step.method else self._pills(step)),
                "</g>",
            ]
        if not self.highlight:
            parts += self._item_marks()
        parts += [*self._key(), "</svg>"]
        return "\n".join(parts) + "\n"


def draw(
    protocol: Protocol, highlight: str | None = None, scheme: str = "light"
) -> str:
    """Draw a protocol as SVG, in ``scheme``, light or dark.

    With a participant to highlight, by what the protocol calls them, it is
    their guide's diagram, and with none, the README's, which adds the items.
    """
    return _coloured(_Drawing(protocol, highlight).svg(), COLOURS[scheme])
