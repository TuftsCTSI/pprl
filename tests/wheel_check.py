"""Install a wheel as a user would, and create every role's workspace with it.

    uv run python -m tests.wheel_check dist/pprl_kit-*.whl

CI runs this on Linux, macOS on Apple silicon and Windows before a
wheel is attached to a release. In a temporary folder, it installs the
wheel with ``uv tool install``, using uv tool folders of its own, after
checking that the wheel holds only pprl's package and its metadata. Then,
using only the installed pprl, it:

1. creates the coordinator's workspace from the example project.yml, and
   makes every invitation, synthetic data and every guide
2. runs pprl init on every invitation, each in a folder of its own
3. writes every bundle from the public keys, and reads each in its workspace
4. runs pprl destroy in every workspace, answering yes

It exits with code 1 at the first step that fails, after showing that
step's output.
"""

import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from pprl_kit import _pprl_file, _system
from pprl_kit._io import read_text, write_text
from pprl_kit._shared import DISTRIBUTION, OUTBOX, PACKAGE
from pprl_kit._workspace import MARKER_NAME
from tests.commands import DESTROY_YES, run_text

if TYPE_CHECKING:
    from typing import Never

SOURCE_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = SOURCE_ROOT / "examples"
# A small scenario using the example project's sites, for pprl synth.
SCENARIO = {
    "seed": "wheel check",
    "sites": ["site_a", "site_b"],
    "outputs": ["patients"],
    "generated_individuals": [{"sites": ["site_a", "site_b"], "count": 5}],
}
ROLES = ("site", "link", "merge", "recipient")


def _run(
    step: str,
    command: list[str | Path],
    folder: Path,
    answers: str = "",
    env: dict[str, str] | None = None,
) -> str:
    """Run ``command`` in ``folder``, typing ``answers``, and return its output.

    If the command fails, stop the check and show the output.
    """
    print(f"{step} ... ", end="", flush=True)
    result = run_text(
        [str(part) for part in command],
        cwd=folder,
        input=answers,
        capture_output=True,
        errors="replace",
        env=env,
    )
    if result.returncode != 0:
        print(f"failed (exit code {result.returncode})")
        print(result.stdout, result.stderr, sep="\n")
        sys.exit(1)
    print("ok")
    return result.stdout


def _fail(problem: str) -> Never:
    print(f"failed: {problem}")
    sys.exit(1)


def _contents(wheel: Path) -> None:
    """Check that ``wheel`` holds only pprl's package and its own metadata.

    A file left over from an earlier build, such as a package under an old
    name, would otherwise be installed with it.
    """
    with zipfile.ZipFile(wheel) as archive:
        tops = {name.split("/")[0] for name in archive.namelist()}
    metadata = {t for t in tops if t.endswith(".dist-info")}
    if len(metadata) != 1 or tops - metadata != {PACKAGE}:
        _fail(f"the wheel holds {sorted(tops)}, not only {PACKAGE} and its metadata")


def _installed(wheel: Path, tools: Path) -> tuple[dict[str, str], str]:
    """Install ``wheel`` with uv tool install, in folders under ``tools``.

    Return the environment to run the installed pprl in, and that pprl.
    """
    env = {
        k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "VIRTUAL_ENV")
    }
    env |= {"UV_TOOL_DIR": str(tools / "tools"), "UV_TOOL_BIN_DIR": str(tools / "bin")}
    _run("uv tool install", ["uv", "tool", "install", wheel.resolve()], tools, env=env)
    pprl = shutil.which("pprl", path=str(tools / "bin"))
    if pprl is None:
        _fail(f"uv tool install put no pprl in {tools / 'bin'}")
    # The installed pprl must run its own copy of pprl, never this clone's.
    # uv names the tool's environment for its package.
    environment = tools / "tools" / DISTRIBUTION
    python = shutil.which(
        "python", path=os.pathsep.join(str(environment / d) for d in ("bin", "Scripts"))
    )
    if python is None:
        _fail(f"uv tool install made no Python in {environment}")
    where = _run(
        "pprl from the wheel",
        [python, "-c", "import pprl_kit; print(pprl_kit.__file__)"],
        tools,
        env=env,
    )
    if not Path(where.strip()).resolve().is_relative_to((tools / "tools").resolve()):
        _fail(f"the installed pprl imports pprl from {where.strip()}")
    fingerprint = _run(
        "pprl's code from the wheel",
        [
            python,
            "-c",
            "from pprl_kit import _system; print(_system.code_fingerprint())",
        ],
        tools,
        env=env,
    ).strip()
    if fingerprint != _system.code_fingerprint(SOURCE_ROOT / "src" / "pprl_kit"):
        _fail("the wheel's code has another fingerprint than the source's")
    return env, pprl


def _coordinator(
    root: Path, pprl: str, env: dict[str, str]
) -> tuple[Path, Path, list[Path]]:
    """Make the coordinator's workspace in ``root``/project with the installed ``pprl``.

    Make its invitations, test data and guides. Return the project's folder,
    the coordinator's folder, and the invitations.
    """
    project = root / "project"
    project.mkdir()
    coordinator = project / "coordinator"
    coordinator.mkdir()
    shutil.copy(EXAMPLES / "project.yml", coordinator)
    shutil.copy(EXAMPLES / "deployment.yml", coordinator)
    write_text(coordinator / "synth.yml", yaml.safe_dump(SCENARIO))
    for command in ("init", "invite", "synth", "guides"):
        _run(f"pprl {command}", [pprl, command], coordinator, env=env)
    if not (coordinator / "synth" / "site_a" / "patients.csv").is_file():
        _fail("pprl synth wrote no patient file for site_a")
    if not (coordinator / "coordinator.guide.pdf").is_file():
        _fail("pprl guides wrote no guide for the coordinator")
    invitations = sorted((coordinator / OUTBOX).glob("*/*.invitation.pprl"))
    roles = {_pprl_file.read(i).members["settings"]["role"] for i in invitations}
    if roles != set(ROLES):
        _fail(f"the invitations are for {sorted(roles)}, not every role")
    return project, coordinator, invitations


def _every_role(
    project: Path,
    coordinator: Path,
    invitations: list[Path],
    *,
    wheel: Path,
    pprl: str,
    env: dict[str, str],
) -> None:
    """Make each role's workspace, then destroy them all.

    Each workspace is made from its invitation, and each role's bundle is
    written from the public keys, then read. Then every workspace is
    destroyed, leaving its receipt.
    """
    release = wheel.name.split("-")[1]
    names = [invitation.name.partition(".")[0] for invitation in invitations]
    for invitation, name in zip(invitations, names, strict=True):
        folder = project / name
        folder.mkdir()
        shutil.copy(invitation, folder / invitation.name)
        _run(f"pprl init in {name}", [pprl, "init"], folder, env=env)
        marker = yaml.safe_load(read_text(folder / MARKER_NAME))
        if marker["release"] != release:
            _fail(f"{name}'s marker records {marker['release']}")
    for name in names:
        shutil.copy(
            project / name / OUTBOX / "coordinator" / f"{name}.public_key.pprl",
            coordinator,
        )
    _run("pprl bundles", [pprl, "bundles"], coordinator, env=env)
    for name in names:
        bundle = f"{name}.bundle.pprl"
        shutil.copy(coordinator / OUTBOX / name / bundle, project / name)
        _run(
            f"pprl inspect in {name}",
            [pprl, "inspect", bundle],
            project / name,
            env=env,
        )
    for name in (*names, "coordinator"):
        folder = project / name
        _run(
            f"pprl destroy in {name}",
            [pprl, "destroy"],
            folder,
            DESTROY_YES,
            env,
        )
        left = [p for p in folder.rglob("*") if p.is_file()]
        if len(left) != 1 or not left[0].name.startswith(f"{name}.receipt"):
            _fail(f"{name} was not destroyed, with a receipt")


def main(argv: list[str]) -> int:
    """Install the wheel and create every role's workspace; return the exit code."""
    if len(argv) != 1 or not Path(argv[0]).is_file():
        print(__doc__)
        return 2
    wheel = Path(argv[0])
    _contents(wheel)
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        env, pprl = _installed(wheel, root)
        project, coordinator, invitations = _coordinator(root, pprl, env)
        _every_role(project, coordinator, invitations, wheel=wheel, pprl=pprl, env=env)
    print(f"{wheel.name} installs, and works for every role.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
