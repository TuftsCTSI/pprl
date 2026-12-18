"""Render the guides that ``pprl guides`` writes from project.yml.

Each participant follows a guide, which is one PDF file. pprl puts each guide
together from the text of each of its steps, in Typst's markup, using the
project's settings, then compiles it to PDF/A with Typst. A guide is a
checklist: its steps each have a box to tick, and say only what to do and how
to tell it worked. The rules that hold for every step are said once, before
the first, in the same words for every role. A step that is an exception to
a rule says so itself. Each guide is addressed to its reader by name, and
starts with the process diagram. The text of each step is stored once,
whichever guides have it, and the project's protocol decides which guides
those are.

The guides are the only files that hold the names and email addresses in
`people`. Every guide installs the release that `pprl_version` names, from
PyPI.

``pprl guides`` writes every other role's guide into that role's outbox
folder, next to its bundle: outbox/site_a/site_a.guide.pdf and one for each
other site, outbox/link/link.guide.pdf, outbox/merge/merge.guide.pdf and
outbox/recipient/recipient.guide.pdf. The coordinator's own guide,
coordinator.guide.pdf, is never sent, so it goes in the workspace itself.
Every guide names the running pprl-kit release, as the bundles do. A guide
holds nothing from another role's bundle unless its own role needs it.

Wherever a guide says to send a file, it names the person who receives it.
Questions and problems always go to the coordinator.
"""

import re
import string
from pathlib import Path
from string import Template
from typing import TYPE_CHECKING

import typst

from . import _messages as msg
from . import _wording
from ._bundle import bundle_name, invitation_name
from ._commands import FILES, ROLE_FILES, SITE
from ._config import load_config
from ._destroy import RECEIPTS, REPORT, receipt_name
from ._diagram import draw
from ._io import display_name, for_writing, for_writing_together, read_text
from ._messages import Label
from ._people import HELD_ROLES, Person, project_roles, read_people, sites_of
from ._process import Protocol, protocol
from ._project import (
    BUNDLE_ROLES,
    PROJECT_KEYS,
    check_project,
    roles_sent_to,
    site_tables,
)
from ._rules import rendered, rendered_requirements
from ._schema import field_types, required_fields
from ._shared import (
    DISTRIBUTION,
    OUTBOX,
    PROJECT_FILE,
    RELEASE,
    Role,
    guide_name,
    log_name,
    now,
    outbox,
    owner_name,
)
from ._ui import ValidationContext, add_work, advance, finish_progress, ok_user
from ._workspace import MARKER_NAME

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from datetime import datetime

# Every role other than the sites that gets a guide: the agents, the
# recipient, and the coordinator, last.
GUIDE_ROLES = (*BUNDLE_ROLES, Role.COORDINATOR)
# The steps that every guide begins and ends with, which are not part of a
# project's protocol.
FIRST_STEPS = ("install_uv", "install")
LAST_STEPS = ("uninstall", "remove_uv")
TEMPLATES = Path(__file__).parent / "templates"
# The text that a guide or its steps place within their own, as the value
# part_<name>: the text that several steps share, and the text on whom to ask,
# which is empty in the guide of the coordinator, whom everyone else asks.
SHARED_PARTS = ("workspace", "destroy")
QUESTIONS_PARTS = (
    "questions_heading",
    "questions",
    "questions_install",
    "questions_end",
)
# Where every guide sends the reader to install uv, and to remove it.
UV_INSTALL_URL = "https://docs.astral.sh/uv/getting-started/installation/"
UV_UNINSTALL_URL = f"{UV_INSTALL_URL}#uninstallation"
# The commands outside pprl that every guide shows, as uv's documentation
# gives them: checking uv, putting its tools on the PATH, and uninstalling
# pprl. uv names a tool by its package, pprl-kit, not by its command.
UV_VERSION = "uv --version"
UV_UPDATE_SHELL = "uv tool update-shell"
UNINSTALL_PPRL = f"uv tool uninstall {DISTRIBUTION}"
UV_COMMANDS = (UV_VERSION, UV_UPDATE_SHELL, UNINSTALL_PPRL)
# How every guide installs pprl: the project's release, from PyPI. uv picks
# the one wheel that PyPI holds for the release, and
# refuses it on a computer that its platform tags leave out.
# PyPI never replaces a file it holds, so the release names one wheel.
INSTALL = "uv tool install --compile-bytecode {requirement}"
# How a guide shows when it was generated: local time, then its offset from UTC.
GENERATED_FORMAT = "%Y-%m-%d %H:%M:%S"
# The PDF standard the guides meet: PDF/A-3b, for archiving.
PDF_STANDARD = "a-3b"
# The characters that have a meaning in Typst's markup. Text from elsewhere
# has each escaped with a backslash.
_MARKUP = re.compile(r"""([\\#$*_`<>@\[\]~=+/"'-])""")
# What a value of each field type must look like in a site's patient file.
_FIELD_FORMATS = {
    "text": "As your records have it.",
    "date": "yyyy-mm-dd, such as 1990-03-15, without a time.",
    "zip": "5 digits only, with any leading zeros, such as 02111.",
    "state": "2 capital letters, such as MA.",
}


def _guide_path(role: str, site: str | None = None) -> str:
    """Return where ``pprl guides`` writes a role's guide.

    In the coordinator's workspace, every guide goes in its role's outbox
    folder to be sent, except the coordinator's own.
    """
    name = guide_name(role, site)
    return name if role == Role.COORDINATOR else outbox(site or role, name)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _e(value: object) -> str:
    r"""Escape text for Typst's markup, so that it shows as it is.

    >>> print(_e("a_b [c] @d"))
    a\_b \[c\] \@d
    """
    return _MARKUP.sub(r"\\\1", str(value))


def _literal(text: str) -> str:
    r"""Write text as a Typst string, such as a command for a template to show.

    >>> print(_literal('rm -r "$(uv tool dir)"'))
    "rm -r \"$(uv tool dir)\""
    """
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def code(text: str, kind: str | None = None) -> str:
    """Format text as code: a file or folder, or a column or value.

    ``kind`` is "file" or None. The guides' tests check every file marked
    this way against the code. The call ends with a semicolon, which Typst
    takes as its end, so that a semicolon after it in the text still shows.
    """
    return f"#{kind or 'code'}({_literal(text)});"


def _listed(items: Iterable[str]) -> str:
    """Join items, which the caller has formatted, into a phrase: a, b and c."""
    listed = list(items)
    if not listed:  # Never: guides are made only from checked projects.
        raise AssertionError
    *rest, last = listed
    if not rest:
        return last
    if len(rest) == 1:
        return f"{rest[0]} and {last}"
    return ", ".join(rest) + " and " + last


def _person(person: Person) -> str:
    """Format a person as a name with an email link: Jo Example (jo@example.org)."""
    mailto = _literal(f"mailto:{person.email}")
    return f"{_e(person.name)} (#link({mailto})[{_e(person.email)}])"


def _cells(*cells: str) -> str:
    """Write one row of a Typst table, from cells already formatted."""
    return "  " + " ".join(f"[{c}]," for c in cells)


def _patient_columns(id_column: str, fields: dict) -> str:
    required = required_fields(fields)
    rows = [
        (
            code(id_column),
            (
                "Your own id for the patient, written exactly as in your tables. "
                "Never empty, and on one row only."
            ),
        )
    ]
    rows += [
        (
            code(name),
            _e(_FIELD_FORMATS[kind])
            + (" Needed to link the patient." if name in required else "")
            + " Empty if unknown.",
        )
        for name, kind in field_types(fields).items()
    ]
    return "\n".join(_cells(c, d) for c, d in rows)


def _site_tables(tables: dict) -> str:
    folder = FILES["tables_folder"].named()
    items = []
    for name, settings in site_tables(tables).items():
        listed = _listed(code(c) for c in settings["columns"])
        key = _listed(code(c) for c in settings["primary_key"])
        text = (
            f"- {code(f'{folder}{name}.csv', 'file')}: the columns "
            f"{listed}; one row for each {key}."
        )
        if settings["keep"]:
            kept = _listed(rendered(rule, code, _listed) for rule in settings["keep"])
            text += f" Only rows where {kept} are kept."
        if settings["censor"]:
            censored = _listed(code(c) for c in settings["censor"])
            text += f" pprl empties {censored} in every row."
        for requirement in rendered_requirements(settings, code, _listed):
            text += f" {requirement}."
        items.append(text)
    return "\n".join(items)


def guide_steps(steps: Protocol, person: str) -> dict[str, tuple[int, ...]]:
    """Return the steps of ``person``'s guide, in order, with those each covers.

    A guide letters its steps from A, and gives each the numbers of the
    project's steps that it covers. A template refers to a step only as
    $step_<name>, which is the step's letter.

    >>> from pprl_kit._process import MERGED_DATASET, separate_roles
    >>> separate = protocol(MERGED_DATASET, separate_roles(["site_a", "site_b"]))
    >>> guide_steps(separate, "coordinator")["bundles"]
    (6, 7, 8)
    """
    return {
        **dict.fromkeys(FIRST_STEPS, ()),
        **steps.guide(person),
        **dict.fromkeys(LAST_STEPS, ()),
    }


def pprl_steps(numbers: Iterable[int]) -> str:
    """Name the process steps that a guide step holds, as its heading shows them.

    >>> pprl_steps([4]), pprl_steps([4, 5]), pprl_steps([24, 25, 26])
    ('(PPRL step 4)', '(PPRL steps 4 and 5)', '(PPRL steps 24 to 26)')
    >>> pprl_steps([23, 24, 26])
    '(PPRL steps 23, 24 and 26)'
    """
    *rest, last = numbers
    if not rest:
        return f"(PPRL step {last})"
    if len(rest) > 1 and [*rest, last] == list(range(rest[0], last + 1)):
        return f"(PPRL steps {rest[0]} to {last})"
    return f"(PPRL steps {_listed(map(str, [*rest, last]))})"


def step_letters(steps: Protocol, person: str) -> dict[str, str]:
    """Return the letter of each step of ``person``'s guide, from A.

    >>> from pprl_kit._process import MERGED_DATASET, separate_roles
    >>> separate = protocol(MERGED_DATASET, separate_roles(["site_a", "site_b"]))
    >>> letters = step_letters(separate, "merge")
    >>> letters["install_uv"], letters["merge"], letters["end"]
    ('A', 'E', 'G')
    """
    return dict(zip(guide_steps(steps, person), string.ascii_uppercase, strict=False))


def _values(
    project: dict,
    release: str,
    role: str,
    site: str | None = None,
    *,
    steps: Protocol,
    generated: datetime,
) -> dict:
    """Return every placeholder value a template may use, escaped or as Typst.

    A command is a Typst string, which the template shows on a line of its
    own or in a sentence.
    """
    requirement = f"{DISTRIBUTION}=={release}"
    contacts = {person.owner: person for person in read_people(project)}
    contact = contacts[steps.holder(Role.COORDINATOR)]
    values = {
        "project": _e(project["name"]),
        "release": _e(release),
        "generated": _e(
            f"{generated:{GENERATED_FORMAT}} {_wording.utc_offset(generated)}"
        ),
        "reader": _e(contacts[owner_name(role, site)].name),
        # The coordinator, whom every role writes to with questions
        "contact_name": _e(contact.name),
        "contact": _person(contact),
        # Whom each role sends files to
        **{f"contact_{r}": _person(contacts[steps.holder(r)]) for r in HELD_ROLES},
        "install": _literal(INSTALL.format(requirement=requirement)),
        "uv_install": f"#link({_literal(UV_INSTALL_URL)})",
        "uv_version": _literal(UV_VERSION),
        "uv_update_shell": _literal(UV_UPDATE_SHELL),
        "uninstall_pprl": _literal(UNINSTALL_PPRL),
        "uv_uninstall": f"#link({_literal(UV_UNINSTALL_URL)})",
        "init": _literal("pprl init"),
        "destroy": _literal("pprl destroy"),
        "receipt": code(
            f"{RECEIPTS}/{receipt_name(owner_name(role, site), 1)}", "file"
        ),
        "log": code(log_name(role, site), "file"),
        "marker": code(MARKER_NAME, "file"),
        "outbox": code(f"{OUTBOX}/", "file"),
        **{
            f"step_{name}": letter
            for name, letter in step_letters(steps, owner_name(role, site)).items()
        },
        "diagram": f"#diagram(```svg\n{draw(steps, role)}```.text)",
    }
    if role != Role.COORDINATOR:
        values["bundle"] = code(bundle_name(role, site), "file")
        values["invitation"] = code(invitation_name(role, site), "file")
        values["key_out"] = code(
            FILES["public_key"].written(owner_name(role, site)), "file"
        )
    if role in ROLE_FILES:
        values |= _file_values(role, site, sites_of(read_people(project)))
    if role == Role.SITE:
        values |= {
            "patient_columns": _patient_columns(
                project["patient_id"], project["fields"]
            ),
            "site_tables": _site_tables(project["tables"]),
        }
    if role == Role.LINK:
        values["linkage_sends"] = _sends(
            "linkage", steps.receivers("send_linkage"), contacts
        )
    if role == Role.COORDINATOR:
        values |= _coordinator_values(steps, contacts)
        values |= {
            command: _literal(f"pprl {command}")
            for command in ("invite", "bundles", "guides", "report")
        }
        values["report_file"] = code(REPORT, "file")
        values["destroy_command"] = _literal("pprl destroy")
    return values


def _fragment(name: str, values: dict) -> str:
    """Render the template ``name``, which is part of a guide, with ``values``."""
    return Template(read_text(TEMPLATES / name)).substitute(values).rstrip("\n")


def _parts(steps: Protocol, person: str, values: dict) -> dict[str, str]:
    """Render the text placed within ``person``'s guide, keyed as part_<name>."""
    asks = Role.COORDINATOR not in steps.participants[person].roles
    shown = {*SHARED_PARTS, *(QUESTIONS_PARTS if asks else ())}
    return {
        f"part_{name}": _fragment(f"parts/{name}.typ", values) if name in shown else ""
        for name in (*SHARED_PARTS, *QUESTIONS_PARTS)
    }


def _step_texts(steps: Protocol, person: str, values: dict) -> list[str]:
    """Render each step of ``person``'s guide, in order.

    Its heading shows its letter, then the project's steps that it covers.
    """
    letters = step_letters(steps, person)
    return [
        _fragment(
            f"steps/{name}.typ",
            values
            | {
                "letter": letters[name],
                "covers": f" #pprl-step[{pprl_steps(covered)}]" if covered else "",
            },
        )
        for name, covered in guide_steps(steps, person).items()
    ]


def _file_values(role: str, site: str | None, sites: list[str]) -> dict:
    """List a role's files, keyed by what they are (the keys of FILES).

    - A file the role reads or writes is listed by its name.
    - A file the role uploads is listed by its name in the outbox, under the
      key with ``_out`` added. An agent's file with a copy for each site it
      is sent to is listed as each copy together with its site.
    - A file the role downloads is listed by its name, or as a list of each
      site's copy together with its site, under the key with ``_received``
      added.

    ``sites`` are the project's sites, in order.
    """
    files = ROLE_FILES[Role(role)]
    values = {}
    for key in (*files.reads, *files.writes):
        values[key] = code(FILES[key].named(owner_name(role, site)), "file")
    for key in files.uploads:
        file = FILES[key]
        if file.sent_to == SITE and site is None:
            values[f"{key}_out"] = "\n".join(
                f"- {code(file.written(s), 'file')}, for {_e(s)}" for s in sites
            )
        else:
            values[f"{key}_out"] = code(file.written(site), "file")
    for key in files.downloads:
        file = FILES[key]
        if file.of_site and file.sent_to != SITE:
            values[f"{key}_received"] = "\n".join(
                f"- {code(file.named(s), 'file')}, from {_e(s)}" for s in sites
            )
        else:
            values[key] = code(file.named(site), "file")
    return values


def _sends(key: str, sites: list[str], contacts: dict[str, Person]) -> str:
    """List whom an agent's guide sends each of ``sites``' copies of FILES[key] to.

    A table of sends names each file alone, without the outbox folder it is in.
    """
    return "\n".join(
        _cells(
            _e(msg.owner(Role.SITE, s)),
            _person(contacts[s]),
            code(FILES[key].named(s), "file"),
        )
        for s in sites
    )


def _coordinator_values(steps: Protocol, contacts: dict[str, Person]) -> dict:
    """List which files the coordinator's guide sends to whom, by name alone."""

    def sends(step: str, *names: Callable[[str, str | None], str]) -> str:
        """Give each receiver in ``step`` a row, with the files that ``names`` name."""
        rows = []
        for person in steps.receivers(step):
            site = steps.participants[person].site
            [role] = steps.participants[person].roles
            who = msg.owner(role, site) if site else msg.SENT_TO[role]
            files = _listed(code(name(role, site), "file") for name in names)
            rows.append(_cells(_e(who), _person(contacts[person]), files))
        return "\n".join(rows)

    keys = [
        FILES["public_key"].named(p) for p, _ in steps.step("send_public_keys").sends
    ]
    return {
        "project_file": code(PROJECT_FILE, "file"),
        "keys": _listed(code(key, "file") for key in keys),
        "invitation_sends": sends("send_invitations", invitation_name, guide_name),
        "bundle_sends": sends("send_bundles", bundle_name),
    }


def render(
    project: dict,
    release: str,
    role: str,
    site: str | None = None,
    *,
    generated: datetime,
) -> str:
    """Render a role's guide as a complete Typst document.

    ``generated`` is when ``pprl guides`` ran, which the guide shows.
    """
    steps = protocol(project["output"], project_roles(read_people(project)))
    values = _values(project, release, role, site, steps=steps, generated=generated)
    person = owner_name(role, site)
    values |= _parts(steps, person, values)
    body = [
        _fragment("parts/process.typ", values),
        values["part_questions"],
        _fragment("parts/rules.typ", values),
        *_step_texts(steps, person, values),
    ]
    page = Template(read_text(TEMPLATES / "base.typ"))
    return page.substitute(values | {"body": "\n\n".join(filter(None, body)) + "\n"})


def pdf(source: str, generated: datetime) -> bytes:
    """Compile a guide's Typst document to PDF/A.

    Only the fonts built into Typst are used, and the PDF is dated
    ``generated``, to the second, so the same document always gives the
    same bytes.
    """
    return typst.compile(
        source.encode(),
        ignore_system_fonts=True,
        format="pdf",
        pdf_standards=PDF_STANDARD,
        timestamp=generated.replace(microsecond=0),
    )


def guides(project: dict, release: str, generated: datetime) -> dict:
    """Return every guide's Typst document, keyed by its path in the workspace.

    The path is the one in the coordinator's workspace. Every guide shows
    the same time, ``generated``.
    """
    return {
        _guide_path(role, site): render(
            project, release, role, site, generated=generated
        )
        for role, site in roles_sent_to(sites_of(read_people(project)), GUIDE_ROLES)
    }


def write_guides(folder: Path) -> int:
    """Run ``pprl guides``: write every guide, and return the exit code.

    First check project.yml in the coordinator's workspace ``folder``.
    """
    project = load_config(PROJECT_FILE, PROJECT_KEYS)
    if isinstance(project, int):
        return project

    ctx = ValidationContext()
    people = check_project(ctx, project)
    if people is not None:
        for role, site in roles_sent_to(sites_of(people), GUIDE_ROLES):
            name = _guide_path(role, site)
            label = Label.GUIDE(who=Path(name).name.split(".")[0])
            if (folder / name).exists():
                ctx.fail(label, msg.GUIDE_EXISTS(name=name))
    if ctx.conclude():
        return 1

    generated = now()
    written = guides(project, RELEASE, generated)
    add_work(len(written))
    with for_writing_together(*(folder / name for name in written)):
        for name, source in written.items():
            with for_writing(folder / name, binary=True) as handle:
                handle.write(pdf(source, generated))
            advance()
    finish_progress()
    ok_user(
        msg.WROTE_GUIDES(
            guides=_wording.listed(
                display_name(folder / n) for n in written if n.startswith(OUTBOX)
            ),
            own=guide_name(Role.COORDINATOR),
        )
    )
    return 0
