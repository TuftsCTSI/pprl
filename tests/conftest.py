"""Configure pytest: register the markers, and start the slow tests first.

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
    """Register one marker per objective, plus ``extended`` and ``slow``.

    The objectives are OBJECTIVES in the objectives module. ``extended`` marks
    the exhaustive tests, which run only when every test is run. ``slow``
    marks the default tests that take longest (see
    ``pytest_collection_modifyitems``).
    """
    for name, description in OBJECTIVES.items():
        config.addinivalue_line("markers", f"{name}: {description}")
    config.addinivalue_line(
        "markers",
        "extended: an exhaustive test, run only with every test "
        "(uv run pytest -m 'extended or not extended'), "
        "before a release and on version tags",
    )
    config.addinivalue_line(
        "markers",
        "slow: one of the longest tests in the default run, started first",
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Move the tests marked ``slow`` to the front, in the order they were collected.

    With ``--dist loadgroup``, xdist hands out each xdist_group first and then
    the other tests in the order the workers collected them. Starting the slow
    tests early spreads them over the workers while the quick tests fill in
    behind, so none of them starts last and holds up the end of the run.

    Only xdist workers reorder. A run on one worker keeps the collected order,
    so that a module's fixtures are built once.
    """
    if hasattr(config, "workerinput"):
        items.sort(key=lambda item: item.get_closest_marker("slow") is None)
