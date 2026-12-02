# TuftsCTSI/pprl

[![CI](https://github.com/TuftsCTSI/pprl/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/TuftsCTSI/pprl/actions/workflows/ci.yml?query=branch%3Amain)
[![Release](https://img.shields.io/github/v/release/TuftsCTSI/pprl?include_prereleases)](https://github.com/TuftsCTSI/pprl/releases)
[![Python](https://img.shields.io/badge/python-3.14-blue)](https://www.python.org/downloads/)
[![License](https://img.shields.io/github/license/TuftsCTSI/pprl)](LICENSE)

This software is used to orchestrate privacy-preserving record linkage (PPRL) in order to merge datasets.

## Overview

PPRL allows us determine whether the same individual has records at different sites without sharing any patient identifiers. This involves multiple people, each with access to only a limited part of the project.

The following diagram shows each step of the process:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/process-dark.svg">
  <img alt="The linking and merging process, with one row per step and one lane per role" src="docs/process.svg">
</picture>

Our linking and merging process involves the following roles:

- The **coordinator** sets up and manages the project.
- Each **site participant** handles their health system's data and identifiers.
- The **link agent** determines what patients are present at more than one site.
- The **merge agent** combines the sites' clinical tables into one dataset.
- The **recipient** receives the merged dataset and hosts it.

At a glance, the process involves 3 major steps:

1. Each site participant hashes their site's patient identifiers with a project secret. Similar records yield similar hashes, but the hashes can't be converted back to identifiers.
2. The link agent compares the hashes to find likely matches.
3. A merge agent merges the dataset based on the linkages.

Careful adherence to the plan is the primary way to keep the process secure and compliant. Sharing a file with the wrong individual, or keeping files longer than what is approved, is an unnapproved disclosure and should be reported.

## Quick start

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

Contact the coordinator for questions regarding a deployment, or [open a public GitHub issue](https://github.com/TuftsCTSI/pprl/issues) for general questions/suggestions.
