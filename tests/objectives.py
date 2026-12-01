"""Name the objectives that every test belongs to.

Every test belongs to exactly one objective, given by a pytest marker
(``@pytest.mark.security``, or ``pytestmark = pytest.mark.security`` for a
whole module). The pytest configuration registers OBJECTIVES as markers, and
a maintainability test checks that every test has one.

This module imports nothing else, so the pytest configuration can load it
without the libraries the tests themselves need.
"""

OBJECTIVES = {
    "security": "Hashes and messages reveal neither patient identifiers nor "
    "the secret, and file access stays inside the workspace",
    "reliability": "Commands do what they are configured to do, give the same "
    "result every time, and each output is a valid input to the next",
    "quality": "Linkage finds the true matches under realistic data quality, "
    "and behaves predictably as the threshold changes",
    "usability": "Every kind of user input is accepted, or rejected with a "
    "clear message",
    "maintainability": "The code passes lint and formatting checks, every "
    "message is in the catalog, and the test suite follows its own conventions",
    "performance": "How long each command takes, and how much memory it needs, "
    "by the number of records, against a baseline (tests/benchmarks)",
}
