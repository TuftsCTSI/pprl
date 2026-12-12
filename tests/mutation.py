"""Run mutmut on pprl, and report each change that no test noticed.

    uv run --group mutation python tests/mutation.py --module MODULE COMMAND
    uv run --group mutation python tests/mutation.py --module MODULE \
        --tests "PATH ..." COMMAND

COMMAND is report (see ``report``) or any of mutmut's own commands, such as
run, results, show NAME or browse, with its arguments. ``make mutate
MODULE=...`` runs ``run`` and then ``report``.

MODULE is a module's path in the package, without .py, such as _locking or
synth/scenario. mutmut reads its settings only from [tool.mutmut] in
pyproject.toml, so this tool replaces some of them for MODULE: which file
changes, which tests may notice, and where the results go
(build/mutants/MODULE), so that each module keeps its own. It also has
mutmut fork its workers from a server process: a worker forked from
mutmut's own process hangs when a test starts processes, as pprl link does,
and so counts as timed out. The server is forked from
this process, so the workers see the same settings; this does not work
where mutmut must spawn them instead, as on Windows.

This file runs as a script, not as tests.mutation: mutmut runs the tests on
its own copy of the project, and a tests package already imported from the
project would take that copy's place.

The tests for MODULE are its own examples and, unless --tests names others,
the test files in DEFAULT_TESTS. A test that runs pprl in a subprocess runs
it unchanged, so it could never notice a change.
"""

import argparse
import dataclasses
import importlib
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from types import ModuleType

pytestmark = pytest.mark.maintainability

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "src" / "pprl"
# Where each module's results go, in a folder of their own.
RESULTS = Path("build") / "mutants"
# The test files left out by default. Each starts pprl, or Python, in a
# subprocess for at least one test, except test_fuzz.py: mutmut runs the
# tests more than once in one process, which Hypothesis refuses.
LEFT_OUT = {
    "test_fuzz.py",
    "test_log.py",
    "test_maintainability.py",
    "test_playground.py",
}
DEFAULT_TESTS = sorted(
    f"tests/{path.name}"
    for path in (ROOT / "tests").glob("test_*.py")
    if path.name not in LEFT_OUT
)
# What mutmut says of a change that no test noticed: a test ran and passed,
# or mutmut found no test that runs the function. mutmut sees only what runs
# in the tests' own process, so a function that only a worker process runs
# has no tests, even when a test starts workers that run it.
UNNOTICED = {
    "survived": "No test noticed this change to {function} ({name}):",
    "no tests": "No test runs {function} in its own process, so this change to "
    "it was not tried ({name}):",
}
# What it says of a change it has not finished checking.
UNCHECKED = {"not checked", "check was interrupted by user"}


def _function(name: str) -> str:
    """Name the function that mutant ``name`` changes, as the source does.

    >>> _function("pprl._locking.x_unlock__mutmut_37")
    'unlock'
    >>> _function("pprl._link.xǁLinkerǁ_pairs__mutmut_2")
    'Linker._pairs'
    """
    mangled = name.rpartition("__mutmut_")[0].rpartition(".")[2]
    if mangled.startswith("x_"):
        return mangled[2:]
    return mangled[1:].replace("ǁ", ".").strip(".")


def _shown(diff: str) -> str:
    r"""Show the lines that a mutant's ``diff`` removes and adds, indented.

    >>> print(_shown("--- a\n+++ b\n@@ -1 +1 @@\n-    a(4, 'big')\n+    a(4, )"))
        - a(4, 'big')
        + a(4, )
    """
    lines = [line for line in diff.splitlines() if line[:3] not in ("---", "+++")]
    return "\n".join(
        f"    {line[0]} {line[1:].strip()}" for line in lines if line[:1] in "-+"
    )


def _say(text: str = "") -> None:
    """Write ``text`` and a new line to the terminal."""
    sys.stdout.write(f"{text}\n")


def _results(mutmut: ModuleType, path: Path) -> dict[str, str]:
    """Read what mutmut found of each change to the file at ``path``."""
    data = mutmut.SourceFileMutationData(path=path)
    data.load()
    return {
        name: mutmut.status_by_exit_code[code]
        for name, code in data.exit_code_by_key.items()
    }


def report() -> int:
    """Show each change that no test noticed, and return 1 if there is any.

    A change that mutmut has not checked yet counts too, since a test may
    not notice it.
    """
    mutmut = importlib.import_module("mutmut.__main__")
    problems = 0
    for path in mutmut.walk_mutatable_files():
        module = Path(path).relative_to("src/pprl").with_suffix("").as_posix()
        statuses = _results(mutmut, path)
        if not statuses:
            _say(f"There are no results for {module} yet. Run mutmut first.")
            problems += 1
            continue
        unchecked = [name for name, status in statuses.items() if status in UNCHECKED]
        unnoticed = [name for name, status in statuses.items() if status in UNNOTICED]
        if unchecked:
            _say(f"{len(unchecked)} changes to {module} are not checked yet.\n")
        for name in unnoticed:
            _say(UNNOTICED[statuses[name]].format(function=_function(name), name=name))
            _say(f"{_shown(mutmut.get_diff_for_mutant(name, path=path))}\n")
        _say(
            f"The tests noticed {len(statuses) - len(unnoticed) - len(unchecked)} "
            f"of the {len(statuses)} changes to {module}."
        )
        problems += len(unchecked) + len(unnoticed)
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    """Run the command in ``argv``, on the module that it names."""
    parser = argparse.ArgumentParser(prog="python tests/mutation.py")
    parser.add_argument(
        "--module", required=True, help="the module to change, such as _locking"
    )
    parser.add_argument(
        "--tests",
        metavar="PATHS",
        help="the test files or folders that may notice a change, separated by "
        "spaces (default: DEFAULT_TESTS)",
    )
    parser.add_argument(
        "command", nargs=argparse.REMAINDER, help="report, or a mutmut command"
    )
    args = parser.parse_args(argv)
    if not args.command:
        parser.error("give a command, such as run or report")
    source = PACKAGE / f"{args.module}.py"
    if not source.is_file():
        parser.error(f"pprl has no module {args.module} ({source} is not a file)")
    os.chdir(ROOT)
    # Python put this file's folder on the path, where tests' own modules
    # would shadow any of the same name.
    here = Path(__file__).resolve().parent
    sys.path[:] = [entry for entry in sys.path if Path(entry).resolve() != here]
    # Imported by name, since only the mutation dependency group installs it,
    # so the type checker cannot know what it holds.
    configuration: Any = importlib.import_module("mutmut.configuration")
    module = source.relative_to(ROOT).as_posix()
    tests = args.tests.split() if args.tests else DEFAULT_TESTS
    results = RESULTS / args.module
    # mutmut takes no settings but its own file's, so they are replaced here.
    configuration._config = dataclasses.replace(
        configuration.config(),
        only_mutate=[module],
        pytest_add_cli_args_test_selection=[module, *tests],
        mutants_dir=results,
        log_file_path=str(results / "mutmut-debug.log"),
        process_isolation=configuration.ProcessIsolation.FORKSERVER,
    )
    if args.command == ["report"]:
        return report()
    importlib.import_module("mutmut.__main__").cli.main(
        args=args.command, prog_name="mutmut"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
