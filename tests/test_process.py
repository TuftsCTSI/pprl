"""Test the steps of a project: process.yml, the protocols it gives, and diagrams."""

import re

import pytest

from pprl_kit import _commands
from pprl_kit._commands import FILES
from pprl_kit._diagram import CARD_PADDING, bold_width, draw, lane_label
from pprl_kit._process import (
    KINDS,
    LINKAGE_REPORT,
    MERGED_DATASET,
    METHODS,
    OUTPUTS,
    Protocol,
    definitions,
    output_roles,
    protocol,
    separate_roles,
)
from pprl_kit._shared import Role
from pprl_kit.cli import PROJECT_COMMANDS
from tests.helpers import SOURCE_ROOT, assert_text_matches
from tests.test_guides import EVERY_ROLE

pytestmark = pytest.mark.maintainability

SEPARATE = separate_roles(["site_a", "site_b", "site_c"])
_COORDINATOR_SITE = {"coordinator": "site_a"}
_LINK_MERGE = {"link": "both", "merge": "both"}
_MERGE_RECIPIENT = {"merge": "both", "recipient": "both"}
# Every way that a merged dataset project may combine its roles: the roles that
# differ from SEPARATE, and the steps that the project gains and loses by it
COMBINATIONS = {
    "separate": ({}, set(), set()),
    "merge and recipient": (_MERGE_RECIPIENT, set(), {"send_merged"}),
    "coordinator and site": (_COORDINATOR_SITE, set(), set()),
    "link and merge": (_LINK_MERGE, {"delete_hashes"}, set()),
    "coordinator and site, merge and recipient": (
        _COORDINATOR_SITE | _MERGE_RECIPIENT,
        set(),
        {"send_merged"},
    ),
    "coordinator and site, link and merge": (
        _COORDINATOR_SITE | _LINK_MERGE,
        {"delete_hashes"},
        set(),
    ),
}
# The projects that stop at the linkage, by name, each with the combination of
# COMBINATIONS that it has. One that combines link and merge has no merge.
REPORTS = {
    "linkage report": "separate",
    "linkage report, coordinator and site": "coordinator and site",
}
# The steps of a linkage report project with every role separate
REPORT_STEPS = [
    "invite",
    "send_invitations",
    "init",
    "send_public_keys",
    "bundles",
    "send_bundles",
    "export_patients",
    "hash",
    "send_hashes",
    "link_for_report",
    "confirm_linked",
    "end",
    "destroy",
    "send_receipts",
    "report",
    "coordinator_destroy",
]
_COMMON_FIELDS = {"name", "kind", "outputs", "guide", "text"}
_CONDITIONS = {"only_if_also", "unless_also"}


def _combined(name: str) -> Protocol:
    """Return the protocol of a project in COMBINATIONS or REPORTS."""
    if name in REPORTS:
        return protocol(LINKAGE_REPORT, SEPARATE | COMBINATIONS[REPORTS[name]][0])
    return protocol(MERGED_DATASET, SEPARATE | COMBINATIONS[name][0])


def _separate(name: str) -> Protocol:
    """Return the protocol of the project ``name`` with every role separate."""
    return _combined("linkage report" if name in REPORTS else "separate")


class TestProcess:
    """process.yml: the steps of every project, in order."""

    def test_fields(self) -> None:
        """Every step has a unique name, and only the fields and values of its kind."""
        names = [step["name"] for step in definitions()]
        assert len(names) == len(set(names)), "Step names repeat"
        for step in definitions():
            name, kind = step["name"], step["kind"]
            assert kind in KINDS, f"{name}: kind {kind}"
            assert step["outputs"], f"{name} is in no project"
            assert set(step["outputs"]) <= set(OUTPUTS), name
            if kind == "transfer":
                needed = _COMMON_FIELDS | {"from", "to", "method"}
                optional = _CONDITIONS | {"file", "carries", "keeps"}
                involved = [*step["from"], *step["to"]]
                assert step["method"] in METHODS, f"{name}: method"
                assert ("carries" in step) == ("keeps" in step), name
                carried = step.get("carries", {})
                assert set(carried) <= set(step["to"]), name
                items = {item for held in carried.values() for item in held}
                assert set(step.get("keeps", [])) <= items, name
            else:
                needed = _COMMON_FIELDS | {"roles"}
                optional = _CONDITIONS | {"makes", "deletes"}
                involved = step["roles"]
            assert needed <= set(step) <= needed | optional, name
            assert involved, f"{name} involves no role"
            assert len(involved) == len(set(involved)), f"{name} repeats a role"
            others = [step[key] for key in _CONDITIONS if key in step]
            assert {*involved, *others} <= set(Role), name
            assert set(step["guide"]) == set(involved), f"{name}: guide"
        for output in OUTPUTS:
            roles = set(output_roles(output))
            assert {Role.COORDINATOR, Role.SITE, Role.LINK} <= roles, output
            used = {
                role
                for step in definitions()
                if output in step["outputs"]
                for key in ("roles", "from", "to")
                for role in step.get(key, ())
            }
            assert roles <= used, f"{output} has a role in none of its steps"

    def test_files(self) -> None:
        """Each file that the commands send has one transfer, between the same roles.

        It goes through the pair's channel, unless it is for the coordinator.
        Everything else goes by email.
        """
        sent = {}
        for step in definitions():
            if step["kind"] != "transfer":
                continue
            name, key = step["name"], step.get("file")
            by_channel = key is not None and step["to"] != ["coordinator"]
            assert step["method"] == ("channel" if by_channel else "email"), name
            if key is not None:
                assert key not in sent, f"{name} sends {key} again"
                sent[key] = step
                assert step["to"] == [FILES[key].sent_to_role], name
                writers = [
                    c.role for c in _commands.COMMANDS.values() if key in c.writes
                ]
                assert step["from"] == (writers or list(_commands.ROLE_FILES)), name
        assert set(sent) == {key for key, file in FILES.items() if file.sent_to}

    @pytest.mark.parametrize("output", OUTPUTS)
    def test_commands(self, output: str) -> None:
        """Each command is one its roles can run, and each role's come in order.

        Every role makes its workspace first, the coordinator with pprl
        invite and every other with pprl init, and ends with pprl destroy.
        A linkage report project packs, merges and unpacks nothing.
        """
        run: dict[str, list[str]] = {role: [] for role in output_roles(output)}
        for step in protocol(output, SEPARATE).steps:
            if step.kind != "command":
                continue
            words = step.text.split()
            assert words[:1] == ["pprl"], step.name
            assert len(words) == 2, step.name
            for role in step.roles:
                allowed = EVERY_ROLE | {
                    n for n, c in _commands.COMMANDS.items() if c.role == role
                }
                if role == "coordinator":
                    allowed = EVERY_ROLE | set(PROJECT_COMMANDS)
                assert words[1] in allowed, f"{role} cannot run {step.text}"
                run[role].append(words[1])
        for role, commands in run.items():
            first = "invite" if role == Role.COORDINATOR else "init"
            assert commands[0] == first, f"{role} starts with {commands[0]}"
            assert commands[-1] == "destroy", f"{role} ends with {commands[-1]}"
            own = [n for n, c in _commands.COMMANDS.items() if c.role == role]
            if output == LINKAGE_REPORT:
                own = [n for n in own if n not in ("pack", "merge", "unpack")]
            assert [c for c in commands if c in own] == own, f"{role} runs {own}"

    def test_linkage_report(self) -> None:
        """A linkage report project ends with the linkage, and has no tables.

        The link agent confirms that the linkage is done, and the sites keep
        their identifiers until they destroy their workspaces.
        """
        report = protocol(LINKAGE_REPORT, SEPARATE)
        assert [step.name for step in report.steps] == REPORT_STEPS
        assert list(report.participants) == [
            "coordinator",
            *SEPARATE["sites"],
            "link",
        ]
        assert report.step("confirm_linked").sends == (("link", "coordinator"),)
        assert "identifiers" in report.step("destroy").deletes


@pytest.mark.parametrize("combination", [*COMBINATIONS, *REPORTS])
class TestProtocol:
    """The protocol of a project, however its roles are combined."""

    def test_steps(self, combination: str) -> None:
        """A combination adds and leaves out only its own steps, numbered in order."""
        _, gained, lost = COMBINATIONS[REPORTS.get(combination, combination)]
        steps = _combined(combination).steps
        names = {step.name for step in steps}
        assert names == {step.name for step in _separate(combination).steps} - lost | (
            gained
        )
        assert [step.number for step in steps] == list(range(1, len(steps) + 1))

    def test_participants(self, combination: str) -> None:
        """Each participant has one workspace to make and one to destroy.

        Nobody sends themselves anything, and everyone else gets one of each
        file from the coordinator.
        """
        project = _combined(combination)
        for step in project.steps:
            assert all(sender != to for sender, to in step.sends), step.name
            assert {p for send in step.sends for p in send} <= set(step.people)
        commands = [step for step in project.steps if step.kind == "command"]
        others = []
        for person, who in project.participants.items():
            run = [step.text for step in commands if person in step.people]
            made = run.count("pprl init") + run.count("pprl invite")
            assert made == 1, f"{person} runs {run}"
            assert run.count("pprl destroy") == 1, f"{person} runs {run}"
            if Role.COORDINATOR not in who.roles:
                others.append(person)
        for name in ("send_invitations", "send_bundles", "end"):
            assert sorted(to for _, to in project.step(name).sends) == sorted(others)
        for name in ("send_public_keys", "send_receipts"):
            assert sorted(by for by, _ in project.step(name).sends) == sorted(others)

    def test_guides(self, combination: str) -> None:
        """A participant's guide covers each of their steps once, in order."""
        project = _combined(combination)
        for person in project.participants:
            own = [step for step in project.steps if person in step.people]
            for step in own:
                covering = {step.guide[role] for role in step.people[person]}
                assert len(covering) == 1, f"{person}, {step.name}: {covering}"
            covered = [n for held in project.guide(person).values() for n in held]
            assert covered == [step.number for step in own], person

    def test_items(self, combination: str) -> None:
        """Everyone who can read a sensitive item had it first, and then deletes it."""
        project = _combined(combination)
        readers: dict[str, set[str]] = {}
        for step in project.steps:
            for item in step.makes:
                assert item not in readers, f"{step.name} makes the {item} again"
                readers[item] = set(step.people)
            for role, items in step.carries.items():
                senders = {sender for sender, _ in step.sends}
                to = {p for p, roles in step.people.items() if role in roles}
                for item in items:
                    assert senders <= readers[item], f"{step.name} lacks the {item}"
                    # A sender who also holds the receiving role has a copy too.
                    keep = {p for p in senders if role in project.participants[p].roles}
                    gone = set() if item in step.keeps else senders - keep
                    readers[item] = readers[item] - gone | to
            # A step deletes an item only from those who have it, if any do.
            for item in step.deletes:
                readers[item] = readers.get(item, set()) - set(step.people)
        left = {item: people for item, people in readers.items() if people}
        assert not left, f"Never deleted: {left}"


def _check_lanes(project: Protocol) -> None:
    """Check that a diagram has a lane for each participant, and each pair an arrow.

    So it is in the README's diagram and in every guide's. Each participant
    in a command or action has one pill, which the sites in the stack share.
    Each lane's heading fits its box.
    """
    stacked = [
        p
        for p, who in project.participants.items()
        if who.site and Role.COORDINATOR not in who.roles
    ]
    for reader in (None, *project.participants):
        drawn = draw(project, reader)
        lanes = re.findall(r'<g class="lane[^"]*" data-lane="([^"]+)"', drawn)
        assert sorted(lanes) == sorted(project.participants), reader
        for width, texts in re.findall(
            r'<g class="lane[^"]*" data-lane="[^"]+"><rect [^>]*width="([\d.]+)"'
            r"[^>]*/>(.*?)</g>",
            drawn,
        ):
            for line in re.findall(r">([^<]+)</text>", texts):
                assert bold_width(line) + 2 * CARD_PADDING <= float(width), line
        for step in project.steps:
            [row] = re.findall(
                rf'<g class="row[^"]*" data-step="{step.number}">(.*?)\n</g>\n',
                drawn,
                re.DOTALL,
            )
            arrows = re.findall(r'data-from="([^"]+)" data-to="([^"]+)"', row)
            assert sorted(arrows) == sorted(step.sends), (reader, step.name)
            pills = [p.split() for p in re.findall(r'data-lanes="([^"]+)"', row)]
            assert sorted(p for pill in pills for p in pill) == sorted(
                [] if step.method else step.people
            ), (reader, step.name)
            shared = [pill for pill in pills if set(pill) & set(stacked)]
            assert shared in ([], [stacked]), (reader, step.name)


@pytest.mark.parametrize("count", [1, 2, 3])
def test_diagram_lanes(count: int) -> None:
    """Every site has a lane of its own, however many there are."""
    _check_lanes(
        protocol(MERGED_DATASET, separate_roles(["site_a", "site_b", "site_c"][:count]))
    )


@pytest.mark.parametrize("combination", [*COMBINATIONS, *REPORTS])
def test_combined_lanes(combination: str) -> None:
    """A participant who holds several roles has one lane, headed with each role.

    A site that the coordinator holds is in the coordinator's lane, and not
    among the stacked sites.
    """
    project = _combined(combination)
    _check_lanes(project)
    headings = draw(project)
    for person, who in project.participants.items():
        label = lane_label(who.roles, who.site)
        [shown] = re.findall(rf'data-lane="{re.escape(person)}">(.*?)</g>', headings)
        assert " ".join(re.findall(r">([^<]+)</text>", shown)) == label


def test_long_combined_lane() -> None:
    """A lane whose heading is too long for one line is widened to fit it."""
    site = "s" * 64
    roles = separate_roles([site, "site_b", "site_c"]) | {"coordinator": site}
    _check_lanes(protocol(MERGED_DATASET, roles))


@pytest.mark.parametrize(
    ("name", "scheme"), [("process", "light"), ("process-dark", "dark")]
)
def test_readme_diagrams_current(name: str, scheme: str) -> None:
    """The README's diagrams match what the code draws now."""
    drawn = draw(protocol(MERGED_DATASET, SEPARATE), scheme=scheme)
    assert_text_matches(drawn, SOURCE_ROOT / "docs" / f"{name}.svg", f"diagram {name}")
