"""Set up and guard every run of pprl.

Every run in a workspace starts with ``in_workspace``. It finds the
workspace marker, opens the log, and checks the marker and the bundle. Then
it runs the command inside ``guarded``, which reports Ctrl+C and crashes. The command
line runs all of this inside ``guarded`` too, so a crash is also reported when
no log is open.
"""

import contextlib
import signal
import sys
import warnings
from typing import TYPE_CHECKING, Never

from colorama import just_fix_windows_console

from . import _messages as msg
from ._commands import workspace_bundle
from ._crashes import Cause, describe, incident_code
from ._io import workspace
from ._shared import RELEASE
from ._starting import take_line
from ._ui import LogFailedError, fail, info_log, is_logged, run_log, show_warning
from ._workspace import WorkspaceError
from ._workspace import read as read_workspace
from ._workspace import verify as verify_workspace

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from types import FrameType

    from ._crashes import Crash
    from ._workspace import Marker


def stopped(_signum: int, _frame: FrameType | None) -> Never:
    """Raise KeyboardInterrupt on Ctrl+C, so that ``guarded`` can report it.

    Any further Ctrl+C is ignored while the first is reported and the run
    cleans up. Otherwise it could interrupt the report with a traceback.
    """
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    raise KeyboardInterrupt


def prepare_terminal() -> None:
    """Set up the terminal for a run.

    Erase the starting line, if it is on screen. Turn on colors on Windows,
    and use UTF-8 output. Also make Ctrl+C raise KeyboardInterrupt again, for
    ``guarded`` to report. Until this point, the startup handler stopped pprl
    on Ctrl+C.
    """
    signal.signal(signal.SIGINT, stopped)
    shown = take_line()
    if shown:  # A carriage return and spaces, which need no terminal codes
        sys.stdout.write("\r" + " " * len(shown) + "\r")
        sys.stdout.flush()
    just_fix_windows_console()
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            with contextlib.suppress(OSError, ValueError):
                reconfigure(encoding="utf-8")


def _trace(crash: Crash) -> str:
    """Write out every error in ``crash``, with the places it passed through."""
    return msg.CRASH_HANDLING.join(
        msg.CRASH_ERROR(
            kind=one.kind,
            places=" → ".join(msg.CRASH_PLACE(**p._asdict()) for p in one.places),
        )
        for one in crash.raised
    )


def _report(crash: Crash) -> int:
    """Log ``crash``, tell the user, and return the exit code.

    The log gets the whole trace. If no log is open, the message shows the
    trace instead. Neither ever has an error's text or a variable's value.
    """
    code, trace = incident_code(crash), _trace(crash)
    logged = is_logged()
    info_log(msg.INFO_CRASH(code=code, trace=trace))
    if crash.cause is not None:
        return fail(_CAUSES[crash.cause]())
    if not logged:
        return fail(msg.UNEXPECTED_UNLOGGED(code=code, version=RELEASE, trace=trace))
    place = crash.place
    return fail(
        msg.UNEXPECTED(
            kind=crash.kind,
            place=f"{place.module}, line {place.line}",
            code=code,
            version=RELEASE,
        )
    )


# The message for each cause of a crash that is no fault in pprl.
_CAUSES = {
    Cause.DISK_FULL: msg.DISK_FULL,
    Cause.OUT_OF_MEMORY: msg.OUT_OF_MEMORY,
    Cause.WORKER_STOPPED: msg.WORKER_STOPPED,
}


def guarded(body: Callable[[], int]) -> int:
    """Run ``body()`` and return its exit code.

    Return 130 if the user stopped it with Ctrl+C. Return 1 after any
    unexpected error, which is reported without its text (see ``_report``).
    """
    try:
        return body()
    except KeyboardInterrupt as e:
        info_log(msg.INFO_INTERRUPTED(trace=_trace(describe(e))))
        fail(msg.INTERRUPTED())
        return 130
    except LogFailedError:  # in_workspace reports this without logging it
        raise
    except Exception as e:  # noqa: BLE001 (report anything at all, without its text)
        return _report(describe(e))


def in_workspace(
    command_line: str,
    body: Callable[[Marker, dict | None], int],
    command: str | None,
    *,
    needs_bundle: bool = True,
    bundle_optional: bool = False,
    role: str | None = None,
) -> int:
    """Run ``body(marker, bundle)`` in the workspace and return its exit code.

    The workspace is the current folder. ``command`` names the command, for
    the log's data line (see _facts), or is None if it is not one of pprl's.
    Without ``needs_bundle``, the bundle is not read, and ``body`` gets None
    for it: a workspace is made before its bundle arrives. With
    ``bundle_optional``, a bundle that has not arrived is not a problem, and
    ``body`` gets None for it too, but one that is there must be usable.
    ``body`` gets the bundle's part for ``role``, whose work the command
    does (see _commands.workspace_bundle).

    Every run in a workspace starts the same way: find the marker, open the
    log, check the marker and the bundle, and then run the body. A problem
    found before the log is open can only be shown on screen. Everything
    after that is also logged, under a header that names ``command_line``.
    """
    folder = workspace()
    try:
        marker = read_workspace(folder)
    except WorkspaceError as e:
        return fail(str(e))
    holder = msg.log_holder(marker.roles, marker.site)
    about = {"participant": marker.name, "command": command}
    try:
        with (
            run_log(folder / marker.log_name, holder, command_line, about) as run,
            warnings.catch_warnings(),
        ):
            # This is the documented hook, though typeshed declares it a
            # plain function.
            warnings.showwarning = show_warning  # ty: ignore[invalid-assignment]
            run.exit_code = guarded(
                lambda: _verified(
                    marker,
                    folder,
                    body,
                    needs_bundle=needs_bundle,
                    bundle_optional=bundle_optional,
                    role=role,
                )
            )
    except LogFailedError as e:  # shown on screen, but not logged
        return fail(str(e))
    return run.exit_code


def _verified(
    marker: Marker,
    folder: Path,
    body: Callable[[Marker, dict | None], int],
    *,
    needs_bundle: bool,
    bundle_optional: bool,
    role: str | None,
) -> int:
    """Check the marker and the bundle, then run ``body(marker, bundle)``.

    ``bundle`` is the workspace's bundle, or None in the coordinator's
    workspace, which has none, or without ``needs_bundle``, or if it has not
    arrived and is ``bundle_optional``.
    """
    try:
        verify_workspace(marker)
        bundle = (
            workspace_bundle(marker, folder, role, missing_ok=bundle_optional)
            if needs_bundle
            else None
        )
    except WorkspaceError as e:
        return fail(str(e))
    return body(marker, bundle)
