"""Create a workspace with ``pprl init``.

The user creates a new, empty folder and puts the invitation they received
in it. Then they open a terminal there and run ``pprl init``. The command
takes no arguments: the workspace is always the current folder. ``pprl
init`` does the following:

1. Find the invitation: the one pprl file in the folder whose header says
   it is an invitation. Other pprl files stay where they are. A pprl file
   whose header can't be read might be a damaged invitation, so it counts
   as one. If there are several invitations, or none, stop. Never look at
   the folder's files that aren't pprl files, but project.yml.
2. Check the invitation: it must be readable, complete, and meant for this
   release. If not, create nothing.
3. Make a key pair for each of the participant's roles, which belongs to
   the project, and to no bundle set. The merge agent's also holds a
   signing key. Each role's private key stays in the workspace, in a file
   named for the role, with the coordinator's public signing key from the
   invitation, which checks every bundle's signature. The public keys go
   in one file, named for the participant, to outbox/coordinator/, to be
   sent to the coordinator.
4. Rename the invitation to the participant's name if it has a different
   name. Write the workspace marker last, with every role.

   Before step 3, check that none of the files it makes exists, since pprl
   never replaces a file. If any step from 3 on fails, undo the earlier
   ones, so the folder is left as it was and pprl init can run again.
5. Report each file it created, and record the same list in the log's first
   section.

Once the coordinator has every participant's public keys, they send each
participant their bundle, which the participant saves in the workspace
beside the invitation. Every command but init and destroy needs it.

The coordinator's workspace is made by ``pprl invite`` instead, with the key
pair of their site, if they hold one. In a folder that holds project.yml
and no invitation, ``pprl init`` says so.

Running ``pprl init`` in an existing workspace lists the same files, each
with its status.
"""

import contextlib
from typing import TYPE_CHECKING

from . import _bundle, _locking, _pprl_file, _wording, _workspace
from . import _messages as msg
from ._commands import FILES
from ._io import (
    OutsideWorkspaceError,
    display_name,
    remove,
    remove_folder,
    rename_new,
    workspace,
)
from ._messages import Label
from ._runs import in_workspace
from ._shared import (
    KEY_ROLES,
    PROJECT_FILE,
    Role,
    owner_name,
    participant_name,
)
from ._ui import (
    ValidationContext,
    fail,
    finish_progress,
    info_block,
    note_user,
    ok_user,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from contextlib import ExitStack
    from pathlib import Path

    from ._workspace import Marker

# The workspace files that init creates.
_STATUS_KEYS = ("invitation", "private_key", "public_key", "marker", "log")


def _private_keys(roles: Iterable[str], site: str | None) -> dict[Role, str]:
    """Name each role's private key file, by role: for the site, or else the role."""
    return {
        Role(role): FILES["private_key"].named(owner_name(role, site))
        for role in roles
        if role in KEY_ROLES or role == Role.COORDINATOR
    }


def _files(roles: tuple[Role, ...], site: str | None, statuses: dict) -> None:
    """Describe a workspace's files, one line each, in the order init makes them.

    Each line gives the file's name, its status from ``statuses`` (keyed by
    _STATUS_KEYS), and what the file is. A participant with several private
    keys is told which role each is for.
    """
    name = participant_name(roles, site)
    keys = _private_keys(roles, site)
    lines = []
    if Role.COORDINATOR not in roles:
        lines.append((_bundle.invitation_name(name), "invitation"))
    lines += [(key, "private_key") for key in keys.values()]
    if any(role in KEY_ROLES for role in roles):
        lines.append((FILES["public_key"].written(name, roles), "public_key"))
    lines += [(_workspace.MARKER_NAME, "marker"), (f"{name}.log", "log")]
    whose = {
        key: msg.INIT_ROLE_KEY(who=msg.owner(role, site))
        for role, key in keys.items()
        if len(keys) > 1
    }
    info_block(
        [
            (
                file,
                msg.INIT_FILE(
                    status=statuses[key], what=whose.get(file, msg.INIT_WHAT[key])
                ),
            )
            for file, key in lines
        ]
    )


def _found_invitations(folder: Path) -> list[Path]:
    """Find the pprl files in ``folder`` that may be an invitation.

    These are the invitations, and any pprl file whose header can't be read.
    If there is exactly one, it is the invitation.
    """
    return sorted(
        path
        for path in folder.glob("*.pprl")
        if path.is_file() and _may_be_invitation(path)
    )


def _may_be_invitation(path: Path) -> bool:
    """Tell whether the file at ``path`` is an invitation, or may be a damaged one."""
    try:
        return _pprl_file.read_header(path)["kind"] == "invitation"
    except FileNotFoundError:  # The file was removed after it was found.
        return False
    except OSError, _pprl_file.PprlFileError:
        return True


def _renaming(path: Path, name: str) -> tuple[tuple[Path, Path] | None, str]:
    """Tell how the invitation at ``path`` gets its role's name, ``name``.

    Return its path now and its new path, or None if it already has that
    name, and the invitation's status.
    """
    if path.name == name:
        return None, msg.INIT_STATUS["kept"]()
    renamed = msg.INIT_STATUS["renamed"](name=_wording.supplied(path.name))
    return (path, path.with_name(name)), renamed


def _any_exist(paths: list[Path]) -> bool:
    """Report each of ``paths`` that exists, and tell whether any does."""
    ctx = ValidationContext()
    for path in paths:
        if path.exists():
            ctx.fail(Label.OUTPUT_FILE, msg.OUTPUT_EXISTS(name=display_name(path)))
    return ctx.conclude()


def _write_keys(
    private: Mapping[Role, Path], public: Path, invitation: dict, undo: ExitStack
) -> None:
    """Write a key pair for each role: the ``private`` keys, by role, and ``public``.

    The keys belong to the project and site of ``invitation``, and to no
    bundle set. Add to ``undo`` the removal of the keys and of each folder
    made for them.
    """
    undo.callback(remove_folders, new_folders([public]))
    _locking.write_key_pairs(
        private,
        public,
        {
            "project": invitation["project"]["id"],
            "bundle_set": None,
            "site": invitation.get("site"),
        },
        coordinator=invitation["signing"],
    )
    undo.callback(_remove_files, [*private.values(), public])


def _remove_files(paths: Iterable[Path]) -> None:
    """Delete each of ``paths`` that can be deleted."""
    for path in paths:
        with contextlib.suppress(OSError):
            remove(path)


def new_folders(paths: Iterable[Path]) -> list[Path]:
    """List the folders that writing ``paths`` would make, deepest first."""
    made = {p: None for path in paths for p in path.parents if not p.exists()}
    return sorted(made, key=lambda folder: len(folder.parts), reverse=True)


def remove_folders(folders: Iterable[Path]) -> None:
    """Delete each of ``folders`` that is empty, in order."""
    for folder in folders:
        with contextlib.suppress(OSError):
            remove_folder(folder)


def _rename_back(path: Path, renamed: Path) -> None:
    """Give the file renamed from ``path`` to ``renamed`` its old name again."""
    with contextlib.suppress(OSError):
        rename_new(renamed, path)


def _create(command_line: str, invitation: dict, path: Path) -> int:
    """Make the current folder a workspace from ``invitation``; return the exit code.

    The invitation was read from the file at ``path``. Either the whole
    workspace is made, or the folder is left as it was.
    """
    folder = workspace()
    roles, site = invitation["roles"], invitation.get("site")
    statuses = dict.fromkeys(_STATUS_KEYS, msg.INIT_STATUS["created"]())
    name = participant_name(roles, site)
    private = {role: folder / key for role, key in _private_keys(roles, site).items()}
    public = folder / FILES["public_key"].written(name)
    move, statuses["invitation"] = _renaming(path, _bundle.invitation_name(name))
    marker = folder / _workspace.MARKER_NAME
    if _any_exist([*private.values(), public, *(move[1:] if move else ()), marker]):
        return 1

    try:
        with contextlib.ExitStack() as undo:
            _write_keys(private, public, invitation, undo)
            if move:
                rename_new(*move)
                undo.callback(_rename_back, *move)
            _workspace.create(
                folder, project=invitation["project"]["id"], roles=roles, site=site
            )
            undo.pop_all()
    except (FileExistsError, OutsideWorkspaceError) as e:
        # A file appeared after the check, or the outbox is a link elsewhere.
        return fail(str(e))

    def created(_marker: Marker, _: dict | None) -> int:
        finish_progress()
        project = invitation["project"]["name"]
        ok_user(msg.INIT_CREATED(owner=msg.holder(roles, site), project=project))
        _files(roles, site, statuses)
        return 0

    return in_workspace(command_line, created, "init", needs_bundle=False)


def _not_one(folder: Path, found: list[Path]) -> str:
    """Say why ``folder``, with the invitations ``found``, has no one invitation."""
    if found:
        names = _wording.listed(_wording.supplied(path.name) for path in found)
        return msg.INIT_SEVERAL_INVITATIONS(count=len(found), names=names)
    if any(_bundle.is_bundle_name(path.name) for path in folder.glob("*.pprl")):
        return msg.INIT_BUNDLE_FIRST()
    return msg.INIT_NO_INVITATION()


def init(command_line: str) -> int:
    """Run ``pprl init`` in a folder that is not yet a workspace.

    Make the folder a workspace from the invitation in it. A folder with
    project.yml and no invitation is where a coordinator starts a project,
    with pprl invite. Return the exit code.
    """
    folder = workspace()
    found = _found_invitations(folder)
    if not found and (folder / PROJECT_FILE).is_file():
        return fail(msg.INIT_PROJECT_FILE())
    if len(found) != 1:
        return fail(_not_one(folder, found))
    path = found[0]
    try:
        invitation = _bundle.read_invitation(path)
    except FileNotFoundError:  # The invitation was removed after it was found.
        return fail(msg.INIT_NO_INVITATION())
    except _bundle.BundleError as e:
        return fail(
            msg.INIT_INVITATION_UNUSABLE(
                name=_wording.supplied(path.name), reason=str(e)
            )
        )
    return _create(command_line, invitation, path)


def show_files(command_line: str) -> int:
    """Run ``pprl init`` in an existing workspace: list its files.

    Return the exit code.
    """

    def body(marker: Marker, _: dict | None) -> int:
        finish_progress()
        owner = marker.owner
        note_user(msg.INIT_HERE(owner=owner))
        here = dict.fromkeys(_STATUS_KEYS, msg.INIT_STATUS["here"]())
        _files(marker.roles, marker.site, here)
        return 0

    return in_workspace(command_line, body, "init", needs_bundle=False)
