"""Run a developer tool on one settings file.

A tool needs no workspace, and keeps no log. It works in the folder that
holds its settings file: it finds the files named there in that folder, and
writes its output there.
"""

import contextlib
from pathlib import Path
from typing import TYPE_CHECKING

from pprl_kit import _wording
from pprl_kit._config import run_command
from pprl_kit._io import confined
from pprl_kit._runs import guarded, prepare_terminal
from pprl_kit._ui import fail, progress

from . import messages as msg

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence


def run_tool(
    tool: str,
    argv: Sequence[str],
    steps: Sequence[tuple[str, float]],
    body: Callable[[str], int],
) -> int:
    """Run ``tool`` on the file that ``argv`` names, and return the exit code.

    ``body`` gets the file's name, and runs in the file's folder. It may
    change files only there. ``steps`` are the steps of the tool's bar.
    """
    prepare_terminal()
    if len(argv) != 1 or argv[0].startswith("-"):
        return fail(msg.TOOL_USAGE(tool=tool))
    path = Path(argv[0]).absolute()
    if not path.exists():
        return fail(msg.INPUT_NOT_FOUND(name=argv[0]))

    def run() -> int:
        # A problem with the settings comes with the fix for who writes them.
        with _wording.for_settings_writer(), progress(tool, steps, name=tool):
            return run_command(lambda: body(path.name), {})

    with contextlib.chdir(path.parent), confined():
        return guarded(run)
