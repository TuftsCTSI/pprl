"""Test the steps of a project, in process.yml."""

import pytest

from pprl_kit import _commands
from pprl_kit._diagram import KINDS, METHODS, ROLES, step_roles, steps
from pprl_kit.cli import PROJECT_COMMANDS
from tests.test_guides import EVERY_ROLE

pytestmark = pytest.mark.maintainability

# The files that go through a channel: between a site participant and an
# agent, and from the merge agent to the recipient
_CHANNEL_FILES = {"hash file", "linkage file", "tables file", "merge file"}


class TestProcess:
    """process.yml: the steps of a project, in order."""

    def test_fields(self) -> None:
        """Every step has a unique name, and each kind, role and method is known."""
        names = [step["name"] for step in steps()]
        assert len(names) == len(set(names)), "Step names repeat"
        for step in steps():
            name, kind = step["name"], step["kind"]
            assert kind in KINDS, f"{name}: kind {kind}"
            assert isinstance(step["text"], str), name
            if kind == "transfer":
                expected = {"name", "kind", "text", "from", "to", "method"}
                assert step["method"] in METHODS, f"{name}: method"
                assert not set(step["from"]) & set(step["to"]), name
            else:
                expected = {"name", "kind", "text", "roles"}
            assert set(step) == expected, name
            assert step_roles(step), f"{name} involves no role"
            assert all(r in ROLES for r in step.get("roles", [])), name
            assert all(r in ROLES for r in step.get("from", [])), name
            assert all(r in ROLES for r in step.get("to", [])), name

    def test_methods(self) -> None:
        """A file sent through a channel goes by channel, and every other by email."""
        for step in steps():
            if step["kind"] == "transfer":
                by_channel = step["text"].lower() in _CHANNEL_FILES
                expected = "channel" if by_channel else "email"
                assert step["method"] == expected, step["name"]

    def test_commands(self) -> None:
        """Each command is one its roles can run, and each role's come in order.

        Every role has a pprl init step and a pprl destroy step.
        """
        run: dict[str, list[str]] = {role: [] for role in ROLES}
        for step in steps():
            if step["kind"] != "command":
                continue
            words = step["text"].split()
            assert words[:1] == ["pprl"], step["name"]
            assert len(words) == 2, step["name"]
            for role in step["roles"]:
                allowed = EVERY_ROLE | {
                    n for n, c in _commands.COMMANDS.items() if c.role == role
                }
                if role == "coordinator":
                    allowed = EVERY_ROLE | set(PROJECT_COMMANDS)
                assert words[1] in allowed, f"{role} cannot run {step['text']}"
                run[role].append(words[1])
        for role, commands in run.items():
            assert commands[0] == "init", f"{role} starts with {commands[0]}"
            assert commands[-1] == "destroy", f"{role} ends with {commands[-1]}"
            own = [n for n, c in _commands.COMMANDS.items() if c.role == role]
            assert [c for c in commands if c in own] == own, f"{role} runs {own}"
