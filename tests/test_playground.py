"""Test the playground's demo, which runs every role as a user would.

The demo runs pprl in a subprocess for each step, in the playground's own
workspaces, so these tests point the playground at a tmp_path.
"""

from typing import TYPE_CHECKING

import pytest

from tests import playground
from tests.helpers import RECEIPT_GLOB

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.reliability


class TestPlayground:
    """The playground's demo, start to finish."""

    @pytest.mark.extended
    @pytest.mark.slow
    def test_demo(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """The demo, with messy exports, leaves every role with its receipt."""
        folder = tmp_path / "build" / "playground"
        monkeypatch.setattr(playground, "SOURCE_ROOT", tmp_path)
        monkeypatch.setattr(playground, "PLAYGROUND", folder)
        monkeypatch.setattr(playground, "OURS", folder / ".playground")
        playground.demo("small", messy=True, keep=False)
        for role in ("coordinator", "site_a", "site_b", "link", "merge", "recipient"):
            assert len(list((folder / role).glob(RECEIPT_GLOB))) == 1, role
