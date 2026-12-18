"""Start a project with ``pprl invite``.

The coordinator writes project.yml in a new folder, opens a terminal there
and runs ``pprl invite``. The command takes no arguments: the folder is
always the current one. ``pprl invite`` does the following:

1. Refuse a folder that is already a workspace. A project's settings are
   fixed once it begins, so changing one means starting again in a new
   folder.
2. Check every setting in project.yml, and that none of the files it makes
   exists, since pprl never replaces a file. Report every problem together,
   and make nothing if there are any.
3. Explain the risk of each combination of roles that adds one, and ask
   the coordinator to accept it by typing "yes". With any other answer, or
   none, make nothing. Nothing turns the prompt off.
4. Make the workspace's files, all of them or none:
   - the coordinator's private key, which signs every bundle. The
     invitations carry its public half, so there is no public key to send;
   - for a coordinator who is also a site's participant, the site's key
     pair, as pprl init makes it for any other site. The site's public key
     stays in the workspace, where pprl bundles reads it, and the site gets
     no invitation;
   - one invitation for each other participant, with all of their roles,
     in the outbox folder named for them (see ``_project``). A site
     participant's holds the settings that check the site's exports, so
     that they can be checked before the bundle arrives;
   - one guide for each participant: the others' beside their invitations,
     and the coordinator's own in the workspace (see ``_guides``);
   - the marker, last, which records project.yml's fingerprint, and every
     role of the coordinator (see ``_workspace``).
5. Report each file it made, and record the same list in the log's first
   section, after the prompts and their answers. The data line lists each
   combination whose risk was accepted.
"""

import contextlib
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import _bundle, _locking, _workspace
from . import _messages as msg
from ._bundle import invitation_name
from ._commands import FILES
from ._guides import guide_path, guides, pdf
from ._init import new_folders, remove_folders
from ._io import (
    OutsideWorkspaceError,
    display_name,
    for_writing,
    for_writing_together,
    workspace,
)
from ._messages import Label
from ._people import Person, holder, invited, risks
from ._pprl_file import file_name
from ._project import check_project, export_checks, load_project
from ._runs import in_workspace
from ._shared import (
    OUTBOX,
    RELEASE,
    Role,
    now,
    outbox,
    present,
)
from ._ui import (
    ValidationContext,
    add_work,
    advance,
    ask,
    fact,
    fail,
    finish_progress,
    held,
    info_block,
    log_held,
    ok_user,
    warn_user,
)

if TYPE_CHECKING:
    from pathlib import Path

    from ._workspace import Marker

# The coordinator's private key, which signs every bundle.
_KEY = file_name("private_key", Role.COORDINATOR)


@dataclass(frozen=True)
class _Accepted:
    """The risks that the coordinator accepted at pprl invite's prompts.

    ``shown`` holds what the prompts showed, as the log holds it, and
    ``roles`` the roles of each combination whose risk was accepted.
    """

    shown: tuple[str, ...]
    roles: tuple[tuple[str, ...], ...]


def start(command_line: str) -> int:
    """Run ``pprl invite``: start a project in the current folder.

    Return the exit code.
    """
    folder = workspace()
    if _workspace.is_workspace(folder):
        return fail(msg.INVITE_IN_WORKSPACE())
    loaded = load_project()
    if isinstance(loaded, int):
        return loaded
    project, settings = loaded
    people = _checked(project, folder)
    if people is None:
        return 1
    accepted = _accept_risks(people)
    if accepted is None:
        return fail(msg.INVITE_RISK_DECLINED())
    try:
        _write(project, settings, people, folder)
    except (FileExistsError, OutsideWorkspaceError) as e:
        # A file appeared after the check, or the outbox is a link elsewhere.
        return fail(str(e))

    def started(_marker: Marker, _: dict | None) -> int:
        log_held(accepted.shown)
        if accepted.roles:
            fact("accepted", [list(roles) for roles in accepted.roles])
        finish_progress()
        ok_user(msg.INVITE_STARTED(project=project["name"]))
        info_block(_made(people))
        return 0

    return in_workspace(command_line, started, "invite", needs_bundle=False)


def _accept_risks(people: list[Person]) -> _Accepted | None:
    """Explain each risk of ``people``'s combinations, and ask to accept it.

    Each risk has a prompt of its own, in the order of `people`. Return what
    was accepted, or None as soon as one is not, or nobody can answer.
    """
    found = risks(people)
    with held() as shown:
        for _person, risk in found:
            warn_user(risk)
            answer = ask(msg.INVITE_RISK_PROMPT, answers=(msg.INVITE_RISK_YES,))
            if answer is None or answer.lower() != msg.INVITE_RISK_YES:
                return None
    return _Accepted(
        tuple(shown), tuple(tuple(str(r) for r in p.held) for p, _ in found)
    )


def _site_keys(coordinator: Person) -> dict[Role, str]:
    """Name the files of the key pair of the coordinator's site, if they hold one.

    Return the private key's name under the site's role, and the public
    key's under the coordinator's, which keeps it in the workspace.

    >>> jo = Person("Jo Example", "jo@example.org", (Role.COORDINATOR,), "site_a")
    >>> list(_site_keys(jo).values())
    ['site_a.private_key.pprl', 'site_a.public_key.pprl']
    """
    if coordinator.site is None:
        return {}
    return {
        Role.SITE: FILES["private_key"].named(coordinator.site),
        Role.COORDINATOR: FILES["public_key"].written(
            coordinator.site, coordinator.held
        ),
    }


def _log(coordinator: Person) -> str:
    """Name the log of the coordinator's workspace, as their files are named."""
    return f"{coordinator.owner}.log"


def _invitation_path(person: Person) -> str:
    """Return where ``person``'s invitation goes: the outbox folder for them."""
    return outbox(person.owner, invitation_name(person.owner))


def _checked(project: dict, folder: Path) -> list[Person] | None:
    """Check every setting of ``project``, and that ``folder`` has none of its files.

    Return the project's people, or None after reporting every problem.
    """
    ctx = ValidationContext()
    people = check_project(ctx, project)
    paths = [folder / _KEY]
    if people is not None:
        coordinator = holder(people, Role.COORDINATOR)
        paths += [folder / name for name in _site_keys(coordinator).values()]
        paths.append(folder / _log(coordinator))
        paths += [folder / _invitation_path(person) for person in invited(people)]
        paths += [folder / guide_path(person) for person in people]
    for path in paths:
        if path.exists():
            ctx.fail(Label.OUTPUT_FILE, msg.OUTPUT_EXISTS(name=display_name(path)))
    if ctx.conclude():
        return None
    # This is None only after a failure, which conclude has reported.
    return present(people)


def _write(project: dict, settings: str, people: list[Person], folder: Path) -> None:
    """Make the coordinator's workspace in ``folder``, for a new project.

    ``project`` holds the checked settings, ``settings`` their fingerprint,
    and ``people`` the project's people. Every file is written, or none, and
    the folders made for them are removed again. Raise FileExistsError if a
    file appeared after the check, or OutsideWorkspaceError if the outbox is
    a link elsewhere.
    """
    project_id = str(uuid.uuid4())
    generated = now()
    pages = {
        folder / name: source
        for name, source in guides(project, RELEASE, generated).items()
    }
    invitations = {
        folder / _invitation_path(person): person for person in invited(people)
    }
    checks = export_checks(project)
    coordinator = holder(people, Role.COORDINATOR)
    keys = {role: folder / name for role, name in _site_keys(coordinator).items()}
    made = [
        folder / _KEY,
        *keys.values(),
        *invitations,
        *pages,
        folder / _workspace.MARKER_NAME,
    ]
    add_work(len(made))
    with contextlib.ExitStack() as undo:
        undo.callback(remove_folders, new_folders(made))
        with for_writing_together(*made):
            signing = _locking.write_signing_key(
                folder / _KEY,
                {"project": project_id, "bundle_set": None, "site": None},
            )
            advance()
            if keys:
                _locking.write_key_pairs(
                    {Role.SITE: keys[Role.SITE]},
                    keys[Role.COORDINATOR],
                    {
                        "project": project_id,
                        "bundle_set": None,
                        "site": coordinator.site,
                    },
                    coordinator=signing,
                )
                advance(len(keys))
            for path, person in invitations.items():
                _bundle.write_invitation(
                    path,
                    {
                        "project": {
                            "id": project_id,
                            "name": project["name"],
                            "output": project["output"],
                        },
                        "roles": person.held,
                        "site": person.site,
                        "signing": signing,
                        **(checks if person.site else {}),
                    },
                )
                advance()
            for path, source in pages.items():
                with for_writing(path, binary=True) as handle:
                    handle.write(pdf(source, generated))
                advance()
            _workspace.create(
                folder,
                project=project_id,
                roles=coordinator.held,
                site=coordinator.site,
                settings=settings,
            )
        undo.pop_all()


def _made(people: list[Person]) -> list[tuple[str, str]]:
    """Describe each file that pprl invite made, one line each, as (name, line)."""
    created = msg.INIT_STATUS["created"]()
    coordinator = holder(people, Role.COORDINATOR)

    def line(what: str) -> str:
        return msg.INIT_FILE(status=created, what=what)

    made = [(_KEY, line(msg.INVITE_WHAT["key"]))]
    if keys := _site_keys(coordinator):
        site_key = msg.INIT_ROLE_KEY(who=msg.owner(Role.SITE, coordinator.site))
        made += [
            (keys[Role.SITE], line(site_key)),
            (keys[Role.COORDINATOR], line(msg.INVITE_SITE_PUBLIC_KEY)),
        ]
    return [
        *made,
        (guide_path(coordinator), line(msg.INVITE_WHAT["guide"])),
        *(
            (
                f"{OUTBOX}/{person.owner}/",
                line(msg.INVITE_SENT(who=msg.holder(person.held, person.site))),
            )
            for person in invited(people)
        ),
        (_workspace.MARKER_NAME, line(msg.INIT_WHAT["marker"])),
        (_log(coordinator), line(msg.INIT_WHAT["log"])),
    ]
