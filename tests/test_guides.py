"""Test the guides.

Each role follows its guide, which pprl guides renders from a template. So
every command, file and folder that a guide names is checked here against
the code. Each command must be one its role can run, in the order the role
runs them. Each file must have the name that pprl reads or writes it by. The
example project's rendered guides are stored with the expected outputs.
"""

import re
import string
from datetime import datetime
from html.parser import HTMLParser

import pytest

from pprl import _commands
from pprl._bundle import bundle_name
from pprl._commands import (
    FILES,
    PATIENTS,
    TABLES,
    site_files,
)
from pprl._config import read_config
from pprl._destroy import RECEIPTS, receipt_name
from pprl._diagram import step_roles
from pprl._diagram import steps as process_steps
from pprl._guides import (
    CHANNELS,
    DEPLOYMENT_FILE,
    GUIDE_ROLES,
    TEMPLATES,
    UNINSTALL_PPRL,
    UV_COMMANDS,
    UV_INSTALL_UNIX,
    UV_INSTALL_WINDOWS,
    UV_REMOVE_DATA,
    UV_REMOVE_UNIX,
    UV_REMOVE_WINDOWS,
    guide_name,
    guide_steps,
    guides,
    render,
    workspace_name,
)
from pprl._io import read_text
from pprl._project import AGENTS, roles_sent_to
from pprl._shared import OUTBOX, PROJECT_FILE, RELEASE, log_name, outbox, owner_name
from pprl._workspace import MARKER_NAME
from pprl.cli import PROJECT_COMMANDS
from tests.helpers import EXAMPLES, EXPECTED_DIR, SOURCE_ROOT, assert_text_matches

pytestmark = pytest.mark.maintainability

EXAMPLE_GUIDES = EXPECTED_DIR / "guides"
# When the example guides were generated. It is fixed so that the stored
# example guides change only with the templates and the release. They name the
# running release, so they are regenerated after each version change.
EXAMPLE_GENERATED = datetime.fromisoformat("2026-11-16T08:30:00-05:00")
# Commands that every pprl role may run.
EVERY_ROLE = {"init", "inspect", "destroy"}
_FILE_LIKE = re.compile(r"/|\.(csv|pprl|html|txt|log|yml|md)\b")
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
    r'class="step">\w|\bsteps? (?:\$step_\w+ (?:to|and) )?(?:[A-Z]\b|\d)'
)
# A guide step's heading: its letter, and the process steps it holds, such
# as "(PPRL steps 4 and 5)", if any
_HEADING = re.compile(
    r'<h2><span class="step">([A-Z])\.</span>[^<]*'
    r'(?:<span class="pprl-step">\(PPRL steps? ([^)]+)\)</span>)?</h2>'
)


def _guide_steps(page: str) -> dict[str, str]:
    """Split a rendered guide into its steps, keyed by letter."""
    found = re.findall(
        r'<h2><span class="step">([A-Z])\.</span>(.*?)(?=<h2>|<footer>)',
        page,
        re.DOTALL,
    )
    return dict(found)


class _Code(HTMLParser):
    """Collect every <code> element's class (None if it has none) and text."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.found: list = []
        self._open: list | None = None
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "code":
            self._open = [dict(attrs).get("class"), ""]

    def handle_data(self, data: str) -> None:
        if self._open is not None:
            self._open[1] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "code" and self._open is not None:
            self.found.append(tuple(self._open))
            self._open = None


def _stored_sites(project: dict) -> list[str]:
    """List the sites whose guides are stored: a recipient site, and one that isn't.

    The example project's first site is a recipient, and its second is not.
    """
    first, second = project["sites"][:2]
    assert first in project["recipients"], "The first site is a recipient"
    assert second not in project["recipients"], "The second site is not"
    return [first, second]


def _example() -> tuple[dict, dict]:
    project = read_config(EXAMPLES / PROJECT_FILE)
    roles = {
        **{guide_name("site", site): ("site", site) for site in _stored_sites(project)},
        **{guide_name(role): (role, None) for role in (*AGENTS, "coordinator")},
    }
    return project, roles


def _channel_rows(page: str) -> list[str]:
    """Return the rows of a guide's table of channels, without its header row."""
    section = re.search(r"<h2>Who sends what</h2>(.*?)(?=<h2>)", page, re.DOTALL)
    assert section, "The guide has no section Who sends what"
    return re.findall(r"<tr><td>.*?</tr>", section.group(1))


def _known_files(project: dict, role: str, site: str) -> set[str]:
    """Return every file and folder a role's guide may name, as the code names them."""
    sites, tables = project["sites"], project["tables"]
    folder = workspace_name(project["name"], role, site)
    common = {log_name(role, site), f"{OUTBOX}/", MARKER_NAME, folder}
    common.add(f"{RECEIPTS}/{receipt_name(owner_name(role, site), '<date>', 1)}")
    if role == "site":
        files = site_files(site)
        received = set()
        if site in project["recipients"]:
            merged = FILES["merged_folder"].named()
            received = {
                files["merged"],
                merged,
                *(f"{merged}{t}.csv" for t in tables),
            }
        return (
            common
            | received
            | {
                files["bundle"],
                files["private_key"],
                files["secret"],
                outbox("coordinator", files["public_key"]),
                PATIENTS,
                f"{TABLES}/",
                *(f"{TABLES}/{t}.csv" for t in tables),
                files["selected"],
                files["cleaned"],
                files["set_aside"],
                files["linkage"],
                outbox("link", files["hashes"]),
                outbox("merge", files["tables"]),
            }
        )
    if role == "link":
        return common | {
            bundle_name(role),
            *(site_files(s)["hashes"] for s in sites),
            *(FILES["linkage"].written(s) for s in sites),
        }
    if role == "merge":
        return common | {
            bundle_name(role),
            *(site_files(s)["tables"] for s in sites),
            *(FILES["merged"].written(s) for s in project["recipients"]),
        }
    sent = [outbox(s, bundle_name("site", s)) for s in sites]
    sent += [outbox(s, guide_name("site", s)) for s in sites]
    sent += [outbox(agent, bundle_name(agent)) for agent in AGENTS]
    sent += [outbox(agent, guide_name(agent)) for agent in AGENTS]
    return common | {
        PROJECT_FILE,
        DEPLOYMENT_FILE,
        guide_name("coordinator"),
        *(site_files(s)["public_key"] for s in sites),
        *(outbox(s, site_files(s)["secret"]) for s in sites),
        *sent,
    }


def _pprl_problem(words: list[str], role: str) -> str | None:
    """Find what is wrong with the pprl command ``words`` that a guide shows.

    Return None if nothing is wrong.
    """
    if len(words) == 1:
        return None
    allowed = EVERY_ROLE | {
        name for name, c in _commands.COMMANDS.items() if c.role == role
    }
    if role == "coordinator":
        allowed = EVERY_ROLE | set(PROJECT_COMMANDS) | set(_commands.COMMANDS)
    if words[1] not in allowed:
        return f"{role} cannot run pprl {words[1]}"
    if words[1] in ("init", "destroy") and words[2:]:
        return f"{words[1]} takes no folder or file"
    return None


def _command_problems(command: str, role: str) -> str | None:
    """Find what is wrong with a command a guide shows, or None."""
    words = command.split()
    if words[0] == "pprl":
        return _pprl_problem(words, role)
    if words[:4] == ["uv", "tool", "install", "--compile-bytecode"] and len(words) == 5:
        return None
    if command in UV_COMMANDS:
        return None
    return "not a command"


def render_examples(release: str) -> dict:
    """Render the example project's guides, keyed by file name.

    Render them the way the stored copies hold them: the guides of a site
    that is a recipient and of one that isn't, and every other role's.
    """
    project = read_config(EXAMPLES / PROJECT_FILE)
    deployment = read_config(EXAMPLES / DEPLOYMENT_FILE)
    return {
        guide_name(role, site): render(
            project, deployment, release, role, site, generated=EXAMPLE_GENERATED
        )
        for role, site in roles_sent_to(_stored_sites(project), GUIDE_ROLES)
    }


@pytest.fixture(name="guides", scope="module")
def _guides() -> dict:
    """Render the guides of the example project once."""
    return render_examples(RELEASE)


class TestGuides:
    """The guides that pprl guides writes for each role."""

    def test_example_guides_current(self, guides: dict) -> None:
        """The stored example guides match what pprl guides renders now."""
        for name, page in guides.items():
            assert_text_matches(page, EXAMPLE_GUIDES / name, f"guide {name}")
        assert sorted(p.name for p in EXAMPLE_GUIDES.iterdir()) == sorted(guides)

    def test_walkthrough_cites_guides(self, guides: dict) -> None:
        """The walkthrough's steps are the process's, citing the guides correctly.

        docs/walkthrough.md has one step for each step of process.yml, under
        its number. Each has a Guide line that names, for each role the step
        involves, the guide and its step that holds the process step. Each
        pprl command the walkthrough step runs is in a guide step it names.
        """
        project = read_config(EXAMPLES / PROJECT_FILE)
        steps = read_text(WALKTHROUGH).split("\n## Step ")[1:]
        numbers = [step.split(".", 1)[0] for step in steps]
        expected = [str(n) for n in range(1, len(process_steps()) + 1)]
        assert numbers == expected, f"The walkthrough's steps are {numbers}"
        problems = []
        for number, (step, process) in enumerate(
            zip(steps, process_steps(), strict=True), 1
        ):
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
                site = "site_a" if who == "site" else who
                role = "site" if site in project["sites"] else who
                roles.add(role)
                name = guide_name(role, site if role == "site" else None)
                if name not in guides:
                    problems.append(f"Step {heading}: no {who} guide")
                    continue
                held = guide_steps(role, recipient=site in project["recipients"])
                holding = [
                    letter
                    for letter, numbers in zip(
                        string.ascii_uppercase, held.values(), strict=False
                    )
                    if number in numbers
                ]
                if letters != holding:
                    problems.append(
                        f"Step {heading}: {name} holds it in {holding}, not {letters}"
                    )
                sections = _guide_steps(guides[name])
                shown += "".join(sections.get(letter, "") for letter in letters)
            if missing := set(step_roles(process)) - roles:
                problems.append(f"Step {heading}: no guide for {sorted(missing)}")
            problems += [
                f"Step {heading}: {command!r} is in none of the steps it names"
                for command in _WALKTHROUGH_COMMAND.findall(step)
                if command not in shown
            ]
        assert not problems, "\n".join(problems)

    def test_generated_at(self) -> None:
        """Every guide from one run shows the same time, in header and footer."""
        project = read_config(EXAMPLES / PROJECT_FILE)
        deployment = read_config(EXAMPLES / DEPLOYMENT_FILE)
        pages = guides(project, deployment, RELEASE, EXAMPLE_GENERATED)
        shown = "2026-11-16 08:30:00"
        assert len(pages) == len(roles_sent_to(project["sites"], GUIDE_ROLES))
        for name, page in pages.items():
            assert f"pprl {RELEASE}, generated at {shown}." in page, name
            assert f"This guide was generated at {shown} for " in page, name

    @pytest.mark.parametrize("name", list(_example()[1]))
    def test_steps_numbered(self, guides: dict, name: str) -> None:
        """A guide's steps are lettered from A, one for each of its role's steps."""
        project, roles = _example()
        role, site = roles[name]
        letters = list(_guide_steps(guides[name]))
        steps = guide_steps(role, recipient=site in project["recipients"])
        expected = list(string.ascii_uppercase[: len(steps)])
        assert letters == expected, f"{name} letters its steps {letters}"

    @pytest.mark.parametrize("name", list(_example()[1]))
    def test_process_steps(self, guides: dict, name: str) -> None:
        """A guide's steps hold, in order, each process step that involves its role.

        Each heading gives the process steps its step holds, and together
        they are every step of process.yml that involves the role, each once,
        in order. A site that isn't a recipient has no recipient-only step.
        """
        project, roles = _example()
        role, site = roles[name]
        recipient = site in project["recipients"]
        shown = []
        for _, held in _HEADING.findall(guides[name]):
            for part in re.split(r", | and ", held) if held else []:
                first, _, last = part.partition(" to ")
                shown += range(int(first), int(last or first) + 1)
        expected = [
            n
            for n, step in enumerate(process_steps(), 1)
            if role in step_roles(step)
            and (recipient or role != "site" or not step.get("recipients_only"))
        ]
        assert shown == expected, f"{name} holds process steps {shown}"

    @pytest.mark.parametrize("name", list(_example()[1]))
    def test_install_and_remove(self, guides: dict, name: str) -> None:
        """A guide installs uv and then pprl first, and removes them last.

        Its first step shows uv's installers, its second installs pprl, the
        step before last uninstalls pprl, and the last removes uv.
        """
        steps = list(_guide_steps(guides[name]).values())
        shown = [[t for k, t in _Code(s).found if k == "command"] for s in steps]
        first, second, before_last, last = shown[0], shown[1], shown[-2], shown[-1]
        assert {UV_INSTALL_UNIX, UV_INSTALL_WINDOWS} <= set(first), name
        assert any(c.startswith("uv tool install ") for c in second), name
        assert UNINSTALL_PPRL in before_last, name
        removal = {*UV_REMOVE_DATA, *UV_REMOVE_UNIX, *UV_REMOVE_WINDOWS}
        assert removal <= set(last), name

    @pytest.mark.parametrize("name", list(_example()[1]))
    def test_steps_cited(self, guides: dict, name: str) -> None:
        """Every step a guide cites by number is one of its own steps.

        In "steps N to M", N also comes before M.
        """
        page = guides[name]
        sections = _guide_steps(page)
        problems = []
        for cited in _STEP_CITED.finditer(page):
            first, joined, last = cited.groups()
            if missing := [n for n in (first, last) if n and n not in sections]:
                problems.append(f"{cited.group()!r}: no step {missing}")
            elif joined == "to" and first >= last:
                problems.append(f"{cited.group()!r}: not in order")
        assert not problems, "\n".join(problems)

    @pytest.mark.parametrize(
        "template",
        sorted(
            p.relative_to(TEMPLATES).as_posix() for p in TEMPLATES.glob("**/*.html")
        ),
    )
    def test_no_written_step_numbers(self, template: str) -> None:
        """A template refers to each step by its name, never by a letter or number."""
        text = read_text(TEMPLATES / template)
        written = [m.group() for m in _STEP_WRITTEN.finditer(text)]
        assert not written, f"{template} writes step numbers: {written}"

    @pytest.mark.parametrize("name", list(_example()[1]))
    def test_guide_matches_code(self, guides: dict, name: str) -> None:
        """Every command and file a guide shows matches the code.

        Each command a guide shows can be run by its role, and the role's
        commands appear in the order the role runs them. Only a recipient
        site runs pprl unpack. Each file and folder is named the way pprl
        names it.
        """
        project, roles = _example()
        role, site = roles[name]
        found = _Code(guides[name]).found
        files = _known_files(project, role, site)
        problems = []
        for kind, text in found:
            if kind == "command":
                problem = _command_problems(text, role)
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
        own = [c for c, cmd in _commands.COMMANDS.items() if cmd.role == role]
        if role == "site" and site not in project["recipients"]:
            own.remove("unpack")
        if role != "coordinator":
            assert list(dict.fromkeys(commands)) == own, f"{role} runs {own}, in order"

    @pytest.mark.parametrize("name", list(_example()[1]))
    def test_channels(self, guides: dict, name: str) -> None:
        """A guide's table of channels lists every pair its role is in, and no other.

        Each pair is a site participant and an agent: a site's guide lists
        its own with each agent, an agent's lists its own with each site,
        and the coordinator's lists every pair. The merged dataset goes back
        through the merge agent's channel with a recipient site only.
        """
        project, roles = _example()
        role, site = roles[name]
        deployment = read_config(EXAMPLES / DEPLOYMENT_FILE)
        contacts = deployment["contacts"]
        rows = _channel_rows(guides[name])
        if role == "site":
            pairs = [(site, agent) for agent in AGENTS]
        elif role in AGENTS:
            pairs = [(s, role) for s in project["sites"]]
        else:
            pairs = [(s, agent) for s in project["sites"] for agent in AGENTS]
        assert len(rows) == len(pairs), f"{name} lists {len(rows)} channels"
        for row, (pair, agent) in zip(rows, pairs, strict=True):
            other = agent if role == "site" else pair
            assert contacts[other]["email"] in row, f"{name}: {row}"
            others = set(project["sites"]) - {pair}
            assert not any(contacts[s]["email"] in row for s in others), row
            merged = agent == "merge" and pair in project["recipients"]
            assert (CHANNELS["merge"][1] in row) == merged, f"{name}: {row}"
