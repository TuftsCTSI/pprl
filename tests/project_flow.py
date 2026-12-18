"""Run a whole project, role by role, one step at a time.

Each role works in its own workspace, named for the role, in one project
folder. The caller decides how pprl runs and how files move between roles,
and checks whatever it needs between the steps.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pprl_kit import _bundle, _locking, _pprl_file
from pprl_kit import _messages as msg
from pprl_kit._config import read_config
from pprl_kit._guides import DEPLOYMENT_FILE
from pprl_kit._io import read_csv_frame, write_csv_frame
from pprl_kit._shared import OUTBOX
from tests.commands import DESTROY_YES
from tests.helpers import (
    EXAMPLES,
    PROJECT_SETTINGS,
    RECEIPT_GLOB,
    write_yaml,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The prefix of every site's own person_ids in the exports, if any. It makes
# them easy to tell apart from the study_ids that replace them: a study_id is a
# number, and a hyphen never appears in a hash (base64), a name or a setting.
SITE_ID = "local-"
# The agents, each with its own workspace, named for the role.
AGENTS = ("link", "merge")
# The roles other than the coordinator and the sites, each with its own
# workspace, named for the role.
OTHER_ROLES = (*AGENTS, "recipient")


def _say_nothing(_text: str) -> None:
    """Show no step headings."""


@dataclass
class Flow:
    """A project in progress, and how its roles run pprl and move files.

    - ``run(workspace, argv, answers)`` runs pprl, or the developer tool that
      ``argv`` starts with, in ``workspace``, typing
      ``answers`` if it asks, and returns its output.
    - ``transfer(sender, path, receiver_folder)`` moves the file at ``path``
      from ``sender`` to the receiver's workspace, ``receiver_folder``.
    - ``say(text)`` shows the heading of each step.
    """

    folder: Path
    sites: list[str]
    run: Callable[[Path, list[str], str], str]
    transfer: Callable[[str, Path, Path], None]
    say: Callable[[str], None] = _say_nothing

    def workspace(self, name: str) -> Path:
        """Return the workspace of ``name``, a site or another role."""
        return self.folder / name

    def pprl(self, name: str, *argv: str, answers: str = "") -> str:
        """Run pprl with ``argv`` in the workspace of ``name``."""
        return self.run(self.workspace(name), list(argv), answers)

    def tool(self, name: str, tool: str, file: str) -> str:
        """Run a developer tool on ``file``, in the workspace of ``name``."""
        return self.run(self.workspace(name), [tool, file], "")

    def send(self, sender: str, receiver: str, file_name: str) -> None:
        """Move ``file_name`` from the sender's outbox to the receiver's workspace."""
        path = self.workspace(sender) / OUTBOX / receiver / file_name
        self.transfer(sender, path, self.workspace(receiver))


def _role_of(name: str) -> tuple[str, str | None]:
    """Return the role and site of ``name``, which is a site or another role."""
    return (name, None) if name in OTHER_ROLES else ("site", name)


def coordinator(
    flow: Flow, scenario: dict, *, guides: bool, name: str | None = None
) -> Path:
    """Set up the coordinator's workspace, test data, and every invitation.

    The coordinator writes project.yml (named ``name``, if given), creates
    the workspace, and makes every invitation and test data from
    ``scenario``. With ``guides``, the coordinator also writes the
    deployment file, with a contact for each site, and every role's guide.
    Return the workspace.
    """
    workspace = flow.workspace("coordinator")
    flow.say("The coordinator writes project.yml, and creates its workspace")
    workspace.mkdir()
    settings = PROJECT_SETTINGS | {"sites": flow.sites}
    if name is not None:
        settings |= {"name": name}
    write_yaml(workspace / "project.yml", settings)
    flow.pprl("coordinator", "init")
    flow.say("The coordinator writes every invitation, and makes test data")
    flow.pprl("coordinator", "invite")
    write_yaml(workspace / "synth.yml", scenario)
    flow.tool("coordinator", "synth", "synth.yml")
    if guides:
        flow.say("The coordinator writes every role's guide")
        deployment = read_config(EXAMPLES / DEPLOYMENT_FILE)
        deployment["contacts"] |= {
            site: {"name": f"{site} Example", "email": f"{site}@example.org"}
            for site in flow.sites
        }
        write_yaml(workspace / DEPLOYMENT_FILE, deployment)
        flow.pprl("coordinator", "guides")
    return workspace


def workspaces(flow: Flow) -> dict[str, Path]:
    """Create each other role's workspace from its invitation, with pprl init.

    Return each workspace, by name.
    """
    made = {}
    for name in (*flow.sites, *OTHER_ROLES):
        role, site = _role_of(name)
        flow.say(f"{msg.owner(role, site)} creates a workspace from its invitation")
        made[name] = flow.workspace(name)
        made[name].mkdir()
        flow.send("coordinator", name, _bundle.invitation_name(role, site))
        flow.pprl(name, "init")
    return made


def key_exchange(flow: Flow) -> str:
    """Exchange the public keys for the bundles.

    Each site participant, both agents and the recipient send a public key
    to the coordinator, who writes every bundle, each locked to its owner's
    key, and sends each role its own. Return the secret, as the sites open
    it from their bundles.
    """
    flow.say("Each role sends its public key, and the coordinator writes the bundles")
    for name in (*flow.sites, *OTHER_ROLES):
        flow.send(name, "coordinator", f"{name}.public_key.pprl")
    flow.pprl("coordinator", "bundles")
    secrets = set()
    for name in (*flow.sites, *OTHER_ROLES):
        bundle = _bundle.bundle_name(*_role_of(name))
        flow.send("coordinator", name, bundle)
        if name in flow.sites:
            workspace = flow.workspace(name)
            opened = _locking.open_bundle(
                _pprl_file.read(workspace / bundle),
                _pprl_file.read(workspace / f"{name}.private_key.pprl"),
                name,
            )
            secrets.add(_locking.secret_of(opened))
    assert len(secrets) == 1, "One secret"
    [secret] = secrets
    return secret


def site_exports(flow: Flow, *, id_prefix: str = "") -> set[str]:
    """Write each site's exports from the coordinator's test data.

    Each site participant exports the site's patient file and a clinical
    table to merge, with one score per person, both keyed by the site's own
    person_ids (each prefixed with ``id_prefix``). Return every name written.
    """
    names = set()
    for site in flow.sites:
        workspace = flow.workspace(site)
        export = flow.workspace("coordinator") / "synth" / site / "patients.csv"
        patients = read_csv_frame(export)
        patients["person_id"] = id_prefix + patients["person_id"]
        write_csv_frame(patients, workspace / "patients.csv")
        names |= set(patients["name"])
        scores = patients[["person_id"]].copy()
        scores["score"] = [str(len(name)) for name in patients["name"]]
        (workspace / "tables").mkdir()
        write_csv_frame(scores, workspace / "tables" / "scores.csv")
    return names


def site_commands(flow: Flow) -> None:
    """Run each site's select, clean and hash, and send its hashes on."""
    for site in flow.sites:
        flow.say(f"{site} selects the study's rows of its tables")
        flow.pprl(site, "select")
        flow.say(f"{site} cleans and hashes its patient file")
        flow.pprl(site, "clean")
        flow.pprl(site, "hash")
        flow.send(site, "link", f"{site}.hashes.pprl")


def link(flow: Flow) -> Path:
    """Have the link agent link the hash files. Return its workspace."""
    flow.say("The link agent links the hash files")
    flow.pprl("link", "link")
    return flow.workspace("link")


def pack(flow: Flow) -> None:
    """Send each site its linkage file, and have the site pack its tables and send them.

    Each site packs only once its own linkage file is in.
    """
    for site in flow.sites:
        flow.say(f"{site} receives its linkage file, and packs its tables")
        flow.send("link", site, f"{site}.linkage.pprl")
        flow.pprl(site, "pack")
        sent = flow.workspace(site) / OUTBOX / "merge"
        assert [p.name for p in sent.iterdir()] == [f"{site}.tables.pprl"], (
            "The tables are for the merge agent alone"
        )
        flow.send(site, "merge", f"{site}.tables.pprl")


def merge(flow: Flow) -> list[str]:
    """Have the merge agent merge the sites' tables, and send the merged file.

    Return the names of the files in the merge agent's outbox, which it
    sends to the recipient.
    """
    flow.say("The merge agent merges the sites' tables")
    flow.pprl("merge", "merge")
    outbox = flow.workspace("merge") / OUTBOX
    sent = sorted(p.relative_to(outbox).as_posix() for p in outbox.glob("*/*"))
    flow.send("merge", "recipient", "merged.pprl")
    return sent


def unpack(flow: Flow) -> Path:
    """Have the recipient unpack the merged dataset. Return the folder it is in."""
    flow.say("The recipient unpacks the merged dataset")
    flow.pprl("recipient", "unpack")
    return flow.workspace("recipient") / "merged"


def destroy(flow: Flow, role: str) -> Path:
    """Have ``role`` destroy its workspace. Return the receipt it leaves."""
    flow.say(f"{role} destroys its workspace")
    flow.pprl(role, "destroy", answers=DESTROY_YES)
    [receipt] = flow.workspace(role).glob(RECEIPT_GLOB)
    return receipt
