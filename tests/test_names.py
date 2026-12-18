"""Test that names included in paths yield suitable paths.

Every setting whose names become part of a path is in SETTINGS, and is run
with every name in BAD_NAMES. A new setting needs only its own entry.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from pprl_kit import _messages as msg
from pprl_kit._names import LONGEST, SITE, TABLE
from tests.helpers import (
    MERGE_TABLES,
    PROJECT_SETTINGS,
    TOOLS,
    files_in,
    make_workspace,
    run_in,
    shows,
    with_sites,
    write_yaml,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pprl_kit._wording import Message

pytestmark = pytest.mark.reliability

# Names that can't all be used, by what is wrong with them, and what pprl says.
BAD_NAMES: dict[str, tuple[list, Message]] = {
    "space": (["a b"], msg.NAMES_BAD_CHARACTERS),
    "dot": (["a.b"], msg.NAMES_BAD_CHARACTERS),
    "parent folder": ([".."], msg.NAMES_BAD_CHARACTERS),
    "slash": (["a/b"], msg.NAMES_BAD_CHARACTERS),
    "backslash": (["a\\b"], msg.NAMES_BAD_CHARACTERS),
    "drive": (["C:a"], msg.NAMES_BAD_CHARACTERS),
    "accent": (["é"], msg.NAMES_BAD_CHARACTERS),
    "other digits": (["a٣"], msg.NAMES_BAD_CHARACTERS),
    "line end": (["a\n"], msg.NAMES_BAD_CHARACTERS),
    "empty": ([""], msg.NAMES_BAD_CHARACTERS),
    "number": ([1], msg.NAMES_NOT_TEXT),
    "null": ([None], msg.NAMES_NOT_TEXT),
    "true": ([True], msg.NAMES_NOT_TEXT),
    "device": (["con"], msg.NAMES_OF_DEVICES),
    "device in capitals": (["NUL"], msg.NAMES_OF_DEVICES),
    "numbered device": (["Com1"], msg.NAMES_OF_DEVICES),
    "too long": (["a" * (LONGEST + 1)], msg.NAMES_TOO_LONG),
    "longer than any file name": (["a" * 300], msg.NAMES_TOO_LONG),
    "case alone": (["north", "North"], msg.NAMES_REPEATED),
}


@dataclass(frozen=True)
class Setting:
    """A setting whose names become part of a path.

    ``what`` is what the names are of. ``command`` reads the setting from
    ``file``, whose contents ``contents`` makes from the names.
    """

    what: str
    command: str
    file: str
    contents: Callable[[list], dict]

    def run(self, folder: Path, names: list) -> tuple[int, str, list[str]]:
        """Run the command with ``names``, in the coordinator's folder.

        pprl invite runs in a new folder, and a tool in a new coordinator's
        workspace. Return the exit code, what was shown, and the files that
        were made, other than the log.
        """
        folder.mkdir(parents=True, exist_ok=True)
        contents = self.contents(names)
        write_yaml(folder / self.file, contents)
        if self.command in TOOLS:
            make_workspace(folder, role="coordinator")
        before = {*files_in(folder), "coordinator.log"}
        argv = [self.command, self.file] if self.command in TOOLS else [self.command]
        rc, output = run_in(folder, argv)
        return rc, output, sorted({*files_in(folder)} - before)


def _project_tables(names: list) -> dict:
    rules = MERGE_TABLES["scores"] | {"keep": []}
    return PROJECT_SETTINGS | {"tables": dict.fromkeys(names, rules)}


SETTINGS = {
    "project sites": Setting(
        SITE,
        "invite",
        "project.yml",
        lambda names: PROJECT_SETTINGS | with_sites(names),
    ),
    "project tables": Setting(TABLE, "invite", "project.yml", _project_tables),
    "scenario sites": Setting(
        SITE,
        "synth",
        "synth.yml",
        lambda names: {
            "seed": 1,
            "sites": names,
            "outputs": ["patients"],
            "generated_individuals": [{"sites": names, "count": 2}],
        },
    ),
}


@pytest.mark.parametrize("setting", SETTINGS.values(), ids=SETTINGS)
class TestNamesInPaths:
    """Test every setting whose names become part of a path."""

    @pytest.mark.parametrize(("names", "message"), BAD_NAMES.values(), ids=BAD_NAMES)
    def test_refused(
        self, tmp_path: Path, setting: Setting, names: list, message: Message
    ) -> None:
        """A name that is unsafe in a path is refused, and nothing is written."""
        rc, output, made = setting.run(tmp_path, ["good", *names])
        assert rc == 1, output
        assert shows(message, output), output
        assert made == []

    def test_role_names(self, tmp_path: Path, setting: Setting) -> None:
        """No site may have a role's name, in any case. A table may."""
        rc, output, made = setting.run(tmp_path, ["good", "Merge"])
        assert (rc == 0) == (setting.what == TABLE), output
        assert bool(made) == (rc == 0)
        assert shows(msg.NAMES_OF_ROLES, output) == (rc == 1), output

    def test_allowed(self, tmp_path: Path, setting: Setting) -> None:
        """The longest name, and one that only starts as a device's, can be used."""
        rc, output, made = setting.run(tmp_path, ["a" * LONGEST, "con_1"])
        assert rc == 0, output
        assert made


def test_every_problem_reported(tmp_path: Path) -> None:
    """Every bad name is reported at once, whichever rule it breaks."""
    names = ["a b", "c d", "con", "x", "X"]
    rc, output, _made = SETTINGS["project sites"].run(tmp_path, names)
    assert rc == 1, output
    for text in ("a b, c d", "con", "x, X"):
        assert text in " ".join(output.split()), output
