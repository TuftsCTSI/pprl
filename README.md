# TuftsCTSI/pprl

[![CI](https://github.com/TuftsCTSI/pprl/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/TuftsCTSI/pprl/actions/workflows/ci.yml?query=branch%3Amain)
[![Release](https://img.shields.io/github/v/release/TuftsCTSI/pprl?include_prereleases)](https://github.com/TuftsCTSI/pprl/releases)
[![Python](https://img.shields.io/badge/python-3.14-blue)](https://www.python.org/downloads/)
[![License](https://img.shields.io/github/license/TuftsCTSI/pprl)](LICENSE)

This software is used to perform privacy-preserving record linkage (PPRL) in order to merge datasets.

## Overview

PPRL allows us determine whether the same individual has records across different datasets without sharing any patient identifiers:

1. Each participating site (a hospital or health system) hashes patient identifiers. Similar records yield similar hashes, but the hashes can't be converted back to identifiers.
2. Hashes are sent only to the integration agent, who compares the hashes to detect any likely matches, and sends each site its linkage file.
3. Each site packs its clinical data with its linkage file and sends it to the integration agent, who merges it into a consolidated dataset.

The following diagram shows each step of the process:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/process-dark.svg">
  <img alt="The steps of a project: one lane each for the coordinator, the site participants and the integration agent, and one row for each step, from pprl init to pprl destroy" src="docs/process.svg">
</picture>

## Quick start

**If you were sent a guide for a project:** follow the guide. It covers everything your role needs, from installing pprl to the end of the project, so you don't need to read anything here. If something in the guide is missing or unclear, please contact the coordinator.

**If you want to test out the software:**

1. Download this code and install it (see [Developing](#developing) below).
2. Run a demonstration (see [Commands](#commands) for more options):
   - `uv run python -m tests.playground demo` simulates a complete project, playing out each role.
   - `uv run python -m tests.playground list` lists smaller scenarios, many containing deliberate mistakes that pprl must catch.
3. To try out each step of the process on your own computer, follow [docs/walkthrough.md](docs/walkthrough.md).

## Installing

pprl can be installed in two ways:

| | Wheel install | Source install |
| --- | --- | --- |
| **For** | Anyone following a project guide | Developers, and anyone exploring how pprl works |
| **How** | The `uv tool install` command in your guide | Clone this repository and run `uv sync` (see [Developing](#developing)) |
| **Runs as** | `pprl` | `uv run pprl`, from the clone |
| **Includes** | Every `pprl` command, for every role | Every `pprl` command, plus the test suite, demonstrations, walkthrough, examples, benchmarks and maintenance tasks |

The wheel is published only as an asset of each [GitHub release](https://github.com/TuftsCTSI/pprl/releases). This software is not published on PyPI, so do not try to install it with `pip`.

### Installing the wheel without uv

If you can't install uv, you can install the wheel with pip instead. You need Python 3.14 already installed: unlike uv, pip doesn't install Python for you, and many Linux distributions ship an older version. You also need access to github.com, because some of pprl's dependencies are downloaded from there.

In the commands below, replace `WHEEL` with the wheel's address from your guide's `uv tool install` command, such as `https://github.com/TuftsCTSI/pprl/releases/download/v3.0.0/pprl-3.0.0-py3-none-any.whl`, or with the path of a wheel you downloaded.

macOS or Linux:

```bash
python3.14 -m venv ~/.venvs/pprl
~/.venvs/pprl/bin/pip install WHEEL
~/.venvs/pprl/bin/pprl --help
```

Windows (PowerShell):

```powershell
py -3.14 -m venv $HOME\venvs\pprl
& $HOME\venvs\pprl\Scripts\pip install WHEEL
& $HOME\venvs\pprl\Scripts\pprl --help
```

This installs pprl into a virtual environment of its own. To run it as just `pprl`, add the environment's `bin` folder (`Scripts` on Windows) to your PATH. On macOS or Linux, you can instead link the command into `~/.local/bin`:

```bash
mkdir -p ~/.local/bin && ln -s ~/.venvs/pprl/bin/pprl ~/.local/bin/pprl
```

To upgrade, run the `pip install` command again with the new wheel. To uninstall, delete the environment's folder.

If you have [pipx](https://pipx.pypa.io/), it does all of this in one command: `pipx install --python python3.14 WHEEL`.

## Developing

1. Install [uv](https://docs.astral.sh/uv/), a Python package manager:
    * macOS or Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
    * Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
2. Clone the repository, and install pprl and its development tools into `.venv`:

   ```bash
   git clone https://github.com/TuftsCTSI/pprl.git
   cd pprl
   uv sync
   ```

3. Run `uv run pytest` to run the test suite.

### Commands

Run each command from the root of your clone, on any system.

To demonstrate the software (each demo runs in `build/playground`, and removes its files at the end unless given `--keep`):

| Task | Command |
| --- | --- |
| Simulate a full project, on 1,000 records per site | `uv run python -m tests.playground demo` |
| ... on 25,000 or 125,000 records per site | `uv run python -m tests.playground demo --size medium` (or `--size large`) |
| ... from messy raw data, which `pprl clean` repairs | `uv run python -m tests.playground demo --messy` |
| ... keeping its files | `uv run python -m tests.playground demo --keep` |
| List the example inputs | `uv run python -m tests.playground list` |
| List the example inputs for one command | `uv run python -m tests.playground list hash` |
| Run one example, and keep its files | `uv run python -m tests.playground try hash/12` |
| Delete everything in `build/playground` | `uv run python -m tests.playground reset` |

To run the tests:

| Task | Command |
| --- | --- |
| Run the basic test suite | `uv run pytest` |
| Run the regular and exhaustive test suites | `uv run pytest -m "extended or not extended"` |

## Getting help

When pprl finds a problem, its message says what is wrong and how to fix it. If the fix is unclear, or pprl stops unexpectedly, send your log from your workspace folder (named after your role, such as `site_a.log`) to the project's coordinator, named in your guide, over a secure channel. The log never contains patient information or the project's secret, but please review it before sending it.

Please ask about anything that is unclear, and report any problem, however small: a step in your guide you weren't sure about, a message you didn't expect, or anything that didn't seem right. Contact the coordinator for questions regarding the current project, or [open a public GitHub issue](https://github.com/TuftsCTSI/pprl/issues) for general questions/suggestions.
