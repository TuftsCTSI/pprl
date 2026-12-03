"""Check deployment.yml, and render the guides that ``pprl guides`` writes from it.

Each role follows a guide, which is one PDF file. pprl renders each guide
from the role's template, in Typst's markup, using the project's settings
(project.yml) and the deployment's details, then compiles it to PDF/A with
Typst. Text that every guide holds, such as the install step, is written
once, as a part in templates/parts/, which each role's template places.
The coordinator writes those details in deployment.yml, next to
project.yml:

    contacts:  # one person for each role, and for each of the project's sites
      coordinator: {name: Jo Example, email: jo@example.org}
      site_a: {name: Ana Example, email: ana@example.org}
      site_b: {name: Ben Example, email: ben@example.org}
      link: {name: Lee Example, email: lee@example.org}
      merge: {name: Max Example, email: max@example.org}
      recipient: {name: Rae Example, email: rae@example.org}
    times:  # planned times, for scheduling; no command reads them
      bundles: 2026-11-16 09:00  # bundles and guides sent
      secrets: 2026-11-16 09:30  # secrets generated and sent
      hash: 2026-11-16 12:00     # hashes shared
      link: 2026-11-16 14:00     # linkage files sent
      pack: 2026-11-16 15:00     # tables packed and sent
      merge: 2026-11-16 16:30    # merging finished
      unpack: 2026-11-16 16:45   # merged dataset unpacked and stored
      destroy: 2026-11-16 17:00  # workspaces destroyed, receipts sent
    wheel: https://...     # optional: where pprl is installed from, and its
                           # #sha256=... if known

``pprl guides`` writes every other role's guide into that role's outbox
folder, next to its bundle: outbox/site_a/site_a.guide.pdf and one for each other
site, outbox/link/link.guide.pdf, outbox/merge/merge.guide.pdf and
outbox/recipient/recipient.guide.pdf.
The coordinator's own guide, coordinator.guide.pdf, is never sent, so it
goes in the workspace itself. Every guide names the installed pprl release, as the
bundles do. A guide holds nothing from another role's bundle unless its own
role needs it.

Wherever a guide says to send a file, it names the person who receives it.
Questions and problems always go to the coordinator.
"""

import itertools
import re
import string
from pathlib import Path
from string import Template
from typing import TYPE_CHECKING

import typst
from anyascii import anyascii

from . import _messages as msg
from . import _wording
from ._bundle import bundle_name
from ._commands import FILES, ROLE_FILES, SITE
from ._config import load_config
from ._dates import as_datetime
from ._destroy import RECEIPTS, REPORT, receipt_name
from ._diagram import before, draw
from ._diagram import steps as process_steps
from ._io import display_name, for_writing, for_writing_together, read_text
from ._merge import column_rules, merged_columns, table_columns
from ._messages import Label
from ._project import (
    BUNDLE_ROLES,
    PROJECT_KEYS,
    check_project,
    roles_sent_to,
)
from ._rules import rendered
from ._schema import field_types
from ._shared import (
    AGENTS,
    OUTBOX,
    PROJECT_FILE,
    RELEASE,
    Role,
    guide_name,
    is_text,
    log_name,
    now,
    outbox,
    owner_name,
)
from ._ui import ValidationContext, add_work, advance, finish_progress, ok_user
from ._workspace import MARKER_NAME

if TYPE_CHECKING:
    from collections.abc import Iterable
    from datetime import datetime

DEPLOYMENT_FILE = "deployment.yml"
DEPLOYMENT_KEYS = ("contacts", "times", "wheel")
# The project's planned times, in the order the project runs, for scheduling.
# Each is named for a command. No command reads these times.
TIMES = ("bundles", "secrets", "hash", "link", "pack", "merge", "unpack", "destroy")
# Every role other than the sites that gets a guide: the agents, the
# recipient, and the coordinator, last.
GUIDE_ROLES = (*BUNDLE_ROLES, Role.COORDINATOR)
# The roles other than the sites that each name a contact in deployment.yml.
CONTACT_ROLES = (Role.COORDINATOR, *AGENTS, Role.RECIPIENT)
# Each role's steps, in the order its guide shows them, each with the steps
# of the process (process.yml) that it holds, by name. A guide letters its
# steps from A, and gives each the numbers of the process steps it holds. A
# template refers to a step only as $step_<name>, which is the step's letter.
GUIDE_STEPS: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    Role.SITE: (
        ("install_uv", ()),
        ("install", ()),
        ("workspace", ("send_bundles", "init")),
        ("keys", ("public_key", "secret_file")),
        ("export_tables", ("export_tables",)),
        ("select", ("select",)),
        ("export_patients", ("export_patients",)),
        ("clean", ("clean",)),
        ("hash", ("hash",)),
        ("send_hashes", ("hashes",)),
        ("wait_linkage", ("linkage",)),
        ("pack", ("pack",)),
        ("send_tables", ("tables",)),
        ("end", ("end", "destroy", "receipts")),
        ("uninstall", ()),
        ("remove_uv", ()),
    ),
    Role.LINK: (
        ("install_uv", ()),
        ("install", ()),
        ("workspace", ("send_bundles", "init")),
        ("keys", ("public_key",)),
        ("link", ("hashes", "link")),
        ("send_linkage", ("linkage",)),
        ("end", ("end", "destroy", "receipts")),
        ("uninstall", ()),
        ("remove_uv", ()),
    ),
    Role.MERGE: (
        ("install_uv", ()),
        ("install", ()),
        ("workspace", ("send_bundles", "init")),
        ("keys", ("public_key", "key_file")),
        ("merge", ("tables", "merge")),
        ("send_merged", ("merged",)),
        ("end", ("end", "destroy", "receipts")),
        ("uninstall", ()),
        ("remove_uv", ()),
    ),
    Role.RECIPIENT: (
        ("install_uv", ()),
        ("install", ()),
        ("workspace", ("send_bundles", "init")),
        ("keys", ("public_key", "key_file")),
        ("unpack", ("merged", "unpack")),
        ("store", ("store", "confirmation")),
        ("end", ("end", "destroy", "receipts")),
        ("uninstall", ()),
        ("remove_uv", ()),
    ),
    Role.COORDINATOR: (
        ("install_uv", ()),
        ("install", ()),
        ("workspace", ("coordinator_init",)),
        ("bundles", ("bundles", "guides")),
        ("send_bundles", ("send_bundles",)),
        ("secrets", ("public_key", "secrets", "secret_file", "key_file")),
        (
            "end",
            ("confirmation", "end", "receipts", "report", "coordinator_destroy"),
        ),
        ("uninstall", ()),
        ("remove_uv", ()),
    ),
}
TEMPLATES = Path(__file__).parent / "templates"
# The parts shared by the guides, in templates/parts/. Each renders as the
# value part_<name>, which a role's template places.
PARTS = (
    "install",
    "times",
    "transfers",
    "workspace",
    "destroy",
    "uninstall",
    "questions",
)
# How each transfer in process.yml goes, as the guides' tables of transfers
# name it.
METHODS = {"channel": "Secure channel", "email": "Encrypted email"}
# The commands outside pprl that every guide shows, as uv's documentation
# gives them: installing uv, checking it, putting its tools on the PATH,
# uninstalling pprl, then removing uv's data and uv itself.
UV_INSTALL_UNIX = "curl -LsSf https://astral.sh/uv/install.sh | sh"
UV_INSTALL_WINDOWS = (
    'powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"'
)
UV_VERSION = "uv --version"
UV_UPDATE_SHELL = "uv tool update-shell"
UNINSTALL_PPRL = "uv tool uninstall pprl"
UV_REMOVE_DATA = (
    "uv cache clean",
    'rm -r "$(uv python dir)"',
    'rm -r "$(uv tool dir)"',
)
UV_REMOVE_UNIX = ("rm ~/.local/bin/uv ~/.local/bin/uvx",)
UV_REMOVE_WINDOWS = (
    r"rm $HOME\.local\bin\uv.exe",
    r"rm $HOME\.local\bin\uvx.exe",
    r"rm $HOME\.local\bin\uvw.exe",
)
UV_COMMANDS = (
    UV_INSTALL_UNIX,
    UV_INSTALL_WINDOWS,
    UV_VERSION,
    UV_UPDATE_SHELL,
    UNINSTALL_PPRL,
    *UV_REMOVE_DATA,
    *UV_REMOVE_UNIX,
    *UV_REMOVE_WINDOWS,
)
WHEEL_URL = (
    "https://github.com/TuftsCTSI/pprl/releases/download/"
    "v{release}/pprl-{release}-py3-none-any.whl"
)
# How a guide shows when it was generated: local time, with no time zone.
GENERATED_FORMAT = "%Y-%m-%d %H:%M:%S"
# The PDF standard the guides meet: PDF/A-3b, for archiving.
PDF_STANDARD = "a-3b"
# The characters that have a meaning in Typst's markup. Text from elsewhere
# has each escaped with a backslash.
_MARKUP = re.compile(r"""([\\#$*_`<>@\[\]~=+/"'-])""")
# What a value of each field type must look like in a site's patient file.
_FIELD_FORMATS = {
    "text": "As your records have it.",
    "date": "yyyy-mm-dd, such as 1990-03-15.",
    "zip": "5 digits, such as 02111: in Excel, format the column as text.",
    "state": "2 capital letters, such as MA.",
}


def _guide_path(role: str, site: str | None = None) -> str:
    """Return where ``pprl guides`` writes a role's guide.

    In the coordinator's workspace, every guide goes in its role's outbox
    folder to be sent, except the coordinator's own.
    """
    name = guide_name(role, site)
    return name if role == Role.COORDINATOR else outbox(site or role, name)


def workspace_name(project_name: str, role: str, site: str | None = None) -> str:
    """Name the workspace folder that the guide tells its reader to create.

    >>> workspace_name("Study 2026", Role.SITE, "site_a")
    'study-2026-site_a'
    >>> workspace_name("Étude 2026", Role.LINK)
    'etude-2026-link'
    >>> workspace_name("!", Role.MERGE)
    'project-merge'
    """
    ascii_name = anyascii(project_name).lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name).strip("-") or "project"
    return f"{slug}-{site or role}"


# ---------------------------------------------------------------------------
# deployment.yml
# ---------------------------------------------------------------------------


def contact_names(sites: list[str]) -> list[str]:
    """List whom deployment.yml names a contact for, in the order it shows them.

    >>> contact_names(["site_a", "site_b"])
    ['coordinator', 'site_a', 'site_b', 'link', 'merge', 'recipient']
    """
    first, *others = CONTACT_ROLES
    return [str(first), *sites, *map(str, others)]


def _is_person(value: object) -> bool:
    """Say whether ``value`` gives a name and an email address, and no more."""
    return (
        isinstance(value, dict)
        and set(value) == {"name", "email"}
        and all(is_text(v) for v in value.values())
        and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value["email"]) is not None
    )


def _check_contacts(
    ctx: ValidationContext, contacts: object, sites: list[str] | None
) -> None:
    """Check that ``contacts`` names one valid person for each role and site.

    If project.yml's sites are not valid, ``sites`` is None: then only the
    roles other than the sites are checked for, and any other entry may be a
    site.
    """
    expected = contact_names(sites or [])
    keys = _wording.listed(contact_names(sites or ["each site"]))

    def fail(problem: str) -> None:
        ctx.fail(Label.CONTACTS, msg.CONTACTS_INVALID(keys=keys, problem=problem))

    if not isinstance(contacts, dict) or not contacts:
        fail(msg.CONTACTS_PROBLEMS["not contacts"](value=_wording.shown(contacts)))
        return
    named = list(map(str, contacts))
    problems = msg.CONTACTS_PROBLEMS
    if missing := [k for k in expected if k not in named]:
        fail(problems["missing"](keys=_wording.listed(missing)))
    if sites and (unknown := [k for k in named if k not in expected]):
        fail(problems["unknown"](keys=_wording.listed(unknown)))
    if invalid := [str(k) for k, v in contacts.items() if not _is_person(v)]:
        fail(problems["invalid"](keys=_wording.listed(invalid)))


def _check_times(ctx: ValidationContext, times: object) -> None:
    keys = _wording.listed(TIMES)
    if not isinstance(times, dict):
        problem = msg.TIMES_PROBLEMS["not times"](value=_wording.shown(times))
        ctx.fail(Label.TIMES, msg.TIMES_INVALID(keys=keys, problem=problem))
        return
    wrong = [key for key in TIMES if as_datetime(times.get(key)) is None]
    unknown = sorted(map(str, set(times) - set(TIMES)))
    if wrong or unknown:
        problem = (
            msg.TIMES_PROBLEMS["wrong"](keys=_wording.listed(wrong))
            if wrong
            else msg.TIMES_PROBLEMS["unknown"](keys=_wording.listed(unknown))
        )
        ctx.fail(Label.TIMES, msg.TIMES_INVALID(keys=keys, problem=problem))
        return
    for earlier, later in itertools.pairwise(TIMES):
        earlier_at, later_at = as_datetime(times[earlier]), as_datetime(times[later])
        if not (earlier_at and later_at):  # Already reported by the check above
            raise AssertionError
        if later_at < earlier_at:
            ctx.fail(
                Label.TIMES,
                msg.TIMES_OUT_OF_ORDER(
                    later=later,
                    later_time=times[later],
                    earlier=earlier,
                    earlier_time=times[earlier],
                    keys=keys,
                ),
            )
            return


def _check_wheel(ctx: ValidationContext, wheel: object, release: str) -> None:
    if wheel is None:
        return
    if isinstance(wheel, str) and re.fullmatch(
        r"https://\S+\.whl(#sha256=[0-9a-f]{64})?", wheel
    ):
        return
    ctx.fail(
        Label.WHEEL, msg.WHEEL_INVALID(value=_wording.shown(wheel), release=release)
    )


def check_deployment(
    ctx: ValidationContext,
    deployment: dict,
    release: str,
    sites: list[str] | None,
) -> None:
    """Check every setting in deployment.yml.

    ``sites`` are project.yml's sites, or None if they are not valid.
    """
    _check_contacts(ctx, deployment.get("contacts"), sites)
    _check_times(ctx, deployment.get("times"))
    _check_wheel(ctx, deployment.get("wheel"), release)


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
    this way against the code.
    """
    return f"#{kind or 'code'}({_literal(text)})"


def _commands(commands: Iterable[str]) -> str:
    """Write commands as Typst strings, for a template to show one to a line."""
    return ", ".join(map(_literal, commands))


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


def _person(person: dict) -> str:
    """Format a contact as a name with an email link: Jo Example (jo@example.org)."""
    email = person["email"]
    mailto = _literal(f"mailto:{email}")
    return f"{_e(person['name'])} (#link({mailto})[{_e(email)}])"


def _cells(*cells: str) -> str:
    """Write one row of a Typst table, from cells already formatted."""
    return "  " + " ".join(f"[{c}]," for c in cells)


def _when(value: object) -> str:
    """Format a time the way a guide shows it: 09:00 on Monday 16 November 2026."""
    moment = as_datetime(value)
    if moment is None:  # Never: guides are made only from checked times.
        raise AssertionError
    return f"{moment:%H:%M on %A} {moment.day} {moment:%B %Y}"


def _patient_columns(id_column: str, fields: dict) -> str:
    rows = [
        (
            code(id_column),
            "Your own id for the patient. Never empty, and on one row only.",
        )
    ]
    rows += [
        (code(name), _e(_FIELD_FORMATS[kind]) + " Empty if unknown.")
        for name, kind in field_types(fields).items()
    ]
    return "\n".join(_cells(c, d) for c, d in rows)


def _site_tables(tables: dict) -> str:
    folder = FILES["tables_folder"].named()
    items = []
    for name, rules in tables.items():
        listed = _listed(code(c) for c in table_columns(rules))
        key = _listed(code(c) for c in rules["primary_key"])
        text = (
            f"- {code(f'{folder}{name}.csv', 'file')}: exactly the columns "
            f"{listed}; one row for each {key}."
        )
        if rules.get("keep"):
            kept = _listed(rendered(rule, code, _listed) for rule in rules["keep"])
            text += f" Only rows where {kept} are kept."
        if rules.get("censor"):
            censored = _listed(code(c) for c in rules["censor"])
            text += f" pprl empties {censored} in every row."
        items.append(text)
    return "\n".join(items)


def _merged_tables(rules: dict, folder: str | None = None) -> str:
    """List each merged table, with its columns and its primary key.

    Each table is named as its CSV file in ``folder``, or by its name alone
    if it is in no folder the reader has.
    """
    items = []
    for name, table in rules.items():
        columns = merged_columns(table["primary_key"], column_rules(table))
        listed = _listed(code(c) for c in columns)
        key = _listed(code(c) for c in table["primary_key"])
        shown = code(name) if folder is None else code(f"{folder}/{name}.csv", "file")
        items.append(f"- {shown}: {listed}; one row for each {key}.")
    return "\n".join(items)


def guide_steps(role: str) -> dict[str, tuple[int, ...]]:
    """Return a role's steps, in order, each with the process steps it holds.

    >>> guide_steps(Role.COORDINATOR)["secrets"]
    (6, 7, 8, 9)
    """
    numbers = {step["name"]: n for n, step in enumerate(process_steps(), 1)}
    return {name: tuple(numbers[p] for p in held) for name, held in GUIDE_STEPS[role]}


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


def step_numbers(role: str) -> dict[str, str]:
    """Return each of a role's steps' letter, from A, and its process steps.

    Each step's letter is keyed by step_<name>, and the process steps it
    holds, ready to follow its heading, by pprl_<name>.

    >>> agent = step_numbers(Role.MERGE)
    >>> agent["step_merge"], agent["step_end"], agent["pprl_merge"]
    ('E', 'G', ' #pprl-step[(PPRL steps 19 and 20)]')
    >>> site = step_numbers(Role.SITE)
    >>> site["step_end"], site["pprl_install"]
    ('N', '')
    """
    values = {}
    for letter, (name, held) in zip(
        string.ascii_uppercase, guide_steps(role).items(), strict=False
    ):
        values[f"step_{name}"] = letter
        values[f"pprl_{name}"] = f" #pprl-step[{pprl_steps(held)}]" if held else ""
    return values


def _values(
    project: dict,
    deployment: dict,
    release: str,
    role: str,
    site: str | None = None,
    *,
    generated: datetime,
) -> dict:
    """Return every placeholder value a template may use, escaped or as Typst.

    A command is a Typst string, which the template shows on a line of its
    own or in a sentence.
    """
    times = {f"time_{k}": _when(deployment["times"][k]) for k in TIMES}
    sites = project["sites"]
    wheel = deployment.get("wheel") or WHEEL_URL.format(release=release)
    contacts = deployment["contacts"]
    contact = contacts[Role.COORDINATOR]
    values = {
        "project": _e(project["name"]),
        "release": _e(release),
        "generated": _e(f"{generated:{GENERATED_FORMAT}}"),
        "role_title": _e(
            msg.owner(role, site) if role == Role.SITE else msg.SENT_TO[role]
        ),
        # The coordinator, whom every role writes to with questions
        "contact_name": _e(contact["name"]),
        "contact": _person(contact),
        # Whom each role sends files to
        **{f"contact_{r}": _person(contacts[r]) for r in CONTACT_ROLES},
        "install": _literal(f"uv tool install --compile-bytecode {wheel}"),
        "uv_install_unix": _literal(UV_INSTALL_UNIX),
        "uv_install_windows": _literal(UV_INSTALL_WINDOWS),
        "uv_version": _literal(UV_VERSION),
        "uv_update_shell": _literal(UV_UPDATE_SHELL),
        "uninstall_pprl": _literal(UNINSTALL_PPRL),
        "uv_remove_data": _commands(UV_REMOVE_DATA),
        "uv_remove_unix": _commands(UV_REMOVE_UNIX),
        "uv_remove_windows": _commands(UV_REMOVE_WINDOWS),
        "folder": code(workspace_name(project["name"], role, site), "file"),
        "init": _literal("pprl init"),
        "destroy": _literal("pprl destroy"),
        "receipt": code(
            f"{RECEIPTS}/{receipt_name(owner_name(role, site), '<date>', 1)}", "file"
        ),
        "log": code(log_name(role, site), "file"),
        "marker": code(MARKER_NAME, "file"),
        "outbox": code(f"{OUTBOX}/", "file"),
        "sites": _listed(_e(s) for s in sites),
        "site_count": len(sites),
        "id": code(project["id"]),
        **times,
        **step_numbers(role),
        "install_help": (
            ""
            if role == Role.COORDINATOR
            else " If a step fails, or your computer restricts what you can "
            f"install, write to {_person(contact)}."
        ),
        "may_open": "",
        "diagram": f"#diagram(```svg\n{draw(role)}```.text)",
        "before_diagram": _e(before()),
        **_transfer_values(role, site, sites, contacts),
    }
    if role != Role.COORDINATOR:
        values["bundle"] = code(bundle_name(role, site), "file")
        values["key_out"] = code(
            FILES["public_key"].written(owner_name(role, site)), "file"
        )
        values["private_key"] = code(
            FILES["private_key"].named(owner_name(role, site)), "file"
        )
    if role in ROLE_FILES:
        values |= _file_values(role, site, project)
    if role == Role.SITE:
        values |= {
            "site": _e(site),
            "patient_columns": _patient_columns(project["id"], project["fields"]),
            "site_tables": _site_tables(project["tables"]),
        }
        values["may_open"] = f" but {values['set_aside']} (step {values['step_clean']})"
    if role == Role.LINK:
        values["linkage_sends"] = _sends("linkage", sites, contacts)
    if role == Role.MERGE:
        values["merged_tables"] = _merged_tables(project["tables"])
    if role == Role.RECIPIENT:
        values["merged_tables"] = _merged_tables(
            project["tables"], FILES["merged_folder"].name
        )
    if role == Role.COORDINATOR:
        values |= _coordinator_values(sites, contacts)
        values |= {
            command: _literal(f"pprl {command}")
            for command in ("synth", "sweep", "bundles", "secrets", "guides", "report")
        }
        values["may_open"] = (
            f" but {values['project_file']}, {values['deployment_file']} and the guides"
        )
        values["report_file"] = code(REPORT, "file")
        values["destroy_command"] = _literal("pprl destroy")
    return values


def _fragment(name: str, values: dict) -> str:
    """Render the template ``name``, which is part of a guide, with ``values``."""
    return Template(read_text(TEMPLATES / name)).substitute(values).rstrip("\n")


def _parts(role: str, values: dict) -> dict:
    """Render the role's rows of the times table, then every part, with ``values``.

    Return each as the value that a template places it by.
    """
    values = values | {"time_rows": _fragment(f"{role}_times.typ", values)}
    return {f"part_{name}": _fragment(f"parts/{name}.typ", values) for name in PARTS}


def _file_values(role: str, site: str | None, project: dict) -> dict:
    """List a role's files, keyed by what they are (the keys of FILES).

    - A file the role reads or writes is listed by its name.
    - A file the role uploads is listed by its name in the outbox, under the
      key with ``_out`` added. An agent's file with a copy for each site it
      is sent to is listed as each copy together with its site.
    - A file the role downloads is listed by its name, or as a list of each
      site's copy together with its site, under the key with ``_received``
      added.
    """
    files = ROLE_FILES[Role(role)]
    values = {}
    for key in (*files.reads, *files.writes):
        values[key] = code(FILES[key].named(owner_name(role, site)), "file")
    for key in files.uploads:
        file = FILES[key]
        if file.sent_to == SITE and site is None:
            values[f"{key}_out"] = "\n".join(
                f"- {code(file.written(s), 'file')}, for {_e(s)}"
                for s in file.sites(project)
            )
        else:
            values[f"{key}_out"] = code(file.written(site), "file")
    for key in files.downloads:
        file = FILES[key]
        if file.of_site and file.sent_to != SITE:
            values[f"{key}_received"] = "\n".join(
                f"- {code(file.named(s), 'file')}, from {_e(s)}"
                for s in file.sites(project)
            )
        else:
            values[key] = code(file.named(site), "file")
    return values


def transfer_pairs(sites: list[str]) -> list[tuple[tuple, tuple, str, list, list]]:
    """List each pair of parties that send each other files, and how.

    A party is a (role, site) pair, with a site only for a site participant.
    Each entry is the pair, in the order the process first has them send,
    then the method (channel or email), and the names of what each of the
    two sends the other, in the order process.yml sends them.

    >>> first = transfer_pairs(["site_a"])[0]
    >>> first[:3]
    (('coordinator', None), ('site', 'site_a'), 'email')
    >>> first[4]
    ['Public key', 'Receipt']
    """

    def parties(roles: list[str]) -> list[tuple]:
        return [
            party
            for role in roles
            for party in (
                [(str(Role.SITE), s) for s in sites]
                if role == Role.SITE
                else [(role, None)]
            )
        ]

    pairs: dict[tuple, tuple[list, list]] = {}
    for step in process_steps():
        if step["kind"] != "transfer":
            continue
        for sender in parties(step["from"]):
            for receiver in parties(step["to"]):
                forward = (sender, receiver, step["method"])
                backward = (receiver, sender, step["method"])
                if backward in pairs:
                    pairs[backward][1].append(step["text"])
                else:
                    pairs.setdefault(forward, ([], []))[0].append(step["text"])
    return [(a, b, method, *sent) for (a, b, method), sent in pairs.items()]


def _what(texts: list[str]) -> str:
    """Join the names of what is sent into one phrase.

    >>> _what(["Bundle and guide", "Signal to wrap up"]), _what([])
    ('Bundle and guide; signal to wrap up', 'Nothing')
    """
    if not texts:
        return "Nothing"
    first, *rest = texts
    return _e("; ".join([first, *(t[0].lower() + t[1:] for t in rest)]))


def _transfer_values(
    role: str, site: str | None, sites: list[str], contacts: dict
) -> dict:
    """Return the table of a role's transfers, and the lines around it.

    Each row is a pair that sends files, with what each sends and how. A
    pair's channel is set up by its agent. The coordinator's guide lists
    every pair in the project, and every other guide the pairs its role is in.
    """
    me = (str(role), site)

    def name(party: tuple) -> str:
        if party == me:
            return "You"
        who, where = party
        return _e(msg.owner(who, where) if where else msg.SENT_TO[who])

    def person(party: tuple) -> str:
        who, where = party
        return _person(contacts[where or who])

    def how(pair: tuple, method: str) -> str:
        if method != "channel":
            return METHODS[method]
        agent = next(party for party in pair if party[0] in AGENTS)
        by = "you" if agent == me else _e(msg.SENT_TO[agent[0]])
        return f"{METHODS[method]}, set up by {by}"

    pairs = transfer_pairs(sites)
    if role == Role.COORDINATOR:
        lead = "Each pair in the project sends these:"
        header = ("Between", "And", "The first sends", "The second sends", "How")
        rows = [
            _cells(
                f"{name(a)}: {person(a)}" if a != me else name(a),
                f"{name(b)}: {person(b)}",
                _what(there),
                _what(back),
                how((a, b), method),
            )
            for a, b, method, there, back in pairs
        ]
        help_line = " If one stops working, its pair writes to you."
    else:
        lead = "You send and receive these:"
        header = ("With", "Contact", "You send", "You receive", "How")
        rows = []
        for a, b, method, there, back in pairs:
            if me in (a, b):
                other, sent, received = (
                    (b, there, back) if a == me else (a, back, there)
                )
                rows.append(
                    _cells(
                        name(other),
                        person(other),
                        _what(sent),
                        _what(received),
                        how((a, b), method),
                    )
                )
        help_line = (
            f" If one stops working, write to {_person(contacts[Role.COORDINATOR])}."
        )
    return {
        "transfers_lead": lead,
        "transfers": "\n".join(
            ["  table.header(" + ", ".join(f"[{h}]" for h in header) + "),", *rows]
        ),
        "channel_help": help_line,
    }


def _sends(key: str, sites: list[str], contacts: dict) -> str:
    """List whom an agent's guide sends each of ``sites``' copies of FILES[key] to."""
    return "\n".join(
        _cells(
            _e(msg.owner(Role.SITE, s)),
            _person(contacts[s]),
            code(FILES[key].written(s), "file"),
        )
        for s in sites
    )


def _coordinator_values(sites: list[str], contacts: dict) -> dict:
    """List which files the coordinator's guide sends to whom."""

    def send(who: str, contact: str, what: str) -> str:
        return _cells(_e(who), _person(contacts[contact]), what)

    rows = []
    for role, site in roles_sent_to(sites):
        folder = site or role
        files = [bundle_name(role, site), guide_name(role, site)]
        rows.append(
            send(
                msg.owner(role, site) if site else msg.SENT_TO[role],
                folder,
                _listed(code(outbox(folder, f), "file") for f in files),
            )
        )
    secrets = [
        send(msg.owner(Role.SITE, s), s, code(FILES["secret"].written(s), "file"))
        for s in sites
    ]
    secrets += [
        send(
            msg.SENT_TO[Role.MERGE], Role.MERGE, code(FILES["keys"].written(), "file")
        ),
        send(
            msg.SENT_TO[Role.RECIPIENT],
            Role.RECIPIENT,
            code(FILES["recipient_keys"].written(), "file"),
        ),
    ]
    owners = [*sites, *map(str, BUNDLE_ROLES)]
    return {
        "project_file": code(PROJECT_FILE, "file"),
        "deployment_file": code(DEPLOYMENT_FILE, "file"),
        "keys": _listed(code(FILES["public_key"].named(o), "file") for o in owners),
        "secret_files": _listed(
            code(FILES["secret"].written(s), "file") for s in sites
        ),
        "merge_keys": code(FILES["keys"].written(), "file"),
        "secret_sends": "\n".join(secrets),
        "sends": "\n".join(rows),
    }


def render(
    project: dict,
    deployment: dict,
    release: str,
    role: str,
    site: str | None = None,
    *,
    generated: datetime,
) -> str:
    """Render a role's guide as a complete Typst document.

    ``generated`` is when ``pprl guides`` ran, which the guide shows.
    """
    values = _values(project, deployment, release, role, site, generated=generated)
    values |= _parts(role, values)
    body = Template(read_text(TEMPLATES / f"{role}.typ"))
    body = body.substitute(values)
    page = Template(read_text(TEMPLATES / "base.typ"))
    return page.substitute(values | {"body": body})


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


def guides(project: dict, deployment: dict, release: str, generated: datetime) -> dict:
    """Return every guide's Typst document, keyed by its path in the workspace.

    The path is the one in the coordinator's workspace. Every guide shows
    the same time, ``generated``.
    """
    return {
        _guide_path(role, site): render(
            project, deployment, release, role, site, generated=generated
        )
        for role, site in roles_sent_to(project["sites"], GUIDE_ROLES)
    }


def write_guides(folder: Path) -> int:
    """Run ``pprl guides``: write every guide, and return the exit code.

    First check project.yml and deployment.yml in the coordinator's workspace
    ``folder``.
    """
    project = load_config(PROJECT_FILE, PROJECT_KEYS)
    if isinstance(project, int):
        return project
    deployment = load_config(DEPLOYMENT_FILE, DEPLOYMENT_KEYS)
    if isinstance(deployment, int):
        return deployment

    ctx = ValidationContext()
    sites_ok = check_project(ctx, project)
    check_deployment(ctx, deployment, RELEASE, project["sites"] if sites_ok else None)
    if sites_ok:
        for role, site in roles_sent_to(project["sites"], GUIDE_ROLES):
            name = _guide_path(role, site)
            label = Label.GUIDE(who=Path(name).name.split(".")[0])
            if (folder / name).exists():
                ctx.fail(label, msg.GUIDE_EXISTS(name=name))
    if ctx.conclude():
        return 1

    generated = now()
    written = guides(project, deployment, RELEASE, generated)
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
