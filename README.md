# TuftsCTSI/pprl

[![CI](https://github.com/TuftsCTSI/pprl/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/TuftsCTSI/pprl/actions/workflows/ci.yml?query=branch%3Amain)
[![Release](https://img.shields.io/github/v/release/TuftsCTSI/pprl?include_prereleases)](https://github.com/TuftsCTSI/pprl/releases)
[![Python](https://img.shields.io/badge/python-3.14-blue)](https://www.python.org/downloads/)
[![License](https://img.shields.io/github/license/TuftsCTSI/pprl)](LICENSE)

This software is used to perform privacy-preserving record linkage (PPRL) to determine whether the same individual has records across different datasets without sharing any patient identifiers:

1. Each participating site (a hospital or health system) hashes patient identifiers. Similar records yield similar hashes, but the hashes can't be converted back to identifiers.
2. Hashes are sent only to the integration agent, who compares the hashes to detect any likely matches, and sends each site its linkage file.
3. Each site packs its clinical data with its linkage file and sends it to the integration agent, who merges it into a consolidated dataset.

Before the first step, each pair's channel is set up and tested.

![The steps of a project: one lane each for the coordinator, the site participants and the integration agent, and one row for each step, from pprl init to pprl destroy](docs/process.svg)

## Quick start

**If you were sent a guide for a project:** follow the guide. It covers everything your role needs, from installing pprl to the end of the project, so you don't need to read anything here. If something in the guide is missing or unclear, please contact the coordinator.

**If you want to test out the software:**

1. Clone the repository and install it (see [Developing](#developing) below).
2. Run a demonstration from the root of your clone (see [Commands](#commands) for more options):
   - `uv run python -m tests.playground demo` simulates a complete project, playing out each role.
   - `uv run python -m tests.playground list` lists smaller scenarios, many containing deliberate mistakes that pprl must catch.
3. After a demonstration runs, you can look at its input and output files as examples.
4. For a guided tour, follow [docs/walkthrough.md](docs/walkthrough.md). You play every role in a small project on made-up data, in less than half an hour.

**If you are coordinating a new project:** put a `project.yml` in a new folder and run `pprl init` there. Then `pprl bundles` writes each role's settings, and `pprl guides` writes each role's guide. The walkthrough shows each of these steps.

## Installing

pprl can be installed in two ways:

| | Wheel install | Source install |
| --- | --- | --- |
| **For** | Anyone following a project guide | Developers, and anyone exploring how pprl works |
| **How** | The `uv tool install` command in your guide | Clone this repository and run `uv sync` (see [Developing](#developing)) |
| **Runs as** | `pprl` | `uv run pprl`, from the clone |
| **Includes** | Every `pprl` command, for every role | Every `pprl` command, plus the test suite, demonstrations, walkthrough, examples, benchmarks and maintenance tasks |

The wheel is published only as an asset of each [GitHub release](https://github.com/TuftsCTSI/pprl/releases). This software is not published on PyPI, so **do not run** `pip install pprl`. Python 3.14 is required, which uv installs if needed.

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
| Rewrite the stored outputs, after an intended change; then review the diff | `UPDATE_FIXTURES=1 uv run pytest -m "extended or not extended"` |
| Measure time and memory at up to 100,000 records per site | See [tests/benchmarks/test_benchmarks.py](tests/benchmarks/test_benchmarks.py) |

For maintenance:

| Task | Command |
| --- | --- |
| Write `build/input-handling.md`, an input-handling report | `uv run python -m tests.usability_cases` |
| Record exact package versions in `pyproject.toml` and `uv.lock`, from `[tool.pprl]` | `uv run --frozen python -m tests.pins` |
| ... using the newest versions | `uv run --frozen python -m tests.pins --upgrade` |
| Check the locked packages for known vulnerabilities | `uv audit --preview-features audit-command` |

`UPDATE_FIXTURES=1` is set this way on macOS and Linux. In PowerShell, run `$env:UPDATE_FIXTURES = "1"` first, and then the command without it.

## Getting help

When pprl finds a problem, its message says what is wrong and how to fix it. If the fix is unclear, or pprl stops unexpectedly, send your log from your workspace folder (named after your role, such as `site_a.log`) to the project's coordinator, named in your guide, over a secure channel. The log never contains patient information or the project's secret, but please review it before sending it.

Please ask about anything that is unclear, and report any problem, however small: a step in your guide you weren't sure about, a message you didn't expect, or anything that didn't seem right. Contact the coordinator for questions regarding the current project, or [open a public GitHub issue](https://github.com/TuftsCTSI/pprl/issues) for general questions/suggestions.
