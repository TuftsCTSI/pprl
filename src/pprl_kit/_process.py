"""Work out a project's protocol: its steps, in order, and who does each.

process.yml defines every step, with the roles that take part in it. A
project's output and the people who hold its roles decide which steps it has,
and so how they are numbered (see ``protocol``). The guides and the diagrams
are made from the result, and nothing else decides whether a step applies.

A person who holds several roles is one participant. They take part in a step
once, whichever of their roles are in it, and never send themselves anything.
"""

from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

from ._io import load_yaml
from ._shared import Role

if TYPE_CHECKING:
    from collections.abc import Mapping

PROCESS_FILE = Path(__file__).parent / "process.yml"
KINDS = ("command", "action", "transfer")
METHODS = ("email", "channel")
# What a project can produce: the sites' tables, merged, or only the report
# of how their patients link.
MERGED_DATASET = "merged_dataset"
LINKAGE_REPORT = "linkage_report"
OUTPUTS = (MERGED_DATASET, LINKAGE_REPORT)


@dataclass(frozen=True)
class Participant:
    """A person who takes part in a project: their roles, and their site if any."""

    roles: tuple[Role, ...]
    site: str | None = None


@dataclass(frozen=True, kw_only=True)
class Step:
    """A step of one project's protocol.

    ``people`` gives each participant in the step, with the roles in which
    they take part. ``roles`` are those who do a command or an action, and
    ``senders`` and ``receivers`` those of a transfer. ``sends`` pairs each
    participant who sends with each who receives. The other fields are as
    process.yml describes them.
    """

    number: int
    name: str
    kind: str
    text: str
    guide: Mapping[str, str]
    people: Mapping[str, tuple[Role, ...]]
    roles: tuple[Role, ...] = ()
    senders: tuple[Role, ...] = ()
    receivers: tuple[Role, ...] = ()
    sends: tuple[tuple[str, str], ...] = ()
    method: str | None = None
    file: str | None = None
    makes: tuple[str, ...] = ()
    deletes: tuple[str, ...] = ()
    carries: Mapping[str, tuple[str, ...]]
    keeps: tuple[str, ...] = ()

    @property
    def involved(self) -> tuple[Role, ...]:
        """Return every role that does the step, sends in it or receives in it."""
        named = {*self.roles, *self.senders, *self.receivers}
        return tuple(role for role in Role if role in named)


@dataclass(frozen=True)
class Protocol:
    """A project's participants, by what its ``roles`` call them, and its steps."""

    participants: Mapping[str, Participant]
    steps: tuple[Step, ...]

    def step(self, name: str) -> Step:
        """Return the step called ``name``."""
        [found] = [step for step in self.steps if step.name == name]
        return found

    def holder(self, role: str) -> str:
        """Return the participant who holds ``role``, which is not a site's.

        >>> protocol(MERGED_DATASET, separate_roles(["site_a"])).holder("link")
        'link'
        """
        [found] = [p for p, held in self.participants.items() if role in held.roles]
        return found

    def receivers(self, name: str) -> list[str]:
        """List the participants who are sent something in the step ``name``."""
        return list(dict.fromkeys(to for _, to in self.step(name).sends))

    def guide(self, person: str) -> dict[str, tuple[int, ...]]:
        """Return ``person``'s guide steps, in order, with the steps each covers.

        >>> separate = protocol(MERGED_DATASET, separate_roles(["site_a", "site_b"]))
        >>> separate.guide("recipient")["store"], separate.guide("merge")["merge"]
        ((18, 19), (14, 15))
        """
        found: dict[str, tuple[int, ...]] = {}
        for step in self.steps:
            if person in step.people:
                name = step.guide[step.people[person][0]]
                found[name] = (*found.get(name, ()), step.number)
        return found


@cache
def _process() -> dict:
    """Return what process.yml holds."""
    process = load_yaml(PROCESS_FILE)
    if not isinstance(process, dict):  # Never: process.yml is part of pprl.
        raise TypeError(PROCESS_FILE)
    return process


def definitions() -> list[dict]:
    """Return every step that process.yml defines, in order, as it is there."""
    return _process()["steps"]


def output_roles(output: str) -> tuple[Role, ...]:
    """Return the roles of a project with ``output``, in Role's order.

    >>> [str(role) for role in output_roles(LINKAGE_REPORT)]
    ['coordinator', 'site', 'link']
    """
    named = _process()["outputs"][output]
    return tuple(role for role in Role if role in named)


def separate_roles(sites: list[str]) -> dict:
    """Return the roles of a project in which a different person holds each.

    Each person is called by their site or role.

    >>> separate_roles(["site_a"])["sites"], separate_roles(["site_a"])["link"]
    ({'site_a': 'site_a'}, 'link')
    """
    others = {str(role): str(role) for role in Role if role != Role.SITE}
    return {**others, "sites": {site: site for site in sites}}


def _participants(output: str, roles: Mapping) -> dict[str, Participant]:
    """Return each person whom ``roles`` names, with all that they hold.

    Only the roles of a project with ``output`` count, and a person who
    holds none of them is left out.
    """
    sites = {person: site for site, person in roles["sites"].items()}
    holders = {
        role: list(sites) if role == Role.SITE else [roles[role]]
        for role in output_roles(output)
        if role == Role.SITE or role in roles
    }
    people = dict.fromkeys(person for held in holders.values() for person in held)
    return {
        person: Participant(
            tuple(role for role, held in holders.items() if person in held),
            sites.get(person),
        )
        for person in people
    }


def _step(
    definition: dict, participants: Mapping[str, Participant], number: int
) -> Step | None:
    """Return a step of process.yml as it is in a project, or None if nobody does it."""
    also, unless = definition.get("only_if_also"), definition.get("unless_also")

    def taking(key: str) -> list[tuple[str, Role]]:
        """List who takes part under ``key``, each with a role they do it in."""
        return [
            (person, Role(role))
            for role in definition.get(key, ())
            for person, who in participants.items()
            if role in who.roles
            and (also is None or also in who.roles)
            and (unless is None or unless not in who.roles)
        ]

    doing = taking("roles")
    sent = [
        (sender, receiver)
        for sender in taking("from")
        for receiver in taking("to")
        if sender[0] != receiver[0]
    ]
    people: dict[str, tuple[Role, ...]] = {}
    for person, role in [*doing, *(end for pair in sent for end in pair)]:
        held = people.get(person, ())
        people[person] = held if role in held else (*held, role)
    if not people:
        return None
    return Step(
        number=number,
        **{key: definition[key] for key in ("name", "kind", "text", "guide")},
        people=people,
        roles=tuple(dict.fromkeys(role for _, role in doing)),
        senders=tuple(dict.fromkeys(role for (_, role), _ in sent)),
        receivers=tuple(dict.fromkeys(role for _, (_, role) in sent)),
        sends=tuple(dict.fromkeys((a, b) for (a, _), (b, _) in sent)),
        method=definition.get("method"),
        file=definition.get("file"),
        makes=tuple(definition.get("makes", ())),
        deletes=tuple(definition.get("deletes", ())),
        carries={to: tuple(i) for to, i in definition.get("carries", {}).items()},
        keeps=tuple(definition.get("keeps", ())),
    )


def protocol(output: str, roles: Mapping) -> Protocol:
    """Return the protocol of a project with this output and these roles.

    ``roles`` names the person who holds each role, and under ``sites``,
    the one for each site. The roles that the output has no steps for are
    left out. A person named more than once is
    one participant. A step that nobody is left in is left out, such as a
    transfer between two roles that one person holds.

    >>> roles = separate_roles(["site_a", "site_b"])
    >>> len(protocol(MERGED_DATASET, roles).steps)
    24
    >>> both = protocol(MERGED_DATASET, roles | {"merge": "max", "recipient": "max"})
    >>> len(both.steps), both.participants["max"].roles[0].value
    (23, 'merge')
    >>> report = protocol(LINKAGE_REPORT, roles)
    >>> len(report.steps), list(report.participants)
    (16, ['coordinator', 'site_a', 'site_b', 'link'])
    """
    participants = _participants(output, roles)
    steps: list[Step] = []
    for definition in definitions():
        if output not in definition["outputs"]:
            continue
        step = _step(definition, participants, len(steps) + 1)
        if step:
            steps.append(step)
    return Protocol(participants, tuple(steps))
