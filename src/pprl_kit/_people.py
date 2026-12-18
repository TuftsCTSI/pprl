"""Check `people`, project.yml's list of participants, and say who holds what.

Each entry is one participant: their name, their email address, and what
they hold. A participant holds a ``role`` (the coordinator, link, merge or
recipient) or a ``site``, whose participant they are:

    people:
      - {name: Jo Example, email: jo@example.org, role: coordinator}
      - {name: Ana Example, email: ana@example.org, site: site_a}
      - {name: Lee Example, email: lee@example.org, role: link}

``role`` may also be a list of roles. A person who holds more than one role,
or a role and a site, holds a combination. pprl allows only the
combinations in COMBINATIONS, and only if the coordinator waives role
separation with `waive_role_separation: true`. Without a combination, it is
false. A combination that adds a risk is explained, and pprl invite asks
the coordinator to accept it (see ``risks``): the coordinator who is also a
site's participant, and one link and merge agent.

The sites are in the order of `people`. People's names and email addresses
go into the guides, and nowhere else: a message names a person by what they
hold, or else by their place in the list.
"""

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import _messages as msg
from . import _wording
from ._messages import Label
from ._names import SITE, check_names
from ._process import OUTPUTS, output_roles
from ._shared import Role, is_text, participant_name, repeated

if TYPE_CHECKING:
    from collections.abc import Sequence

    from ._ui import ValidationContext
    from ._wording import Message

# What every entry gives, and what it may hold.
CONTACT_KEYS = ("name", "email")
HOLDING_KEYS = ("role", "site")
# The roles that an entry's `role` can name, in the order that messages list
# them. A project has those of its output (see _process.output_roles).
HELD_ROLES = (Role.COORDINATOR, Role.LINK, Role.MERGE, Role.RECIPIENT)
# The roles that one person may hold together, each with the risk it adds,
# or None if it adds none. Any other combination is refused, even with role
# separation waived.
COMBINATIONS: dict[frozenset[Role], Message | None] = {
    frozenset({Role.MERGE, Role.RECIPIENT}): None,
    frozenset({Role.COORDINATOR, Role.SITE}): msg.RISK_COORDINATOR_SITE,
    frozenset({Role.LINK, Role.MERGE}): msg.RISK_LINK_MERGE,
}
# The fewest sites a project can have.
FEWEST_SITES = 2
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


@dataclass(frozen=True)
class Person:
    """A participant: their name and email address, and what they hold.

    ``roles`` are the roles other than a site's, in the order of HELD_ROLES.
    """

    name: str
    email: str
    roles: tuple[Role, ...] = ()
    site: str | None = None

    @property
    def held(self) -> tuple[Role, ...]:
        """Return every role the person holds, a site's included, in Role's order."""
        named = {*self.roles, *((Role.SITE,) if self.site else ())}
        return tuple(role for role in Role if role in named)

    @property
    def owner(self) -> str:
        """Name the person, for their own files (see ``participant_name``).

        >>> Person("Ana Example", "ana@example.org", site="site_a").owner
        'site_a'
        >>> Person("Max Example", "max@example.org", (Role.MERGE, Role.RECIPIENT)).owner
        'merge'
        """
        return participant_name(self.held, self.site)


def _who(entry: object, number: int) -> str:
    """Name an entry of `people` by what it holds, or by its place in the list.

    >>> _who({"role": "link"}, 3), _who({"role": ["merge"], "site": "a"}, 4)
    ('the person with `role: link`', 'the person with `site: a`')
    >>> _who({"name": "Ana Example"}, 2)
    'the person in entry 2'
    """
    if isinstance(entry, dict):
        site, role = entry.get("site"), entry.get("role")
        if is_text(site):
            return msg.PERSON_WITH_SITE(site=site)
        if is_text(role):
            return msg.PERSON_WITH_ROLE(role=role)
    return msg.PERSON_AT(n=number)


def _listed_roles(value: object) -> list:
    """Return what an entry's `role` gives, as a list: one role, or several.

    >>> _listed_roles("link"), _listed_roles(["merge", "recipient"])
    (['link'], ['merge', 'recipient'])
    """
    return value if isinstance(value, list) else [value]


def _roles(ctx: ValidationContext, who: str, value: object) -> tuple[Role, ...] | None:
    """Return the roles that an entry's `role` gives, or None if it is not valid."""
    listed = _listed_roles(value)
    roles = [Role(r) for r in listed if isinstance(r, str) and r in HELD_ROLES]
    if not listed or len(roles) < len(listed) or repeated(roles):
        ctx.fail(
            Label.PEOPLE,
            msg.PERSON_ROLE_INVALID(
                who=who,
                allowed=_wording.listed(HELD_ROLES),
                value=_wording.shown(value),
            ),
        )
        return None
    return tuple(role for role in HELD_ROLES if role in roles)


def _person(ctx: ValidationContext, entry: object, number: int) -> Person | None:
    """Check one entry of `people`, and return the person, or None if not valid."""
    who = _who(entry, number)
    if not isinstance(entry, dict):
        value = _wording.supplied(_wording.shown(entry))
        ctx.fail(Label.PEOPLE, msg.PERSON_NOT_BLOCK(who=who, value=value))
        return None
    allowed = (*CONTACT_KEYS, *HOLDING_KEYS)
    found = len(ctx.rows)
    if missing := [key for key in CONTACT_KEYS if key not in entry]:
        ctx.fail(Label.PEOPLE, msg.PERSON_SETTINGS_MISSING(who=who, keys=missing))
    if unknown := sorted(str(key) for key in entry if key not in allowed):
        ctx.fail(
            Label.PEOPLE,
            msg.PERSON_SETTINGS_UNKNOWN(
                who=who,
                keys=[_wording.supplied(key) for key in unknown],
                allowed=_wording.listed(allowed),
            ),
        )
    name, email = entry.get("name"), entry.get("email")
    if not missing and not (
        is_text(name) and isinstance(email, str) and _EMAIL.fullmatch(email)
    ):
        ctx.fail(Label.PEOPLE, msg.PERSON_CONTACT_INVALID(who=who))
    if not any(key in entry for key in HOLDING_KEYS):
        ctx.fail(Label.PEOPLE, msg.PERSON_HOLDS_NOTHING(who=who))
    roles = _roles(ctx, who, entry["role"]) if "role" in entry else ()
    if len(ctx.rows) > found or roles is None:
        return None
    return Person(str(name), str(email), roles, entry.get("site"))


def _check_sites(ctx: ValidationContext, people: list) -> bool:
    """Check the sites in the entries of `people`: their names, and their number.

    Each entry that has a `site` gives one, whether or not the rest of the
    entry is valid.
    """
    names = [
        entry["site"] for entry in people if isinstance(entry, dict) and "site" in entry
    ]
    if not check_names(ctx, Label.SITES, names, SITE):
        return False
    if len(names) < FEWEST_SITES:
        ctx.fail(Label.SITES, msg.SITES_TOO_FEW(count=len(names)))
        return False
    return True


def _check_roles(
    ctx: ValidationContext, people: Sequence[Person], output: object
) -> None:
    """Check that each role of the project is held, and by one person only.

    The project's roles are those of ``output``. If it is not an output,
    which is reported elsewhere, only repeated roles are checked.
    """
    held = [role for person in people for role in person.roles]
    if output in OUTPUTS:
        roles = output_roles(str(output))
        needed = [role for role in HELD_ROLES if role in roles]
        if missing := [str(role) for role in needed if role not in held]:
            ctx.fail(Label.PEOPLE, msg.ROLE_MISSING(roles=missing))
        if unused := [str(r) for r in HELD_ROLES if r in held and r not in roles]:
            ctx.fail(Label.PEOPLE, msg.ROLE_NOT_IN_OUTPUT(roles=unused, output=output))
    if twice := [str(role) for role in HELD_ROLES if held.count(role) > 1]:
        ctx.fail(Label.PEOPLE, msg.ROLE_REPEATED(roles=twice))


def _who_of(person: Person) -> str:
    """Name a checked person by what they hold, as ``_who`` names their entry."""
    if person.site:
        return msg.PERSON_WITH_SITE(site=person.site)
    return msg.PERSON_WITH_ROLE(role=person.roles[0])


def _roles_of(person: Person) -> str:
    """Name the roles that a checked person holds, a site's included.

    >>> _roles_of(Person("Ana Example", "ana@example.org", (Role.MERGE,), "site_a"))
    'the roles site and merge'
    """
    return msg.PERSON_ROLES(roles=_wording.listed_and(person.held))


def _check_separation(
    ctx: ValidationContext, people: Sequence[Person], waive: object
) -> None:
    """Check each combination of roles in ``people``, and `waive_role_separation`.

    A combination that pprl allows needs ``waive`` to be true, and any other
    is refused. Without ``waive``, a combination that adds a risk is refused
    with the risk explained. ``waive`` is true only for a project with a
    combination.
    """
    combined = [person for person in people if len(person.held) > 1]
    for person in combined:
        found = {"who": _who_of(person), "roles": _roles_of(person)}
        if frozenset(person.held) not in COMBINATIONS:
            ctx.fail(Label.PEOPLE, msg.ROLES_COMBINED(**found))
        elif waive is False and (risk := _risk(person)) is not None:
            ctx.fail(Label.WAIVE, msg.WAIVE_RISKY(**found, risk=risk))
        elif waive is False:
            ctx.fail(Label.WAIVE, msg.WAIVE_NEEDED(**found))
    if not isinstance(waive, bool):
        ctx.fail(Label.WAIVE, msg.WAIVE_INVALID(value=_wording.shown(waive)))
    elif waive and not combined:
        ctx.fail(Label.WAIVE, msg.WAIVE_UNNEEDED())


def _risk(person: Person) -> str | None:
    """Explain the risk of the combination that ``person`` holds, or return None.

    The combination is one that pprl allows, or else ``person`` holds none.
    """
    risk = COMBINATIONS.get(frozenset(person.held))
    return None if risk is None else risk(site=person.site)


def risks(people: Sequence[Person]) -> list[tuple[Person, str]]:
    """List each of ``people`` whose combination adds a risk, with the risk.

    The people are checked, so each combination is one that pprl allows.
    They are in the order of `people`. The coordinator accepts each risk at
    a prompt of its own.
    """
    return [(person, risk) for person in people if (risk := _risk(person)) is not None]


def check_people(
    ctx: ValidationContext, people: object, waive: object, output: object
) -> list[Person] | None:
    """Check `people`, and `waive_role_separation`, which is ``waive``.

    The roles must be those of a project with ``output``, if it is one.

    Return the people if every entry is valid and the sites can be used,
    even if the roles are not. ``ctx`` records each problem.
    """
    if not (isinstance(people, list) and people):
        value = _wording.supplied(_wording.shown(people))
        ctx.fail(Label.PEOPLE, msg.PEOPLE_NOT_LIST(value=value))
        return None
    checked = [_person(ctx, entry, n) for n, entry in enumerate(people, 1)]
    sites_ok = _check_sites(ctx, people)
    if any(person is None for person in checked):
        return None
    found = [person for person in checked if person is not None]
    emails = repeated(person.email.lower() for person in found)
    if emails:
        who = [_who_of(p) for p in found if p.email.lower() in emails]
        ctx.fail(Label.PEOPLE, msg.EMAILS_REPEATED(who=_wording.listed(who)))
    _check_roles(ctx, found, output)
    _check_separation(ctx, found, waive)
    return found if sites_ok else None


def sites_of(people: Sequence[Person]) -> list[str]:
    """List the sites, in the order of `people`.

    >>> sites_of([Person("A", "a@b.c", site="site_b"), Person("C", "c@b.c", site="x")])
    ['site_b', 'x']
    """
    return [person.site for person in people if person.site]


def invited(people: Sequence[Person]) -> list[Person]:
    """List the people whom the coordinator invites: all but the coordinator.

    The sites' participants come first, in the order of `people`, then the
    others, by the first of their roles in Role's order.
    """
    order = list(Role)
    others = [person for person in people if Role.COORDINATOR not in person.held]
    return sorted(others, key=lambda person: order.index(person.held[0]))


def bundled(people: Sequence[Person]) -> list[Person]:
    """List the people who get a bundle: all who hold a role but the coordinator's.

    They are in the order of ``invited``. A coordinator who is also a site's
    participant is among them, in their site's place.
    """
    order = list(Role)
    found = [p for p in people if any(r != Role.COORDINATOR for r in p.held)]
    return sorted(found, key=lambda person: order.index(person.held[0]))


def bundled_roles(person: Person) -> tuple[Role, ...]:
    """Return the roles of ``person`` that their bundle has a part for.

    >>> jo = Person("Jo Example", "jo@example.org", (Role.COORDINATOR,), "site_a")
    >>> [str(role) for role in bundled_roles(jo)]
    ['site']
    """
    return tuple(role for role in person.held if role != Role.COORDINATOR)


def holder(people: Sequence[Person], role: str) -> Person:
    """Return the person who holds ``role``, which is not a site's."""
    [found] = [person for person in people if role in person.roles]
    return found


def project_roles(people: Sequence[Person]) -> dict:
    """Return who holds each role, as a project's protocol takes them.

    Each person is called by the name of their files (see ``Person.owner``).
    A role that nobody holds is left out.
    """
    roles: dict = {
        str(role): person.owner for person in people for role in person.roles
    }
    return roles | {"sites": {p.site: p.owner for p in people if p.site}}


def read_people(project: dict) -> list[Person]:
    """Return the people of a project whose settings are checked."""
    return [
        Person(
            entry["name"],
            entry["email"],
            tuple(r for r in HELD_ROLES if r in _listed_roles(entry.get("role"))),
            entry.get("site"),
        )
        for entry in project["people"]
    ]
