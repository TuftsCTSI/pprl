"""Start pprl: show a first line at once, and handle Ctrl+C until pprl is ready.

The ``pprl`` command runs ``main``. pprl's libraries take a moment to load, so
``main`` first shows "Starting pprl..." in a terminal, without a newline, and
then loads the command line. The terminal setup erases the line before
anything else is shown (see ``take_line``). The line is never logged, and
isn't shown when the output is a file or a pipe.

pprl's main function can't report a Ctrl+C until its libraries have loaded.
This module is imported before anything else. Until pprl's main function takes
over, it catches Ctrl+C and stops pprl with the usual message and exit code
130, instead of a traceback. The handler is installed before pprl imports
anything beyond what Python has already loaded, because even the message
catalog takes a moment to import. If the starting line is still on screen, the
message starts on a new line.

A worker process ignores Ctrl+C and leaves it to the main process, starting
as early as it can. On Linux and macOS, the worker pool blocks
Ctrl+C before the workers even start.
"""

import os
import signal
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import FrameType


@dataclass
class _Line:
    """The starting line, while it is on screen."""

    shown: str = ""  # The line's text, or "" when it isn't on screen


_line = _Line()


def take_line() -> str:
    """Return the starting line's text if it is on screen, or "" if not.

    The caller erases it, so it is no longer on screen afterwards.
    """
    shown, _line.shown = _line.shown, ""
    return shown


def main() -> int:
    """Run the ``pprl`` command, showing a first line while it loads."""
    from . import _messages as msg  # noqa: PLC0415 (loaded after the handler)

    isatty = getattr(sys.stdout, "isatty", None)
    if isatty and isatty():
        _line.shown = msg.STARTING()
        sys.stdout.write(_line.shown)
        sys.stdout.flush()
    from . import cli  # noqa: PLC0415 (loaded while the line is on screen)

    return cli.main()


def stopped_while_starting(_signum: int, _frame: FrameType | None) -> None:
    """Stop pprl before it has finished starting, with exit code 130.

    Ctrl+C may arrive while the message catalog or the UI module is only
    partly imported. So the message is shown the normal way if possible, as
    plain text if not, and not at all during pprl's first moments.

    pprl exits immediately with ``os._exit``. That is safe because nothing is
    open or written yet. Raising SystemExit would not be safe: it could be
    raised in the middle of a library's imports, and some libraries (numpy,
    for one) catch it there, so pprl would carry on.
    """
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ignore a second Ctrl+C.
    if take_line():
        sys.stdout.write("\n")
        sys.stdout.flush()
    try:
        from . import _messages as msg  # noqa: PLC0415 (may be half imported)

        message = msg.INTERRUPTED()
        try:
            from ._ui import fail  # noqa: PLC0415 (may be half imported)

            fail(message)
        except Exception:  # noqa: BLE001 (_ui may be half imported)
            from ._wording import FIX_PREFIX  # noqa: PLC0415 (as above)

            first, *rest = message.splitlines()
            sys.stderr.write(
                f"[STOP] {first}\n"
                + "".join(
                    f"{r}\n" if r.startswith(FIX_PREFIX) else f"       {r}\n"
                    for r in rest
                )
            )
    except Exception:  # noqa: BLE001, S110 (pprl must stop, message or not)
        pass
    for stream in (sys.stdout, sys.stderr):
        stream.flush()
    os._exit(130)


# A worker process has already imported multiprocessing by the time it
# imports pprl. The main pprl process has not.
_multiprocessing = sys.modules.get("multiprocessing")
if _multiprocessing is not None and _multiprocessing.parent_process() is not None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)
else:
    signal.signal(signal.SIGINT, stopped_while_starting)
