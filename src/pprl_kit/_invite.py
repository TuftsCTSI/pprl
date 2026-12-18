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
3. Make the workspace's files, all of them or none:
   - the coordinator's private key, which signs every bundle. The
     invitations carry its public half, so there is no public key to send;
   - one invitation for each other participant, with all of their roles,
     in the outbox folder named for them (see ``_project``). A site
     participant's holds the settings that check the site's exports, so
     that they can be checked before the bundle arrives;
   - one guide for each participant: the others' beside their invitations,
     and the coordinator's own in the workspace (see ``_guides``);
   - the marker, last, which records project.yml's fingerprint (see
     ``_workspace``).
4. Report each file it made, and record the same list in the log's first
   section.
"""

import contextlib
import uuid
from typing import TYPE_CHECKING

from . import _bundle, _locking, _workspace
from . import _messages as msg
from ._bundle import invitation_name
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
from ._people import Person, invited, sites_of
from ._pprl_file import file_name
from ._project import (
    check_project,
    load_project,
    roles_sent_to,
    site_tables,
)
from ._runs import in_workspace
from ._shared import (
    OUTBOX,
    RELEASE,
    Role,
    log_name,
    now,
    outbox,
    present,
)
from ._ui import (
    ValidationContext,
    add_work,
    advance,
    fail,
    finish_progress,
    info_block,
    ok_user,
)

if TYPE_CHECKING:
    from pathlib import Path

    from ._workspace import Marker

# The coordinator's private key and log.
_KEY = file_name("private_key", Role.COORDINATOR)
_LOG = log_name(Role.COORDINATOR)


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
    try:
        _write(project, settings, people, folder)
    except (FileExistsError, OutsideWorkspaceError) as e:
        # A file appeared after the check, or the outbox is a link elsewhere.
        return fail(str(e))

    def started(_marker: Marker, _: dict | None) -> int:
        finish_progress()
        ok_user(msg.INVITE_STARTED(project=project["name"]))
        info_block(_made(people))
        return 0

    return in_workspace(command_line, started, "invite", needs_bundle=False)


def _invitation_path(person: Person) -> str:
    """Return where ``person``'s invitation goes: the outbox folder for them."""
    return outbox(person.owner, invitation_name(person.owner))


def _checked(project: dict, folder: Path) -> list[Person] | None:
    """Check every setting of ``project``, and that ``folder`` has none of its files.

    Return the project's people, or None after reporting every problem.
    """
    ctx = ValidationContext()
    people = check_project(ctx, project)
    paths = [folder / _KEY, folder / guide_path(Role.COORDINATOR), folder / _LOG]
    if people is not None:
        paths += [folder / _invitation_path(person) for person in invited(people)]
        paths += [
            folder / guide_path(role, site)
            for role, site in roles_sent_to(sites_of(people))
        ]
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
    checks = {
        "patient_id": project["patient_id"],
        "fields": project["fields"],
        "tables": site_tables(project["tables"]),
    }
    made = [folder / _KEY, *invitations, *pages, folder / _workspace.MARKER_NAME]
    add_work(len(made))
    with contextlib.ExitStack() as undo:
        undo.callback(remove_folders, new_folders(made))
        with for_writing_together(*made):
            signing = _locking.write_signing_key(
                folder / _KEY,
                {"project": project_id, "bundle_set": None, "site": None},
            )
            advance()
            for path, person in invitations.items():
                _bundle.write_invitation(
                    path,
                    {
                        "project": {"id": project_id, "name": project["name"]},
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
                roles=[Role.COORDINATOR],
                settings=settings,
            )
        undo.pop_all()


def _made(people: list[Person]) -> list[tuple[str, str]]:
    """Describe each file that pprl invite made, one line each, as (name, line)."""
    created = msg.INIT_STATUS["created"]()

    def line(what: str) -> str:
        return msg.INIT_FILE(status=created, what=what)

    return [
        (_KEY, line(msg.INVITE_WHAT["key"])),
        (guide_path(Role.COORDINATOR), line(msg.INVITE_WHAT["guide"])),
        *(
            (
                f"{OUTBOX}/{person.owner}/",
                line(msg.INVITE_SENT(who=msg.holder(person.held, person.site))),
            )
            for person in invited(people)
        ),
        (_workspace.MARKER_NAME, line(msg.INIT_WHAT["marker"])),
        (_LOG, line(msg.INIT_WHAT["log"])),
    ]
