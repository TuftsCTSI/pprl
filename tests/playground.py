"""Try pprl by hand, in a workspace, as a user would (see --help).

    uv run python -m tests.playground list                every usability case
    uv run python -m tests.playground try hash/12         set up one case, then run it
    uv run python -m tests.playground demo --size medium  every role, start to finish
    uv run python -m tests.playground demo --messy        ... with raw exports to clean
    uv run python -m tests.playground reset               empty the playground

Each command really runs pprl, in your terminal, so you see what a user sees:
progress bars, colors, and the messages for every problem.

The playground lives in build/playground/. It holds one workspace for each
role (coordinator, site_a, site_b, link and merge), all in one project.
The playground deletes that folder only if it made the folder itself, so it
never deletes anything else.
"""

import argparse
import os
import random
import shutil
import signal
import sys
from pathlib import Path

from pprl_kit import _workspace
from pprl_kit._io import read_csv_frame, write_text
from pprl_kit._shared import OUTBOX
from pprl_kit._ui import silenced
from tests import project_flow as steps
from tests.commands import run_text
from tests.helpers import SOURCE_ROOT, TOOLS, make_workspace
from tests.project_flow import Flow
from tests.usability_cases import CASES
from tests.usability_grid import build_inputs, prepare_case, role_of

PLAYGROUND = SOURCE_ROOT / "build" / "playground"
OURS = PLAYGROUND / ".playground"  # Marks the folder as made by the playground
# The workspace that each role's usability cases run in.
ROLE_WORKSPACES = {
    "coordinator": "coordinator",
    "site": "site_a",
    "link": "link",
    "merge": "merge",
}
# The project that the playground's workspaces belong to.
PROJECT = "00000000-0000-4000-8000-00000000abcd"
INPUTS = SOURCE_ROOT / "tests" / "tmp" / "playground-inputs"
INTERRUPTED = 130  # The exit code of a run stopped with Ctrl+C

# Individuals per demo size: (at both sites, at only one site, for each site).
SIZES = {
    "small": (800, 200),  # 1,000 records per site: every step is instant
    "medium": (20_000, 5_000),  # 25,000: synth takes about 30 seconds
    "large": (100_000, 25_000),  # 125,000: synth a few minutes, link about a minute
}


# ---------------------------------------------------------------------------
# The playground's workspaces
# ---------------------------------------------------------------------------


def _shown(folder: Path) -> str:
    return folder.relative_to(SOURCE_ROOT).as_posix()


def _ours(folder: Path) -> bool:
    """Tell whether the playground made this workspace."""
    try:
        return _workspace.read(folder).project == PROJECT
    except _workspace.WorkspaceError:
        return False


def reset() -> None:
    """Empty the playground.

    The demo creates each role's workspace with pprl init, as people will. A
    usability case creates the workspace it runs in (see try_case).
    """
    if PLAYGROUND.exists() and not (OURS.exists() or _ours(PLAYGROUND)):
        sys.exit(
            f"{_shown(PLAYGROUND)}/ was not made by the playground. Move it "
            "somewhere else first: the playground deletes that folder."
        )
    shutil.rmtree(PLAYGROUND, ignore_errors=True)
    PLAYGROUND.mkdir(parents=True)
    write_text(OURS, "This folder is the playground's: see tests/playground.py\n")


def _run(
    folder: Path, *argv: str, answers: str | None = None, stop: bool = False
) -> str:
    """Run pprl with ``argv`` in ``folder``, as a user would.

    Type ``answers`` if pprl asks. With ``stop``, stop the playground if pprl
    fails, with pprl's exit code, once pprl has said why. Return the command
    as shown.
    """
    if argv[0] in TOOLS:
        return _run_tool(folder, *argv, stop=stop)
    shown = " ".join(str(a).replace(str(folder), ".") for a in argv)
    pprl = shutil.which("pprl", path=str(Path(sys.executable).parent))
    if pprl is None:  # Never: it is installed next to this Python, with the project.
        raise AssertionError
    typed = f"uv run pprl {shown}"
    _start([pprl, *map(str, argv)], folder, typed, answers=answers, stop=stop)
    return typed


def _run_tool(folder: Path, tool: str, *argv: str, stop: bool) -> str:
    """Run a developer tool on a file in ``folder``, from the clone (see _run)."""
    files = [Path(os.path.relpath(folder / a, SOURCE_ROOT)).as_posix() for a in argv]
    typed = " ".join(["make", tool, *(f"FILE={file}" for file in files)])
    command = [sys.executable, "-m", f"tools.{tool}", *files]
    _start(command, SOURCE_ROOT, typed, stop=stop)
    return typed


def _start(
    command: list[str],
    folder: Path,
    typed: str,
    *,
    answers: str | None = None,
    stop: bool,
) -> None:
    """Run ``command`` in ``folder``, shown as ``typed`` (see _run)."""
    print(f"\n\033[1m{_shown(folder)}$ {typed}\033[0m", flush=True)
    # Leave Ctrl+C to pprl while it runs, as a shell does: pprl reports it, and
    # then the playground stops. Install a handler that does nothing, rather
    # than ignoring the signal, because pprl would inherit an ignored signal.
    previous = signal.signal(signal.SIGINT, lambda _signum, _frame: None)
    try:
        result = run_text(
            command,
            cwd=folder,
            input=answers,
        )
    finally:
        signal.signal(signal.SIGINT, previous)
    if result.returncode in (INTERRUPTED, -signal.SIGINT):  # Stopped either way
        sys.exit(INTERRUPTED)
    if stop and result.returncode != 0:
        sys.exit(result.returncode)


# ---------------------------------------------------------------------------
# Usability cases
# ---------------------------------------------------------------------------


def _case_ids() -> dict:
    """Map each case id to its command and its position among that command's cases."""
    ids, counts = {}, {}
    for case in CASES:
        counts[case.command] = counts.get(case.command, 0) + 1
        ids[f"{case.command}/{counts[case.command]}"] = case
    return ids


def list_cases(command: str | None = None) -> None:
    """List the usability cases, only for ``command`` if given."""
    for case_id, case in _case_ids().items():
        if command in (None, case.command):
            print(f"{case_id:<14} {case.outcome:<10} {case.did}")


def try_case(case_id: str) -> None:
    """Set up the playground for one usability case, then run it."""
    cases = _case_ids()
    if case_id not in cases:
        sys.exit(
            f"No case {case_id}. Run `uv run python -m tests.playground list` "
            "to list them."
        )
    case = cases[case_id]
    if not INPUTS.exists():
        print("Building the files the cases start from (once)...")
        with silenced():
            build_inputs(INPUTS)
    reset()
    role = case.role or role_of(case.command)
    folder = PLAYGROUND / ROLE_WORKSPACES[role]
    make_workspace(folder, role=role)
    outside_before = set(folder.parent.iterdir())
    argv = prepare_case(case, INPUTS, folder)
    print(f"\n{case_id}: the user {case.did}.")
    print(f"pprl should say this is {case.outcome}.")
    try:
        shown = _run(folder, *argv)
    finally:
        # Cases about paths outside the workspace put a file next to it.
        for path in set(folder.parent.iterdir()) - outside_before:
            shutil.rmtree(path) if path.is_dir() else path.unlink()
    print(
        f"\n{_shown(folder)}/ holds this case's files: open a terminal there, "
        f"change one, and run {shown} again."
    )


# ---------------------------------------------------------------------------
# The demo: every role, start to finish
# ---------------------------------------------------------------------------


def _messy(path: Path, seed: int, *, windows_text: bool) -> None:
    """Rewrite a patient file to look like a raw export.

    Add values that clean repairs (spaces, ZIP+4 codes, lowercase states,
    times after dates) and values that it sets aside (US dates, 4-digit ZIP
    codes, states in full, repeated person_ids, rows with no identifying
    value). With ``windows_text``, save the file as Windows text, which
    clean converts.
    """
    rng = random.Random(seed)
    df = read_csv_frame(path)
    changes = (
        ("zip", lambda v: f"{v}-{rng.randint(1000, 9999)}"),
        ("zip", lambda v: f" {v} "),
        ("zip", lambda v: v.removeprefix("0")),
        ("state", str.lower),
        ("state", lambda v: "Massachusetts" if v == "MA" else v),
        ("dob", lambda v: f"{v} 00:00:00"),
        ("dob", lambda v: f"{v[5:7]}/{v[8:10]}/{v[:4]}" if v else v),
        ("name", lambda v: v.replace("e", "é", 1)),
    )
    for index in df.index:
        if rng.random() < 0.15:
            column, change = rng.choice(changes)
            df.at[index, column] = change(df.at[index, column])
    for index in rng.sample(list(df.index), max(1, len(df) // 200)):
        df.loc[index, ["name", "city", "state", "zip", "dob"]] = ""
    repeated = rng.sample(list(df.index), max(2, len(df) // 500))
    df.loc[repeated[1:], "person_id"] = df.at[repeated[0], "person_id"]
    text = df.to_csv(index=False, lineterminator="\r\n")
    path.write_bytes(
        text.encode("cp1252", errors="replace") if windows_text else text.encode()
    )


def _scenario(size: str, sites: list[str]) -> dict:
    """Return the test data to make for the demo, of ``size``."""
    shared, only_one = SIZES[size]
    return {
        "seed": f"playground-{size}",
        "sites": sites,
        "outputs": ["patients"],
        "generated_individuals": [
            {"sites": sites, "count": shared},
            *({"sites": [site], "count": only_one} for site in sites),
        ],
        "pii": {
            "name": {"typos": {"rate": 0.05, "max_edits": 1}},
            "address": {"typos": {"rate": 0.05, "max_edits": 1}},
        },
    }


def _demo_run(folder: Path, argv: list[str], answers: str) -> str:
    """Run one step of the demo, and stop the demo if it fails."""
    return _run(folder, *argv, answers=answers or None, stop=True)


def _copy(_sender: str, path: Path, folder: Path) -> None:
    """Move a file from one role to another, by copying it."""
    shutil.copy(path, folder)


def _say(text: str) -> None:
    """Show the heading of a step of the demo."""
    print(f"\n== {text}")


def demo(size: str, *, messy: bool, keep: bool = False) -> None:
    """Run a project, with each role in its own workspace.

    1. The coordinator makes test data and the bundles.
    2. Each role creates its workspace from its bundle.
    3. The coordinator locks the secret to each site's public key, and
       sends the merge agent the recipient's public key.
    4. site_a and site_b select, clean and hash.
    5. The link agent links, and sends each site its linkage file.
    6. site_a and site_b pack their tables.
    7. The merge agent merges the sites' score tables.
    8. The recipient unpacks the merged dataset.
    9. Each role destroys its workspace (unless ``keep``), leaving its
       receipt.

    If a step fails, the demo stops there, after pprl says why.
    """
    reset()
    flow = Flow(
        folder=PLAYGROUND,
        sites=["site_a", "site_b"],
        run=_demo_run,
        transfer=_copy,
        say=_say,
    )
    steps.coordinator(
        flow,
        _scenario(size, flow.sites),
        guides=False,
        name=f"Playground ({size})",
    )
    steps.workspaces(flow)
    steps.key_exchange(flow)
    steps.site_exports(flow)
    if messy:
        _demo_messy(flow)
    steps.site_commands(flow)
    steps.link(flow)
    flow.pprl("link", "inspect", f"{OUTBOX}/site_a/site_a.linkage.pprl")
    steps.pack(flow)
    steps.merge(flow)
    steps.unpack(flow)
    if keep:
        print(
            f"\nEvery workspace is in {_shown(PLAYGROUND)}/; "
            "`uv run python -m tests.playground reset` empties it."
        )
        return
    for role in (*flow.sites, *steps.OTHER_ROLES, "coordinator"):
        steps.destroy(flow, role)
    print(
        f"\nEach role's receipt is in its outbox/coordinator/, in "
        f"{_shown(PLAYGROUND)}/."
    )


def _demo_messy(flow: Flow) -> None:
    """Make each site's patient file a messy raw export, and hash one uncleaned."""
    for i, site in enumerate(flow.sites):
        _messy(
            flow.workspace(site) / "patients.csv",
            seed=i,
            windows_text=site == "site_b",
        )
    print("\n(Each site's patient file is now a messy raw export.)")
    _say("What if site_a hashed its raw export without cleaning it?")
    site_a = flow.workspace("site_a")
    raw = site_a / "site_a.clean.pprl"
    shutil.copy(site_a / "patients.csv", raw)
    _run(site_a, "hash")
    raw.unlink()


def main(argv: list[str] | None = None) -> None:
    """Run the playground's command line."""
    parser = argparse.ArgumentParser(prog="python -m tests.playground")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="list the usability cases")
    listing.add_argument("pprl_command", nargs="?", help="only this command's cases")
    trying = commands.add_parser("try", help="set up one usability case and run it")
    trying.add_argument("case", help="a case id from list, such as hash/12")
    demoing = commands.add_parser("demo", help="run every role on demo data")
    demoing.add_argument("--size", choices=SIZES, default="small")
    demoing.add_argument("--messy", action="store_true", help="raw exports to clean")
    demoing.add_argument("--keep", action="store_true", help="keep the workspaces")
    commands.add_parser("reset", help="empty the playground's workspaces")
    args = parser.parse_args(argv)
    if args.command == "list":
        list_cases(args.pprl_command)
    elif args.command == "try":
        try_case(args.case)
    elif args.command == "demo":
        demo(args.size, messy=args.messy, keep=args.keep)
    else:
        reset()


if __name__ == "__main__":
    # Importing pprl installs a handler that stops pprl quietly on Ctrl+C
    # while it starts. The playground handles Ctrl+C itself instead.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        main()
    except KeyboardInterrupt:  # Pressed between pprl's runs
        print("\nThe playground was stopped (Ctrl+C).", file=sys.stderr)
        sys.exit(INTERRUPTED)
