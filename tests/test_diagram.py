"""Test the steps of a project, in process.yml, and the diagram drawn from them.

The README shows the diagram as docs/process.svg, and every guide shows it
inline, with its own role highlighted and the rows that don't involve that
role faded.
"""

import re
import xml.etree.ElementTree as ET

import pytest

from pprl import _commands, _diagram
from pprl._config import read_config
from pprl._diagram import (
    KINDS,
    LANE_WIDTH,
    LANE_X,
    METHODS,
    ROLES,
    draw,
    label_gap,
    pill_width,
    step_roles,
    steps,
    text_width,
)
from pprl._guides import (
    CHANNEL_TO_AGENT,
    CHANNEL_TO_RECIPIENT,
    CHANNEL_TO_SITE,
    TEMPLATES,
)
from pprl._io import read_text
from pprl._shared import PROJECT_FILE, RELEASE
from pprl.cli import PROJECT_COMMANDS
from tests.helpers import EXAMPLES, SOURCE_ROOT, assert_text_matches
from tests.test_guides import EVERY_ROLE, render_examples

pytestmark = pytest.mark.maintainability

README_DIAGRAM = SOURCE_ROOT / "docs" / "process.svg"
_SVG = "{http://www.w3.org/2000/svg}"
# The files that go through a channel between a site participant and the agent
_CHANNEL_FILES = f"{CHANNEL_TO_AGENT} {CHANNEL_TO_SITE} {CHANNEL_TO_RECIPIENT}".lower()


def _tag(name: str) -> str:
    return f"{_SVG}{name}"


def _classes(element: ET.Element) -> set[str]:
    return set((element.get("class") or "").split())


def _attr(element: ET.Element, name: str) -> str:
    """Return an element's attribute, which it must have."""
    value = element.get(name)
    assert value is not None, f"<{element.tag}> has no {name}"
    return value


def _number(element: ET.Element, name: str) -> float:
    return float(_attr(element, name))


def _child(element: ET.Element, name: str) -> ET.Element:
    """Return an element's first child of a kind, which it must have."""
    child = element.find(_tag(name))
    assert child is not None, f"<{element.tag}> has no <{name}>"
    return child


def _parsed(svg: str) -> ET.Element:
    return ET.fromstring(svg)  # noqa: S314 (pprl's own drawing)


def _method(arrow: ET.Element) -> str:
    """Return how an arrow's file is sent, from its class."""
    return next(c for c in _classes(arrow) if c in METHODS)


def _guide_diagrams() -> dict[str, tuple[str, bool, ET.Element]]:
    """Return each example guide's diagram, its role, and if it is a recipient's."""
    project = read_config(EXAMPLES / PROJECT_FILE)
    found = {}
    for name, page in render_examples(RELEASE).items():
        svg = re.search(r"<svg .*?</svg>", page, re.DOTALL)
        assert svg, f"{name} holds no diagram"
        role = name.removesuffix(".guide.html")
        site = role if role in project["sites"] else None
        recipient = site in project["recipients"]
        found[name] = ("site" if site else role, recipient, _parsed(svg.group()))
    return found


@pytest.fixture(name="diagrams", scope="module")
def _diagrams() -> dict[str, tuple[str | None, bool, ET.Element]]:
    """Draw the README's diagram, and render every example guide's, by where shown."""
    readme = _parsed(draw(standalone=True))
    return {"README": (None, True, readme), **_guide_diagrams()}


def _rows(svg: ET.Element) -> list[ET.Element]:
    return [g for g in svg.iter(_tag("g")) if "row" in _classes(g)]


class TestProcess:
    """process.yml: the steps of a project, in order."""

    def test_fields(self) -> None:
        """Every step has a unique name, and each kind, role and method is known."""
        names = [step["name"] for step in steps()]
        assert len(names) == len(set(names)), "Step names repeat"
        for step in steps():
            name, kind = step["name"], step["kind"]
            assert kind in KINDS, f"{name}: kind {kind}"
            assert isinstance(step["text"], str), name
            if kind == "transfer":
                expected = {"name", "kind", "text", "from", "to", "method"}
                assert step["method"] in METHODS, f"{name}: method"
                assert not set(step["from"]) & set(step["to"]), name
            else:
                expected = {"name", "kind", "text", "roles"}
            assert set(step) - {"recipients_only"} == expected, name
            assert step_roles(step), f"{name} involves no role"
            assert all(r in ROLES for r in step.get("roles", [])), name
            assert all(r in ROLES for r in step.get("from", [])), name
            assert all(r in ROLES for r in step.get("to", [])), name

    def test_methods(self) -> None:
        """A file sent through a channel goes by channel, and every other by email."""
        for step in steps():
            if step["kind"] == "transfer":
                by_channel = step["text"].lower() in _CHANNEL_FILES
                expected = "channel" if by_channel else "email"
                assert step["method"] == expected, step["name"]

    def test_commands(self) -> None:
        """Each command is one its roles can run, and each role's come in order.

        Every role has a pprl init step and a pprl destroy step.
        """
        run: dict[str, list[str]] = {role: [] for role in ROLES}
        for step in steps():
            if step["kind"] != "command":
                continue
            words = step["text"].split()
            assert words[:1] == ["pprl"], step["name"]
            assert len(words) == 2, step["name"]
            for role in step["roles"]:
                allowed = EVERY_ROLE | {
                    n for n, c in _commands.COMMANDS.items() if c.role == role
                }
                if role == "coordinator":
                    allowed = EVERY_ROLE | set(PROJECT_COMMANDS)
                assert words[1] in allowed, f"{role} cannot run {step['text']}"
                run[role].append(words[1])
        for role, commands in run.items():
            assert commands[0] == "init", f"{role} starts with {commands[0]}"
            assert commands[-1] == "destroy", f"{role} ends with {commands[-1]}"
            own = [n for n, c in _commands.COMMANDS.items() if c.role == role]
            assert [c for c in commands if c in own] == own, f"{role} runs {own}"

    def test_recipient_steps_together(self) -> None:
        """The recipient-only steps come one after another."""
        numbers = [n for n, s in enumerate(steps(), 1) if s.get("recipients_only")]
        assert numbers, "No step is for recipients only"
        assert numbers == list(range(numbers[0], numbers[-1] + 1)), numbers

    def test_fits_lanes(self) -> None:
        """Every pill and label fits within a lane's width."""
        for step in steps():
            width = (label_gap if step["kind"] == "transfer" else pill_width)(
                step["text"]
            )
            assert width <= LANE_WIDTH, f"{step['text']!r} is {width} wide"


class TestDiagram:
    """The diagram, in the README and in every guide."""

    def test_readme_diagram_current(self) -> None:
        """docs/process.svg is what pprl draws now."""
        assert_text_matches(draw(standalone=True), README_DIAGRAM, "diagram")

    def test_colours(self) -> None:
        """The guides' page defines each of the diagram's colours, light and dark."""
        page = read_text(TEMPLATES / "base.html")
        light, dark = page.split("@media (prefers-color-scheme: dark)")
        for scheme, text in (("light", light), ("dark", dark)):
            for name, value in _diagram.COLOURS[scheme].items():
                assert f"{name}: {value};" in text, f"{scheme} {name}"

    def test_described(self, diagrams: dict) -> None:
        """Each diagram is an image, with a title, and a desc that names every step."""
        for where, (_, _, svg) in diagrams.items():
            assert svg.get("role") == "img", where
            title, desc = svg.find(_tag("title")), svg.find(_tag("desc"))
            assert title is not None, f"{where} has no title"
            assert title.text, f"{where} has an empty title"
            assert desc is not None, f"{where} has no desc"
            assert desc.text, f"{where} has an empty desc"
            for number, step in enumerate(steps(), 1):
                line = re.search(rf"^{number}\. (.*)$", desc.text, re.MULTILINE)
                assert line, f"{where}: step {number} is not described"
                assert step["text"] in line.group(1), f"{where}: step {number}"

    def test_rows(self, diagrams: dict) -> None:
        """The rows are numbered 1 to N in order, one to a row, all one height."""
        for where, (_, _, svg) in diagrams.items():
            rows = _rows(svg)
            numbers = [
                next(t.text for t in row.iter(_tag("text")) if "number" in _classes(t))
                for row in rows
            ]
            assert numbers == [str(n) for n in range(1, len(steps()) + 1)], where
            bands = [r for r in svg.iter(_tag("rect")) if "band" in _classes(r)]
            heights = {_number(b, "height") for b in bands}
            assert len(bands) == len(steps()), where
            assert len(heights) == 1, f"{where}: rows of heights {heights}"
            tops = [_number(b, "y") for b in bands]
            assert tops == sorted(tops), f"{where}: rows out of order"

    def test_lanes(self, diagrams: dict) -> None:
        """Each guide highlights its own role's lane, and the README none."""
        for where, (role, _, svg) in diagrams.items():
            lanes = [g for g in svg.iter(_tag("g")) if "lane" in _classes(g)]
            assert [g.get("data-role") for g in lanes] == list(ROLES), where
            own = [g.get("data-role") for g in lanes if "own" in _classes(g)]
            assert own == ([role] if role else []), f"{where} highlights {own}"

    def test_faded(self, diagrams: dict) -> None:
        """A guide fades exactly the rows that don't involve its role.

        A site that isn't a recipient fades the recipient-only rows too.
        """
        for where, (role, recipient, svg) in diagrams.items():
            faded = [r.get("data-step") for r in _rows(svg) if "faded" in _classes(r)]
            expected = [
                str(n)
                for n, step in enumerate(steps(), 1)
                if role is not None
                and (
                    role not in step_roles(step)
                    or (
                        role == "site" and not recipient and step.get("recipients_only")
                    )
                )
            ]
            assert faded == expected, f"{where} fades {faded}"
        site_b = diagrams["site_b.guide.html"]
        assert not site_b[1], "The example's site_b is not a recipient"

    def test_arrows(self, diagrams: dict) -> None:
        """Each arrow runs from a lane that sends to just before one that receives.

        Each arrow's line has one gap, which holds its step's label, and
        each step has one label.
        """
        _, _, svg = diagrams["README"]
        for row, step in zip(_rows(svg), steps(), strict=True):
            arrows = [g for g in row.iter(_tag("g")) if "arrow" in _classes(g)]
            labels = [t for t in row.iter(_tag("text")) if "label" in _classes(t)]
            if step["kind"] != "transfer":
                assert not arrows, step["name"]
                assert not labels, step["name"]
                continue
            assert len(arrows) == len(step["from"]) * len(step["to"]), step["name"]
            assert [t.text for t in labels] == [step["text"]], step["name"]
            middle = _number(labels[0], "x")
            half = text_width(step["text"]) / 2
            for arrow in arrows:
                sender, receiver = _attr(arrow, "data-from"), _attr(arrow, "data-to")
                assert sender in step["from"], step["name"]
                assert receiver in step["to"], step["name"]
                assert _method(arrow) == step["method"], step["name"]
                lines = sorted(
                    sorted((_number(line, "x1"), _number(line, "x2")))
                    for line in arrow.iter(_tag("line"))
                )
                assert len(lines) == 2, step["name"]
                (left, gap_start), (gap_end, right) = lines
                direction = 1 if LANE_X[receiver] > LANE_X[sender] else -1
                start = left if direction == 1 else right
                assert abs(start - LANE_X[sender]) <= _diagram.ARROW_INSET, step["name"]
                points = _attr(_child(arrow, "polygon"), "points").split()
                tip = float(points[0].split(",")[0])
                assert (LANE_X[receiver] - tip) * direction > 0, step["name"]
                assert left < gap_start <= middle - half, step["name"]
                assert middle + half <= gap_end < right, step["name"]

    def test_pills_fit(self, diagrams: dict) -> None:
        """Every pill sits in its lane, within the lane's width."""
        _, _, svg = diagrams["README"]
        for row, step in zip(_rows(svg), steps(), strict=True):
            pills = [g for g in row.iter(_tag("g")) if "pill" in _classes(g)]
            if step["kind"] == "transfer":
                assert not pills, step["name"]
                continue
            assert [p.get("data-role") for p in pills] == step["roles"], step["name"]
            assert all(step["kind"] in _classes(p) for p in pills), step["name"]
            for pill in pills:
                rect = _child(pill, "rect")
                width = _number(rect, "width")
                centre = _number(rect, "x") + width / 2
                assert width <= LANE_WIDTH, step["name"]
                assert centre == LANE_X[_attr(pill, "data-role")], step["name"]
