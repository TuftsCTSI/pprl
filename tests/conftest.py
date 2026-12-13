"""Configure pytest: register the markers, start the slow tests first, and limit time.

Each test also runs pprl with one worker process, unless it asks for more.

The shared test helpers live in the ``tests.helpers`` module.
"""

import signal
import sys
import time
from typing import TYPE_CHECKING

import pytest

import pprl  # noqa: F401 (installs the handler restored below)
from pprl import _system
from tests.objectives import OBJECTIVES

if TYPE_CHECKING:
    from collections.abc import Generator

# Importing pprl installs a handler that makes Ctrl+C stop pprl quietly while
# it starts. Restore the default handler so pytest keeps its own handling of
# Ctrl+C. Only the pprl package and its standard-library-only _system module
# are imported here: the main pytest process loads this file before it starts
# any worker, and the libraries the helpers need would delay every worker.
signal.signal(signal.SIGINT, signal.default_int_handler)

# How long one test may take, in seconds: a default test, and a test marked
# ``extended``. A test that takes longer fails, even if its checks pass.
TEST_LIMIT = 10
EXTENDED_TEST_LIMIT = 30

# How long a whole run may take, in seconds: the default tests, and every
# test. A run that takes longer fails, even if every test passes.
RUN_LIMIT = 30
FULL_RUN_LIMIT = 60

# How many times longer each limit is while coverage measures the tests,
# which slows them down.
COVERAGE_FACTOR = 2


def _limit_factor() -> int:
    """Return how many times its usual length each limit is in this process."""
    coverage = sys.modules.get("coverage")
    measuring = coverage is not None and coverage.Coverage.current() is not None
    return COVERAGE_FACTOR if measuring else 1


@pytest.fixture(autouse=True)
def _one_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    """Have pprl use one worker process unless a test gives a number of workers.

    By default pprl uses a worker per processor. Every worker is a new Python
    process that imports pprl and its libraries, which takes far longer than
    the work a test hands it. The tests of parallel work give their number of
    workers.
    """
    monkeypatch.setattr(_system, "cpus", lambda: 1)


def pytest_configure(config: pytest.Config) -> None:
    """Register one marker per objective, plus ``extended`` and ``slow``.

    Also limit how long a whole set of tests takes (see ``_RunLimit``).

    The objectives are OBJECTIVES in the objectives module. ``extended`` marks
    the exhaustive tests, which run only when every test is run. ``slow``
    marks the tests that take longest in the run they are part of (see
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
        "slow: one of the longest tests in the run it is part of, started first",
    )
    if not hasattr(config, "workerinput"):
        config.pluginmanager.register(_RunLimit(config), "pprl_run_limit")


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


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """Fail a test that passes but takes longer than its limit.

    The limit is EXTENDED_TEST_LIMIT for a test marked ``extended``, and
    TEST_LIMIT for any other, longer while coverage measures (see
    COVERAGE_FACTOR). It applies only on xdist workers, so a run on one
    worker, such as one that profiles the tests, has no limit.
    """
    report = yield
    if report.when == "call" and report.passed and hasattr(item.config, "workerinput"):
        extended = item.get_closest_marker("extended") is not None
        limit = (EXTENDED_TEST_LIMIT if extended else TEST_LIMIT) * _limit_factor()
        if call.duration > limit:
            report.outcome = "failed"
            report.longrepr = (
                f"The test took {call.duration:.1f} s, "
                f"more than the limit of {limit} s."
            )
    return report


class _RunLimit:
    """Fail a whole set of tests that takes longer than its limit.

    The limit is FULL_RUN_LIMIT when a test marked ``extended`` ran, and
    RUN_LIMIT otherwise, longer while coverage measures (see
    COVERAGE_FACTOR). A whole set runs every test in the test paths that
    its markers select, with no paths or ``-k`` given, on more than one
    worker.
    """

    def __init__(self, config: pytest.Config) -> None:
        self.config = config
        self.started = time.monotonic()
        self.extended_ran = False
        self.message = ""

    def whole_set(self) -> bool:
        """Whether the run is a whole set of tests, on more than one worker."""
        config = self.config
        return (
            config.pluginmanager.has_plugin("dsession")
            and config.args_source == pytest.Config.ArgsSource.TESTPATHS
            and not config.getoption("keyword")
        )

    def pytest_sessionstart(self) -> None:
        """Note when the run started."""
        self.started = time.monotonic()

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        """Note whether a test marked ``extended`` ran."""
        if "extended" in report.keywords:
            self.extended_ran = True

    def pytest_sessionfinish(self, session: pytest.Session) -> None:
        """Fail the run if it is a whole set and took longer than its limit."""
        if not self.whole_set():
            return
        elapsed = time.monotonic() - self.started
        limit = (FULL_RUN_LIMIT if self.extended_ran else RUN_LIMIT) * _limit_factor()
        if elapsed > limit:
            run = "full" if self.extended_ran else "default"
            self.message = (
                f"The {run} test run took {elapsed:.1f} s, "
                f"more than the limit of {limit} s."
            )
            if session.exitstatus == pytest.ExitCode.OK:
                session.exitstatus = pytest.ExitCode.TESTS_FAILED

    def pytest_terminal_summary(
        self, terminalreporter: pytest.TerminalReporter
    ) -> None:
        """Say that the run took longer than its limit, if it did."""
        if self.message:
            terminalreporter.section("Time limit", red=True)
            terminalreporter.write_line(self.message, red=True)
