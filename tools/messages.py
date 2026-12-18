"""Hold the messages that the developer tools show, besides pprl's own."""

from pprl_kit._wording import Message

TOOL_USAGE = Message(
    "{tool} needs one settings file.",
    "Run `make {tool} FILE=`, with the path of the file after `FILE=`.",
)
INPUT_NOT_FOUND = Message(
    "Cannot find {name}.",
    "Check the path and name of the file or folder.",
)
# The words on each tool's bar, one per step. Each is at most 24 characters.
STEP_GENERATING = "Generating individuals"
STEP_WRITING_SITES = "Writing site files"
STEP_PREPARING = "Preparing records"
STEP_LINKING = "Linking records"


class Label:
    """Labels for the tools' check tables, besides pprl's own."""

    SCENARIO = "scenario"
    SCENARIO_CONTENT = "scenario content"
    THRESHOLDS = "thresholds"
    SETTINGS = "settings"
    ASSESSMENT = "assessment"


THRESHOLDS_INVALID = Message(
    "`thresholds` should be a list of numbers from 0.0 to 1.0, but is {value}.",
    "Write it as a list, such as `thresholds: [0.9, 0.95, 0.975]`.",
)
CONFIG_NOT_TRUE_FALSE = Message(
    "`{key}` should be true or false, but is {value}.",
    "Write `{key}: true` or `{key}: false`.",
)
SWEEP_MISSING_KEY = Message(
    "The config file has no `{key}` setting.",
    "Add `{key}`: a sweep needs `patient_id`, `fields` and `hashing`, written as "
    "in project.yml, and `assessment: true` or `assessment: false`.",
)
SWEEP_PATIENTS_NOT_LIST = Message(
    "`patients` should list 2 or more patient files, but is {value}.",
    "List the patient files, such as "
    "`patients: [site_a/patients.csv, site_b/patients.csv]`.",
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
SWEPT = Message("Linked at {count:threshold(s)}.")
SWEPT_TO_FILE = Message("Linked at {count:threshold(s)}. Wrote {output}.")

# Scenario messages may show scenario values, because a scenario holds only
# synthetic data. Each message starts with the value's location in the YAML,
# such as ``individuals[3].condition[1]: missing `start_date```.

WROTE_DATASET = Message(
    "Wrote the dataset to the folder {output}: {individuals:individual(s)} at "
    "{sites:site(s)}.",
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
