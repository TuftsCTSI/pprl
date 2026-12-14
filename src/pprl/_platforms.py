"""Name the computers that pprl installs on, and the tag its wheel carries for them.

pprl itself is pure Python, but several packages it depends on are not. On
a computer that one of them has no wheel for, installing it means building
it from its source, which fails. So pprl's wheel is tagged with each
platform below, instead of ``any``, and uv and pip refuse it at once, with a
clear reason, on any other computer.

Each platform's tag is the lowest that every pinned package has a wheel
for: a wheel built for macOS 11 runs on macOS 11 or later, and one built
for glibc 2.27 (manylinux_2_27) on any Linux with glibc 2.27 or later.

This module imports nothing so that setup.py can read it while building
the wheel.
"""

# Each platform pprl supports, by name, with its wheels' platform tag.
PLATFORMS = {
    "Windows on x64": "win_amd64",
    "macOS on Apple silicon": "macosx_11_0_arm64",
    "Linux on x64": "manylinux_2_27_x86_64",
    "Linux on ARM64": "manylinux_2_27_aarch64",
}

# The tag at the end of the wheel's file name: any Python 3, with no ABI of
# its own, on each platform pprl supports. The platforms are sorted, as a
# set of tags in a wheel's name must be.
WHEEL_TAG = "py3-none-" + ".".join(sorted(PLATFORMS.values()))
