"""Test the guides.

Each participant follows one guide, which pprl invite renders from templates,
whatever roles they hold. So every command, file and folder that a guide
names is checked here against the code. Each command must be one that the
reader's roles can run, in the order they run them. Each file must have the
name that pprl reads or writes it by. The guides are written during the
test, for the example project and for each way that it may combine roles.
"""

import re
import string
from datetime import datetime

import pytest
import typst

from pprl_kit import _commands
from pprl_kit._bundle import bundle_name, invitation_name
from pprl_kit._commands import FILES, PATIENTS, TABLES
from pprl_kit._config import read_config
from pprl_kit._destroy import RECEIPTS, REPORT, receipt_name
from pprl_kit._diagram import lane_label
from pprl_kit._guides import (
    FIRST_STEPS,
    LAST_STEPS,
    PARTS,
    TEMPLATES,
    UNINSTALL_PPRL,
    UV_COMMANDS,
    UV_INSTALL_URL,
    UV_UNINSTALL_URL,
    guide_path,
    guide_steps,
    guides,
    pdf,
    render,
)
from pprl_kit._io import read_text
from pprl_kit._people import Person, invited, project_roles, read_people, sites_of
from pprl_kit._process import (
    LINKAGE_REPORT,
    MERGED_DATASET,
    Protocol,
    definitions,
    protocol,
)
from pprl_kit._shared import (
    OUTBOX,
    PROJECT_FILE,
    RELEASE,
    Role,
    guide_name,
    outbox,
)
from pprl_kit.cli import PROJECT_COMMANDS
from tests.helpers import EXAMPLES, SOURCE_ROOT, as_linkage_report

pytestmark = pytest.mark.maintainability

# When the guides are generated
GENERATED = datetime.fromisoformat("2026-11-16T08:30:00-05:00")
# The most pages a guide may fill, the process diagram included.
MAX_PAGES = 4
# Commands that every pprl role may run.
EVERY_ROLE = {"init", "inspect", "destroy"}
# Each way that the example project's roles are combined, for which pprl
# writes guides: what each participant who holds several holds. Each takes the
# name and email address of the first entry of `people` whose role or site
# they hold, in place of every such entry.
COMBINATIONS: dict[str, list[dict]] = {
    "separate": [],
    "merge and recipient": [{"role": ["merge", "recipient"]}],
    "coordinator and site": [{"role": ["coordinator"], "site": "site_a"}],
    "link and merge": [{"role": ["link", "merge"]}],
    "coordinator and site, merge and recipient": [
        {"role": ["coordinator"], "site": "site_a"},
        {"role": ["merge", "recipient"]},
    ],
    "coordinator and site, link and merge": [
        {"role": ["coordinator"], "site": "site_a"},
        {"role": ["link", "merge"]},
    ],
}
# Each project that the tests write guides for, by name: its output, and how
# its roles are combined (a key of COMBINATIONS).
PROJECTS: dict[str, tuple[str, str]] = {
    **{name: (MERGED_DATASET, name) for name in COMBINATIONS},
    "linkage report": (LINKAGE_REPORT, "separate"),
    "linkage report, coordinator and site": (LINKAGE_REPORT, "coordinator and site"),
}
_FILE_LIKE = re.compile(r"/|\.(csv|pprl|pdf|txt|log|yml|md)\b")
WALKTHROUGH = SOURCE_ROOT / "docs" / "walkthrough.md"
# The line under each walkthrough step's heading that names the guide steps
# it follows, such as "> **Guide:** site guide, step D; coordinator guide,
# step F.", and each guide it names, with its steps' letters
_CITED = re.compile(r"^> \*\*Guide:\*\* (.+)\.$", re.MULTILINE)
_CITED_GUIDE = re.compile(r"^(\w+) guide, steps? (.+)$")
# A walkthrough step's pprl commands, without their arguments
_WALKTHROUGH_COMMAND = re.compile(r"^(pprl \w+)", re.MULTILINE)
# A guide's mention of a step or two by letter, such as "step G",
# "steps B to D" or "steps N and O"
_STEP_CITED = re.compile(r"\bsteps? ([A-Z])\b(?: (to|and) ([A-Z])\b)?")
# A step letter or number written into a template, in a heading or after "step"
_STEP_WRITTEN = re.compile(
    r"#step\[\w|\bsteps? (?:\$step_\w+ (?:to|and) )?(?:[A-Z]\b|\d)"
)
# A guide step's heading: its letter, and the process steps it holds, such
# as "(PPRL steps 4 and 5)", if any
_HEADING = re.compile(
    r"^== #step\[([A-Z])\.\][^\n]*?(?: #pprl-step\[\(PPRL steps? ([^)]+)\)\])?$",
    re.MULTILINE,
)
# A Typst string, and a guide's call that shows code: commands (cmd, on lines
# of their own, or ic, in a sentence), a file or folder, or a column or value
_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"')
_SHOWN = re.compile(r'#(cmd|ic|file|code)\(((?:"(?:[^"\\]|\\.)*"(?:, )?)+)\)')
_KINDS = {"cmd": "command", "ic": "command", "file": "file", "code": None}


def _unescaped(text: str) -> str:
    """Remove the backslashes that escape characters in Typst."""
    return re.sub(r"\\(.)", r"\1", text)


def _guide_steps(page: str) -> dict[str, str]:
    """Split a rendered guide into its steps, keyed by letter."""
    found = re.findall(
        r"^== #step\[([A-Z])\.\](.*?)(?=^== |^#generated-by)",
        page,
        re.DOTALL | re.MULTILINE,
    )
    return dict(found)


def _code(page: str) -> list[tuple[str | None, str]]:
    """List every piece of code a guide shows, as its kind and its text.

    The kind is "command", "file", or None for a column or value.
    """
    return [
        (_KINDS[call.group(1)], _unescaped(text))
        for call in _SHOWN.finditer(page)
        for text in _STRING.findall(call.group(2))
    ]


def _holds(entry: dict, holding: dict) -> bool:
    """Tell whether an entry of `people` holds a role or the site of ``holding``."""
    site = entry.get("site")
    return (site is not None and site == holding.get("site")) or entry.get(
        "role"
    ) in holding.get("role", [])


def combined(project: dict, combination: str) -> dict:
    """Return ``project`` with its roles combined as COMBINATIONS gives."""
    people = list(project["people"])
    for holding in COMBINATIONS[combination]:
        taken = [entry for entry in people if _holds(entry, holding)]
        first = {"name": taken[0]["name"], "email": taken[0]["email"], **holding}
        people = [
            first if entry is taken[0] else entry
            for entry in people
            if entry is taken[0] or entry not in taken
        ]
    return project | {"people": people}


def _project(name: str) -> dict:
    """Return the example project as PROJECTS gives it: its output and its roles."""
    output, combination = PROJECTS[name]
    example = read_config(EXAMPLES / PROJECT_FILE)
    if output == LINKAGE_REPORT:
        example = as_linkage_report(example)
    return combined(example, combination)


def _protocol(project: dict) -> Protocol:
    """Return a project's protocol, with each participant named as their files are."""
    return protocol(project["output"], project_roles(read_people(project)))


def _people(combination: str) -> dict[str, Person]:
    """Return the participants of a combination, by the name of their files."""
    return {person.owner: person for person in read_people(_project(combination))}


# Every guide, as its combination and the name of its reader's files
GUIDES = [(c, owner) for c in PROJECTS for owner in _people(c)]
_IDS = [f"{c}: {owner}" for c, owner in GUIDES]


def _known_files(project: dict, person: Person) -> set[str]:
    """Return every file and folder that a guide may name, as the code names them."""
    sites, tables = sites_of(read_people(project)), project.get("tables", {})
    owner, held, site = person.owner, person.held, person.site
    known = {f"{owner}.log", f"{OUTBOX}/", f"{RECEIPTS}/{receipt_name(owner, 1)}"}
    if Role.COORDINATOR not in held:
        known |= {
            bundle_name(owner),
            invitation_name(owner),
            FILES["public_key"].written(owner),
        }
    if Role.SITE in held:
        known |= {
            FILES["private_key"].named(site),
            PATIENTS,
            f"{TABLES}/",
            *(f"{TABLES}/{t}.csv" for t in tables),
            FILES["prepared"].named(site),
            FILES["linkage"].named(site),
            FILES["hashes"].written(site, held),
            FILES["tables"].written(site, held),
        }
    if Role.LINK in held:
        known |= {
            *(FILES["hashes"].named(s) for s in sites),
            *(FILES["linkage"].written(s) for s in sites),
            *(FILES["linkage"].named(s) for s in sites),
        }
    if Role.MERGE in held:
        known |= {
            *(FILES["tables"].named(s) for s in sites),
            FILES["merged"].written(held=held),
        }
    if Role.RECIPIENT in held:
        merged = FILES["merged_folder"].name
        known |= {
            FILES["private_key"].named(Role.RECIPIENT),
            FILES["merged"].named(),
            FILES["merged_folder"].named(),
            *(f"{merged}/{t}.csv" for t in tables),
        }
    if Role.COORDINATOR in held:
        # The coordinator's tables of sends name each file alone.
        others = [p.owner for p in invited(read_people(project))]
        known |= {
            PROJECT_FILE,
            guide_name(owner),
            REPORT,
            *(FILES["public_key"].named(o) for o in others),
            *(
                name(o)
                for name in (bundle_name, invitation_name, guide_name)
                for o in others
            ),
        }
    return known


def _pprl_problem(words: list[str], held: tuple[Role, ...]) -> str | None:
    """Find what is wrong with the pprl command ``words`` that a guide shows.

    ``held`` are the roles of the guide's reader. Return None if nothing is
    wrong.
    """
    if len(words) == 1:
        return None
    allowed = EVERY_ROLE | {
        name for name, c in _commands.COMMANDS.items() if c.role in held
    }
    if Role.COORDINATOR in held:
        allowed |= set(PROJECT_COMMANDS) | set(_commands.COMMANDS)
    if words[1] not in allowed:
        return f"{'/'.join(held)} cannot run pprl {words[1]}"
    if words[1] in ("init", "destroy") and words[2:]:
        return f"{words[1]} takes no folder or file"
    return None


def _command_problems(command: str, held: tuple[Role, ...]) -> str | None:
    """Find what is wrong with a command a guide shows, or None."""
    words = command.split()
    if words[0] == "pprl":
        return _pprl_problem(words, held)
    if words[:4] == ["uv", "tool", "install", "--compile-bytecode"] and len(words) == 5:
        return None
    if command in UV_COMMANDS:
        return None
    return "not a command"


@pytest.fixture(name="written", scope="module")
def _written() -> dict[str, dict[str, str]]:
    """Write every combination's guides once, keyed by its path in the workspace."""
    return {c: guides(_project(c), RELEASE, GENERATED) for c in PROJECTS}


@pytest.fixture(name="page")
def _page(written: dict, request: pytest.FixtureRequest) -> str:
    """Return the guide of the participant that the test is for."""
    combination, owner = request.param
    return written[combination][guide_path(_people(combination)[owner])]


@pytest.mark.parametrize("combination", PROJECTS)
class TestEachProject:
    """The guides that pprl invite writes for one project."""

    def test_one_for_each(self, written: dict, combination: str) -> None:
        """Each participant gets one guide, named as their files are.

        The coordinator's is in the workspace, and each other one in the
        outbox folder of its reader, beside their invitation.
        """
        people = _people(combination).values()
        expected = {guide_name(p.owner) for p in people if Role.COORDINATOR in p.held}
        expected |= {
            outbox(p.owner, guide_name(p.owner))
            for p in people
            if Role.COORDINATOR not in p.held
        }
        assert set(written[combination]) == expected

    def test_sends_listed(self, written: dict, combination: str) -> None:
        """The coordinator's guide lists each other participant once in each table.

        A row labels them as the diagram labels their lane, and gives their
        email address and files.
        """
        people = read_people(_project(combination))
        [coordinator] = [p for p in people if Role.COORDINATOR in p.held]
        page = written[combination][guide_path(coordinator)]
        for name in (invitation_name, bundle_name):
            rows = [
                _unescaped(line)
                for line in page.splitlines()
                if line.startswith("  [") and name("") in _unescaped(line)
            ]
            assert len(rows) == len(invited(people)), rows
            for person in invited(people):
                label = lane_label(person.held, person.site)
                [row] = [row for row in rows if person.email in row]
                assert row.startswith(f"  [{label}],"), row
                assert name(person.owner) in row, row


@pytest.mark.parametrize("page", GUIDES, ids=_IDS, indirect=True)
class TestEachGuide:
    """Each participant's guide, in every combination."""

    def test_compiles(self, page: str) -> None:
        """A guide compiles to a PDF/A file."""
        assert pdf(page, GENERATED).startswith(b"%PDF-")

    def test_short(self, page: str) -> None:
        """A guide is short enough to follow every time, not read once."""
        pages = typst.compile(page.encode(), ignore_system_fonts=True, format="svg")
        count = len(pages) if isinstance(pages, list) else 1
        assert count <= MAX_PAGES, f"The guide fills {count} pages"

    def test_install_and_remove(self, page: str) -> None:
        """A guide installs uv and then pprl first, and removes them last.

        Its first step links to uv's installation page, its second installs
        pprl, the step before last uninstalls pprl, and the last links to
        uv's own instructions for removing uv.
        """
        steps = list(_guide_steps(page).values())
        shown = [[t for k, t in _code(s) if k == "command"] for s in steps]
        second, before_last = shown[1], shown[-2]
        assert UV_INSTALL_URL in steps[0]
        assert any(c.startswith("uv tool install ") for c in second)
        assert UNINSTALL_PPRL in before_last
        assert UV_UNINSTALL_URL in steps[-1]

    def test_steps_cited(self, page: str) -> None:
        """Every step a guide cites by number is one of its own steps.

        In "steps N to M", N also comes before M.
        """
        sections = _guide_steps(page)
        problems = []
        for cited in _STEP_CITED.finditer(page):
            first, joined, last = cited.groups()
            if missing := [n for n in (first, last) if n and n not in sections]:
                problems.append(f"{cited.group()!r}: no step {missing}")
            elif joined == "to" and first >= last:
                problems.append(f"{cited.group()!r}: not in order")
        assert not problems, "\n".join(problems)


@pytest.mark.parametrize(("combination", "owner"), GUIDES, ids=_IDS)
class TestEachReader:
    """Each participant's guide, checked against their roles and steps."""

    def test_steps_numbered(self, written: dict, combination: str, owner: str) -> None:
        """A guide's steps are lettered from A, one for each of its reader's steps."""
        project = _project(combination)
        page = written[combination][guide_path(_people(combination)[owner])]
        letters = list(_guide_steps(page))
        steps = guide_steps(_protocol(project), owner)
        assert letters == list(string.ascii_uppercase[: len(steps)])

    def test_process_steps(self, written: dict, combination: str, owner: str) -> None:
        """A guide's steps hold, in order, each process step that involves its reader.

        Each heading gives the process steps its step holds, and together
        they are every step of the project that involves the reader, each
        once, in order.
        """
        project = _project(combination)
        page = written[combination][guide_path(_people(combination)[owner])]
        shown = []
        for _, held in _HEADING.findall(page):
            for part in re.split(r", | and ", held) if held else []:
                first, _, last = part.partition(" to ")
                shown += range(int(first), int(last or first) + 1)
        expected = [s.number for s in _protocol(project).steps if owner in s.people]
        assert shown == expected

    def test_reader_not_named(
        self, written: dict, combination: str, owner: str
    ) -> None:
        """A guide never names its reader as someone to send to or receive from.

        So it never tells them to send a file to themself, or to save one
        that their own command wrote.
        """
        person = _people(combination)[owner]
        page = written[combination][guide_path(person)]
        assert person.email not in _unescaped(page)

    def test_guide_matches_code(
        self, written: dict, combination: str, owner: str
    ) -> None:
        """Every command and file a guide shows matches the code.

        Each command a guide shows can be run by one of its reader's roles,
        and their commands appear in the order they run them. Each file and
        folder is named the way pprl names it.
        """
        project = _project(combination)
        person = _people(combination)[owner]
        found = _code(written[combination][guide_path(person)])
        files = _known_files(project, person)
        problems = []
        for kind, text in found:
            if kind == "command":
                problem = _command_problems(text, person.held)
                if problem:
                    problems.append(f"{text!r}: {problem}")
            elif kind == "file":
                if text not in files:
                    problems.append(f"{text!r}: no such file or folder")
            elif _FILE_LIKE.search(text):
                problems.append(f"{text!r}: a file, not marked as one")
        assert not problems, "\n".join(problems)

        commands = [t.split()[1] for k, t in found if k == "command" and " " in t]
        commands = [c for c in commands if c in _commands.COMMANDS]
        ran = {s.text for s in _protocol(project).steps if owner in s.people}
        own = [c for c in _commands.COMMANDS if f"pprl {c}" in ran]
        assert list(dict.fromkeys(commands)) == own, f"{owner} runs {own}, in order"


class TestGuides:
    """What holds for the guides as a whole, and their templates."""

    def test_walkthrough_cites_guides(self, written: dict) -> None:
        """The walkthrough's steps are the process's, citing the guides correctly.

        It has one step for each step of the example project, under its
        number. Each has a Guide line that names, for each role the step
        involves, the guide and its step that holds the process step. Each
        pprl command the walkthrough step runs that is a step of the project
        is in a guide step it names. Commands outside the process, such as
        those that make the walkthrough's synthetic data, need no guide.
        """
        project = _project("separate")
        people = _people("separate")
        process = _protocol(project)
        pages = written["separate"]
        process_commands = {s.text for s in process.steps if s.kind == "command"}
        steps = read_text(WALKTHROUGH).split("\n## Step ")[1:]
        numbers = [step.split(".", 1)[0] for step in steps]
        expected = [str(step.number) for step in process.steps]
        assert numbers == expected, f"The walkthrough's steps are {numbers}"
        problems = []
        for step, process_step in zip(steps, process.steps, strict=True):
            heading = step.splitlines()[0]
            cited = _CITED.search(step)
            if cited is None:
                problems.append(f"Step {heading}: no Guide line")
                continue
            shown, roles = "", set()
            for part in cited.group(1).split("; "):
                guide = _CITED_GUIDE.match(part)
                if guide is None:
                    problems.append(f"Step {heading}: {part!r} names no guide")
                    continue
                who, letters = guide.group(1), re.findall(r"\b[A-Z]\b", guide.group(2))
                owner = "site_a" if who == "site" else who
                if owner not in people:
                    problems.append(f"Step {heading}: no {who} guide")
                    continue
                roles.update(people[owner].held)
                held = guide_steps(process, owner)
                holding = [
                    letter
                    for letter, numbers in zip(
                        string.ascii_uppercase, held.values(), strict=False
                    )
                    if process_step.number in numbers
                ]
                if letters != holding:
                    problems.append(
                        f"Step {heading}: {owner}'s guide holds it in {holding}, "
                        f"not {letters}"
                    )
                sections = _guide_steps(pages[guide_path(people[owner])])
                shown += "".join(sections.get(letter, "") for letter in letters)
            if missing := set(process_step.involved) - roles:
                problems.append(f"Step {heading}: no guide for {sorted(missing)}")
            problems += [
                f"Step {heading}: {command!r} is in none of the steps it names"
                for command in _WALKTHROUGH_COMMAND.findall(step)
                if command in process_commands and command not in shown
            ]
        assert not problems, "\n".join(problems)

    def test_required_field(self) -> None:
        """The site guide says which fields a patient needs to be linked."""
        project = _project("separate")
        project["fields"]["dob"] = project["fields"]["dob"] | {"required": True}
        guide = render(
            project, RELEASE, _people("separate")["site_a"], generated=GENERATED
        )
        [line] = [line for line in guide.splitlines() if "Needed to link" in line]
        assert "dob" in line, line

    def test_generated_at(self, written: dict) -> None:
        """Every guide from one run shows the same time, in its footer only."""
        shown = "2026-11-16 08:30:00 UTC-05:00"
        for name, page in written["separate"].items():
            text = _unescaped(page)
            assert text.count(shown) == 1, name
            assert f"This guide was generated at {shown} for " in text, name

    @pytest.mark.parametrize(
        "template",
        sorted(p.relative_to(TEMPLATES).as_posix() for p in TEMPLATES.glob("**/*.typ")),
    )
    def test_no_written_step_numbers(self, template: str) -> None:
        """A template refers to each step by its name, never by a letter or number."""
        text = read_text(TEMPLATES / template)
        written = [m.group() for m in _STEP_WRITTEN.finditer(text)]
        assert not written, f"{template} writes step numbers: {written}"

    def test_no_unused_text(self) -> None:
        """Every stored step and part is in some guide, so a dropped one goes too."""
        used = {*FIRST_STEPS, *LAST_STEPS}
        used.update(name for step in definitions() for name in step["guide"].values())
        stored = {path.stem for path in (TEMPLATES / "steps").iterdir()}
        assert not stored - used, f"In no guide: {sorted(stored - used)}"
        parts = {path.stem for path in (TEMPLATES / "parts").iterdir()}
        placed = {*PARTS, "process", "rules"}
        assert parts == placed, f"Parts placed in no guide: {sorted(parts - placed)}"
