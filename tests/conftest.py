"""Configure pytest: register the objective markers.

The shared test helpers live in the ``tests.helpers`` module.
"""

import signal
from typing import TYPE_CHECKING

import pprl  # noqa: F401 (installs the handler restored below)
from tests.objectives import OBJECTIVES

if TYPE_CHECKING:
    import pytest

# Importing pprl installs a handler that makes Ctrl+C stop pprl quietly while
# it starts. Restore the default handler so pytest keeps its own handling of
# Ctrl+C. Only the pprl package itself is imported here: the main pytest
# process loads this file before it starts any worker, and the libraries the
# helpers need would delay every worker.
signal.signal(signal.SIGINT, signal.default_int_handler)


def pytest_configure(config: pytest.Config) -> None:
    """Register one marker per objective, plus ``extended``.

    The objectives are OBJECTIVES in the objectives module. ``extended`` marks
    the exhaustive tests, which run only when every test is run.
    """
    for name, description in OBJECTIVES.items():
        config.addinivalue_line("markers", f"{name}: {description}")
    config.addinivalue_line(
        "markers",
        "extended: an exhaustive test, run only with every test "
        "(uv run pytest -m 'extended or not extended'), "
        "before a release and on version tags",
    )
