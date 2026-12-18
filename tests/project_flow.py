"""Run a whole project, step by step, as its protocol gives the steps.

The project's settings say who takes part, and the protocol (see
``_process.protocol``) says what each participant does, in order. Each
participant works in their own workspace, named as their files are, in one
project folder. The caller decides how pprl runs and how files move between
participants, and checks whatever it needs between the steps.
"""

from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING

from pprl_kit._commands import FILES, SITE
from pprl_kit._io import read_csv_frame, write_csv_frame
from pprl_kit._people import project_roles, read_people, risks
from pprl_kit._pprl_file import file_name
from pprl_kit._process import MERGED_DATASET, Protocol, Step, protocol
from pprl_kit._shared import OUTBOX, PROJECT_FILE
from tests.commands import DESTROY_YES, RISK_YES
from tests.helpers import write_yaml

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    import pandas as pd

# The prefix of every site's own person_ids in the exports, if any. It makes
# them easy to tell apart from the study_ids that replace them: a study_id is a
# number, and a hyphen never appears in a hash (base64), a name or a setting.
SITE_ID = "local-"
# The folder, beside the workspaces, where synth writes the test data. It
# belongs to no participant.
TEST_DATA = "test_data"
# The folder, beside the workspaces, that stands for the recipient's approved
# storage.
STORAGE = "storage"


def _say_nothing(_text: str) -> None:
    """Show no step headings."""


@dataclass
class Flow:
    """A project in progress, and how its participants run pprl and move files.

    - ``settings`` are the project.yml that the coordinator writes.
    - ``run(folder, argv, answers)`` runs pprl, or the developer tool that
      ``argv`` starts with, in ``folder``, typing ``answers`` if it asks,
      and returns its output.
    - ``transfer(sender, path, receiver, save)`` sends the file at ``path``
      from ``sender`` to ``receiver``. With ``save``, the receiver saves it
      in their workspace, and otherwise only reads it, as a guide.
    - ``say(text)`` shows the heading of each step.
    - ``id_prefix`` starts each site's own person_ids in its exports.
    """

    folder: Path
    settings: dict
    run: Callable[[Path, list[str], str], str]
    transfer: Callable[[str, Path, str, bool], None]
    say: Callable[[str], None] = _say_nothing
    id_prefix: str = ""

    @cached_property
    def protocol(self) -> Protocol:
        """Return the protocol, with each participant named as their files are."""
        roles = project_roles(read_people(self.settings))
        return protocol(self.settings["output"], roles)

    @property
    def merging(self) -> bool:
        """Tell whether the project merges the sites' tables."""
        return self.settings["output"] == MERGED_DATASET

    @property
    def sites(self) -> list[str]:
        """List the sites, in order."""
        return [p.site for p in self.protocol.participants.values() if p.site]

    @property
    def coordinator(self) -> str:
        """Name the participant who is the coordinator."""
        return self.protocol.holder("coordinator")

    def site_participant(self, site: str) -> str:
        """Name the participant for ``site``."""
        [found] = [
            p for p, held in self.protocol.participants.items() if held.site == site
        ]
        return found

    def workspace(self, participant: str) -> Path:
        """Return the workspace of ``participant``."""
        return self.folder / participant

    def pprl(self, participant: str, *argv: str, answers: str = "") -> str:
        """Run pprl with ``argv`` in the workspace of ``participant``."""
        return self.run(self.workspace(participant), list(argv), answers)

    def send(self, sender: str, receiver: str, path: str, *, save: bool = True) -> None:
        """Send the file at ``path`` in the sender's outbox to ``receiver``."""
        self.workspace(receiver).mkdir(exist_ok=True)
        self.transfer(sender, self.workspace(sender) / OUTBOX / path, receiver, save)


def synth_patients(flow: Flow, site: str) -> Path:
    """Return the patient file that synth made for ``site``."""
    return flow.folder / TEST_DATA / "synth" / site / "patients.csv"


def _patients(flow: Flow, site: str) -> pd.DataFrame:
    """Return the site's patients, as its export holds them.

    They are those that synth made for the site, each with the site's own
    person_id, prefixed with the flow's ``id_prefix``.
    """
    patients = read_csv_frame(synth_patients(flow, site))
    patients["person_id"] = flow.id_prefix + patients["person_id"]
    return patients


def export_tables(flow: Flow, site: str) -> None:
    """Write the site's clinical table to merge, with one score per patient."""
    patients = _patients(flow, site)
    scores = patients[["person_id"]].copy()
    scores["score"] = [str(len(name)) for name in patients["name"]]
    tables = flow.workspace(flow.site_participant(site)) / "tables"
    tables.mkdir()
    write_csv_frame(scores, tables / "scores.csv")


def export_patients(flow: Flow, site: str) -> None:
    """Write the site's patient file."""
    workspace = flow.workspace(flow.site_participant(site))
    write_csv_frame(_patients(flow, site), workspace / "patients.csv")


def _invite(flow: Flow, scenario: dict) -> None:
    """Have the coordinator start the project, then make the test data.

    The coordinator writes project.yml in a new folder, and pprl invite
    makes the workspace there, with every invitation and guide. The
    coordinator accepts the risk of each combination that adds one. The
    test data is made from ``scenario``, in a folder of its own.
    """
    workspace = flow.workspace(flow.coordinator)
    workspace.mkdir()
    people = read_people(flow.settings)
    write_yaml(workspace / PROJECT_FILE, flow.settings)
    flow.pprl(flow.coordinator, "invite", answers=RISK_YES * len(risks(people)))
    flow.say("Synthetic test data is made for the sites")
    data = flow.folder / TEST_DATA
    data.mkdir()
    write_yaml(data / "synth.yml", scenario)
    flow.run(data, ["synth", "synth.yml"], "")


def _command(flow: Flow, step: Step, scenario: dict) -> None:
    """Have each participant in ``step`` run its pprl command."""
    if step.name == "invite":
        _invite(flow, scenario)
        return
    argv = step.text.split()[1:]
    answers = DESTROY_YES if argv == ["destroy"] else ""
    for participant in step.people:
        flow.pprl(participant, *argv, answers=answers)


def _action(flow: Flow, step: Step) -> None:
    """Have each participant in ``step`` do what it says, where the test can."""
    for participant in step.people:
        site = flow.protocol.participants[participant].site
        if step.name == "export_tables" and site is not None:
            export_tables(flow, site)
        elif step.name == "export_patients" and site is not None:
            export_patients(flow, site)
        elif step.name == "store":
            storage = flow.folder / STORAGE / participant
            storage.mkdir(parents=True)
            (flow.workspace(participant) / "merged").rename(storage / "merged")


def _sent_file(flow: Flow, step: Step, sender: str, receiver: str) -> str:
    """Return where the file that ``step`` sends is in the sender's outbox.

    A file for a site is in the folder of the site it is for. Any other file
    for a role is in the role's folder, whoever holds it, and is named for
    the sender if it is one of a site's or a participant's.
    """
    if step.file is None:  # Never: only called for a step that sends a file.
        raise AssertionError(step.name)
    file = FILES[step.file]
    if file.sent_to == SITE:
        site = flow.protocol.participants[receiver].site
        return f"{site}/{file.named(site)}"
    return f"{file.sent_to}/{file.named(sender)}"


def _transfer(flow: Flow, step: Step) -> None:
    """Send what ``step`` carries, from each sender to each receiver."""
    for sender, receiver in step.sends:
        if step.file is not None:
            flow.send(sender, receiver, _sent_file(flow, step, sender, receiver))
        elif step.name == "send_invitations":
            flow.send(
                sender, receiver, f"{receiver}/{file_name('invitation', receiver)}"
            )
            flow.send(sender, receiver, f"{receiver}/{receiver}.guide.pdf", save=False)
        elif step.name == "send_bundles":
            flow.send(sender, receiver, f"{receiver}/{file_name('bundle', receiver)}")
        elif step.name == "send_receipts":
            outbox = flow.workspace(sender) / OUTBOX
            [receipt] = outbox.glob(f"coordinator/{sender}.receipt*.txt")
            flow.send(sender, receiver, receipt.relative_to(outbox).as_posix())
        # Any other transfer is a message, with no file.


def walk(flow: Flow, scenario: dict) -> Iterator[Step]:
    """Run the project's protocol, yielding each step once it is done.

    ``scenario`` describes the test data that synth makes. The caller may
    check and change the workspaces before the walk goes on.
    """
    for step in flow.protocol.steps:
        flow.say(f"{step.number}. {step.text}: {', '.join(step.people)}")
        if step.kind == "command":
            _command(flow, step, scenario)
        elif step.kind == "action":
            _action(flow, step)
        else:
            _transfer(flow, step)
        yield step
