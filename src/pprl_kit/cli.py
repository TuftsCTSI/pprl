"""Define the pprl command line, which is the boundary of what a user can reach.

Every command runs in the current folder and takes no folder argument.
init makes the current folder a workspace, and every other command runs
inside a workspace and reads only files in it:

- The commands on data read files by the fixed names their role uses.
- The commands on the project read the files the coordinator writes or
  saves, by fixed names. Only inspect takes a file's name.

The command functions take their folders as arguments. Only this layer
passes those arguments, and it always passes the workspace.

Every run in a workspace starts with ``_runs.in_workspace``.
"""

import argparse
import contextlib
import difflib
import sys
from typing import TYPE_CHECKING, Never

import argcomplete
import yaml
from colorama import Fore, Style

from . import _bundle, _pprl_file, _wording
from . import _messages as msg
from ._commands import COMMANDS as ROLE_COMMANDS
from ._commands import FILES, SITE
from ._commands import run as run_role_command
from ._config import run_command
from ._io import confined, display_name, validated_file_path, workspace
from ._messages import Kind, Label
from ._runs import guarded, in_workspace, prepare_terminal
from ._shared import (
    DISTRIBUTION,
    RELEASE,
    Member,
    Role,
    UserFacingError,
    owner_name,
    present,
)
from ._ui import (
    ValidationContext,
    colored,
    fail,
    finish_progress,
    info_block,
    progress,
    show,
    without_repeats,
)
from ._workspace import WorkspaceError, is_workspace
from ._workspace import read as read_workspace

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path

    from ._commands import Command, File
    from ._pprl_file import PprlFile
    from ._workspace import Marker

# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

# The commands on the project, which the coordinator runs. Each reads its
# config under a fixed name in the workspace, and takes no file argument:
# synth reads synth.yml, sweep reads sweep.yml, invite reads
# project.yml, bundles reads project.yml and the public keys, guides reads
# deployment.yml, and report reads the receipts.
PROJECT_COMMANDS = ("invite", "synth", "sweep", "bundles", "guides", "report")
SYNTH_CONFIG = "synth.yml"
SWEEP_CONFIG = "sweep.yml"
# The steps of synth's progress bar, with each step's share of the bar.
SYNTH_STEPS = ((msg.STEP_GENERATING, 90), (msg.STEP_WRITING_SITES, 10))
# The steps of sweep's progress bar. Sweep prepares first. Then, for each set
# of weights, it prepares again, hashes each site's records, and links them
# once for every threshold (see _sweep._planned). Each step's share of the bar is the
# number of pairs it compares, or the equivalent amount of time.
SWEEP_STEPS = ((msg.STEP_PREPARING, 1), (msg.STEP_LINKING, 99))
# Besides those and the commands on data, there are the
# commands on the workspace. init makes the current folder a workspace, or
# lists the files of an existing one.
_COMMANDS = (*ROLE_COMMANDS, *PROJECT_COMMANDS, "inspect", "init", "destroy")


def run_inspect(file_name: str) -> int:
    """Describe a file in the workspace.

    For a pprl file, show what kind it is, whose it is, its project, bundle
    set and release, when it was written, and each member's rows and
    columns. Also show a hash file's bits, and an invitation's settings. A
    key or a locked bundle is never shown, and an encrypted table shows only
    its name. For a CSV file, show its rows and
    columns. There is no way to turn a pprl file back into CSV. A pprl file
    is described whatever its project.

    The file's name is text the user supplied, and every message marks it
    that way, so that the log withholds it.
    """
    from ._inputs import check_input_csv  # noqa: PLC0415 (loads pandas)

    ctx = ValidationContext()
    try:
        path = validated_file_path(
            "file", Kind.INPUT, file_name, workspace(), supplied=True
        )
    except (FileNotFoundError, TypeError, ValueError) as e:
        return ctx.fail_once(Label.INSPECT_FILE, str(e))
    if _pprl_file.is_pprl_file(path):
        try:
            pprl_file = _pprl_file.read(
                path, check_release=False, lazy=True, supplied=True
            )
            lines = _described(display_name(path, supplied=True), pprl_file)
        except _pprl_file.PprlFileError as e:
            return ctx.fail_once(Label.INSPECT_FILE, str(e))
        finish_progress()
        info_block(lines)
        if pprl_file.header["kind"] in _SHOWN_SETTINGS:
            _show_settings(pprl_file.members.get(Member.SETTINGS) or {})
        return 0
    file_path, df = check_input_csv(
        ctx,
        (Label.INSPECT_FILE, Label.INSPECT_FILE),
        "file",
        Kind.INPUT,
        file_name,
        folder=workspace(),
        supplied=True,
    )
    if ctx.conclude():
        return 1
    # These are None only after a failure, which conclude has reported.
    df, file_path = present(df), present(file_path)
    finish_progress()
    labels = msg.INSPECT_LABELS
    info_block(
        [
            (labels["file"], display_name(file_path, supplied=True)),
            (labels["type"], msg.INSPECT_CSV),
            (labels["rows"], str(len(df))),
            (labels["columns"], _wording.supplied_list(df.columns)),
        ]
    )
    return 0


# The kinds of file whose settings inspect shows.
# A bundle is locked, so its settings are not shown.
_SHOWN_SETTINGS = ("invitation",)


def _show_settings(settings: dict) -> None:
    """Show a bundle's settings as YAML.

    The settings that control how a site hashes are withheld from the log.
    """
    show()
    for key, value in settings.items():
        text = yaml.safe_dump({key: value}, sort_keys=False, allow_unicode=True)
        for line in text.splitlines():
            show(_wording.supplied(line) if key in _bundle.HASHING_KEYS else line)


def _described(name: str, pprl_file: PprlFile) -> list[tuple[str, str]]:
    """List the (label, value) lines describing a pprl file.

    The file is read lazily (see ``_pprl_file.read``). Of its CSV members,
    only a hash file's first hash is read, to show its bits. Raise
    PprlFileError if that hash cannot be read.
    """
    header, labels = pprl_file.header, msg.INSPECT_LABELS
    lines = [
        (labels["file"], name),
        (labels["type"], msg.FILE_KINDS[header["kind"]]),
    ]
    if header["site"]:
        lines.append((labels["site"], header["site"]))
    lines.append((labels["project"], header["project"]))
    if header["bundle_set"] is not None:  # A key pair and an invitation have none.
        lines.append((labels["bundle_set"], header["bundle_set"]))
    lines += [
        (labels["release"], header["release"]),
        (labels["created"], _wording.when(header["created"])),
    ]
    for member in header["members"]:
        if member["type"] == "locked":
            lines.append((labels["member"], msg.INSPECT_LOCKED(name=member["name"])))
            continue
        if member["type"] != "csv":
            below = (
                header["kind"] in _SHOWN_SETTINGS and member["name"] == Member.SETTINGS
            )
            shown = (
                msg.INSPECT_SETTINGS(name=member["name"]) if below else member["name"]
            )
            lines.append((labels["member"], shown))
            continue
        lines.append(
            (
                labels["member"],
                msg.INSPECT_MEMBER(
                    name=member["name"],
                    rows=member["rows"],
                    columns=_wording.supplied_list(member["columns"]),
                ),
            )
        )
    hashes = pprl_file.member(Member.HASHES)
    if (
        header["kind"] == "hashes"
        and hashes is not None
        and hashes["type"] == "csv"
        and hashes["rows"]
    ):
        with contextlib.closing(pprl_file.chunks(Member.HASHES, 1)) as chunks:
            first = next(chunks)["hash"].iloc[0]
        # If the hash can't be read, the other lines still describe the file.
        from ._encoding import hash_bits  # noqa: PLC0415 (loads numpy)

        with contextlib.suppress(ValueError):
            bits = str(hash_bits(first))
            lines.append((labels["bits"], _wording.supplied(bits)))
    for entry in header["inputs"]:
        lines.append(
            (
                labels["input"],
                msg.INSPECT_INPUT(
                    kind=msg.FILE_KINDS[entry["kind"]],
                    site=f" ({entry['site']})" if entry["site"] else "",
                ),
            )
        )
    return lines


# ---------------------------------------------------------------------------
# Help and entry point
# ---------------------------------------------------------------------------


def _bright(text: str) -> str:
    return f"{Style.BRIGHT}{text}{Style.RESET_ALL}"


def _dim(text: str) -> str:
    return f"{Style.DIM}{text}{Style.RESET_ALL}"


def _name(text: str) -> str:
    """Show a command's or argument's name, in bright cyan."""
    return f"{Fore.CYAN + Style.BRIGHT}{text}{Style.RESET_ALL}"


def _cmd(name: str, desc: str, pad: int) -> str:
    """Format a command or argument with its description.

    The description starts ``pad`` columns after the start of the command.
    """
    padding = " " * (pad - len(name))
    return f"  {_name(name)}{padding}{desc}"


def _pad(names: Iterable[str]) -> int:
    """Return the column where descriptions start: 2 past the longest name."""
    return max(len(name) for name in names) + 2


def _format_command_help(
    title: str,
    details: list[tuple[str, str | list[str]]],
    arguments: list[tuple[str, str | None]],
) -> str:
    """Format one command's help in the style of the splash page.

    The help shows the command's title, its (label, value) details, and its
    arguments. A label that repeats the one above it is left out.
    """
    width = max(len(label) for label, _ in details)
    lines = ["", _bright(title), ""]
    labels = without_repeats([label for label, _ in details])
    for shown, (_, value) in zip(labels, details, strict=True):
        lines.append(f"  {shown:<{width}}  {value}")
    if arguments:
        pad = _pad(name for name, _ in arguments)
        lines += ["", _bright(msg.HELP_ARGUMENTS)]
        lines += [_cmd(name, description or "", pad) for name, description in arguments]
    lines.append("")
    return "\n".join(lines)


def _positionals(parser: argparse.ArgumentParser) -> list[argparse.Action]:
    actions = parser._actions  # noqa: SLF001 (argparse exposes them nowhere else)
    return [action for action in actions if not action.option_strings]


def _arguments_of(parser: argparse.ArgumentParser) -> list[tuple[str, str | None]]:
    """List a command's arguments, as (<name>, description)."""
    return [(f"<{action.dest}>", action.help) for action in _positionals(parser)]


def _usage_of(program: str, parser: argparse.ArgumentParser) -> str:
    """Show how a command is written, with its arguments in <angle brackets>.

    Optional arguments are also in [square brackets].
    """
    return " ".join(
        [
            program,
            *(
                f"[<{a.dest}>]" if a.nargs == "?" else f"<{a.dest}>"
                for a in _positionals(parser)
            ),
        ]
    )


def _here() -> Marker | None:
    """Read the current workspace's marker, or return None outside a workspace."""
    try:
        return read_workspace(workspace())
    except WorkspaceError:
        return None


def _read_help(file: File, role: str, site: str) -> str:
    """Name a file that a command of ``role`` reads, for its help.

    The file is named as it is in ``site``'s workspace: a file that the
    role writes to send is named where it is in the outbox.
    """
    if file.folder:
        return msg.HELP_READS["folder"](name=file.named(site))
    if file.sent_to == role and file.of_site:
        return msg.HELP_READS["each site"](name=file.named(msg.HELP_SOME_SITE))
    if file.sent_to and file.sent_to_role != role:
        return file.written(site)
    return file.named(site)


def _files_help(command: Command, site: str) -> tuple[str, str]:
    """List what a role's ``command`` reads and writes, for its help.

    Files are named as they are in ``site``'s workspace.
    """

    def kept(file: File) -> str:
        if file.folder:
            return msg.HELP_WRITES["folder"](name=file.named(site))
        return file.named(site)

    def sent(file: File) -> str:
        name = file.written(site)
        if file.folder:
            name = msg.HELP_WRITES["folder"](name=name)
        if file.sent_to == SITE:
            name = file.written(msg.HELP_SOME_SITE)
            return msg.HELP_WRITES["each site"](names=name)
        role = msg.SENT_TO[file.sent_to or ""]
        return msg.HELP_WRITES["sent"](names=name, role=role)

    written = [FILES[key] for key in command.writes]
    own = [kept(file) for file in written if not file.sent_to]
    writes = [sent(file) for file in written if file.sent_to]
    if own:
        writes.insert(0, msg.HELP_WRITES["kept"](names=_wording.listed_and(own)))
    reads = _wording.listed_and(
        _read_help(FILES[key], command.role, site) for key in command.reads
    )
    return reads, _wording.listed_and(writes)


def _command_help(name: str, parser: argparse.ArgumentParser) -> str:
    """Return the text for ``pprl <name> --help``.

    It says what the command does, how it is written, and the files it reads
    and writes, named as they are in this workspace.
    """
    labels = msg.HELP_LABELS
    usages = msg.HELP_USAGES.get(name) or (
        _usage_of(f"pprl {name}", parser) + msg.HELP_WHERE,
    )
    marker = _here()
    site = marker.site if marker and marker.site else msg.HELP_SOME_SITE
    if name in ROLE_COMMANDS:
        command = ROLE_COMMANDS[name]
        if command.role != Role.SITE:  # Its own files are named for its role.
            site = owner_name(command.role)
        reads, writes = _files_help(command, site)
    else:
        reads, writes = msg.HELP_FILES[name]
    return colored(
        _format_command_help(
            msg.HELP_COMMAND_TITLE(
                command=f"pprl {name}", description=msg.HELP_DESCRIPTIONS[name]
            ),
            [
                *((labels["usage"], usage) for usage in usages),
                (labels["reads"], reads),
                (labels["writes"], writes),
            ],
            _arguments_of(parser),
        )
    )


def _format_help() -> str:
    """Format pprl's help, which is the splash page.

    It lists every command on one line for each role that runs it, with the
    roles' commands lined up. The page is the same in any folder.
    """
    groups = msg.HELP_GROUPS
    width = max(len(role) for role, _ in groups)
    lines = ["", _bright(msg.HELP_TITLE(version=RELEASE)), ""]
    lines += [
        _bright(f"{role:<{width}}") + "  " + "  ".join(map(_name, commands))
        for role, commands in groups
    ]
    lines += ["", _dim(msg.HELP_FOOTER), ""]
    return colored("\n".join(lines))


def _example(command: str) -> str:
    """Show how a command is written, for messages about the command line."""
    return msg.HELP_EXAMPLES.get(command, msg.HELP_EXAMPLES["default"])(command=command)


class CommandLineError(UserFacingError):
    """Raised for a command line that pprl cannot run."""


class Parser(argparse.ArgumentParser):
    """An ArgumentParser whose errors are messages from the message catalog."""

    def parse(self, argv: list[str]) -> argparse.Namespace:
        """Parse the command line.

        Raise CommandLineError if the command line cannot run. The error
        names the command that was given.
        """
        args, extra = self.parse_known_args(argv)
        if extra:
            command = getattr(args, "command", None)
            raise CommandLineError(
                msg.EXTRA_ARGUMENTS(
                    command=" ".join(filter(None, (self.prog, command))),
                    extra=_wording.supplied(" ".join(extra)),
                    example=_example(command or self.prog),
                )
            )
        return args

    def error(self, message: str) -> Never:
        """Raise CommandLineError instead of printing usage and exiting."""
        # self.prog is "pprl", or for a subcommand's parser, e.g. "pprl hash".
        program, _, command = self.prog.partition(" ")
        example = _example(command or program)
        if message.startswith("the following arguments are required"):
            raise CommandLineError(
                msg.MISSING_ARGUMENTS(
                    command=self.prog,
                    missing=_wording.listed(
                        msg.ARGUMENT_NAMES.get(name.strip(), name.strip())
                        for name in message.split(":", 1)[1].split(",")
                    ),
                    example=example,
                )
            )
        raise CommandLineError(
            msg.COMMAND_LINE_PROBLEM(detail=_wording.supplied(message))
        )


def _build_parser() -> Parser:
    parser = Parser(prog="pprl", add_help=True)
    parser.format_help = _format_help
    parser.add_argument(
        "--version", action="version", version=f"{DISTRIBUTION} {RELEASE}"
    )
    subparsers = parser.add_subparsers(dest="command")
    commands = {name: subparsers.add_parser(name) for name in _COMMANDS}
    commands["inspect"].add_argument("file", help=msg.HELP_INSPECT_ARGUMENT)
    for name, command in commands.items():
        command.format_help = lambda name=name, command=command: _command_help(
            name, command
        )
    return parser


# The commands that run outside a workspace and are not logged. init makes
# the folder a workspace, or lists its files if it already is one.
# destroy's receipt serves as its log.
_OUTSIDE = ("init", "destroy")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the pprl command line ``argv`` and return the exit code.

    If ``argv`` is not given, use the program's own command line.

    Some command lines run outside a workspace and are not logged: help, the
    version, pprl on its own, the _OUTSIDE commands, and an unknown command
    typed outside a workspace. Every other command runs in the workspace it
    is typed in (see ``in_workspace``). It is logged under its command line
    (see ``command_line``). Only the role commands read the bundle, so the
    rest run in a workspace whose bundle has not arrived yet.
    """
    prepare_terminal()
    words = sys.argv[1:] if argv is None else list(argv)
    with confined():
        return guarded(lambda: _main(words))


def _main(argv: list[str]) -> int:
    """Run the pprl command line ``argv`` (see ``main``)."""
    parser = _build_parser()
    argcomplete.autocomplete(parser)
    logged = command_line(parser.prog, argv, _COMMANDS)

    def parsed(marker: Marker | None, bundle: dict | None) -> int:
        return _parse_and_run(parser, argv, marker, bundle, logged)

    if (
        not argv
        or argv[0] in _OUTSIDE
        or any(a in _OPTIONS for a in argv)
        or _unknown_outside(argv[0])
    ):
        return parsed(None, None)
    return in_workspace(
        logged,
        parsed,
        argv[0] if argv[0] in _COMMANDS else None,
        needs_bundle=argv[0] in ROLE_COMMANDS,
    )


# The options a command line may have. The log shows them as typed.
_OPTIONS = ("-h", "--help", "--version")


def command_line(program: str, argv: Sequence[str], commands: Iterable[str]) -> str:
    """Write a command line the way the log's header shows it.

    The program name, and each word that is one of ``commands`` or _OPTIONS,
    are shown as they are. Any other word (such as a folder or file name) is
    text the user supplied, and is withheld from the log.
    >>> _wording.logged(command_line("pprl", ["inspect", "notes.csv"], ["inspect"]))
    'pprl inspect <withheld>'
    """
    words = [
        word if word in commands or word in _OPTIONS else _wording.supplied(word)
        for word in argv
    ]
    return " ".join([program, *words])


def _unknown_outside(command: str) -> bool:
    """Tell whether ``command`` is unknown and was typed outside a workspace.

    Such a command is refused as unknown, rather than as outside a workspace.
    """
    return (
        command not in _COMMANDS
        and not command.startswith("-")
        and not is_workspace(workspace())
    )


def _parse_and_run(
    parser: Parser,
    argv: list[str],
    marker: Marker | None,
    bundle: dict | None,
    logged: str,
) -> int:
    """Parse the command line, run its command (see ``main``), return the exit code."""
    if argv and not argv[0].startswith("-") and argv[0] not in _COMMANDS:
        return fail(_unknown_command(parser.prog, argv[0]))
    try:
        args = parser.parse(argv)
    except CommandLineError as e:
        return fail(str(e))
    except SystemExit as e:  # --help and --version exit with code 0
        if e.code == 0:
            raise
        return 1
    if not args.command:
        print(parser.format_help())  # noqa: T201 (the help, as --help shows it)
        return 1
    return _run(args, marker, bundle, logged)


def _unknown_command(program: str, command: str) -> str:
    """Refuse ``command``, which is not a command, naming the nearest one if any.

    >>> "Did you mean pprl hash?" in _unknown_command("pprl", "hahs")
    True
    """
    near = difflib.get_close_matches(command.lower(), _COMMANDS, n=1)
    shown = _wording.supplied(command)
    if near:
        return msg.UNKNOWN_COMMAND_NEAR(program=program, command=shown, near=near[0])
    return msg.UNKNOWN_COMMAND(program=program, command=shown)


def _run(
    args: argparse.Namespace,
    marker: Marker | None,
    bundle: dict | None,
    command_line: str,
) -> int:
    """Run the pprl command named by the parsed arguments; return the exit code."""
    if args.command in ROLE_COMMANDS:
        if marker is None:  # Never: main runs this only in a workspace.
            raise AssertionError
        return run_role_command(args.command, marker, bundle, workspace())
    if args.command in PROJECT_COMMANDS:
        if marker is None:  # Never: main runs this only in a workspace.
            raise AssertionError
        # The coordinator writes the project's settings, so a problem with
        # them comes with the coordinator's fix.
        with _wording.for_settings_writer():
            return _run_project_command(args, marker, workspace())
    if args.command == "inspect":
        with progress("inspect", ((msg.STEP_READING_FILE, 1),)):
            return run_inspect(args.file)
    if args.command == "destroy":
        from . import _destroy  # noqa: PLC0415 (loaded only when it runs)

        return _destroy.destroy()
    from . import _init  # noqa: PLC0415 (loaded only when it runs)

    if is_workspace(workspace()):
        with progress("init", ((msg.STEP_READING_WORKSPACE, 1),)):
            return _init.show_files(command_line)
    with progress("init", ((msg.STEP_CREATING_WORKSPACE, 1),)):
        return _init.init(command_line)


def _run_project_command(args: argparse.Namespace, marker: Marker, folder: Path) -> int:
    """Run the project command named by the parsed arguments.

    It runs in the workspace ``folder``, whose marker is ``marker``. Return
    the exit code.
    """
    if args.command == "synth":
        with progress("synth", SYNTH_STEPS):
            from .synth import synthesize  # noqa: PLC0415 (loads mimesis)

            return run_command(
                synthesize,
                {
                    "scenario": SYNTH_CONFIG,
                    "data_folder": folder,
                    "output_folder": folder,
                },
            )
    if args.command == "sweep":
        with progress("sweep", SWEEP_STEPS):
            from . import _sweep  # noqa: PLC0415 (loads pandas)

            return run_command(_sweep.sweep, {"config_path": SWEEP_CONFIG})
    if args.command == "invite":
        with progress("invite", ((msg.STEP_WRITING_INVITATIONS, 1),)):
            from . import _project  # noqa: PLC0415 (loads pandas)

            return run_command(
                _project.write_invitations, {"marker": marker, "folder": folder}
            )
    if args.command == "bundles":
        with progress("bundles", ((msg.STEP_WRITING_BUNDLES, 1),)):
            from . import _project  # noqa: PLC0415 (loads pandas)

            return run_command(
                _project.write_bundles, {"marker": marker, "folder": folder}
            )
    if args.command == "report":
        with progress("report", ((msg.STEP_WRITING_REPORT, 1),)):
            from . import _report  # noqa: PLC0415 (loads pandas)

            return run_command(
                _report.write_report, {"marker": marker, "folder": folder}
            )
    with progress("guides", ((msg.STEP_WRITING_GUIDES, 1),)):
        from . import _guides  # noqa: PLC0415 (loads pandas)

        return run_command(_guides.write_guides, {"folder": folder})
