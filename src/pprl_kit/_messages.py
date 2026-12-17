"""Hold every message that pprl can show a user, in one place.

pprl says what it is doing, what it did, and what is wrong. It says each
fact once, and repeats no instruction that the guide already gives. A
problem has a ``text`` (what is wrong) and a ``fix`` (what to do). A result
(an ``[OK]`` line) has no fix.

Rules for every message:

* No patient information. Never show a value from a patient, hash, linkage
  or site data file. Instead, name the file, the column and the study_id
  (study_ids are made by pprl clean, for the study only). Identify rows of
  a file the site exported by their row number, never by the site's own
  id. Counts, column names, site names and measurements (such as the
  secret check's agreement) are fine.
* Never show the secret or a key.
* Name files as they are inside the workspace (``site_a/patients.csv``),
  never by a full path.
* Write settings in backticks (`threshold`), as in the config file.
* Write a count with its noun as the placeholder's format,
  ``{count:row(s)}``, so that no message shows "row(s)" to a user.

Every template (text with {placeholders}) is a ``Message``, which is called
with values for its placeholders. Text with no placeholders is a plain
string. The wording module fills in the templates.

A generated document lists every message, so the wording can be reviewed
there.
"""

from ._wording import ESCALATES, SETTINGS, Message, begin_section

# Whose workspace it is, for each role except a site.
_OWNERS = {
    "coordinator": "the coordinator",
    "link": "the link agent",
    "merge": "the merge agent",
    "recipient": "the recipient",
}


def owner(role: str, site: str | None = None) -> str:
    """Say whose workspace it is, for use in a sentence.

    A site with no name given is "a site participant".

    >>> owner("site", "site_a"), owner("site"), owner("link")
    ('the site_a participant', 'a site participant', 'the link agent')
    """
    if role == "site":
        return f"the {site} participant" if site else "a site participant"
    return _OWNERS[role]


# ---------------------------------------------------------------------------
begin_section("Results and summaries")
# ---------------------------------------------------------------------------

NOTHING_WRITTEN = Message(
    "Nothing was written.",
)
WROTE_HASHES = Message("Wrote the hashes from {site} to {output}.")
WROTE_LINKAGES = Message("Wrote each site's linkage file: {names}.")
# Link deletes every site's hashes once its outputs are written.
DELETED_HASHES = Message("Deleted every site's hashes from the workspace: {names}.")
HASHES_LEFT = Message(
    "Could not delete {names}, which hold a site's hashes.",
    "Close any program that has them open, and delete them permanently.",
)
# Findings about a linkage, which link writes into the linkage summary for the
# coordinator, who weighs them. They are informational only and have no fix.
LINK_MOST = Message(
    "{first} and {second} linked {share:.0%} of the records of {smaller}, the "
    "smaller site. This can be right, if nearly every patient of one site is the "
    "other's too.",
)
LINK_MANY_FALSE = Message(
    "{first} and {second}: roughly {share:.0%} of the linked pairs may be false, from "
    "the records with two or more candidates.",
)
LINK_MOSTLY_FALSE = Message(
    "{first} and {second}: about half or more of the linked pairs may be false, from "
    "the records with two or more candidates.",
)
LINK_MOSTLY_WEAK = Message(
    "{first} and {second}: {share:.0%} of the linked pairs scored just above the "
    "threshold.",
)
NOTHING_LINKED_PAIR = Message("{first} and {second}: no records linked.")
LINK_SECRET_UNCONFIRMED = Message(
    "{first} and {second}: how often each bit is set does not agree (correlation "
    "{correlation:.2f}). The sites may have hashed with different secrets, or the "
    "project's `record_salt` or `xor_folds` may have lowered the correlation.",
)
SELECT_TABLE_REPORT = Message("{table}: kept {kept:,} of {rows:row(s)}.")
SELECT_RULE_REPORT = Message("Left out {count:row(s)}: {rule}.")
SELECT_CENSORED = Message("Emptied {columns} in every row kept.")
WROTE_SELECTED = Message("Wrote the selected tables to {output}.")
CLEAN_NOT_SELECTED = Message(
    "Left out {count:row(s)} of {name}, whose {id} is in none of the selected tables.",
)
WROTE_CLEANED = Message(
    "Wrote {output}, with a new study_id in place of each {id}.",
)
# What merge decided, by table and then by column.
MERGE_SITE_ORDER = Message(
    "Where the sites' values tie, the first site's is kept, in this order: {sites}."
)
MERGE_TABLE_REPORT = Message(
    "{table}: {rows_in:row(s)} from the sites, merged into {rows_out:row(s)}."
)
MERGE_COLUMN_REPORT = Message(
    "{column}: {conflicts:merged row(s)} where the sites differed{how}; "
    "{changed:site value(s)} not kept; {empty:merged row(s)} with no value."
)
# What decided a column's value where the sites differed, shown in brackets.
MERGE_DECIDED = Message("{count:,} by {criterion}")
MERGE_BY_STRATEGY = Message("{strategy} on {column}")
MERGE_BY_SITES = "the order of the sites"
MERGE_TETHERED = Message("each from the row its {lead} came from")
# A check of merge's own counts. Only a fault in pprl can make it fail.
MERGE_INCONSISTENT = Message(
    "pprl's own check of the merged {table} failed: {check}. Nothing was written.",
    kind=ESCALATES,
)
MERGE_CHECKS = {
    "key": Message("two of its rows have the same primary key"),
    "rows": Message("it has more rows than the sites gave"),
    "conflicts": Message("{column} has more rows where the sites differed than rows"),
    "changed": Message("{column} has more values not kept than it can have"),
    "empty": Message("{column} has more rows with no value than rows"),
    "decided": Message(
        "what decided {column} does not add up to its rows where the sites differed"
    ),
}
WROTE_MERGED = Message(
    "Wrote the merged tables, locked to the recipient's public key, to {name}."
)
WROTE_DATASET = Message(
    "Wrote the dataset to the folder {output}: {individuals:individual(s)} at "
    "{sites:site(s)}.",
)
SWEPT = Message("Linked at {count:threshold(s)}.")
SWEPT_TO_FILE = Message("Linked at {count:threshold(s)}. Wrote {output}.")

# ---------------------------------------------------------------------------
begin_section("Command line")
# ---------------------------------------------------------------------------

UNKNOWN_COMMAND = Message(
    "{program} {command} is not a command.",
    "Run {program} on its own to see every command.",
)
# An unknown command that is close to one of pprl's, such as a typo.
UNKNOWN_COMMAND_NEAR = Message(
    "{program} {command} is not a command.",
    "Did you mean {program} {near}? Otherwise, run {program} on its own to see "
    "every command.",
)
MISSING_ARGUMENTS = Message(
    "{command} needs {missing} on the command line.",
    "Write it as {example}.",
)
EXTRA_ARGUMENTS = Message(
    "{command} was given more than it reads: {extra}.",
    "Write it as {example}.",
)
COMMAND_LINE_PROBLEM = Message(
    "pprl could not read the command line ({detail}).",
    "Run pprl on its own to see every command.",
)
OUT_OF_MEMORY = Message(
    "pprl stopped: the computer ran out of memory. Nothing it was writing was kept.",
    "Close other programs, then run the command again.",
)
# The system stops a process without saying why, most often to free memory.
WORKER_STOPPED = Message(
    "pprl stopped: the system ended one of its processes, probably because the "
    "computer ran out of memory. Nothing it was writing was kept.",
    "Close other programs, then run the command again.",
    kind=ESCALATES,
)
DISK_FULL = Message(
    "pprl stopped: the drive is full. Nothing it was writing was kept.",
    "Free some space, then run the command again.",
)
UNEXPECTED = Message(
    "pprl stopped because of an unexpected problem: {kind} in {place} "
    "(incident {code}, pprl-kit {version}). Nothing it was writing was kept.",
    kind=ESCALATES,
)
# A crash while no log is open: the message itself says what the log would.
UNEXPECTED_UNLOGGED = Message(
    "pprl stopped because of an unexpected problem (incident {code}, pprl-kit "
    "{version}): {trace}.",
    "Send this message to the coordinator over a secure channel.",
)

# ---------------------------------------------------------------------------
begin_section("Workspace")
# ---------------------------------------------------------------------------


NOT_A_WORKSPACE = Message(
    "This folder is not a pprl workspace.",
    "Open a terminal in your workspace folder, or run pprl init in a new folder "
    "holding your bundle.",
)
MARKER_DAMAGED = Message(
    "pprl-workspace.yml in this folder is damaged.",
    kind=ESCALATES,
)
WORKSPACE_OTHER_RELEASE = Message(
    "This workspace uses pprl-kit {release}, but this is pprl-kit {version}.",
    "Install the release your guide names.",
)

# ---------------------------------------------------------------------------
begin_section("Creating a workspace (pprl init)")
# ---------------------------------------------------------------------------

INIT_NO_INVITATION = Message(
    "This folder holds no invitation and no project.yml.",
    "Put your invitation here, then run pprl init again.",
)
INIT_BUNDLE_FIRST = Message(
    "This folder holds a bundle but no invitation, and a workspace is made "
    "from an invitation.",
    "Put your invitation here in place of the bundle, then run pprl init "
    "again. Save the bundle in the workspace once it is made.",
)
INIT_SEVERAL_INVITATIONS = Message(
    "This folder holds {count:invitation(s)}, and pprl cannot tell which is "
    "yours: {names}.",
    "Remove every invitation but yours, then run pprl init again.",
)
INIT_INVITATION_UNUSABLE = Message(
    "{name} cannot be used: {reason}.",
    "Download it again, or install the release your guide names.",
)
INIT_CREATED = Message("Created the workspace for {owner} in {project}:")
INIT_COORDINATOR_CREATED = Message(
    "Created the workspace for {owner}, for a new project:"
)
# pprl init in an existing workspace lists the same files, each with its status.
INIT_HERE = Message("This folder is the workspace for {owner}:")
# Each file that init makes: its status, then what it is.
INIT_FILE = Message("{status}: {what}")
INIT_STATUS = {
    "created": Message("created"),
    "kept": Message("kept"),
    "renamed": Message("renamed from {name}"),
    "here": Message("already here"),
}
INIT_WHAT = {
    "invitation": "says whose workspace this is, and for which project",
    "marker": "marks this folder as a pprl workspace",
    "log": "a record of each run, in plain text",
    "private_key": "your private key, which never leaves this folder",
    "public_key": "your public key, for the coordinator",
}

# ---------------------------------------------------------------------------
begin_section("Destroying a workspace (pprl destroy)")
# ---------------------------------------------------------------------------

DESTROY_HOLDS = Message(
    "This folder, {folder}, the workspace for {owner}, holds {count:file(s)}, "
    "{size} in all:"
)
# Notes on anything unusual about the workspace being destroyed. They are
# shown, and so also recorded in the receipt.
DESTROY_NOTE_MARKER = (
    "pprl-workspace.yml in this folder is damaged, so whose workspace it is "
    "is not known."
)
DESTROY_UNKNOWN_OWNER = "an unknown role"
DESTROY_NOTE_RELEASE = Message(
    "This workspace was created with pprl-kit {release}; this is pprl-kit {version}."
)
# Who receives what each role sends.
SENT_TO = {
    "link": "the link agent",
    "merge": "the merge agent",
    "recipient": "the recipient",
    "coordinator": "the coordinator",
}
DESTROY_PROMPT = 'To delete these files, type "yes": '
DESTROY_YES = "yes"
DESTROYED = Message("Deleted the workspace's files.")
DESTROY_RECEIPT_FAILED = Message(
    "Nothing was deleted: pprl could not write its receipt in this folder.",
    "Check that you can create files in this folder, then run pprl destroy again.",
)
DESTROY_INCOMPLETE = Message(
    "{count:file(s)} in this folder could not be deleted, and are left:",
    "Close any program that has one of them open, then run pprl destroy again.",
)
DESTROY_RECEIPT_NAME = Message("{owner}.receipt{suffix}.txt")
# The owner in a receipt's name when the marker cannot be read.
DESTROY_NO_OWNER = "workspace"
DESTROY_RECEIPT = Message("Wrote the receipt {name}.")
DESTROY_KEPT_REPORT = Message("Kept the final report, {name}.")
# The receipt holds this run's record, then the workspace's log.
DESTROY_RECEIPT_UNFINISHED = (
    "pprl destroy began deleting the workspace, and had not finished when "
    "this receipt was written."
)
DESTROY_RECEIPT_LOG = "The workspace's log, as it was before it was deleted:"
DESTROY_RECEIPT_NO_LOG = "The workspace had no log."
DESTROY_DECLINED = Message(
    "Nothing was deleted.",
    'To delete them, run pprl destroy again, and type "yes".',
)
DESTROY_NOT_A_WORKSPACE = Message(
    "This folder is not a pprl workspace, so nothing was deleted.",
    "Open a terminal in your workspace folder, and run pprl destroy there.",
)


# ---------------------------------------------------------------------------
begin_section("Bundles")
# ---------------------------------------------------------------------------

PROJECT_NAME_INVALID = Message(
    "`name` should be the project's name, such as Study 2026, but is {value}.",
    "Write the project's name after `name:` in project.yml.",
)
SITES_NOT_LIST = Message(
    "`sites` should list 2 or more site names, but is {value}.",
    "Write them as a list, such as `sites: [site_a, site_b]`; the first is "
    "the one whose values merge prefers.",
)
# What is wrong with the names of sites or tables, which become part of paths.
NAMES_NOT_TEXT = Message(
    "A {what} name should be text, which these are not: {names}.",
    'Write each name in quotes, such as "1".',
    kind=SETTINGS,
)
NAMES_BAD_CHARACTERS = Message(
    "A {what} name may contain only the letters A to Z (in either case), digits "
    "and underscores, which rules out: {names}.",
    "Use a name such as {example}.",
    kind=SETTINGS,
)
NAMES_TOO_LONG = Message(
    "A {what} name may have at most {longest} characters, which rules out: {names}.",
    "Shorten each name.",
    kind=SETTINGS,
)
NAMES_OF_DEVICES = Message(
    "Windows keeps some names for devices, and allows no file to have them, "
    "which rules out these {what} names: {names}.",
    "Use a name such as {example}.",
    kind=SETTINGS,
)
NAMES_OF_ROLES = Message(
    "A {what} may not have the name of a role, since its files would be named as "
    "the role's: {names}.",
    "Use any name but {taken}.",
    kind=SETTINGS,
)
NAMES_REPEATED = Message(
    "More than one {what} has the same name, ignoring upper and lower case: {names}.",
    "Give each {what} a name of its own, and list it once.",
    kind=SETTINGS,
)
# What pprl says about a file or folder it would otherwise overwrite.
_EXISTS = "{name} already exists, and pprl never replaces a file or folder."
INVITATION_EXISTS = Message(
    _EXISTS,
    "To write new invitations, first delete every earlier one.",
)
WROTE_INVITATIONS = Message("Wrote {names}.")
BUNDLE_EXISTS = Message(
    _EXISTS,
    "To write new bundles, first delete every earlier one.",
)
WROTE_BUNDLES = Message(
    "Wrote {names}, each signed, and locked to its owner's public key, with "
    "one new secret in each site's."
)
KEY_NOT_SIGNING = Message(
    "{name} holds no signing key, so it is not the merge agent's public key.",
    "Save the public key that the merge agent sent you as {name}, in place of "
    "this file.",
)

# Why a bundle can't be used, as a phrase for a message about that bundle.
BUNDLE_REASONS = {
    "not a bundle": Message("it is not a pprl bundle"),
    "not an invitation": Message("it is not a pprl invitation"),
    "release": Message("it is for pprl-kit {release}, but this is pprl-kit {version}"),
    "other workspace": Message(
        "it is for another project, role or site than this workspace"
    ),
    "missing": Message("it is not in the workspace"),
}
_PUT_BUNDLE_BACK = (
    "Put the copy you received back in this folder, unchanged, or ask the "
    "coordinator to send it again."
)
BUNDLE_MISSING = Message(
    "The bundle {name} is not in this workspace.",
    "Save the bundle that the coordinator sent you in this folder, unchanged.",
)
BUNDLE_NOT_SIGNED = Message(
    "{name} was not signed by the coordinator who sent this workspace's "
    "invitation, or has changed since it was signed.",
    "Ask the coordinator whether they sent it, and to send it again. If they "
    "have sent you a new invitation, make a new workspace from it.",
)
BUNDLE_OTHER_KEY = Message(
    "{name} was not locked to this workspace's public key.",
    "Send outbox/coordinator/{owner}.public_key.pprl to the coordinator by "
    "encrypted email, and ask for a new bundle.",
)
PRIVATE_KEY_MISSING = Message(
    "The private key {name} is not in this workspace, so the bundle cannot be opened.",
    "Put the private key back if it was moved. If it was deleted, make a new "
    "workspace from your invitation, and send its public key to the "
    "coordinator for a new bundle.",
)
BUNDLE_UNUSABLE = Message(
    "The bundle {name} cannot be used: {reason}.",
    _PUT_BUNDLE_BACK,
)
# A command whose bundle lacks a setting it needs, such as pprl link run in
# a site's workspace.
SETTING_MISSING = Message(
    "{command} needs the setting `{setting}`, which the bundle {name} does not have.",
    "Run {command} in a workspace whose bundle has it.",
)
SETTING_NO_BUNDLE = Message(
    "{command} needs the setting `{setting}`, and this workspace has no bundle.",
    "Run {command} in a workspace whose bundle has it.",
)

# ---------------------------------------------------------------------------
begin_section("Guides")
# ---------------------------------------------------------------------------

CONTACTS_INVALID = Message(
    "`contacts` should give the name and email address of one person for each "
    "of {keys}, but {problem}.",
    "Write one line for each, such as "
    "`site_a: {{name: Ana Example, email: ana@example.org}}`.",
)
# What is wrong with `contacts`, as the ending of CONTACTS_INVALID.
CONTACTS_PROBLEMS = {
    "not contacts": Message("it is {value}"),
    "missing": Message("{keys} is missing"),
    "unknown": Message("it also has {keys}"),
    "invalid": Message("{keys} has no valid name and email address"),
}
WHEEL_INVALID = Message(
    "`wheel` should be the https address of a pprl-kit wheel, optionally ending "
    "in #sha256= and the wheel's 64-character SHA-256, but is {value}.",
    "Leave `wheel` out to install pprl-kit {release} from PyPI, or give the "
    "address your sites install from.",
)
GUIDE_EXISTS = Message(
    _EXISTS,
    "To write them again, first delete every earlier guide.",
)
WROTE_GUIDES = Message(
    "Wrote {guides}, and {own}.",
)

# ---------------------------------------------------------------------------
begin_section("The final report")
# ---------------------------------------------------------------------------

# pprl report writes the final report from the receipts the coordinator saved.
REPORT_EXISTS = Message(
    _EXISTS,
    "To write it again, first delete the earlier report.",
)
WROTE_REPORT = Message("Wrote the final report, {name}.")
# The words the report fills in around its counts. Its other words are in
# its template, templates/report.typ.
REPORT_TITLE = Message("{project}: final report")
REPORT_NONE = "none"
REPORT_MASKED = Message(
    "{count:,} ({small:,} from 1 to {limit}, {derived:,} by subtraction)"
)
# Why a receipt the coordinator saved was not used.
REPORT_UNUSED = {
    "other project": Message("{owner}, from another project or bundle set"),
    "other workspace": Message(
        "{owner}, from a workspace whose key is not the public key saved here"
    ),
    "other release": Message("{owner}, written by another release of pprl-kit"),
}
REPORT_WHOLE_TABLE = "all"
REPORT_TOTAL = "Total"
REPORT_AT_SITES = Message("{count:site(s)}")
REPORT_RULE = Message("{table} {n}, {rule}")
REPORT_SECRET = {"same": "yes", "other": "not confirmed", "unchecked": "not checked"}
REPORT_MOSTLY_FALSE_PAIRS = "half or more"
REPORT_RARE_COMBINATIONS = Message(
    "Combinations of sites shared by {limit} or fewer linked patients: "
    "{combinations}, holding {groups} patients."
)
# Why patients are not hashed, by the keys of clean's count of them.
REPORT_NOT_HASHED = {
    "no_row": "No row in the patient file",
    "no_identifiers": "No identifying value",
    "missing_required": "No value in a required field",
}
REPORT_TIMES = {
    "guides": "Guides written",
    "bundles": "Bundles written",
    "hash": "Hashes written",
    "link": "Linkage files written",
    "pack": "Tables packed",
    "merge": "Merged dataset written",
    "unpack": "Merged dataset unpacked",
    "destroy": "Workspace destroyed",
}
REPORT_SECONDS = Message("{seconds} s")
REPORT_MINUTES = Message("{minutes} min {seconds} s")
REPORT_SOURCES = {
    "pypi": "release, from PyPI",
    "release wheel": "release, from GitHub",
    "remote wheel": "another wheel",
    "local wheel": "a wheel on the computer",
    "git": "git",
    "editable": "source code, editable",
    "source": "source code",
    "other index": "another package index",
    "index": "a package index",
}
REPORT_UNKNOWN = "unknown"
REPORT_PACKAGES_SAME = "the same for every role."
REPORT_PACKAGES_DIFFER = Message("different for {roles}.")

# ---------------------------------------------------------------------------
begin_section("Run log")
# ---------------------------------------------------------------------------

# Each run is one section of the workspace's log (such as site_a.log): a
# header, what the terminal showed, and a footer. A section without a
# footer means the run was killed.
LOG_HEADER = Message("===== {time} · pprl-kit {version} · {role} · {command} =====")
LOG_SYSTEM = Message("{system} · Python {python}")
LOG_FOOTER = Message("----- exit code {code} -----")
# Who a workspace is for, as the header says it.
LOG_ROLES = {
    "coordinator": Message("coordinator"),
    "site": Message("{site}"),
    "link": Message("link agent"),
    "merge": Message("merge agent"),
    "recipient": Message("recipient"),
}

LOG_OPEN_FAILED = Message(
    "pprl could not open its log file, {log} ({reason}). Nothing was done.",
    "Check that you can create and change files in this folder, then run the "
    "command again.",
)
LOG_WRITE_FAILED = Message(
    "pprl stopped because it could not write to its log file, {log} ({reason}). "
    "Nothing it was writing was kept.",
    "Free some space, or reconnect the drive, then run the command again.",
)
# Why a log file could not be used, by kind of error. The error's own text is
# never used, because it can quote paths.
LOG_REASONS = {
    "full": "the disk is full",
    "read-only": "the drive is read-only",
    "in use": "the file is open in another program",
    "permission": "permission denied",
    "folder": "it is a folder",
    "unreachable": "the drive could not be reached",
    "outside": "it is a link out of the workspace",
    "other": "the file could not be used",
}
# Shown at once in a terminal while pprl loads, and erased before anything else.
STARTING = Message("Starting pprl...")
INTERRUPTED = Message(
    "pprl was stopped (Ctrl+C). Nothing it was writing was kept.",
    "Run it again when you are ready.",
)
LIBRARY_WARNING = Message(
    "A library pprl uses gave a warning ({kind}, in {place}). The run went on, "
    "and the warning is in your log.",
)

# ---------------------------------------------------------------------------
begin_section("Run log: [INFO] lines (logged, never shown)")
# ---------------------------------------------------------------------------

# The log's [INFO] lines, for troubleshooting. They are written to the
# log only, never shown, each after this tag. They hold measurements,
# versions, and names that pprl and the bundle give things. They never hold
# text the user supplied or anything from a data file.
INFO_TAG = "[INFO]"
INFO_INSTALL = Message("installed: {how}")
# How pprl was installed.
INSTALL_KINDS = {
    "uv tool": Message("with uv tool install"),
    "uv": Message("with uv"),
    "pip": Message("with pip"),
    "other": Message("with {installer}"),
    "unknown": Message("by an unknown installer"),
}
INSTALL_SOURCES = {
    "pypi": Message("from PyPI"),
    "release wheel": Message("from the release's wheel, {wheel}, on GitHub"),
    "remote wheel": Message("from the wheel {wheel}, at {host}"),
    "local wheel": Message("from the wheel {wheel}, on this computer"),
    "git": Message("from git, at commit {commit}"),
    "editable": Message("from source, editable"),
    "source": Message("from source"),
    "other index": Message("from the package index at {host}"),
    "index": Message("from a package index"),
}
INFO_PACKAGES = Message("packages: {packages}")
INFO_COMPUTER = Message("computer: {cpus:CPU(s)} · {memory} memory")
INFO_INPUT_CSV = Message(
    "read {name}: {size} · {rows:row(s)} · {columns:column(s)} · {encoding} · "
    "{endings} line endings"
)
INFO_INPUT_PPRL = Message(
    "read {name}: {size} · {kind} · pprl-kit {release} · file {id} · bundle set "
    "{bundle_set} · {members}{inputs}"
)
INFO_MEMBER = Message("{name} {rows:row(s)} × {columns:column(s)}")
INFO_FROM = Message(" · made from {files}")
INFO_FROM_FILE = Message("{kind} {id}")
INFO_CRASH = Message("crash {code}: {trace}")
INFO_INTERRUPTED = Message("interrupted: {trace}")
# A crash's trace: its error, then each error being handled when it was raised.
CRASH_ERROR = Message("{kind} at {places}")
CRASH_PLACE = Message("{module}, line {line}, in {function}")
CRASH_HANDLING = " · raised while handling "
INFO_OTHER_BUNDLES = Message("other bundles here: {names}")
# The data line that ends every run's record: a JSON object (see _facts).
INFO_FACTS = Message("facts: {data}")
INFO_UNKNOWN = "unknown"
ENCODINGS = {
    "utf-8": "UTF-8",
    "utf-8-sig": "UTF-8 with a byte-order mark",
}
LINE_ENDINGS = {
    "\r\n": "Windows",
    "\n": "Unix",
    "\r": "classic Mac",
    "mixed": "mixed",
    "none": "no",
}

# ---------------------------------------------------------------------------
begin_section("Config files")
# ---------------------------------------------------------------------------

_USE_GIVEN_CONFIG = (
    "Write each setting on a line of its own, as its name, a colon and its "
    "value, such as `threshold: 0.80`."
)

CONFIG_NOT_FOUND = Message(
    "Cannot find the config file {name} in this workspace.",
    "Put it in this workspace, with exactly that name.",
    kind=SETTINGS,
)
CONFIG_EMPTY = Message(
    "The config file {name} is empty.", _USE_GIVEN_CONFIG, kind=SETTINGS
)
CONFIG_NOT_YAML = Message(
    "The config file {name} cannot be read: its layout is wrong near line "
    "{line}, column {column}.",
    "Correct that line; each setting is one line, such as `threshold: 0.80`.",
    kind=SETTINGS,
)
CONFIG_KEY_REPEATED = Message(
    "The config file {name} cannot be read: line {line} gives a setting that "
    "line {first} already gives.",
    "Keep only one of them.",
    kind=SETTINGS,
)
CONFIG_NOT_MAPPING = Message(
    "The config file {name} does not hold settings.",
    _USE_GIVEN_CONFIG,
    kind=SETTINGS,
)
CONFIG_UNKNOWN_KEYS = Message(
    "The config file {name} has the {keys:setting(s)}, which this command does "
    "not read.",
    "Remove them, or correct their spelling. The settings it reads are: {allowed}.",
    kind=SETTINGS,
)
CONFIG_RESERVED_KEYS = Message(
    "The config file {name} sets {keys}, which only pprl itself may set.",
    "Remove those lines from {name}.",
    kind=SETTINGS,
)
CONFIG_MISSING_KEY = Message(
    "The config file has no `{key}` setting.",
    "Add `{key}:`.",
    kind=SETTINGS,
)
CONFIG_KEY_NOT_A_NAME = Message(
    "`{key}` should be one file name, but is {value}.",
    "Write a single file name, such as `{key}: site_a.csv`.",
    kind=SETTINGS,
)
CONFIG_NOT_TRUE_FALSE = Message(
    "`{key}` should be true or false, but is {value}.",
    "Write `{key}: true` or `{key}: false`.",
    kind=SETTINGS,
)

# ---------------------------------------------------------------------------
begin_section("Files and folders")
# ---------------------------------------------------------------------------

NAME_OUTSIDE = Message(
    "{what} is outside the workspace ({name}), and pprl reads and writes files "
    "only inside it.",
    "Move the file into the workspace, and give its name there, such as "
    "site_a/patients.csv.",
)
FILE_NOT_FOUND = Message(
    "Cannot find the {what} {name} in this workspace.",
    "Put it in this workspace, with exactly that name.",
)
OUTPUT_OUTSIDE = Message(
    "{name} leads out of the workspace, through a link to another folder or "
    "file. pprl writes and deletes files only inside the workspace.",
    "Replace the link with a folder or file of the same name in this workspace, "
    "then run the command again.",
)
OUTPUT_EXISTS = Message(
    _EXISTS,
    "To write it again, first delete the earlier {name}.",
)
FILE_EMPTY = Message(
    "{name} is empty (0 bytes).",
    "Check that it is the right file, saved completely.",
)
FILE_NO_ROWS = Message(
    "{name} has column names but no rows.",
    "Check that it is the right file, exported completely.",
)
FILE_MALFORMED = Message(
    "{name} is not a well-formed CSV file{near}.",
    "Export it again, and save it as CSV UTF-8.",
)
FILE_NOT_UTF8 = Message(
    "{name} is not saved as UTF-8 text.",
    "Save it again as CSV UTF-8 (in Excel: File > Save As > CSV UTF-8).",
)
BLANK_ROWS = Message(
    "{name} has empty rows before its last row: {rows:row(s)} (the header is row 1).",
    "Delete the empty rows, or check that the file was exported completely.",
)
RAGGED_ROWS = Message(
    "{name} has {count:row(s)} without {columns} values, as its header has: "
    "{rows:row(s)} (the header is row 1).",
    "Export it again: those rows have a missing or extra comma, or were cut off.",
)
WRONG_SEPARATOR = Message(
    "{name} separates its values with semicolons or tabs, not commas.",
    "Save it again as CSV, with commas (in Excel: File > Save As > CSV UTF-8).",
)
UNNAMED_COLUMNS = Message(
    "{name} has {count:column(s)} without a name, often empty columns left at "
    "the right of a spreadsheet.",
    "Delete those columns, then save the file again.",
)
SPACED_COLUMNS = Message(
    "{name} has spaces around the {columns:column name(s)}.",
    "Remove the spaces from the first row of the file.",
)
DUPLICATE_COLUMNS = Message(
    "{name} has more than one column named {columns}.",
    "Keep one column of each name.",
)

# ---------------------------------------------------------------------------
begin_section("pprl files")
# ---------------------------------------------------------------------------

# What each kind of pprl file is called in messages.
FILE_KINDS = {
    "invitation": "invitation",
    "bundle": "bundle",
    "private_key": "private key file",
    "public_key": "public key file",
    "selected": "selected tables file",
    "clean": "cleaned patient file",
    "hashes": "hash file",
    "tables": "packed tables file",
    "linkage": "linkage file",
    "merged": "merged dataset file",
}
_SEND_AGAIN = (
    "If you received it, download it again, and use it without opening it. If pprl "
    "wrote it here, delete it, and run again the command that writes it."
)
NOT_A_PPRL_FILE = Message(
    "{name} is not a pprl file.",
    _SEND_AGAIN,
)
FILE_DAMAGED = Message(
    "{name} is damaged: it is not whole, or not as pprl wrote it.",
    _SEND_AGAIN,
)
FILE_TOO_LARGE = Message(
    "{name} unpacks to far more than any file of its size that pprl writes.",
    _SEND_AGAIN,
)
FILE_IS_BUNDLE = Message(
    "{name} is a bundle, not the file your guide names.",
    "Delete it from this workspace, and wherever you shared it, now.",
    kind=ESCALATES,
)
FILE_OTHER_KIND = Message(
    "{name} is a {found}, not a {expected}.",
    "Use the file your guide names, saved under that name.",
)
FILE_OTHER_RELEASE = Message(
    "{name} was written by pprl-kit {release}, but this is pprl-kit {version}.",
    kind=ESCALATES,
)
FILE_OTHER_PROJECT = Message(
    "{name} is from another project.",
    "Use the file sent for this project.",
)
FILE_OTHER_SET = Message(
    "{name} was made with other bundles than this workspace's: an earlier "
    "set, or another project's.",
    kind=ESCALATES,
)
FILE_OF_OTHER_SITE = Message(
    "{name} holds the records of {found}, not {site}.",
    "Use {site}'s own file, saved under the name your guide gives.",
)
# A hash file or a tables file, which a site locks for an agent.
AGENT_OTHER_KEY = Message(
    "{name} was not locked to this workspace's public key.",
    "Ask the coordinator to check that the public key in {site}'s bundle is "
    "this workspace's, and then ask the {site} participant for a new {file}, "
    "sent over a secure channel.",
)
# A linkage file, which the link agent locks for a site.
LINKAGE_OTHER_KEY = Message(
    "{name} was not locked to this workspace's public key.",
    "Ask the coordinator to check that the public key for {site} in the link "
    "agent's bundle is this workspace's, and then ask the link agent for a "
    "new linkage file, sent over a secure channel.",
)
FILE_OTHER_RUN = Message(
    "{name} and {linkage} come from different runs of pprl clean at {site}: the "
    "study_ids would join the wrong patients' records.",
    kind=ESCALATES,
)

# ---------------------------------------------------------------------------
begin_section("File contents")
# ---------------------------------------------------------------------------

MISSING_COLUMNS = Message(
    "{name} is missing the {columns:column(s)}. Its columns are: {found}.",
    "Make the first row of the file match the column names in your guide, capitals "
    "included.",
)
UNEXPECTED_COLUMNS = Message(
    "{name} has the {columns:column(s)}, which pprl does not use.",
    "Remove them from the file.",
)
_USE_AS_WRITTEN = "Use the file pprl wrote, unchanged."
DUPLICATE_IDS = Message(
    "{name} uses {count:value(s)} of {column} on more than one row: {rows:row(s)}.",
    _USE_AS_WRITTEN,
)
# The same problem, in a file that the site exported.
EXPORT_DUPLICATE_IDS = Message(
    "{name} uses {count:value(s)} of {column} on more than one row: {rows:row(s)} "
    "(the header is row 1).",
    "Correct the export, so that each patient has one row, then run pprl clean again.",
)
BAD_FORMAT = Message(
    "The {column} column of {name} has {count:value(s)} not {format}: {rows:row(s)}.",
    _USE_AS_WRITTEN,
)
# The same problem, in a file that the site exported.
EXPORT_BAD_FORMAT = Message(
    "The {column} column of {name} has {count:value(s)} not {format}: {rows:row(s)} "
    "(the header is row 1).",
    "{how} Leave an unknown value empty. Correct the export, then run pprl clean "
    "again.",
)
FORMATS = {
    "date": (
        "dates written yyyy-mm-dd",
        (
            "Dates are written yyyy-mm-dd, such as 1990-03-15; a spreadsheet may "
            "have changed their format when the file was saved."
        ),
    ),
    "zip": (
        "5-digit ZIP codes",
        (
            "ZIP codes are 5 digits; a spreadsheet may have dropped a leading zero "
            "(2101 for 02101)."
        ),
    ),
    "state": (
        "2-letter state codes in capitals",
        "States are 2 capital letters, such as MA.",
    ),
}
IDS_INVALID = Message(
    "{name} has {count:row(s)} whose {column} is empty, or has spaces around "
    "it: {rows:row(s)} (the header is row 1).",
    _USE_AS_WRITTEN,
)
# The same problem, in a file that the site exported.
EXPORT_IDS_INVALID = Message(
    "{name} has {count:row(s)} whose {column} is empty, or has spaces around "
    "it: {rows:row(s)} (the header is row 1).",
    "Correct the export, then run pprl {command} again.",
)
NO_IDENTIFIERS = Message(
    "{name} has {count:row(s)} with no identifying value at all, or none in a "
    "required field: {rows:row(s)}.",
    _USE_AS_WRITTEN,
)

# ---------------------------------------------------------------------------
begin_section("Hashing: secret, fields and hashing settings")
# ---------------------------------------------------------------------------

_COPY_FIELDS = (
    "Write each field to hash on a line of its own under `fields`, with its "
    "weight, such as `name: 0.45`, or with its weight and type, such as "
    "`dob: {{weight: 0.25, type: date}}`."
)

FIELDS_MISSING = Message(
    "The config file has no `fields`.", _COPY_FIELDS, kind=SETTINGS
)
_USE_ID = (
    "Set `id` to the name of the column of each site's patient file and "
    "tables that holds the site's own id for each patient, such as `id: person_id`."
)
ID_COLUMN_MISSING = Message("The config file has no `id`.", _USE_ID, kind=SETTINGS)
ID_COLUMN_INVALID = Message(
    "`id` should be the name of a column, without spaces around it, but is {value}.",
    _USE_ID,
    kind=SETTINGS,
)
ID_COLUMN_RESERVED = Message(
    "`id` is {value}, a name pprl gives a column of its own.",
    _USE_ID,
    kind=SETTINGS,
)
ID_COLUMN_IS_FIELD = Message(
    "`id` is {value}, which is also one of `fields`.",
    "Remove it from `fields`, since the id is never hashed, or set `id` to "
    "another column.",
    kind=SETTINGS,
)
FIELDS_NOT_SETTINGS = Message(
    "`fields` should be a block of fields to hash, each with its weight, such "
    "as `name: 0.5` or `dob: {{weight: 0.25, type: date}}`, but is {value}.",
    _COPY_FIELDS,
    kind=SETTINGS,
)
FIELD_NO_WEIGHT = Message(
    "The field {field} in `fields` has no `weight`.",
    "Give it a weight above 0, such as `{field}: 0.45`, or "
    "`{field}: {{weight: 0.25, type: date}}` for a field that is not text.",
    kind=SETTINGS,
)
FIELD_UNKNOWN_KEYS = Message(
    "The field {field} in `fields` has the {keys:setting(s)}, which pprl does "
    "not read. A field may have weight, type and required.",
    "Remove them, or correct their spelling.",
    kind=SETTINGS,
)
FIELD_BAD_TYPE = Message(
    "The field {field} in `fields` has the type {value}, but the types are {types}.",
    "Give it one of those types, or leave `type` out for a field that is text.",
    kind=SETTINGS,
)
FIELD_BAD_REQUIRED = Message(
    "`required` of the field {field} in `fields` should be true or false, but is "
    "{value}.",
    "Write `required: true` to link only patients with a value in the field, or "
    "leave `required` out.",
    kind=SETTINGS,
)
FIELD_BAD_WEIGHT = Message(
    "The weight of the field {field} should be a number above 0, but is {value}.",
    "Give it a weight above 0, such as `{field}: 0.45`.",
    kind=SETTINGS,
)

# ---------------------------------------------------------------------------
begin_section("Linkage")
# ---------------------------------------------------------------------------

HASHES_NOT_LIST = Message(
    "`hashes` should list 2 or more hash files, but is {value}.",
    "List every site's hash file, such as "
    "`hashes: [site_a.hashes.pprl, site_b.hashes.pprl]`.",
    kind=SETTINGS,
)
LINK_OUTPUTS_NOT_LIST = Message(
    "`outputs` should list one linkage file for each hash file, but is {value}.",
    "List each site's linkage file, in the order of `hashes`, such as "
    "`outputs: [site_a.linkage.pprl, site_b.linkage.pprl]`.",
    kind=SETTINGS,
)
THRESHOLD_INVALID = Message(
    "`threshold` should be a number from 0.0 to 1.0, but is {value}.",
    "Give a number such as `threshold: 0.80`.",
    kind=SETTINGS,
)
EXPECTED_OVERLAP_INVALID = Message(
    "`expected_overlap` should be a number above 0, up to 1, but is {value}.",
    "Give your guess at the share of the smaller site's records that link, such "
    "as `expected_overlap: 0.20`.",
    kind=SETTINGS,
)
HASH_LENGTH_INVALID = Message(
    "`hash_length` should be a power of 2 from {lo} to {hi}, such as 512, 1024 "
    "or 2048, with at least 8 bits for each field, but is {value}.",
    "Give the number of bits the project chose with pprl sweep, such as "
    "`hash_length: 1024`.",
    kind=SETTINGS,
)
FILL_RATIO_INVALID = Message(
    "`fill_ratio` should be a number above 0, up to {hi}, but is {value}.",
    "Give the fill ratio the project chose with pprl sweep, such as `fill_ratio: 1.0`.",
    kind=SETTINGS,
)
XOR_FOLDS_INVALID = Message(
    "`xor_folds` should be a whole number of 0 or more, but is {value}.",
    "Remove the line to leave hashes unfolded, or give a number such as "
    "`xor_folds: 1`.",
    kind=SETTINGS,
)
XOR_FOLDS_TOO_MANY = Message(
    "`xor_folds` can be at most {most} with `hash_length: {length}`, but is "
    "{value}. Hashes are made {hi} bits long at most before folding, and each "
    "fold halves them.",
    "Give the number of folds the project chose with pprl sweep, or remove the "
    "line to leave hashes unfolded.",
    kind=SETTINGS,
)
PROJECT_SALT_INVALID = Message(
    "`project_salt` should be text, but is {value}.",
    "Remove the line to hash without one, or write it as text, in quotes if it "
    "holds only digits.",
    kind=SETTINGS,
)
RECORD_SALT_INVALID = Message(
    "`record_salt` should be a block with a `field`, and perhaps a `length`, a "
    "whole number of 1 or more, but is {value}.",
    "Remove the lines to hash without one, or write it as "
    "`record_salt: {{field: zip, length: 3}}`.",
    kind=SETTINGS,
)
RECORD_SALT_NOT_A_FIELD = Message(
    "The `field` of `record_salt` is {value}, which is not one of `fields`.",
    "Name one of the fields to hash.",
    kind=SETTINGS,
)
WORKERS_INVALID = Message(
    "`workers` should be a whole number of 1 or more, but is {value}.",
    "Remove the line to use every processor, or give a number such as `workers: 4`.",
    kind=SETTINGS,
)
DUPLICATE_SITES = Message(
    "More than one hash file comes from {sites}.",
    kind=ESCALATES,
)
HASHES_UNREADABLE = Message(
    "{name} has hashes (the hash column) that cannot be read.",
    kind=ESCALATES,
)
HASHES_UNEVEN = Message(
    "{name} has hashes of different lengths, which pprl hash never writes.",
    kind=ESCALATES,
)
HASHES_NOT_LOCKED = Message(
    "{name} is not locked to the link agent's public key, as pprl hash locks it.",
    "Ask the {site} participant for the hash file that pprl hash wrote to "
    "outbox/link/, sent over a secure channel.",
)
LINKAGE_NOT_LOCKED = Message(
    "{name} is not locked to this site's public key, as pprl link locks it.",
    "Ask the link agent for the linkage file that pprl link wrote to "
    "outbox/{site}/, sent over a secure channel.",
)
# A sweep reads only the hash files that it writes for itself, which are not
# locked.
HASHES_LOCKED = Message(
    "{name} is locked to the link agent's public key, so only pprl link can read "
    "its hashes.",
    kind=ESCALATES,
)
HASH_LENGTH_MISMATCH = Message(
    "The hash files have different lengths: {details}.",
    kind=ESCALATES,
)

# ---------------------------------------------------------------------------
begin_section("Threshold and weight sweeps")
# ---------------------------------------------------------------------------

THRESHOLDS_INVALID = Message(
    "`thresholds` should be a list of numbers from 0.0 to 1.0, but is {value}.",
    "Write it as a list, such as `thresholds: [0.9, 0.95, 0.975]`.",
)
SWEEP_MISSING_KEY = Message(
    "The config file has no `{key}` setting, which a sweep over {mode} needs.",
    "Add `{key}`: a sweep over patient files needs `fields`, written as in "
    "project.yml, and `assessment: true` or `assessment: false`.",
)
SWEEP_PATIENTS_NOT_LIST = Message(
    "`patients` should list 2 or more patient files, but is {value}.",
    "List the patient files, such as "
    "`patients: [site_a/patients.csv, site_b/patients.csv]`.",
)
SWEEP_NO_ASSESSMENT = Message(
    "`assessment` needs patient files: hash files have study_ids, which pprl "
    "clean draws anew at each site, so nothing tells which records are the "
    "same person.",
    "Remove `assessment`, or sweep the patient files synth wrote instead.",
)
SWEEP_CONFIG_DONE = Message("Configuration {index}/{total} ({label}): done")
SWEEP_CONFIG_BEST_F1 = Message(
    "Configuration {index}/{total} ({label}): best F1 {f1:.2%}"
)
SWEEP_BEST = Message(
    "Best: F1 {f1:.2%} (precision {precision:.2%}, recall {recall:.2%}) at {settings}",
)
SWEEP_SUGGESTED = Message("Suggested: {settings} ({matches:match(es)})")
SWEEP_TABLE_HEADINGS = ("Threshold", "Matches", "Precision", "Recall")

# ---------------------------------------------------------------------------
begin_section("Cleaning")
# ---------------------------------------------------------------------------

# The patients who are not hashed, by reason, and what to do about them.
_NOT_LINKED = (
    "If your records have what is missing, correct the export, delete {output}, "
    "and run pprl clean again. Otherwise, carry on: their rows in the tables are "
    "kept."
)
CLEAN_NO_ROW = Message(
    "{count:patient(s)} in the selected tables can't be linked, having no row in "
    "{name}.",
    "Check that {name} and the tables were exported together, with each {id} "
    "written exactly the same. " + _NOT_LINKED,
)
CLEAN_NO_IDENTIFIERS = Message(
    "{count:patient(s)} in {name} can't be linked, having no identifying value at "
    "all: {rows:row(s)} (the header is row 1).",
    _NOT_LINKED,
)
CLEAN_NO_REQUIRED = Message(
    "{count:patient(s)} in {name} can't be linked, having no value in the {column} "
    "column, which this project requires: {rows:row(s)} (the header is row 1).",
    _NOT_LINKED,
)
CLEAN_NOBODY = Message(
    "No patient can be hashed. Of the {count:patient(s)} in the selected tables, "
    "{no_row:,} have no row in {name}, {no_identifiers:,} have no identifying value, "
    "and {missing_required:,} have no value in a column that this project requires.",
    "Export {name} and the tables together, with each {id} written exactly the "
    "same, then run pprl select and pprl clean again.",
)

# ---------------------------------------------------------------------------
begin_section("Selecting a site's rows")
# ---------------------------------------------------------------------------

_SELECT_RULES = (
    "Write each rule on a line of its own under `keep`, as one of "
    '`- not_empty: score`, `- one_of: {{year: ["2023", "2024"]}}` or '
    "`- found_in: {{table: visits, on: [person_id]}}`."
)
_CORRECT_TABLES = "Correct `tables` in project.yml, then run pprl bundles again."
SITE_TABLES_INVALID = Message(
    "`tables` in the bundle should give each table's columns, primary key, "
    "rules, and what merge compares.",
    _CORRECT_TABLES,
    kind=SETTINGS,
)
SITE_TABLES_NO_ID = Message(
    "`tables` in the bundle has the {tables:table(s)} without the column "
    "{column} in its primary key.",
    _CORRECT_TABLES,
    kind=SETTINGS,
)
KEEP_INVALID = Message(
    "`keep` of the table {table} should be a list of rules, but is {value}.",
    _SELECT_RULES,
    kind=SETTINGS,
)
RULE_INVALID = Message(
    "Rule {n} of the table {table}'s `keep` {problem}.",
    _SELECT_RULES,
    kind=SETTINGS,
)
# What is wrong with a rule, for RULE_INVALID.
RULE_PROBLEMS = {
    "form": Message(
        "should be one of `not_empty`, `one_of` or `found_in`, with its settings"
    ),
    "column": Message("names {column}, which is not a column of {table}"),
    "one_of": Message(
        "should give one column, with a list of its values, each in quotes"
    ),
    "found_in": Message(
        "should give the `table` to look in, and the columns `on` which "
        "to match its rows, {id} among them"
    ),
    "table": Message("looks in {other}, which is not another of the project's tables"),
    "on": Message("matches on {column}, which {other} does not have"),
}
RULES_CIRCULAR = Message(
    "The `found_in` rules of {tables} look in each other's tables, in a loop.",
    "Let each table look only in tables that do not look back in it.",
    kind=SETTINGS,
)
CENSOR_INVALID = Message(
    "`censor` of the table {table} should list some of its columns, none in "
    "its `primary_key`, but is {value}.",
    "List the columns to empty, such as `censor: [notes, comments]`.",
    kind=SETTINGS,
)
SELECT_TABLE_MISSING = Message(
    "Cannot find {name} in this workspace.",
    "Save each table your guide names in the folder {folder}, with that name.",
)
SELECT_KEY_REPEATED = Message(
    "{count:row(s)} of {name} that the project's rules keep share their "
    "{columns} with another: {rows:row(s)} (the header is row 1).",
    "Correct the export, then run pprl select again.",
)
SELECT_KEY_EMPTY = Message(
    "{name} has {count:row(s)} whose {column} is empty, though it helps to identify "
    "the row: {rows:row(s)} (the header is row 1).",
    "Give every row a value there in the export, then run pprl select again.",
)
SELECT_VALUES_BAD = Message(
    "{name} has {count:row(s)} whose {column} is not {needs}{where}: {rows:row(s)} "
    "(the header is row 1).",
    "Correct the export, leaving any unknown value empty, then run pprl select again.",
)
SELECT_VALUES_NOT_LISTED = Message(
    "{name} has {count:row(s)} whose {column} is not one of {values}{where}: "
    "{rows:row(s)} (the header is row 1).",
    "Correct the export, then run pprl select again. If its values are already "
    "right, the project's rules need to list them.",
    kind=ESCALATES,
)
# The partition whose rows SELECT_VALUES_BAD or SELECT_VALUES_NOT_LISTED is about.
SELECT_WHERE = Message(" (where {column} is {value})")
SELECT_NOTHING_KEPT = Message(
    "No table has a row that the project's rules keep, so nobody is in the study.",
    "Check that the exports hold the rows your guide describes, then run pprl "
    "select again.",
)
# What select left out, by rule, for SELECT_RULE_REPORT.
RULE_DESCRIPTIONS = {
    "not_empty": Message("{column} is empty"),
    "one_of": Message("{column} is not one of {count:listed value(s)}"),
    "found_in": Message("{table} has no row with the same {columns}"),
}

# ---------------------------------------------------------------------------
begin_section("Packing a site's tables")
# ---------------------------------------------------------------------------

PACK_OTHER_SELECTION = Message(
    "{cleaned} was not made from {selected}: pprl select ran again after pprl clean.",
    kind=ESCALATES,
)
PACK_OTHER_HASHES = Message(
    "{linkage} was not linked from {hashes}, the hashes this site sent: it is "
    "from another run of pprl link, or pprl hash ran again after the hashes were "
    "sent.",
    kind=ESCALATES,
)
PACK_LINKAGE_STUDY_IDS = Message(
    "{linkage} does not give each study_id in {cleaned} exactly one group id, as "
    "pprl link writes it.",
    kind=ESCALATES,
)
PACK_UNKNOWN_PATIENTS = Message(
    "{count:row(s)} of the tables in {selected} are of patients whom {cleaned} does "
    "not list, though pprl clean lists every one.",
    kind=ESCALATES,
)
PACK_NOT_SELECTED = Message(
    "{count:row(s)} of the table {table} in {name} do not meet the project's "
    "rules for it, so pprl select did not write them.",
    kind=ESCALATES,
)
WROTE_TABLES = Message(
    "Wrote the selected tables to {output}, with person keys in place of {id}."
)

# ---------------------------------------------------------------------------
begin_section("Merging")
# ---------------------------------------------------------------------------

_MERGE_RULES = (
    "Give each table its `primary_key`, and under `column` a rule for each "
    "other column: `rank_by`, a `tether` or `drop: true`, such as "
    "`score: {{rank_by: [{{take_highest: {{column: score}}}}]}}`."
)

MERGE_OTHER_LINKAGE = Message(
    "The tables of {sites} were packed with linkage files from another run of "
    "pprl link than {first}'s: their person keys would join the wrong records.",
    kind=ESCALATES,
)
MERGE_SITES_NOT_LIST = Message(
    "`sites` should list the sites to merge, such as [site_a, site_b], but is {value}.",
    "List each site's folder name, in the order that breaks ties.",
    kind=SETTINGS,
)
TABLES_NOT_SETTINGS = Message(
    "`tables` should describe each table to merge, but is {value}.",
    _MERGE_RULES,
    kind=SETTINGS,
)
SITE_TABLE_MISSING = Message(
    "{name} has no table {table}.",
    kind=ESCALATES,
)
TABLE_NOT_SETTINGS = Message(
    "The table {table} should be a block of settings.", _MERGE_RULES, kind=SETTINGS
)
TABLE_UNKNOWN_KEYS = Message(
    "The table {table} has the {keys:setting(s)}, which pprl does not read. A "
    "table may have: {allowed}.",
    "Remove them, or correct their spelling.",
    kind=SETTINGS,
)
PRIMARY_KEY_INVALID = Message(
    "The table {table} needs a `primary_key` list that includes {column}, the "
    "project's `id`.",
    "Add it, such as `primary_key: [{column}]`.",
    kind=SETTINGS,
)
PRIMARY_KEY_NOT_IN_DATA = Message(
    "`primary_key` of the table {table} names the {columns:column(s)}, which "
    "the data does not have.",
    "Correct the column names, or check the site files.",
    kind=SETTINGS,
)
COLUMN_AND_PARTITIONS = Message(
    "The table {table} has both `column` and `partition_by`/`partitions`.",
    "Use `column` for one set of rules, or `partition_by` with `partitions` "
    "for rules by partition, but not both.",
    kind=SETTINGS,
)
PARTITION_BY_NOT_IN_KEY = Message(
    "`partition_by` of the table {table} is {column}, which is not in `primary_key`.",
    "Add {column} to `primary_key`, or partition by a column in it.",
    kind=SETTINGS,
)
PARTITIONS_MISSING = Message(
    "The table {table} has `partition_by`, but no `partitions`.",
    "Add a `partitions` block, with the column rules for each value of "
    "`partition_by`, or remove `partition_by`.",
    kind=SETTINGS,
)
PARTITIONS_NOT_SETTINGS = Message(
    "`partitions` of the table {table} should give the column rules for each "
    "value of {column}.",
    "Write `partitions` as a block with an entry for each value of {column}, "
    "each with its rules under `column`.",
    kind=SETTINGS,
)
PARTITIONS_REPEATED = Message(
    "`partitions` of the table {table} gives {values} more than once, once as "
    "text and once as a number or a date.",
    "Give each value of {column} one entry under `partitions`.",
    kind=SETTINGS,
)
PARTITION_NOT_SETTINGS = Message(
    "The entry for {value} under `partitions` of the table {table} should be a "
    "block of settings, with its rules under `column`.",
    "Write the entry for {value} as a block, with its rules under `column`.",
    kind=SETTINGS,
)
PARTITION_VALUES_EMPTY = Message(
    "The table {table} has {count:row(s)} with an empty {column}, in no partition.",
    "Fill in {column} in the site files.",
    kind=SETTINGS,
)
PARTITIONS_UNDECLARED = Message(
    "The table {table} has {count:value(s)} of {column} with no entry under "
    "`partitions`.",
    "Add an entry under `partitions` for every {column} value in the data.",
    kind=SETTINGS,
)
COLUMNS_NOT_SETTINGS = Message(
    "`column` of the table {table} should give each column its rule.",
    _MERGE_RULES,
    kind=SETTINGS,
)
COLUMNS_UNDECLARED = Message(
    "The table {table} has the {columns:column(s)} without a rule under `column`.",
    "Give each a rule: `rank_by`, a `tether`, or `drop: true`.",
    kind=SETTINGS,
)
COLUMNS_NOT_IN_DATA = Message(
    "The table {table} has rules for the {columns:column(s)}, which the data "
    "does not have.",
    "Remove those rules, or check the site files.",
    kind=SETTINGS,
)
COLUMN_RULE_NOT_SETTINGS = Message(
    "The rule for {column} should be a block of settings, such as `{{drop: true}}`.",
    _MERGE_RULES,
    kind=SETTINGS,
)
COLUMN_RULE_UNKNOWN_KEYS = Message(
    "The rule for {column} has the {keys:setting(s)}, which pprl does not read. "
    "A rule may have: {allowed}.",
    "Remove them, or correct their spelling.",
    kind=SETTINGS,
)
COLUMN_BAD_DROP = Message(
    "`drop` in the rule for {column} should be true or false, but is {value}.",
    "Write `drop: true` to leave the column out of the merged table, or leave "
    "`drop` out.",
    kind=SETTINGS,
)
COLUMN_NO_RULE = Message(
    "The rule for {column} says neither how to choose between sites nor to "
    "drop the column.",
    "Give it `rank_by`, a `tether`, or `drop: true`.",
    kind=SETTINGS,
)
RANK_BY_NOT_LIST = Message(
    "`rank_by` for {column} should be a list of strategies, each with its settings.",
    "Write each strategy on its own line under `rank_by`, such as "
    "`- take_highest: {{column: score}}`.",
    kind=SETTINGS,
)
RANK_BY_ITEM = Message(
    "Item {position} of `rank_by` for {column} should name one strategy, "
    "with its settings.",
    "Write it like `take_highest: {{column: score}}`.",
    kind=SETTINGS,
)
STRATEGY_UNKNOWN = Message(
    "The rule for {column} uses the strategy {strategy}, which pprl does not have.",
    "Use one of: {strategies}.",
    kind=SETTINGS,
)
STRATEGY_SETTINGS = Message(
    "{strategy} in the rule for {column} needs exactly these settings: {settings}.",
    "Add any that are missing, and remove any others.",
    kind=SETTINGS,
)
STRATEGY_NO_SETTINGS = Message(
    "{strategy} in the rule for {column} takes no settings.",
    "Write it as `{strategy}: {{}}`.",
    kind=SETTINGS,
)
RANK_COLUMN_NOT_IN_DATA = Message(
    "{strategy} in the rule for {column} compares {compared}, which the data "
    "does not have.",
    "Name a column of the table.",
    kind=SETTINGS,
)
TETHER_UNKNOWN = Message(
    "{column} is tethered to {target}, which has no rule.",
    "Tether it to a column that has `rank_by`.",
    kind=SETTINGS,
)
TETHER_TARGET_NO_STRATEGY = Message(
    "{column} is tethered to {target}, which has no `rank_by`.",
    "Tether it to a column that has `rank_by`.",
    kind=SETTINGS,
)
TETHER_WITH_STRATEGY = Message(
    "{column} has both a `tether` and `rank_by`.",
    "Keep one: a tethered column takes its value from the same row as the "
    "column it is tethered to.",
    kind=SETTINGS,
)
TETHER_CIRCULAR = Message(
    "The tethers of {column} lead back to {column}.",
    "Tether columns to a column with `rank_by`.",
    kind=SETTINGS,
)
# The values a strategy needs, in "{column} must be ..." and "... is not ...".
NEEDS_NUMBER = "a number"
NEEDS_DATE = "a date written yyyy-mm-dd"
VALUES_NOT_NUMBERS = Message(
    "take_highest needs numbers, but {column} has {count:value(s)} other than "
    "numbers, in {where}.",
    "Correct those values, or use another strategy.",
    kind=SETTINGS,
)
VALUES_NOT_DATES = Message(
    "{strategy} needs dates, but {column} has {count:value(s)} other than "
    "dates written yyyy-mm-dd, in {where}.",
    "Write each date as yyyy-mm-dd, without a time, in the site files.",
    kind=SETTINGS,
)
SCALE_MISSING = Message(
    "take_top_ordinal in the rule for {column} needs `scale`: a list of its "
    "values, lowest first.",
    "Write it like `scale: [low, medium, high]`.",
    kind=SETTINGS,
)
VALUES_NOT_IN_SCALE = Message(
    "{column} has {count:value(s)} not on the `scale` of take_top_ordinal, in {where}.",
    "Add every value the data uses to `scale`, or correct the data.",
    kind=SETTINGS,
)
# Where the values reported by VALUES_NOT_NUMBERS and the messages above are.
ROWS_IN_TABLE = Message("{name}, table {table}")

# ---------------------------------------------------------------------------
begin_section("Unpacking the merged dataset")
# ---------------------------------------------------------------------------

UNPACK_NOT_RECIPIENT = Message(
    "pprl unpack runs only in the recipient's workspace, and this is another role's.",
    "If you are the recipient, run pprl unpack in your own workspace.",
)
MERGED_OTHER_KEY = Message(
    "{name} was not locked to this workspace's public key.",
    "Ask the merge agent for the merged dataset file made for this project's "
    "recipient, sent over a secure channel.",
)
MERGED_NOT_SIGNED = Message(
    "{name} was not signed by this project's merge agent, or has changed since "
    "it was signed.",
    "Ask the merge agent to send the merged dataset file again, over a secure channel.",
)
UNPACKED = Message("Unlocked {name}, and wrote its tables to {output}.")

# ---------------------------------------------------------------------------
begin_section("Synthetic data scenarios")
# ---------------------------------------------------------------------------

# Scenario messages may show scenario values, because a scenario holds only
# synthetic data. Each message starts with the value's location in the YAML,
# such as ``individuals[3].condition[1]: missing `start_date```.

SCENARIO_NOT_FOUND = Message(
    "Cannot find the scenario {name} in this workspace.",
    "Place the scenario file or folder in this workspace, and check its name.",
)
SCENARIO_NOT_YAML = Message(
    "not valid YAML near line {line}, column {column}",
    "Check the layout of that line.",
)
SCENARIO_LINE_REPEATED = Message(
    "line {line} gives a key that line {first} already gives",
    "Keep only one of them.",
)
SCENARIO_NOT_MAPPING = Message(
    "expected keys such as `seed:` and `sites:`, not a list or a single value",
    "Write the scenario as keys and values, one to a line, such as `seed: 42`.",
)
SCENARIO_KEY_REPEATED = Message(
    "already given in an earlier file",
    "Give a key other than a list in one file only.",
)
SCENARIO_FILE_UNNUMBERED = Message(
    "the name must start with a number that sets its load order",
    "Rename it, such as 01_preamble.yml.",
)
SCENARIO_UNKNOWN_KEY = Message(
    "not an OMOP CDM v5.4 table or column, or a synth key",
    "Correct the spelling.",
)
SCENARIO_NOT_MAPPING_VALUE = Message(
    "expected keys and values",
    "Write it as keys and values, one to a line, such as `name: value`.",
)
SCENARIO_NOT_LIST = Message(
    "expected a list", "Write each item on a line of its own, starting with `- `."
)
SCENARIO_KEY_NOT_ALLOWED = Message("unknown key", "Use one of: {allowed}.")
SCENARIO_MISSING = Message("missing `{key}`", "Add `{key}`.")
SCENARIO_RATE = Message(
    "must be a chance from 0 to 1, not {value}",
    "Give a number from 0 to 1.",
)
SCENARIO_WRONG_TYPE = Message("cannot read {value} as {kind}", "Write {kind}.")
# What a scenario value must be, keyed by Python type name.
SCENARIO_TYPES = {
    "int": "an integer",
    "float": "a number",
    "str": "text",
    "bool": "true or false",
    "date": "a date (yyyy-mm-dd)",
    "datetime": "a datetime (yyyy-mm-dd HH:MM:SS)",
}
SCENARIO_UNKNOWN_NAME = Message(
    "unknown {table} {value}",
    "Name a {table} the scenario lists, or give its id number.",
)
SCENARIO_SHORT_COLUMN_NAME = Message(
    "write `{short}` (column names leave off the table name)",
    "Rename the key to `{short}`.",
)
SCENARIO_SHORT_TABLE_NAME = Message(
    "write `{short}` for the {table} table",
    "Rename the key to `{short}`.",
)
SCENARIO_RESERVED_KEYS = Message(
    "only pprl itself may set these keys",
    "Remove them from the scenario.",
)
SCENARIO_PERSON_ROWS_AT_TOP = Message(
    "{key} rows belong to an individual",
    "List them under an individual in `individuals`.",
)
SCENARIO_BAD_SEED = Message(
    "must be an integer or text, not {value}", "Give a seed such as 2026."
)
SCENARIO_NO_SITES = Message(
    "must list at least one site",
    "List the sites, such as [site_a, site_b].",
)
SCENARIO_UNKNOWN_SITE = Message(
    "unknown site {site}", "Use a site listed under `sites`: {sites}."
)
SCENARIO_NO_OUTPUTS = Message(
    "must list at least one output",
    "List omop, patients, or both.",
)
SCENARIO_UNKNOWN_OUTPUT = Message(
    "unknown output {value}", "List omop, patients, or both."
)
SCENARIO_NAME_TAKEN = Message(
    "{value} is already the name of an earlier row",
    "Give each row of a table its own name.",
)
SCENARIO_ONE_ROW = Message("must have at most one row", "Remove the extra rows.")
SCENARIO_ID_TAKEN = Message(
    "{value} is already the id of an earlier individual",
    "Give each individual its own id, or leave `id` out.",
)
SCENARIO_BIRTH_DATETIME = Message(
    "birth_datetime is set from year_of_birth, month_of_birth and day_of_birth",
    "Remove birth_datetime, and give those columns instead.",
)
SCENARIO_NULL_SOURCE_VALUE = Message(
    "`source_value` must not be null",
    "Give each individual a source_value.",
)
SCENARIO_ZIP_UNQUOTED = Message(
    "ZIP codes must be written in quotes",
    'Write it in quotes, such as "02118": unquoted, 02118 is read as a number.',
)
SCENARIO_NOT_AT_SITE = Message(
    "this individual has no record at the site {site}",
    "Add the site to the individual's `sites`, or remove this entry.",
)
SCENARIO_NOT_PII_OR_PERSON = Message(
    "not a PII key ({pii_keys}) or a person column",
    "Use one of those keys, or a column of the person table.",
)
SCENARIO_FIXED_PERSON_COLUMN = Message(
    "identifies the individual or gives their date of birth, so it cannot "
    "differ between sites",
    "Give it on the individual itself, not under `at_sites` or `person_attributes`.",
)
SCENARIO_PERSON_TABLE = Message(
    "person columns are written directly on the individual",
    "Move these keys up to the individual.",
)
SCENARIO_OBSERVATION_PERIOD = Message(
    "observation periods are built from the individual's events",
    "Remove this list.",
)
SCENARIO_VISIT_TABLE = Message(
    "visits are built from events",
    "Give visit columns under an event's `visit` instead.",
)
SCENARIO_SHARED_TABLE_ON_INDIVIDUAL = Message(
    "{table} is a shared table",
    "Move it to the top level of the scenario.",
)
SCENARIO_NO_VISITS = Message(
    "{table} rows are not linked to visits",
    "Remove `visit` from this event.",
)
SCENARIO_SET_BY_SYNTH = Message(
    "this column is set by synth",
    "Remove it; synth links events to their individual and visit.",
)
SCENARIO_NO_START_DATE = Message(
    "missing `{key}`",
    "Give every event its date, such as `{key}: 2023-01-05`.",
)
SCENARIO_VISIT_CONFLICT = Message(
    "events on {date} give conflicting {column} ({first} and {second})",
    "Events on one date share one visit: give them the same visit columns.",
)
SCENARIO_SOURCE_VALUE_TAKEN = Message(
    "the source_value {value} is used by more than one individual",
    "Give each individual its own source_value.",
)
SCENARIO_UNKNOWN_MODULE = Message(
    "unknown module {value}",
    "Use one of: {modules}.",
)
SCENARIO_MODULE_CONCEPT_ID = Message(
    "{value} is a concept clinical modules use, with the id {expected}, not {found}",
    "Give it the id {expected}, or another name.",
)
SCENARIO_PERSON_IDS = Message(
    "must be one of: {modes}",
    "Write `person_ids: shared` or `person_ids: per_site`.",
)
SCENARIO_ID_RANGE = Message(
    "per_site person ids need individual ids from 1 to {limit}, not {value}",
    "Give individuals smaller ids, or use `person_ids: shared`.",
)
SCENARIO_YEAR_SPAN = Message(
    "must be [first year, last year]",
    "Write two years, the first no later than the last, such as [2023, 2025].",
)
SCENARIO_RELATIVES_TOTAL = Message(
    "gave relatives chances that add up to {total}, over 1",
    "Lower the chances so that they add up to 1 at most.",
)
SCENARIO_SHARING_TOTAL = Message(
    "the chances must add up to 1, not {total}",
    "Change one_site, several_sites and all_sites so they add up to 1.",
)
SCENARIO_EMPTY_POOL = Message("must not be empty", "List at least one value.")
SCENARIO_POOL_TOO_SMALL = Message(
    "a change_rate of 1 needs at least two values to choose between",
    "Add a value to the pool, or lower change_rate.",
)
SCENARIO_BAD_WEIGHT = Message(
    "must be a whole number of 1 or more, not {value}",
    "Give a weight such as 10.",
)
SCENARIO_BAD_MAX_EDITS = Message(
    "must be 1 or more, not {value}", "Give the number of typos, such as 1."
)

# ---------------------------------------------------------------------------
# Labels: the first column of a validation table
# ---------------------------------------------------------------------------


class Label:
    """Labels for check tables. A label with a {placeholder} is a Message."""

    CONFIG_FILE = "config file"
    SCENARIO = "scenario"
    SCENARIO_CONTENT = "scenario content"
    OUTPUT_FILE = "output file"
    OUTPUT_FOLDER = "output folder"
    STUDY_IDS_COLUMNS = "study_ids columns"
    NOT_HASHED_COLUMNS = "not hashed columns"
    SELECTED_FILE = "selected tables"
    TABLE_KEY = Message("{table} primary key")
    SELECTION = "selection rules"
    TABLE_COLUMNS = Message("{table} columns")
    PATIENTS_FILE = "patients file"
    PATIENTS_CONTENT = "patients content"
    SITES = "sites"
    RECIPIENT = "recipient"
    PROJECT_NAME = "name"
    BUNDLE = Message("{who} bundle")
    INVITATION = Message("{who} invitation")
    GUIDE = Message("{who} guide")
    CONTACTS = "contacts"
    WHEEL = "wheel"
    IDS = "ids"
    IDENTIFIERS = "identifying values"
    COLUMNS = "columns"
    OWNER_KEY = Message("{owner} key")
    PRIVATE_KEY = "private key"
    FIELDS = "fields"
    ID_COLUMN = "id"
    THRESHOLD = "threshold"
    EXPECTED_OVERLAP = "expected_overlap"
    HASH_LENGTH_SETTING = "hash_length"
    FILL_RATIO = "fill_ratio"
    XOR_FOLDS = "xor_folds"
    PROJECT_SALT = "project_salt"
    RECORD_SALT = "record_salt"
    THRESHOLDS = "thresholds"
    WORKERS = "workers"
    HASH_FILES = "hash files"
    HASH_FILE = Message("hash file {n}")
    HASH_RECORDS = Message("hash file {n} rows")
    HASH_VALUES = Message("hash file {n} hashes")
    SITE_PAIRING = "site pairing"
    HASH_LENGTH = "hash length"
    LINKAGE_FILE = "linkage file"
    SENT_HASHES = "sent hash file"
    MERGED_FILE = "merged dataset file"
    OWN_BUNDLE = "bundle"
    TABLES = "tables"
    OUTPUT = "output"
    SETTINGS = "settings"
    INSPECT_FILE = "file"
    TABLE = Message("{table}")
    SITE_FILE = Message("{site} tables")
    TABLE_SITE = Message("{table}/{site}")
    TABLE_SITE_COLUMNS = Message("{table}/{site} columns")
    TABLE_COLUMN = Message("{table}.{column}")
    FORMAT = Message("{column} format")
    PARTITION = Message("{table}[{value}]")


# What each file is, for messages such as "Cannot find the {what} {name}".
class Kind:
    PATIENTS = "patient file"
    INPUT = "file"


# ---------------------------------------------------------------------------
begin_section("Progress")
# ---------------------------------------------------------------------------

HASH_BITS = Message("{name} has {bits} bits")

# Shown when a command's work is large enough to take a while.
STOPPABLE = Message("Ctrl+C to cancel (all progress will be lost)")

# The line a command's bar leaves in a terminal when its work is done.
PROGRESS_DONE = Message("pprl {command} ({time})")

# The words on each command's bar, one per step. Each is at most 24
# characters and never changes: no file name, site name, table name or count.
STEP_READING_TABLES = "Reading tables"
STEP_SELECTING = "Selecting rows"
STEP_WRITING_SELECTED = "Writing selected file"
STEP_READING_PATIENTS = "Reading patient file"
STEP_CLEANING = "Cleaning records"
STEP_WRITING_CLEANED = "Writing cleaned file"
STEP_READING_CLEANED = "Reading cleaned file"
STEP_HASHING = "Hashing records"
STEP_WRITING_HASHES = "Writing hash file"
STEP_READING_SELECTED = "Reading selected file"
STEP_REPLACING_IDS = "Replacing ids"
STEP_CHECKING_TABLES = "Checking tables"
STEP_SORTING = "Sorting rows"
STEP_WRITING_PACKED = "Writing packed file"
STEP_READING_HASHES = "Reading hash files"
STEP_COMPARING = "Comparing records"
STEP_GROUPING = "Grouping records"
STEP_BEST_SCORES = "Finding best scores"
STEP_WRITING_LINKAGE = "Writing linkage file"
STEP_READING_SITES = "Reading site files"
STEP_SCANNING = "Scanning tables"
STEP_MERGING = "Merging tables"
STEP_WRITING_MERGED = "Writing merged files"
STEP_UNLOCKING = "Unlocking tables"
STEP_PREPARING = "Preparing records"
STEP_LINKING = "Linking records"
STEP_GENERATING = "Generating individuals"
STEP_WRITING_SITES = "Writing site files"
STEP_CREATING_WORKSPACE = "Creating workspace"
STEP_READING_WORKSPACE = "Reading workspace"
STEP_READING_FILE = "Reading file"
STEP_WRITING_INVITATIONS = "Writing invitations"
STEP_WRITING_BUNDLES = "Writing bundles"
STEP_WRITING_GUIDES = "Writing guides"
STEP_WRITING_REPORT = "Writing the report"
STEP_DELETING = "Deleting files"

# Labels for inspect.
INSPECT_LABELS = {
    "file": "File:",
    "type": "Type:",
    "site": "Site:",
    "project": "Project:",
    "bundle_set": "Bundle set:",
    "release": "Release:",
    "created": "Written:",
    "member": "Holds:",
    "bits": "Bits:",
    "input": "Made from:",
    "rows": "Rows:",
    "columns": "Columns:",
}
INSPECT_CSV = "a CSV file"
INSPECT_MEMBER = Message("{name}: {rows:row(s)}; columns {columns}")
INSPECT_SETTINGS = Message("{name}, below")
INSPECT_LOCKED = Message("{name}: encrypted")
INSPECT_INPUT = Message("{kind}{site}")

# ---------------------------------------------------------------------------
begin_section("Help")
# ---------------------------------------------------------------------------

HELP_TITLE = Message(
    "pprl-kit {version} · Privacy-Preserving Record Linkage and Merging"
)
# Every command, on one line for each role that runs it, in the order the
# role runs them. Every role runs the workspace's commands.
HELP_GROUPS = (
    ("Workspace", ("init", "inspect <file>", "destroy")),
    ("Coordinator", ("invite", "guides", "synth", "sweep", "bundles", "report")),
    ("Site", ("select", "clean", "hash", "pack")),
    ("Link", ("link",)),
    ("Merge", ("merge",)),
    ("Recipient", ("unpack",)),
)
HELP_FOOTER = "Run pprl <command> in your workspace folder, or pprl <command> --help."
# Each command's description, which its own help shows.
HELP_DESCRIPTIONS = {
    "init": "Create or inspect a workspace",
    "inspect": "Inspect a .pprl or .csv file in this workspace",
    "destroy": "Delete every file in this workspace",
    "synth": "Generate synthetic data from synth.yml",
    "sweep": "Compare linkage across thresholds or schemas, from sweep.yml",
    "invite": "Write every role's invitation from project.yml",
    "bundles": "Write every role's bundle, with a new secret, from project.yml",
    "guides": "Write every role's guide from project.yml and deployment.yml",
    "report": "Write the final report from the receipts of every role",
    "select": "Filter and validate data files for merging",
    "clean": "Filter and validate patient identifiers for hashing",
    "hash": "Hash a set of patient identifiers",
    "pack": "Pack a site's tables for the merge agent",
    "unpack": "Unlock the merged dataset that the merge agent sent",
    "link": "Link the sites' hash files",
    "merge": "Merge the sites' data based on linkages",
}
# A command's own help (pprl <command> --help): its usage, and the files it
# reads and writes, by their names in the workspace. {site} is this
# workspace's site, or <site> outside a workspace.
HELP_LABELS = {
    "usage": "Usage:",
    "reads": "Reads:",
    "writes": "Writes:",
}
HELP_COMMAND_TITLE = Message("{command} · {description}")
HELP_ARGUMENTS = "Arguments:"
HELP_SOME_SITE = "<site>"
HELP_WHERE = ", in your workspace folder"
HELP_USAGES = {
    "init": (
        "pprl init, in the new folder you put your invitation in",
        "pprl init, in a new folder holding project.yml, for a new project",
        "pprl init, in a workspace",
    ),
    "destroy": ("pprl destroy, in your workspace folder",),
}
# A role command's files, as its help lists them. {name} is what it reads: a
# folder of tables, or each site's file by name. {names} is what it writes:
# files kept in the workspace, or sent from the outbox.
HELP_READS = {
    "folder": Message("each table in {name}"),
    "each site": Message("each site's {name}"),
}
HELP_WRITES = {
    "folder": Message("{name}, a CSV file per table"),
    "kept": Message("{names}, kept in this workspace"),
    "sent": Message("{names}, for {role}"),
    "each site": Message("{names}, for each site"),
}
# The files that the other commands read and write.
HELP_FILES = {
    "inspect": ("the file you name", "nothing"),
    "init": (
        "the invitation in this folder",
        "pprl-workspace.yml, the log and any key pair, in this folder",
    ),
    "synth": ("synth.yml", "synth/, a folder of CSV files per site"),
    "sweep": (
        "sweep.yml, and the files it names",
        "a CSV file of the results",
    ),
    "invite": ("project.yml", "every role's invitation, in outbox/<role>/"),
    "bundles": (
        "project.yml, and every role's public key",
        "every role's bundle, locked to its owner's public key, in outbox/<role>/",
    ),
    "guides": (
        "project.yml and deployment.yml",
        "every other role's guide, in outbox/<role>/, and coordinator.guide.pdf",
    ),
    "report": (
        "project.yml, this workspace's log, and each receipt and public key saved here",
        "report.pdf, which pprl destroy keeps",
    ),
    "destroy": (
        "this workspace, to list its files",
        "a receipt in this folder, once every other file is deleted",
    ),
}
HELP_INSPECT_ARGUMENT = "A pprl file or CSV file in the workspace"
# Command-line arguments, as messages describe them.
ARGUMENT_NAMES = {
    "file": "the file to describe",
}
# How each command is written. Where it takes a name, the name is given in
# words, so that no example can be typed in as it is.
HELP_EXAMPLES = {
    "inspect": Message("pprl inspect, then the file's name"),
    "default": Message("pprl {command}"),
}

# The linkage summary, a checklist that pprl link writes to the link agent's
# log only, after this heading. The receipt carries it to the coordinator.
LINKAGE_SUMMARY = "Linkage summary, for the coordinator:"
REPORT_SAME_SECRET = Message(
    "Same secret: {first}-{second}, bit correlation {correlation:.2f}."
)
REPORT_SECRET_UNCONFIRMED = Message(
    "Same secret: {first}-{second}, not confirmed (bit correlation {correlation:.2f})."
)
REPORT_SECRET_UNCHECKED = Message(
    "Same secret: {first}-{second}, not checked (too few records)."
)
REPORT_PAIR = Message(
    "Linked pairs: {first}-{second} {linked:,} ({first} {first_share:.1%}, "
    "{second} {second_share:.1%})."
)
REPORT_PAIR_EXPECTED = Message(
    "Linked pairs: {first}-{second} {linked:,} ({first} {first_share:.1%}, "
    "{second} {second_share:.1%}; expected {expected:.0%} of the smaller site)."
)
REPORT_BEST = Message("Best scores at each other site, {count:,} ({scope}):")
REPORT_ALL = "every record"
REPORT_SAMPLED = Message("a sample, up to {sample:,} per site")
REPORT_BELOW = Message("below {low:.2f}")
REPORT_NEAR = Message("{low:.2f}-{threshold:.2f} near miss")
REPORT_WEAK = Message("{threshold:.2f}-{high:.2f} weak")
REPORT_ABOVE = Message("{high:.2f} and up")
REPORT_FALSE = Message(
    "False pairs, estimated: {first}-{second} {false:,} (95% range {low:,}-{high:,})."
)
REPORT_FALSE_OPEN = Message(
    "False pairs, estimated: {first}-{second} {false:,} (95% range {low:,} or more)."
)
REPORT_MOSTLY_FALSE = Message(
    "False pairs, estimated: {first}-{second}, half or more of the linked pairs."
)
REPORT_NO_FINDINGS = "Findings: none."
REPORT_FINDING = Message("Finding: {text}")
REPORT_RARE = Message(
    "Rare combinations of sites, each shared by {limit} or fewer groups: "
    "{combinations:,}, holding {groups:,} groups."
)
# The axes of the histogram in the coordinator's final report.
HISTOGRAM_SCORE = "Best score"
HISTOGRAM_RECORDS = Message("Records (≤{sample:,} per site, log scale)")
# The text histogram that link writes to the link agent's log, after
# the linkage summary.
HISTOGRAM_TEXT_TITLE = (
    "Best scores, every site, by the lowest score in each row (log scale):"
)
HISTOGRAM_TEXT_KEY = Message(
    "{threshold_mark} threshold {threshold:.2f}; {band_mark} review band "
    "{low:.2f}-{high:.2f}."
)
