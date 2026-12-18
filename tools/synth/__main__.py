"""Generate the dataset that a scenario describes, beside the scenario.

uv run python -m tools.synth <scenario>
"""

import sys
from typing import TYPE_CHECKING

from pprl_kit._io import workspace
from tools import messages as msg
from tools.running import run_tool

from .generate import synthesize

if TYPE_CHECKING:
    from collections.abc import Sequence

# The steps of the bar, with each step's share of it.
STEPS = ((msg.STEP_GENERATING, 90), (msg.STEP_WRITING_SITES, 10))


def main(argv: Sequence[str]) -> int:
    """Run synth on the scenario that ``argv`` names, and return the exit code."""

    def run(name: str) -> int:
        return synthesize(name, data_folder=workspace(), output_folder=workspace())

    return run_tool("synth", argv, STEPS, run)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
