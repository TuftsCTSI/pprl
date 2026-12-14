"""Build pprl's wheel with the platform tags of src/pprl_kit/_platforms.py.

Everything else about the build is in pyproject.toml. setuptools tags a
pure Python wheel py3-none-any. Here the wheel names each supported
platform instead, so that it installs only on those (see _platforms).
"""

import runpy
from pathlib import Path

from setuptools import setup
from setuptools.command.bdist_wheel import bdist_wheel

WHEEL_TAG = runpy.run_path(
    str(Path(__file__).parent / "src" / "pprl_kit" / "_platforms.py")
)["WHEEL_TAG"]


class TaggedWheel(bdist_wheel):
    """Build the wheel with WHEEL_TAG, in its file name and its WHEEL file."""

    def get_tag(self) -> tuple[str, str, str]:
        """Return the wheel's Python, ABI and platform tags."""
        python, abi, platforms = WHEEL_TAG.split("-")
        return python, abi, platforms


setup(cmdclass={"bdist_wheel": TaggedWheel})
