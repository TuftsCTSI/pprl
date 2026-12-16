"""Create a workspace with ``pprl init``.

The user creates a new, empty folder and puts the invitation they received
in it. Then they open a terminal there and run ``pprl init``. The command
takes no arguments: the workspace is always the current folder. ``pprl
init`` does the following:

1. Find the invitation: the one pprl file in the folder whose header says
   it is an invitation. Other pprl files stay where they are. A pprl file
   whose header can't be read might be a damaged invitation, so it counts
   as one. If there are several invitations, or none and no project.yml,
   stop. Never look at the folder's files that aren't pprl files.
2. Check the invitation: it must be readable, complete, and meant for this
   release. If not, create nothing.
3. Make the role's key pair, which belongs to the project and the role,
   and to no bundle set. The merge agent's also holds a signing key. The
   private key stays in the workspace, with the coordinator's public signing
   key from the invitation, which checks every bundle's signature. The public
   key goes to outbox/coordinator/, to be sent to the coordinator.
4. Rename the invitation to its role's name if it has a different name.
   Write the workspace marker last.

   Before step 3, check that none of the files it makes exists, since pprl
   never replaces a file. If any step from 3 on fails, undo the earlier
   ones, so the folder is left as it was and pprl init can run again.
5. Report each file it created, and record the same list in the log's first
   section.

Once the coordinator has every role's public key, they send each role its
bundle, which the role saves in the workspace beside the invitation. Every
command but init and destroy needs it.

The coordinator works differently. They write project.yml in a new folder,
and ``pprl init`` there makes the folder the coordinator's workspace for a
new project, with no invitation and no bundle. It makes the private key that
signs every bundle. The invitations carry its public half, so there is no
public key to send.

Running ``pprl init`` in an existing workspace lists the same files, each
with its status.
"""

import contextlib
import uuid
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
    SIGNING_ROLE,
    Role,
    log_name,
    owner_name,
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
    from collections.abc import Iterable
    from contextlib import ExitStack
    from pathlib import Path

    from ._workspace import Marker

# The workspace files that init creates.
_STATUS_KEYS = ("invitation", "private_key", "public_key", "marker", "log")


def _files(role: str, site: str | None, statuses: dict) -> None:
    """Describe a workspace's files, one line each, in the order init makes them.

    Each line gives the file's name, its status from ``statuses`` (keyed by
    _STATUS_KEYS), and what the file is.
    """
    names = {
        "marker": _workspace.MARKER_NAME,
        "log": log_name(role, site),
    }
    owner = owner_name(role, site)
    if role in KEY_ROLES:
        names = {"public_key": FILES["public_key"].written(owner), **names}
    names = {"private_key": FILES["private_key"].named(owner), **names}
    if role != Role.COORDINATOR:
        names = {"invitation": _bundle.invitation_name(role, site), **names}
    info_block(
        [
            (name, msg.INIT_FILE(status=statuses[key], what=msg.INIT_WHAT[key]))
            for key, name in names.items()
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
    keys: list[Path], project: str, invitation: dict | None, undo: ExitStack
) -> None:
    """Write the role's ``keys``: the private key, then any public key.

    The keys belong to the project with id ``project``, the site of
    ``invitation``, if any, and no bundle set. With no invitation, the one
    key is the coordinator's. Add to ``undo`` the removal of the keys and of
    each folder made for them.
    """
    of = {"project": project, "bundle_set": None, "site": None}
    if invitation is None:
        [private] = keys
        _locking.write_signing_key(private, of)
    else:
        private, public = keys
        made = [p for p in public.parents if not p.exists()]  # deepest first
        undo.callback(_remove_folders, made)
        _locking.write_key_pair(
            private,
            public,
            of | {"site": invitation.get("site")},
            coordinator=invitation["signing"],
            signing=invitation["role"] == SIGNING_ROLE,
        )
    undo.callback(_remove_files, keys)


def _remove_files(paths: Iterable[Path]) -> None:
    """Delete each of ``paths`` that can be deleted."""
    for path in paths:
        with contextlib.suppress(OSError):
            remove(path)


def _remove_folders(folders: Iterable[Path]) -> None:
    """Delete each of ``folders`` that is empty, in order."""
    for folder in folders:
        with contextlib.suppress(OSError):
            remove_folder(folder)


def _rename_back(path: Path, renamed: Path) -> None:
    """Give the file renamed from ``path`` to ``renamed`` its old name again."""
    with contextlib.suppress(OSError):
        rename_new(renamed, path)


def _create(
    command_line: str,
    role: str,
    project: str,
    *,
    invitation: dict | None = None,
    path: Path | None = None,
) -> int:
    """Make the current folder a workspace for ``role`` and return the exit code.

    The workspace belongs to the project with id ``project``. A site's,
    agent's or recipient's workspace is made from ``invitation``, read from
    the file at ``path``. The coordinator's workspace has neither.
    Either the whole workspace is made, or the folder is left as it was.
    """
    folder = workspace()
    site = invitation.get("site") if invitation else None
    owner = msg.owner(role, site)
    name = invitation["project"]["name"] if invitation else None
    statuses = dict.fromkeys(_STATUS_KEYS, msg.INIT_STATUS["created"]())
    own = owner_name(role, site)
    keys = [folder / FILES["private_key"].named(own)]
    if role in KEY_ROLES:
        keys.append(folder / FILES["public_key"].written(own))
    move = None
    if invitation:
        if path is None:  # An invitation always comes with the path it was read from.
            raise AssertionError
        move, statuses["invitation"] = _renaming(
            path, _bundle.invitation_name(role, site)
        )
    marker = folder / _workspace.MARKER_NAME
    if _any_exist([*keys, *(move[1:] if move else ()), marker]):
        return 1

    try:
        with contextlib.ExitStack() as undo:
            _write_keys(keys, project, invitation, undo)
            if move:
                rename_new(*move)
                undo.callback(_rename_back, *move)
            _workspace.create(folder, project=project, role=role, site=site)
            undo.pop_all()
    except (FileExistsError, OutsideWorkspaceError) as e:
        # A file appeared after the check, or the outbox is a link elsewhere.
        return fail(str(e))

    def created(_marker: Marker, _: dict | None) -> int:
        finish_progress()
        if invitation:
            ok_user(msg.INIT_CREATED(owner=owner, project=name))
        else:
            ok_user(msg.INIT_COORDINATOR_CREATED(owner=owner))
        _files(role, site, statuses)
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

    Make the folder a workspace from the invitation in it. If there is no
    invitation but there is a project.yml, make it the coordinator's
    workspace for a new project. Return the exit code.
    """
    folder = workspace()
    found = _found_invitations(folder)
    if not found and (folder / PROJECT_FILE).is_file():
        return _create(command_line, Role.COORDINATOR, str(uuid.uuid4()))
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
    return _create(
        command_line,
        invitation["role"],
        invitation["project"]["id"],
        invitation=invitation,
        path=path,
    )


def show_files(command_line: str) -> int:
    """Run ``pprl init`` in an existing workspace: list its files.

    Return the exit code.
    """

    def body(marker: Marker, _: dict | None) -> int:
        finish_progress()
        owner = marker.owner
        note_user(msg.INIT_HERE(owner=owner))
        here = dict.fromkeys(_STATUS_KEYS, msg.INIT_STATUS["here"]())
        _files(marker.role, marker.site, here)
        return 0

    return in_workspace(command_line, body, "init", needs_bundle=False)
