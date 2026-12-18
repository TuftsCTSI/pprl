"""Destroy a workspace with ``pprl destroy`` at the end of the project.

The user runs ``pprl destroy`` in the workspace, with no arguments. It does
the following:

1. Check that the current folder holds a marker, so that it never deletes
   any other folder. A damaged marker, or one from another release, is
   enough.
2. List every file in the folder with its size, and ask the user to type
   "yes". The list includes hidden and system files, whoever made them.
3. Delete every file it can. The private key is deleted first, so if the
   run is cut short, the files locked to that key no longer open, unless
   there is another copy of it. The marker is deleted last, once nothing
   else is left. The receipt is the record of this run, ending with its data
   line (see _facts), followed by the workspace's log. Like everything a
   role sends, it is written to the outbox:
   outbox/coordinator/<owner>.receipt.txt, such as
   outbox/coordinator/site_a.receipt.txt. If a receipt is already there, the
   new one ends in _2, then _3 and so on. If the marker cannot be read, the
   owner is unknown, and the receipt is named workspace.receipt.txt.

The folder itself stays, because the user created it. It holds the receipt
and any files that could not be deleted, which the receipt lists. Running
``pprl destroy`` again deletes the rest and keeps the receipts. In the
coordinator's workspace, the final report, report.pdf, is kept too, and the
receipt says so (see _report). In any other, a file of that name is deleted
like the rest.

The command writes no log, since it deletes the log. The receipt serves
as its log. Its data line names the workspace's participant and project,
the bundle set of the bundle in it, and the fingerprint of each role's
public key, which lets the coordinator's report match the receipt to the
bundles and the public key file the coordinator saved for the participant.
A key that pprl link deleted has no fingerprint here, but link's own data
line, earlier in the receipt, gives it.
"""

import contextlib
import re
from typing import TYPE_CHECKING

from . import _messages as msg
from . import _names, _pprl_file, _wording, _workspace
from ._bundle import invitation_name
from ._commands import FILES, ROLE_FILES, SITE, workspace_bundle
from ._config import ConfigError, read_config
from ._io import (
    OutsideWorkspaceError,
    files_below,
    inside_workspace,
    is_link,
    make_folder,
    read_text,
    remove,
    remove_empty_folders,
    remove_folder,
    workspace,
    write_text,
)
from ._people import HELD_ROLES
from ._shared import (
    KEY_ROLES,
    OUTBOX,
    PROJECT_FILE,
    RELEASE,
    Role,
    guide_name,
    is_other_release,
    is_text,
    outbox,
    owner_name,
    participant_name,
)
from ._ui import (
    Recorded,
    add_work,
    advance,
    ask,
    fail,
    finish_progress,
    held,
    note_user,
    ok_user,
    progress,
    record,
    show,
)
from ._workspace import WorkspaceError

if TYPE_CHECKING:
    from pathlib import Path

    from ._commands import File
    from ._workspace import Marker


def _listing(files: list[tuple[str, int]], known: set[str]) -> str:
    """List each (name, size) on its own line, with the sizes lined up.

    The numbers are right-aligned, and their units follow them. A name not in
    ``known`` belongs to the user (see ``_named``).
    """
    sizes = [_wording.size(size).split(" ") for _, size in files]
    name_width = max((len(name) for name, _ in files), default=0)
    number_width = max((len(number) for number, _ in sizes), default=0)
    return "\n".join(
        _named(name, known, f"{name:<{name_width}}")
        + f"  {number:>{number_width}} {unit}"
        for (name, _), (number, unit) in zip(files, sizes, strict=True)
    )


def _named(name: str, known: set[str], text: str | None = None) -> str:
    """Prepare ``text`` (the file name, by default) for use in a message.

    If pprl gave the file its name, the name is shown as it is. Otherwise the
    file is one the user put in the workspace, so its name counts as text
    the user supplied and is withheld from the log and the receipt.
    """
    text = name if text is None else text
    return text if name in known else _wording.supplied(text)


def known_names(marker: Marker | None, settings: dict | None) -> set:
    """List the names that pprl gives the files in a workspace, based on its roles.

    The names include the marker, the log, the invitation, the bundle and
    the public key file, and for each role, its private key, its inputs and
    outputs, and the files it receives. An
    upload is listed under its own name and also under the name the role
    that receives it gives it.
    The coordinator's are its private key, its settings and the guides (see
    ``_guides``), and if they are also a site's participant, the site's
    files too, with no invitation.
    Each table's CSV file in a folder of tables is listed too. If the marker
    cannot be read, no role-specific names are included.
    """
    known = {_workspace.MARKER_NAME, "outbox"}
    if marker is None:
        return known
    known.add(marker.log_name)
    settings = settings or {}
    if Role.COORDINATOR in marker.roles:
        private_key = FILES["private_key"].named(Role.COORDINATOR)
        known |= {private_key, PROJECT_FILE, *_guides(settings)}
    else:
        known.add(invitation_name(marker.name))
    if marker.bundle_name is None:
        return known
    known.add(marker.bundle_name)
    site = marker.site
    names = [FILES["public_key"].written(marker.name, marker.roles)]
    for role in marker.roles:
        if role not in ROLE_FILES:
            continue
        files = ROLE_FILES[role]
        every = (*files.reads, *files.writes, *files.uploads, *files.downloads)
        names += [
            FILES["private_key"].named(owner_name(role, site)),
            *(
                name
                for key in files.uploads
                for name in _written(FILES[key], site, settings)
            ),
            *(
                name
                for key in every
                for name in FILES[key].each(site, FILES[key].sites(settings))
            ),
        ]
    tables = settings.get("tables") or {}
    for name in names:
        if name.endswith("/"):
            known.add(name.removesuffix("/"))
            known |= {f"{name}{table}.csv" for table in tables}
        else:
            known.add(name)
    return known


def _guides(settings: dict) -> list[str]:
    """List the guides that pprl invite writes in the coordinator's workspace.

    There is one for each entry in `people` that holds anything, named as
    that participant's files are. The coordinator's own guide is in the
    workspace itself, and every other in the outbox folder named for its
    reader. ``settings`` are the project's, in which only the roles and
    sites that are text are read.

    >>> _guides({"people": [{"site": "site_a"}, {"site": 2}, "jo"]})
    ['outbox/site_a/site_a.guide.pdf']
    >>> _guides({"people": [{"role": ["coordinator"], "site": "a"}, {"role": "x"}]})
    ['a.guide.pdf']
    """
    people = settings.get("people")
    found = []
    for entry in people if isinstance(people, list) else []:
        if not isinstance(entry, dict):
            continue
        listed = entry.get("role")
        roles = listed if isinstance(listed, list) else [listed]
        site = entry.get("site") if is_text(entry.get("site")) else None
        held = [Role(r) for r in roles if isinstance(r, str) and r in HELD_ROLES]
        held += [Role.SITE] if site else []
        if held:
            owner = participant_name(held, site)
            name = guide_name(owner)
            found.append(name if Role.COORDINATOR in held else outbox(owner, name))
    return found


def _written(file: File, site: str | None, settings: dict) -> list[str]:
    """List where a role keeps ``file``, which it writes to send.

    An agent that writes a copy for each site keeps every copy, each in the
    outbox folder of its site.
    """
    if file.sent_to == SITE and site is None:
        return [file.written(s) for s in file.sites(settings)]
    return [file.written(site)]


def contents(folder: Path, marker: Marker | None) -> list[tuple[str, int]]:
    """List every file and link under ``folder``, with its size.

    Links are never followed, so nothing outside the folder is listed or
    deleted. Each entry is (path relative to ``folder``, size), and the list
    is sorted. Receipts from earlier runs of pprl destroy are left out, and
    so is the final report if ``marker`` is the coordinator's.
    """
    kept = _kept_report(marker)
    found = []
    for path in files_below(folder):
        size = 0 if is_link(path) else path.lstat().st_size
        found.append((path.relative_to(folder).as_posix(), size))
    return sorted(
        entry for entry in found if not _is_receipt(entry[0]) and entry[0] != kept
    )


def _settings(folder: Path, marker: Marker | None) -> dict | None:
    """Return the workspace's settings, or None if they cannot be read.

    These are project.yml's, in the coordinator's workspace, and those of
    every part of the bundle that can be opened. A missing or damaged
    marker, bundle or project.yml must not stop a workspace from being
    destroyed.
    """
    if marker is None:
        return {}
    settings: dict = {}
    if Role.COORDINATOR in marker.roles:
        with contextlib.suppress(ConfigError, OSError):
            settings |= read_config(folder / PROJECT_FILE)
    for role in marker.roles:
        if role == Role.COORDINATOR:
            continue
        with contextlib.suppress(WorkspaceError):
            settings |= workspace_bundle(marker, folder, role) or {}
    return settings


def _notes(marker: Marker | None) -> list:
    """Note anything unusual about the workspace being destroyed, for the receipt.

    This is either a marker that cannot be read, or a workspace created with
    another release.
    """
    if marker is None:
        return [msg.DESTROY_NOTE_MARKER]
    if is_other_release(marker.release):
        return [msg.DESTROY_NOTE_RELEASE(release=marker.release, version=RELEASE)]
    return []


def destroy() -> int:
    """Run ``pprl destroy`` in a workspace and return the exit code.

    Delete every file in the workspace. Leave the folder, with
    the receipt in it.
    """
    folder = workspace()
    if not _workspace.is_workspace(folder):
        return fail(msg.DESTROY_NOT_A_WORKSPACE())
    run = Recorded({})
    try:
        marker = _workspace.read(folder)
    except WorkspaceError:
        marker = None
    try:
        inside_workspace(_receipt_path(folder, marker))
    except OutsideWorkspaceError as e:
        return fail(str(e))
    owner = marker.owner if marker else msg.DESTROY_UNKNOWN_OWNER
    files = contents(folder, marker)
    settings = _settings(folder, marker)
    known = known_names(marker, settings)
    with held() as shown:
        note_user(
            msg.DESTROY_HOLDS(
                folder=_wording.supplied(folder.name),
                owner=owner,
                count=len(files),
                size=_wording.size(sum(size for _, size in files)),
            )
        )
        show(_listing(files, known))
        for note in _notes(marker):
            note_user(note)
        answer = ask(msg.DESTROY_PROMPT, answers=(msg.DESTROY_YES,))
    if answer is None or answer.lower() != msg.DESTROY_YES:
        return fail(msg.DESTROY_DECLINED())
    run.facts = _facts(folder, marker, settings)
    with progress("destroy", ((msg.STEP_DELETING, 1),)):
        return _delete(folder, marker, run, shown, files, known=known)


def _facts(folder: Path, marker: Marker | None, settings: dict | None) -> dict:
    """Start the data line of pprl destroy's record (see _facts).

    It names the workspace's participant, project, the bundle set of its
    bundle, whose contents are ``settings``, and each role's key fingerprint.
    Each is null if it is unknown.
    """
    if marker is None:
        return {"participant": None, "command": "destroy"} | dict.fromkeys(
            ("project", "bundle_set", "key_fingerprints")
        )
    return {
        "participant": marker.name,
        "command": "destroy",
        "project": marker.project,
        "bundle_set": (settings or {}).get("bundle_set"),
        "key_fingerprints": _fingerprints(folder, marker),
    }


def _fingerprints(folder: Path, marker: Marker) -> dict[str, str | None]:
    """Return the fingerprint of each role's public key, by role.

    Each is read from the role's private key, and is None if that file
    cannot be read, or was deleted earlier. The coordinator's private key
    only signs, so it has none.
    """
    from ._locking import fingerprint  # noqa: PLC0415 (loads cryptography)

    found: dict[str, str | None] = {}
    for role in marker.roles:
        if role not in KEY_ROLES:
            continue
        name = owner_name(role, marker.site)
        path = folder / _pprl_file.file_name("private_key", name)
        try:
            key = _pprl_file.read(path, "private_key", check_release=False)
            found[str(role)] = fingerprint(key)
        except OSError, _pprl_file.PprlFileError:
            found[str(role)] = None
    return found


def _delete(
    folder: Path,
    marker: Marker | None,
    run: Recorded,
    shown: list[str],
    files: list[tuple[str, int]],
    *,
    known: set[str],
) -> int:
    """Delete every file in the workspace ``folder``.

    Files never go to a recycle bin. The private key is deleted first. The
    marker is deleted last, once nothing else is left, including files that
    appeared after ``files`` was listed. Those are reported as left. Return
    the exit code.

    The receipt is written first, starting with the workspace's log,
    which is about to be deleted. It is completed at the end with this run's
    record (``shown`` and what follows), the files that could not be
    deleted, and then the log.
    """
    role = (
        msg.log_holder(marker.roles, marker.site)
        if marker
        else msg.DESTROY_UNKNOWN_OWNER
    )
    receipt = _receipt_path(folder, marker)
    log = folder / marker.log_name if marker else None
    # Users may edit the log, perhaps in another encoding, which must not
    # stop destroy.
    appendix = "\n" + (
        f"{msg.DESTROY_RECEIPT_LOG}\n{read_text(log, errors='replace')}"
        if log and log.is_file()
        else f"{msg.DESTROY_RECEIPT_NO_LOG}\n"
    )
    draft = [*shown, msg.DESTROY_RECEIPT_UNFINISHED]
    made = [p for p in (receipt.parent.parent, receipt.parent) if not p.exists()]
    try:
        make_folder(receipt.parent)
        write_text(receipt, record(role, "pprl destroy", run, draft, 1) + appendix)
    except OSError:
        for path in reversed(made):  # Leave the workspace as it was.
            with contextlib.suppress(OSError):
                remove_folder(path)
        return fail(msg.DESTROY_RECEIPT_FAILED())
    left = _delete_files(folder, files)
    if not left:
        # A file that appeared after the listing is still there, so the
        # marker stays until it is deleted too.
        left = [e for e in contents(folder, marker) if e[0] != _workspace.MARKER_NAME]
    if not left:
        try:
            remove(folder / _workspace.MARKER_NAME)
        except OSError:
            left = [e for e in files if e[0] == _workspace.MARKER_NAME]
    # The receipt shows what this run showed, wherever it runs, so no [DONE].
    if not left:
        finish_progress()
    with held() as rest:
        if left:
            fail(msg.DESTROY_INCOMPLETE(count=len(left)))
            show(_listing(left, known))
        else:
            _report(receipt.relative_to(folder).as_posix())
            kept = _kept_report(marker)
            if kept and (folder / kept).is_file():
                ok_user(msg.DESTROY_KEPT_REPORT(name=kept))
    code = 1 if left else 0
    write_text(
        receipt,
        record(role, "pprl destroy", run, [*shown, *rest], code) + appendix,
        replace=True,
    )
    return code


def _delete_files(folder: Path, files: list[tuple[str, int]]) -> list[tuple[str, int]]:
    """Delete each of ``files`` in ``folder`` except the marker, then empty folders.

    Delete any private key first. Return the entries of the files that could
    not be deleted, sorted by name.
    """
    left = []
    add_work(len(files))
    for name, size in sorted(files, key=lambda entry: not _is_private_key(entry[0])):
        if name != _workspace.MARKER_NAME:
            try:
                remove(folder / name)
            except OSError:
                left.append((name, size))
        advance()
    remove_empty_folders(folder)
    return sorted(left)


def _is_private_key(name: str) -> bool:
    """Tell whether ``name``, a path in a workspace, is named as a private key.

    Any owner's counts, since the marker that names the owner may be damaged.
    """
    return name.endswith(_pprl_file.file_name("private_key", ""))


def _report(receipt: str) -> None:
    """Show that the workspace was deleted, and the receipt's path."""
    ok_user(msg.DESTROYED())
    ok_user(msg.DESTROY_RECEIPT(name=receipt))


# Where receipts are written, in the workspace: they are sent to the coordinator.
RECEIPTS = f"{OUTBOX}/coordinator"
# Where pprl report writes the final report, in the coordinator's workspace. It
# is the coordinator's to keep, and is sent to no role, so it isn't in the outbox.
REPORT = "report.pdf"
# A receipt's path in the workspace, whoever's it is (see receipt_name).
_RECEIPT = re.compile(rf"{re.escape(RECEIPTS)}/{_names.PATTERN}\.receipt(_\d+)?\.txt")


def receipt_name(owner: str, n: int) -> str:
    """Return the name of ``owner``'s ``n``th receipt.

    After the first, add _2, _3... to the name.
    """
    return msg.DESTROY_RECEIPT_NAME(owner=owner, suffix="" if n == 1 else f"_{n}")


def _kept_report(marker: Marker | None) -> str | None:
    """Return the final report's path in a workspace that keeps it, or None.

    Only the coordinator's does. Another role's file of that name may hold
    patient data.
    """
    return REPORT if marker and Role.COORDINATOR in marker.roles else None


def _is_receipt(name: str) -> bool:
    """Tell whether ``name``, a path in a workspace, is a receipt from pprl destroy."""
    return _RECEIPT.fullmatch(name) is not None


def _receipt_path(folder: Path, marker: Marker | None) -> Path:
    """Return the receipt's path, in the outbox, named for the owner.

    The owner is unknown if the marker cannot be read. Add _2, _3... if a
    file with that name is already there.
    """
    owner = marker.name if marker else msg.DESTROY_NO_OWNER
    n = 1
    while (path := folder / RECEIPTS / receipt_name(owner, n)).exists():
        n += 1
    return path
