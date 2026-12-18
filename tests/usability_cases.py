"""Define the usability cases: one input given to one command, and what pprl does.

Each Case runs through the CLI, and checks the
exit code and the text the user sees. The cases are grouped by command. The
usability grid lists the kinds of input (``input``), and checks that every
command has a case, or a reason not to, for each kind.

A case states what pprl does today. If that is not what pprl should do, the
case explains why in ``problem``. Fixing the code will then make the case
fail, and the case should be updated to the new behavior, without its
``problem``.
"""

import io
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd
import yaml

from pprl_kit import _bundle, _pprl_file, _wording
from pprl_kit import _messages as msg
from pprl_kit._io import read_strings_csv, read_text, write_text
from pprl_kit._shared import Member
from tests.helpers import (
    HASHING,
    LINKAGE,
    MERGE_TABLES,
    PROJECT_SETTINGS,
    SITE_TABLES,
    SITES,
    SYNTH_ID,
    TEST_PROJECT,
    TEST_SET,
    coordinator_key_file,
    hashed_field,
    other_public_key,
    owner_key_files,
    packed_tables,
    people,
    provenance,
    read_test_bundle,
    site_key,
    with_sites,
    write_again,
    write_locked_tables,
    write_selected,
)
from tests.helpers import SYNTH_FIELDS as FIELDS
from tests.usability_grid import (
    CONFIG_NAMES,
    DEFAULT_CONFIGS,
    DOC_PATH,
    DROP,
    LOCKED,
    Case,
    edited,
    render_markdown,
    repacked,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from pprl_kit._wording import Message

PATIENTS_HEADER = "person_id,name,city,state,zip,dob\n"
CLEANED_HEADER = "study_id,name,city,state,zip,dob\n"


def patients(*rows: str) -> str:
    """Make patient file text, as a site exports it (keyed by person_id)."""
    return PATIENTS_HEADER + "".join(f"{row}\n" for row in rows)


def cleaned_patients(*rows: str) -> str:
    """Make patient file text, as pprl clean writes it (keyed by study_id)."""
    return CLEANED_HEADER + "".join(f"{row}\n" for row in rows)


JOHN = "1,John Example,Boston,MA,02101,1990-01-01"
JANE = "2,Jane Surname,Salem,MA,01970,1985-06-15"
JANE_AS_1 = JANE.replace("2,", "1,", 1)
MALFORMED_CSV = 'person_id,name\n1,Jo,extra,fields\n2,"unclosed\n'
OUTSIDE = "{workspace}/../outside"  # A folder next to the workspace


def with_column(name: str) -> Callable[[Path], str]:
    """Add an extra column to a workspace file."""
    return edited(name, lambda df: df.assign(ward="7"))


def two_sites(name: str) -> Callable[[Path], str]:
    """Give a hash file's last row another site."""
    return edited(
        name, lambda df: df.assign(site=[df["site"][0]] * (len(df) - 1) + ["site_c"])
    )


# ---------------------------------------------------------------------------
# Config files, which mostly behave alike across commands
# ---------------------------------------------------------------------------


_READ_ALIKE = ("empty", "invalid", "repeated-key", "not-mapping")


def config_cases(command: str, **expect: dict | None) -> list[Case]:
    """Make the config-file cases for a command.

    ``expect`` maps a case name below to the Case arguments (says, accepted,
    crashes, problem) to use instead of those for commands that read a
    config file. A value of None leaves that case out.
    """
    usual: dict[str, dict[str, Any]] = {
        "missing": {"says": (msg.CONFIG_NOT_FOUND, "missing.yml")},
        "empty": {"says": msg.CONFIG_EMPTY},
        "invalid": {"says": msg.CONFIG_NOT_YAML},
        "repeated-key": {"says": (msg.CONFIG_KEY_REPEATED, "line 3", "line 1")},
        "not-mapping": {"says": msg.CONFIG_NOT_MAPPING},
        "outside": {"says": (msg.NAME_OUTSIDE, "The config file name")},
        "absolute": {"says": (msg.NAME_OUTSIDE, "The config file name")},
        "unknown-key": {"says": (msg.CONFIG_UNKNOWN_KEYS, "colour")},
        "reserved-key": {"says": (msg.CONFIG_RESERVED_KEYS, "data_folder")},
    }
    inputs: dict[str, tuple[str, str, dict[str, Any]]] = {
        "missing": (
            "config-missing",
            "named a config file that is not there",
            {"argv": (command, "missing.yml")},
        ),
        "empty": ("config-empty", "gave an empty config file", {"config_text": ""}),
        "invalid": (
            "config-invalid",
            "gave a config file that is not YAML",
            {"config_text": ": : : not valid yaml ["},
        ),
        "repeated-key": (
            "repeated-key",
            "gave the same key twice",
            {"config_text": "name: Example\npatient_id: person_id\nname: Another\n"},
        ),
        "not-mapping": (
            "config-not-mapping",
            "gave a list instead of key: value lines",
            {"config_text": "- patients.csv\n- hashes.csv\n"},
        ),
        "outside": (
            "config-outside",
            "named a config file outside the workspace (../outside.yml)",
            {
                "files": {"../outside.yml": yaml.dump(DEFAULT_CONFIGS[command])},
                "argv": (command, "../outside.yml"),
            },
        ),
        "absolute": (
            "config-outside",
            "named the config file by its absolute path",
            {"argv": (command, "{workspace}/" + CONFIG_NAMES[command])},
        ),
        "unknown-key": (
            "unknown-key",
            "added a key the command does not know (colour)",
            {"config": {"colour": "teal"}},
        ),
        "reserved-key": (
            "reserved-key",
            "set an internal key (data_folder)",
            {"config": {"data_folder": "elsewhere"}},
        ),
    }
    return [
        Case(command, input_key, did, **setup, **(expect.get(name, usual[name]) or {}))
        for name, (input_key, did, setup) in inputs.items()
        if expect.get(name, usual[name]) is not None
        # Every config file is read the same way, so these run only on
        # bundles.
        and not (command == "guides" and name in _READ_ALIKE)
    ]


# ---------------------------------------------------------------------------
# pprl, bundles
# ---------------------------------------------------------------------------


def _holds(entry: dict, holds: str) -> bool:
    """Tell whether an entry of `people` holds the role or site ``holds``."""
    return holds in (entry.get("role"), entry.get("site"))


def _people_with(holds: str, **changes: object) -> list[dict]:
    """Return the test project's `people`, with one entry's settings changed.

    The entry is the one that holds the role or site ``holds``. A change to
    DROP removes that setting.
    """
    return [
        {key: value for key, value in (entry | changes).items() if value is not DROP}
        if _holds(entry, holds)
        else entry
        for entry in people()
    ]


def _people_without(holds: str) -> list[dict]:
    """Return the test project's `people`, without the entry that holds ``holds``."""
    return [entry for entry in people() if not _holds(entry, holds)]


PPRL = [
    Case(
        "pprl",
        "no-command",
        "ran pprl alone",
        msg.HELP_FOOTER,
        argv=(),
    ),
    Case(
        "pprl",
        "unknown-command",
        "ran pprl nonexistent",
        (msg.UNKNOWN_COMMAND, "nonexistent"),
        argv=("nonexistent",),
    ),
    Case(
        "pprl",
        "misspelled-command",
        "ran pprl hahs",
        (msg.UNKNOWN_COMMAND_NEAR, "hahs", "pprl hash"),
        argv=("hahs",),
    ),
    Case(
        "pprl",
        "version",
        "ran pprl --version",
        f"pprl-kit {version('pprl-kit')}",
        argv=("--version",),
        accepted=True,
    ),
    Case(
        "pprl",
        "valid",
        "ran pprl --help, in a workspace (every command)",
        msg.HELP_GROUPS[-1][0],
        argv=("--help",),
        accepted=True,
    ),
    Case(
        "pprl",
        "valid",
        "ran pprl hash --help, in a workspace (its files, by their names there)",
        "outbox/link/site_a.hashes.pprl, for the link agent",
        argv=("hash", "--help"),
        accepted=True,
    ),
    Case(
        "pprl",
        "valid",
        "ran pprl pack --help, in a workspace (the private key among its files)",
        "site_a.clean.pprl, site_a.private_key.pprl, site_a.linkage.pprl",
        argv=("pack", "--help"),
        accepted=True,
    ),
]


BUNDLES_WROTE = (
    "Wrote outbox/site_a/site_a.bundle.pprl, outbox/site_b/site_b.bundle.pprl"
)


def _scores_rules(**selection: object) -> dict:
    """Make `tables` for project.yml: the scores table, with ``selection``.

    ``selection`` gives any of the table's settings, such as `keep`.
    """
    rules = MERGE_TABLES["scores"] | {"keep": [], "censor": []}
    return {"scores": rules | selection}


# A table with only a primary key, as project.yml gives it.
NO_RULES: dict[str, object] = {
    "primary_key": ["person_id"],
    "keep": [],
    "censor": [],
    "columns": {},
}

ANA = {"name": "Ana Example", "email": "ana@example.org"}

# The mistakes in `people`, `waive_role_separation`, `output` and
# `site_priority`. pprl bundles checks them as pprl invite and pprl guides do.
PEOPLE_CASES = [
    Case(
        "bundles",
        "missing-key",
        "left out the email address of the link agent",
        (
            msg.PERSON_SETTINGS_MISSING,
            "the person with `role: link` leaves out the setting email.",
        ),
        config={"people": _people_with("link", email=DROP)},
    ),
    Case(
        "bundles",
        "missing-key",
        "named a person who holds no role and no site",
        (msg.PERSON_HOLDS_NOTHING, "the person in entry 7"),
        config={"people": [*people(), ANA]},
    ),
    Case(
        "bundles",
        "missing-key",
        "named nobody as the link agent",
        (msg.ROLE_MISSING, "role link."),
        config={"people": _people_without("link")},
    ),
    Case(
        "bundles",
        "wrong-type",
        "gave a person as a name alone",
        (msg.PERSON_NOT_BLOCK, "the person in entry 7 is Ana Example"),
        config={"people": [*people(), "Ana Example"]},
    ),
    Case(
        "bundles",
        "wrong-type",
        "gave an email address without an @",
        (msg.PERSON_CONTACT_INVALID, "the person with `role: merge`"),
        config={"people": _people_with("merge", email="max.example.org")},
    ),
    Case(
        "bundles",
        "wrong-type",
        "gave a person an empty list of roles",
        (msg.PERSON_ROLE_INVALID, "has empty"),
        config={"people": _people_with("recipient", role=[])},
    ),
    Case(
        "bundles",
        "unknown-choice",
        "gave a person the role of a site",
        (msg.PERSON_ROLE_INVALID, "the person with `role: site` has site"),
        config={"people": _people_with("site_a", site=DROP, role="site")},
    ),
    Case(
        "bundles",
        "project",
        "named a pprl version other than the one running",
        (msg.PPRL_VERSION_INVALID, "`pprl_version` is 4.2.0,"),
        config={"pprl_version": "4.2.0"},
    ),
    Case(
        "bundles",
        "unknown-choice",
        "asked for a linkage report",
        (msg.OUTPUT_INVALID, "is linkage_report"),
        config={"output": "linkage_report"},
    ),
    Case(
        "bundles",
        "wrong-type",
        "waived role separation in words",
        (msg.WAIVE_INVALID, "is sometimes"),
        config={"waive_role_separation": "sometimes"},
    ),
    Case(
        "bundles",
        "project",
        "named two people as the link agent",
        (msg.ROLE_REPEATED, "role link."),
        config={"people": [*people(), ANA | {"role": "link"}]},
    ),
    Case(
        "bundles",
        "project",
        "gave the coordinator a site too",
        (msg.ROLES_COMBINED, "the person with `site: site_a` holds more than one"),
        config={
            "people": [
                entry | {"site": "site_a"} if _holds(entry, "coordinator") else entry
                for entry in _people_without("site_a")
            ]
        },
    ),
    Case(
        "bundles",
        "project",
        "gave the merge agent the recipient's role too",
        (msg.ROLES_COMBINED, "the person with `role: merge` holds more than one"),
        config={
            "people": _people_with("merge", role=["merge", "recipient"])[:-1],
        },
    ),
    Case(
        "bundles",
        "project",
        "gave two people the same email address, in other capitals",
        (
            msg.EMAILS_REPEATED,
            "the person with `site: site_b`, the person with `role: link`",
        ),
        config={"people": _people_with("site_b", email="LEE@example.org")},
    ),
    Case(
        "bundles",
        "project",
        "waived role separation, though every role is held by a different person",
        msg.WAIVE_UNNEEDED,
        config={"waive_role_separation": True},
    ),
    Case(
        "bundles",
        "project",
        "left a site out of the site priority",
        (msg.SITE_PRIORITY_INVALID, "is [site_a]. The sites are: site_a, site_b."),
        config={"site_priority": ["site_a"]},
    ),
    Case(
        "bundles",
        "project",
        "listed a site twice in the site priority",
        msg.SITE_PRIORITY_INVALID,
        config={"site_priority": ["site_a", "site_b", "site_a"]},
    ),
    Case(
        "bundles",
        "every-choice",
        "gave the link agent's role as a list of one",
        BUNDLES_WROTE,
        config={"people": _people_with("link", role=["link"])},
        accepted=True,
    ),
    Case(
        "bundles",
        "every-choice",
        "put the second site first in the site priority",
        BUNDLES_WROTE,
        config={"site_priority": ["site_b", "site_a"]},
        accepted=True,
    ),
]


BUNDLES = [
    *config_cases("bundles", missing=None, outside=None, absolute=None),
    Case(
        "bundles",
        "config-missing",
        "has no project.yml",
        (msg.CONFIG_NOT_FOUND, "project.yml"),
        config_text=DROP,
    ),
    *(
        Case(
            "bundles",
            "missing-key",
            f"left out {what}",
            (msg.SETTINGS_MISSING, f"{place} leaves out the setting {key}."),
            config=config,
        )
        for what, place, key, config in (
            (
                "the id column",
                "The config file project.yml",
                "patient_id",
                {"patient_id": DROP},
            ),
            (
                "a field's type, for a field that is text",
                "The field name in `fields`",
                "type",
                {"fields": FIELDS | {"name": {"weight": 1, "required": False}}},
            ),
            (
                "the rule for what merge does with a table's columns",
                "The table scores",
                "columns",
                {
                    "tables": {
                        "scores": {"primary_key": [SYNTH_ID], "keep": [], "censor": []}
                    }
                },
            ),
        )
    ),
    Case(
        "bundles",
        "wrong-type",
        "gave each site with an email address, instead of a list of people",
        msg.PEOPLE_NOT_LIST,
        config={"people": {"site_a": "ana@example.org", "site_b": "ben@example.org"}},
    ),
    Case(
        "bundles",
        "wrong-type",
        "gave a site name with a space",
        (msg.NAMES_BAD_CHARACTERS, "site a"),
        config=with_sites(["site a", "site_b"]),
    ),
    Case(
        "bundles",
        "out-of-range",
        "gave a threshold above 1",
        msg.THRESHOLD_INVALID,
        config={"linkage": LINKAGE | {"threshold": 1.5}},
    ),
    Case(
        "bundles",
        "out-of-range",
        "gave an expected overlap of 0",
        (msg.EXPECTED_OVERLAP_INVALID, "is 0."),
        config={"linkage": LINKAGE | {"expected_overlap": 0}},
    ),
    Case(
        "bundles",
        "out-of-range",
        "gave an expected overlap above 1",
        (msg.EXPECTED_OVERLAP_INVALID, "is 1.5"),
        config={"linkage": LINKAGE | {"expected_overlap": 1.5}},
    ),
    Case(
        "bundles",
        "wrong-type",
        "gave the expected overlap as a percentage, in text",
        (msg.EXPECTED_OVERLAP_INVALID, "is 20%"),
        config={"linkage": LINKAGE | {"expected_overlap": "20%"}},
    ),
    Case(
        "bundles",
        "out-of-range",
        "gave a hash length that is not a whole number of bytes",
        (msg.HASH_LENGTH_INVALID, "is 1020"),
        config={"hashing": HASHING | {"hash_length": 1020}},
    ),
    Case(
        "bundles",
        "out-of-range",
        "gave a hash length that is a multiple of 8, but not a power of 2",
        (msg.HASH_LENGTH_INVALID, "is 1000"),
        config={"hashing": HASHING | {"hash_length": 1000}},
    ),
    Case(
        "bundles",
        "out-of-range",
        "gave a hash length too short for its fields",
        (msg.HASH_LENGTH_INVALID, "is 32"),
        config={"hashing": HASHING | {"hash_length": 32}},
    ),
    Case(
        "bundles",
        "out-of-range",
        "gave a fill ratio of 0",
        (msg.FILL_RATIO_INVALID, "is 0"),
        config={"hashing": HASHING | {"fill_ratio": 0}},
    ),
    Case(
        "bundles",
        "wrong-type",
        "gave the fill ratio as text",
        (msg.FILL_RATIO_INVALID, "is full"),
        config={"hashing": HASHING | {"fill_ratio": "full"}},
    ),
    Case(
        "bundles",
        "out-of-range",
        "asked for a negative number of XOR folds",
        msg.XOR_FOLDS_INVALID,
        config={"hashing": HASHING | {"xor_folds": -1}},
    ),
    Case(
        "bundles",
        "out-of-range",
        "asked for more XOR folds than the hash length allows",
        (msg.XOR_FOLDS_TOO_MANY, "at most 6"),
        config={"hashing": HASHING | {"xor_folds": 7}},
    ),
    Case(
        "bundles",
        "wrong-type",
        "gave a project salt that is not text",
        msg.PROJECT_SALT_INVALID,
        config={"hashing": HASHING | {"project_salt": 1234}},
    ),
    *(
        Case(
            "bundles",
            "wrong-type",
            f"gave {what} as text, not a block of settings",
            (msg.BLOCK_INVALID, f"`{what}`", "is zip"),
            config={"hashing": hashing},
        )
        for what, hashing in (
            ("hashing", "zip"),
            ("record_salt", HASHING | {"record_salt": "zip"}),
        )
    ),
    Case(
        "bundles",
        "out-of-range",
        "gave a record salt of no length",
        (msg.RECORD_SALT_LENGTH_INVALID, "is 0"),
        config={"hashing": HASHING | {"record_salt": {"field": "zip", "length": 0}}},
    ),
    Case(
        "bundles",
        "out-of-range",
        "gave a record salt of a column that is not hashed",
        msg.RECORD_SALT_NOT_A_FIELD,
        config={
            "hashing": HASHING | {"record_salt": {"field": "shoe_size", "length": None}}
        },
    ),
    *(
        Case("bundles", input_key, did, says, config=config)
        for input_key, did, says, config in (
            (
                "wrong-type",
                "gave the fields as a file name",
                msg.FIELDS_NOT_SETTINGS,
                {"fields": "fields.json"},
            ),
            (
                "wrong-type",
                "gave empty fields",
                (msg.FIELDS_NOT_SETTINGS, "but is empty"),
                {"fields": {}},
            ),
            (
                "wrong-type",
                "gave a field as its weight alone",
                (msg.BLOCK_INVALID, "The field name in `fields`", "is 0.45"),
                {"fields": FIELDS | {"name": 0.45}},
            ),
            (
                "wrong-type",
                "gave a field's weight as a word",
                (msg.FIELD_BAD_WEIGHT, "The weight of the field name"),
                {"fields": FIELDS | {"name": hashed_field(1) | {"weight": "high"}}},
            ),
            (
                "out-of-range",
                "gave a field a weight of 0",
                (msg.FIELD_BAD_WEIGHT, "The weight of the field city"),
                {"fields": FIELDS | {"city": hashed_field(0)}},
            ),
            (
                "out-of-range",
                "gave a field a weight that is not a number (.nan)",
                (msg.FIELD_BAD_WEIGHT, "The weight of the field city"),
                {"fields": FIELDS | {"city": hashed_field(float("nan"))}},
            ),
            (
                "out-of-range",
                "gave a field an infinite weight (.inf)",
                (msg.FIELD_BAD_WEIGHT, "The weight of the field city"),
                {"fields": FIELDS | {"city": hashed_field(float("inf"))}},
            ),
            (
                "unknown-key",
                "gave a field its bits, as an earlier release did",
                (msg.SETTINGS_UNKNOWN, "The field dob"),
                {"fields": FIELDS | {"dob": hashed_field(300, "date") | {"bits": 300}}},
            ),
            (
                "unknown-choice",
                "gave a field a type that does not exist",
                (msg.FIELD_BAD_TYPE, "The field dob"),
                {"fields": FIELDS | {"dob": hashed_field(300, "day")}},
            ),
            (
                "wrong-type",
                "made a field required with a word other than true",
                (msg.FIELD_BAD_REQUIRED, "the field dob"),
                {
                    "fields": FIELDS
                    | {"dob": hashed_field(0.25) | {"required": "always"}}
                },
            ),
            (
                "wrong-type",
                "gave the id as a list of columns",
                msg.ID_COLUMN_INVALID,
                {"patient_id": ["person_id", "visit_id"]},
            ),
            (
                "project",
                "named a field as the id column",
                (msg.ID_COLUMN_IS_FIELD, "`patient_id` is name"),
                {"patient_id": "name"},
            ),
            (
                "project",
                "named pprl's own study_id as the id column",
                (msg.ID_COLUMN_RESERVED, "`patient_id` is study_id"),
                {"patient_id": "study_id"},
            ),
            (
                "project",
                "gave a table a primary key without the id column",
                (msg.PRIMARY_KEY_INVALID, "includes person_id"),
                {"tables": _scores_rules(primary_key=["score"])},
            ),
            (
                "project",
                "gave a rule a column the table does not have",
                (msg.RULE_INVALID, "names ward, which is not a column of scores"),
                {"tables": _scores_rules(keep=[{"not_empty": "ward"}])},
            ),
            (
                "unknown-choice",
                "gave a rule that does not exist (not_null)",
                (msg.RULE_INVALID, "should be one of `not_empty`"),
                {"tables": _scores_rules(keep=[{"not_null": "score"}])},
            ),
            (
                "wrong-type",
                "listed a rule's values as numbers, not in quotes",
                (msg.RULE_INVALID, "each in quotes"),
                {"tables": _scores_rules(keep=[{"one_of": {"score": [5, 7]}}])},
            ),
            (
                "wrong-type",
                "gave keep as one rule, not a list",
                (msg.KEEP_INVALID, "should be a list of rules"),
                {"tables": _scores_rules(keep={"not_empty": "score"})},
            ),
            (
                "project",
                "matched a found_in rule without the id column",
                (msg.RULE_INVALID, "person_id among them"),
                {
                    "tables": _scores_rules(
                        keep=[{"found_in": {"table": "visits", "on": ["score"]}}]
                    )
                    | {"visits": NO_RULES}
                },
            ),
            (
                "project",
                "looked in a table the project does not have",
                (msg.RULE_INVALID, "looks in visits"),
                {
                    "tables": _scores_rules(
                        keep=[{"found_in": {"table": "visits", "on": ["person_id"]}}]
                    )
                },
            ),
            (
                "project",
                "made two tables' found_in rules look in each other",
                (msg.RULES_CIRCULAR, "scores, visits"),
                {
                    "tables": _scores_rules(
                        keep=[{"found_in": {"table": "visits", "on": ["person_id"]}}]
                    )
                    | {
                        "visits": NO_RULES
                        | {
                            "keep": [
                                {"found_in": {"table": "scores", "on": ["person_id"]}}
                            ],
                        }
                    }
                },
            ),
            (
                "project",
                "censored a column of the primary key",
                (msg.CENSOR_INVALID, "none in its `primary_key`"),
                {"tables": _scores_rules(censor=["person_id"])},
            ),
        )
    ),
    Case(
        "bundles",
        "every-choice",
        "gave every kind of rule, and a censored column",
        BUNDLES_WROTE,
        config={
            "tables": _scores_rules(
                keep=[
                    {"not_empty": "score"},
                    {"one_of": {"score": ["5", "7"]}},
                    {"found_in": {"table": "visits", "on": ["person_id"]}},
                ],
            )
            | {
                "visits": NO_RULES
                | {
                    "columns": {"ward": {"prefer": ["first_site"]}},
                    "censor": ["ward"],
                }
            }
        },
        accepted=True,
    ),
    Case(
        "bundles",
        "every-choice",
        "hashed dob as text instead of a date",
        BUNDLES_WROTE,
        config={"fields": FIELDS | {"dob": hashed_field(300)}},
        accepted=True,
    ),
    Case(
        "bundles",
        "too-few",
        "named one site",
        (msg.SITES_TOO_FEW, "names 1."),
        config=with_sites(["site_a"]),
    ),
    Case(
        "bundles",
        "project",
        "gave a site to two people",
        (msg.NAMES_REPEATED, "site_a"),
        config=with_sites(["site_a", "site_b", "site_a"]),
    ),
    Case(
        "bundles",
        "project",
        "named a site for the merge agent",
        (msg.NAMES_OF_ROLES, "the role's: merge"),
        config=with_sites(["site_a", "merge"]),
    ),
    *PEOPLE_CASES,
    Case(
        "bundles",
        "output-exists",
        "already has outbox/site_a/site_a.bundle.pprl",
        (msg.BUNDLE_EXISTS, "outbox/site_a/site_a.bundle.pprl"),
        files={"outbox/site_a/site_a.bundle.pprl": "an earlier bundle\n"},
    ),
    Case(
        "bundles",
        "valid",
        "made a project with two sites",
        (
            BUNDLES_WROTE,
            (
                "outbox/merge/merge.bundle.pprl, "
                "outbox/recipient/recipient.bundle.pprl, "
                "each signed, and locked to its owner's public key"
            ),
        ),
        accepted=True,
        creates="outbox/recipient/recipient.bundle.pprl",
    ),
]

# ---------------------------------------------------------------------------
# The bundle, for every pprl command in a workspace
# ---------------------------------------------------------------------------

# Each pprl command's bundle, and a command that another role runs.
_OTHER_ROLE = {"link": "merge", "merge": "link"}


def _resaved(path: Path) -> bytes:
    """Resave a bundle's bytes, as an editor would.

    The editor uses Windows line endings, and changes a byte it can't show.
    """
    changed = path.read_bytes().replace(b"\n", b"\r\n")
    return changed[:-1] + bytes([changed[-1] ^ 1])


def _replaced(path: Path) -> bytes:
    """Rewrite a site's bundle's bytes, as a later run of pprl bundles would.

    The settings are the same, but in a different bundle set, locked anew
    to the site's public key.
    """
    staged = path.with_name("replaced.tmp")
    site = _pprl_file.read_header(path)["site"]
    contents = read_test_bundle(path, site)
    contents["bundle_set"] = OTHER_SET
    public = path.parent / "outbox" / "coordinator" / f"{site}.public_key.pprl"
    _bundle.write(
        staged,
        contents,
        site_key(),
        _pprl_file.read(public),
        signing_file=coordinator_key_file(),
    )
    data = staged.read_bytes()
    staged.unlink()
    return data


def _forged(path: Path) -> bytes:
    """Rewrite a site's bundle's bytes, as anyone with its public key could."""
    contents = read_test_bundle(path, "site_a")
    staged = path.with_name("forged.tmp")
    _bundle.write(
        staged,
        contents,
        site_key("0" * 64),
        owner_key_files("site_a")[1],
        signing_file=coordinator_key_file(bytes([9]) * 32),
    )
    data = staged.read_bytes()
    staged.unlink()
    return data


def bundle_cases() -> list[Case]:
    """Make the cases for the bundle that a command reads its settings from.

    Every command reads the bundle the same way, so these run only on hash.
    """
    command, name = "hash", "site_a.bundle.pprl"
    return [
        Case(
            command,
            "bundle-missing",
            "ran it in a workspace without its bundle",
            (msg.BUNDLE_MISSING, name),
            bundle_text=DROP,
        ),
        Case(
            command,
            "bundle-changed",
            "opened and saved the bundle in an editor",
            (msg.BUNDLE_UNUSABLE, msg.BUNDLE_REASONS["not a bundle"]()),
            bundle_text=_resaved,
        ),
        Case(
            command,
            "bundle-changed",
            "put in a bundle from a later set, but kept the files of the earlier",
            (msg.FILE_OTHER_SET, CLEANED_FILE),
            bundle_text=_replaced,
        ),
        Case(
            command,
            "bundle-other",
            "put in a bundle that someone other than the coordinator made",
            (msg.BUNDLE_NOT_SIGNED, name),
            bundle_text=_forged,
        ),
        Case(
            command,
            "bundle-other",
            "put another project's bundle in the workspace",
            (msg.BUNDLE_UNUSABLE, msg.BUNDLE_REASONS["other workspace"]()),
            bundle={"project": {"id": OTHER_PROJECT, "name": "Other"}},
        ),
    ]


def setting_case(command: str) -> Case:
    """Make the case for a command whose bundle lacks a setting it needs."""
    role = _OTHER_ROLE.get(command, "link")
    return Case(
        command,
        "setting-missing",
        f"ran it in {msg.owner(role)}'s workspace",
        (msg.SETTING_MISSING, f"pprl {command} needs the setting"),
        role=role,
    )


OTHER_PROJECT = "11111111-1111-4111-8111-111111111111"
OTHER_SET = "22222222-2222-4222-8222-222222222222"
# The id of a hash file that another run of pprl hash wrote.
OTHER_HASHES = "33333333-3333-4333-8333-333333333333"

# ---------------------------------------------------------------------------
# pprl files, for every command that reads one
# ---------------------------------------------------------------------------


def _bundle_bytes(folder: Path) -> bytes:
    """Read the bytes of the workspace's own bundle, or of a site's bundle.

    The coordinator's workspace has no bundle, so it uses a site's.
    """
    bundles = [p for p in Path(folder).glob("*.pprl") if _bundle.is_bundle_name(p.name)]
    if bundles:
        return bundles[0].read_bytes()
    staged = Path(folder) / ".staged.pprl"
    _bundle.write(
        staged,
        {
            "project": {"id": TEST_PROJECT, "name": PROJECT_SETTINGS["name"]},
            "bundle_set": TEST_SET,
            "role": "merge",
            "patient_id": SYNTH_ID,
            "sites": list(SITES),
            "tables": MERGE_TABLES,
        },
        {"public": other_public_key()},
        owner_key_files("merge")[1],
        signing_file=coordinator_key_file(),
    )
    data = staged.read_bytes()
    staged.unlink()
    return data


def _resaved_file(name: str) -> Callable[[Path], bytes]:
    """Make file bytes for a pprl file resaved by an editor, with a byte changed.

    The workspace's pprl file ``name`` is changed as an editor would leave
    it when saving with Windows line endings, and one byte is changed, as a
    spreadsheet would change it.
    """

    def data(folder: Path) -> bytes:
        original = (Path(folder) / name).read_bytes()
        changed = original.replace(b"\n", b"\r\n")
        return changed[:-1] + bytes([changed[-1] ^ 1])

    return data


def pprl_cases(
    command: str,
    name: str,
    *,
    skip: Iterable[str] = (),
    **expect: str | Message | tuple,
) -> list[Case]:
    """Make the cases for a pprl file ``name`` that a command reads.

    There is one case per kind of pprl file mistake, with the message it
    gets. ``expect`` replaces the usual message for a case, and ``skip``
    leaves cases out.
    """
    usual = {
        "not-pprl": (
            "gave a CSV file where its pprl file belongs",
            msg.NOT_A_PPRL_FILE,
            "study_id,hash\n1,AA==\n",
        ),
        "pprl-damaged": (
            "gave a pprl file opened and saved in a spreadsheet",
            msg.FILE_DAMAGED,
            _resaved_file(name),
        ),
        "pprl-other-kind": (
            "gave another kind of pprl file under its name",
            msg.FILE_OTHER_KIND,
            repacked(name, kind="bundle" if name.endswith("tables.pprl") else "tables"),
        ),
        "pprl-bundle": (
            "gave a bundle under the file's name",
            msg.FILE_IS_BUNDLE,
            _bundle_bytes,
        ),
        "pprl-other-project": (
            "gave a file of another project",
            msg.FILE_OTHER_PROJECT,
            repacked(name, project=OTHER_PROJECT),
        ),
        "pprl-other-set": (
            "gave a file made with an earlier set of bundles",
            msg.FILE_OTHER_SET,
            repacked(name, bundle_set=OTHER_SET),
        ),
        "pprl-other-site": (
            "gave another site's file under its name",
            msg.FILE_OF_OTHER_SITE,
            repacked(name, site="site_c"),
        ),
        "pprl-other-release": (
            "gave a file written by another release",
            (msg.FILE_OTHER_RELEASE, "pprl-kit 0.0.1"),
            repacked(name, release="0.0.1"),
        ),
    }
    return [
        Case(command, key, did, expect.get(key, says), files={name: data})
        for key, (did, says, data) in usual.items()
        if key not in skip
    ]


# ---------------------------------------------------------------------------
# select
# ---------------------------------------------------------------------------

SELECTED = "Wrote the selected tables to site_a.selected.pprl."


def exported(text: str) -> dict:
    """Make case files: tables/scores.csv, the table that select reads."""
    return {"files": {"tables/scores.csv": text}}


def _scores_selection(**selection: object) -> dict:
    """Make case arguments: the bundle's `tables`, with the scores ``selection``.

    ``selection`` gives the scores table's `keep` and `censor`.
    """
    return {"bundle": {"tables": {"scores": SITE_TABLES["scores"] | selection}}}


SELECT = [
    setting_case("select"),
    Case(
        "select",
        "input-missing",
        "has no scores table in tables/",
        (msg.SELECT_TABLE_MISSING, "tables/scores.csv"),
        files={"tables/scores.csv": DROP},
    ),
    Case(
        "select", "input-empty", "gave an empty table", msg.FILE_EMPTY, **exported("")
    ),
    Case(
        "select",
        "header-only",
        "gave a table with only a header, and no other table",
        ("scores: kept 0 of 0 rows.", msg.SELECT_NOTHING_KEPT),
        **exported("person_id,score\n"),
    ),
    Case(
        "select",
        "bad-format",
        "gave a value other than a number, which highest needs",
        (msg.SELECT_VALUES_BAD, "row 3", "run pprl select again"),
        **exported("person_id,score\n1,5\n2,high\n3,\n"),
    ),
    Case(
        "select",
        "output-exists",
        "already has the file it writes",
        (msg.OUTPUT_EXISTS, "site_a.selected.pprl"),
        files={"site_a.selected.pprl": "earlier output\n"},
    ),
    Case(
        "select",
        "missing-column",
        "gave a table without its score column",
        (msg.MISSING_COLUMNS, "missing the column score"),
        **exported("person_id\n1\n"),
    ),
    Case(
        "select",
        "extra-columns",
        "gave a table with a column the bundle does not name (ignored)",
        (msg.IGNORED_COLUMNS, "the column ward of tables/scores.csv"),
        files={"tables/scores.csv": with_column("tables/scores.csv")},
        accepted=True,
    ),
    Case(
        "select",
        "bad-format",
        "gave an empty person_id, and one with a space after it",
        (msg.EXPORT_IDS_INVALID, "rows 2, 4", "run pprl select again"),
        **exported("person_id,score\n,5\n2,7\n3 ,3\n"),
    ),
    Case(
        "select",
        "duplicate-id",
        "gave two rows with the same primary key",
        (msg.SELECT_KEY_REPEATED, "rows 2, 3"),
        **exported("person_id,score\n1,5\n1,7\n2,3\n"),
    ),
    Case(
        "select",
        "duplicate-id",
        "gave two rows with the same primary key, one left out by a rule",
        ("scores: kept 2 of 3 rows.", SELECTED),
        **_scores_selection(keep=[{"not_empty": "score"}]),
        **exported("person_id,score\n1,5\n1,\n2,3\n"),
        accepted=True,
    ),
    Case(
        "select",
        "selection",
        "has rows its rules leave out, said rule by rule",
        (
            "scores: kept 2 of 4 rows.",
            "Left out 1 row: score is empty.",
            "Left out 1 row: score is not one of 2 listed values.",
            SELECTED,
        ),
        **_scores_selection(
            keep=[{"not_empty": "score"}, {"one_of": {"score": ["5", "7"]}}]
        ),
        **exported("person_id,score\n1,5\n2,\n3,9\n4,7\n"),
        accepted=True,
    ),
    Case(
        "select",
        "selection",
        "has a censored column, emptied",
        ("Emptied score in every row kept.", SELECTED),
        **_scores_selection(censor=["score"]),
        accepted=True,
    ),
    Case(
        "select",
        "selection",
        "has a bundle whose rule names a column the table does not have",
        (msg.RULE_INVALID, "names ward", _wording.ESCALATE),
        **_scores_selection(keep=[{"not_empty": "ward"}]),
    ),
    Case(
        "select",
        "valid",
        "selected the rows of the site's tables",
        (SELECTED, "scores: kept 10 of 10 rows."),
        accepted=True,
        creates="site_a.selected.pprl",
    ),
]

# ---------------------------------------------------------------------------
# clean
# ---------------------------------------------------------------------------

DOB_REQUIRED = FIELDS | {"dob": hashed_field(0.25, "date", required=True)}
ALL_CLEAR = "Wrote site_a.clean.pprl, with a new study_id"


def raw_file(text: str) -> dict:
    """Make case files: patients.csv, the raw export clean reads, as ``text``."""
    return {"files": {"patients.csv": text}}


def raw(*rows: str) -> dict:
    """Make case files: patients.csv, the raw export that clean reads."""
    return {"files": {"patients.csv": patients(*rows)}}


SELECTED_FILE = "site_a.selected.pprl"


def _only_patients(count: int) -> Callable[[Path], bytes]:
    """Make file bytes for site_a's selected tables, with only some patients.

    Only the first ``count`` patients are the study's patients.
    """
    return repacked(SELECTED_FILE, lambda df: df.iloc[:count], member=Member.COHORT)


CLEAN = [
    setting_case("clean"),
    Case(
        "clean",
        "input-missing",
        "has no selected tables file (pprl select was not run)",
        (msg.FILE_NOT_FOUND, SELECTED_FILE),
        files={SELECTED_FILE: DROP},
    ),
    Case(
        "clean",
        "selection",
        "gave patients that pprl select did not keep (left out)",
        (msg.CLEAN_NOT_SELECTED, "Left out 6 rows of patients.csv", ALL_CLEAR),
        files={SELECTED_FILE: _only_patients(4)},
        accepted=True,
    ),
    Case(
        "clean",
        "selection",
        "has no row for some of the study's patients",
        (msg.CLEAN_NO_ROW, "8 patients in the selected tables"),
        **raw(JOHN, JANE),
        accepted=True,
    ),
    Case(
        "clean",
        "selection",
        "wrote each person_id with a leading zero that the tables do not have",
        (msg.CLEAN_NOBODY, "person_id"),
        **raw("0" + JOHN, "0" + JANE),
    ),
    Case(
        "clean",
        "bad-format",
        "gave an empty person_id, and one with a space before it",
        (msg.EXPORT_IDS_INVALID, "rows 2, 3", "run pprl clean again"),
        **raw(JOHN.replace("1,", ",", 1), " " + JANE),
    ),
    Case(
        "clean",
        "input-missing",
        "has no patients.csv",
        (msg.FILE_NOT_FOUND, "patients.csv"),
        files={"patients.csv": DROP},
    ),
    Case(
        "clean",
        "input-empty",
        "gave an empty patient file",
        (msg.FILE_EMPTY, "patients.csv"),
        files={"patients.csv": ""},
    ),
    Case(
        "clean",
        "header-only",
        "gave a patient file with only a header",
        msg.FILE_NO_ROWS,
        files={"patients.csv": PATIENTS_HEADER},
    ),
    Case(
        "clean",
        "input-malformed",
        "gave a malformed CSV",
        (msg.FILE_MALFORMED, "patients.csv"),
        files={"patients.csv": MALFORMED_CSV},
    ),
    Case(
        "clean",
        "output-exists",
        "already has the cleaned file",
        (msg.OUTPUT_EXISTS, "site_a.clean.pprl"),
        files={"site_a.clean.pprl": "earlier output\n"},
    ),
    Case(
        "clean",
        "missing-column",
        "gave a file without the fields' columns",
        (msg.MISSING_COLUMNS, "missing the columns name, city, state, zip, dob"),
        files={"patients.csv": "person_id,nickname\n1,Jo\n"},
    ),
    Case(
        "clean",
        "missing-column",
        "gave a file without its id column",
        (msg.MISSING_COLUMNS, "missing the column person_id"),
        files={"patients.csv": "patient_id,name,city,state,zip,dob\n1,Jo,,,,\n"},
    ),
    Case(
        "clean",
        "extra-columns",
        "gave a patient file with a column that is not a field (ignored)",
        (msg.IGNORED_COLUMNS, "the column ward of patients.csv"),
        files={"patients.csv": with_column("patients_a.csv")},
        accepted=True,
    ),
    Case(
        "clean",
        "duplicate-id",
        "gave two rows with the same person_id",
        (msg.EXPORT_DUPLICATE_IDS, "of person_id on more than one row: rows 2, 3"),
        **raw(JOHN, JANE_AS_1),
    ),
    *(
        Case("clean", "bad-format", did, (msg.EXPORT_BAD_FORMAT, *says), **raw(*rows))
        for did, says, rows in (
            (
                "wrote a date of birth as mm/dd/yyyy",
                ("dob column", "row 2"),
                (JOHN.replace("1990-01-01", "03/15/1990"), JANE),
            ),
            (
                "gave a date of birth with a time, as Excel writes it",
                ("dob column", "row 2"),
                (JOHN.replace("1990-01-01", "1990-01-01 00:00:00"), JANE),
            ),
            (
                "gave a ZIP code of 4 digits",
                ("zip column", "dropped a leading zero"),
                (JOHN.replace("02101", "2101"), JANE),
            ),
            (
                "gave a ZIP+4 code",
                ("zip column", "row 2"),
                (JOHN.replace("02101", "02101-1234"), JANE),
            ),
            (
                "gave a state in lowercase, and one in full",
                ("state column", "rows 2, 3"),
                (JOHN.replace(",MA,", ",ma,"), JANE.replace(",MA,", ",Massachusetts,")),
            ),
            (
                "put spaces around a state",
                ("state column", "row 2"),
                (JOHN.replace(",MA,", ", MA ,"), JANE),
            ),
        )
    ),
    *(
        Case("clean", "kept-values", did, says, **raw(row, JANE), accepted=True)
        for did, says, row in (
            (
                "gave a row with no identifying value (not hashed)",
                (msg.CLEAN_NO_IDENTIFIERS, "1 patient in patients.csv", "row 2"),
                "1,,,,,",
            ),
            (
                "gave names with spaces, accents and odd characters (kept as they are)",
                ALL_CLEAR,
                JOHN.replace("John Example", " José ??? O'Example "),
            ),
            (
                "gave a placeholder name, NULL (kept: names are never judged)",
                ALL_CLEAR,
                JOHN.replace("John Example", "NULL"),
            ),
        )
    ),
    Case(
        "clean",
        "kept-values",
        "gave a row with no value in a required field (not hashed)",
        (msg.CLEAN_NO_REQUIRED, "in the dob column", "row 2"),
        bundle={"fields": DOB_REQUIRED},
        **raw(JOHN.replace("1990-01-01", ""), JANE),
        accepted=True,
    ),
    Case(
        "clean",
        "kept-values",
        "gave no row with a value in a required field",
        (msg.CLEAN_NOBODY, "8 have no row in patients.csv, 1 have no identifying"),
        bundle={"fields": DOB_REQUIRED},
        **raw(JOHN.replace("1990-01-01", ""), "2,,,,,"),
    ),
    Case(
        "clean",
        "valid",
        "cleaned a patient file that needed no changes",
        ALL_CLEAR,
        accepted=True,
        creates="site_a.clean.pprl",
    ),
]


def copied(name: str) -> Callable[[Path], bytes]:
    """Make file bytes: the workspace's file ``name``, unchanged."""

    def data(folder: Path) -> bytes:
        return (Path(folder) / name).read_bytes()

    return data


# ---------------------------------------------------------------------------
# hash
# ---------------------------------------------------------------------------

# The end of the message that hash shows once it has written its file.
HASHED = "from site_a to outbox/link/site_a.hashes.pprl."
CLEANED_FILE = "site_a.clean.pprl"


def _clean_file(text: str) -> Callable[[Path], bytes]:
    """Make file bytes for a cleaned patient file of site_a, as pprl clean writes it.

    The file's rows are the CSV ``text``.
    """

    def data(folder: Path) -> bytes:
        rows = read_strings_csv(io.StringIO(text))
        staged = Path(folder) / ".cleaned.pprl"
        _pprl_file.write(
            staged,
            "clean",
            {"patients": rows},
            provenance=provenance("site_a"),
        )
        result = staged.read_bytes()
        staged.unlink()
        return result

    return data


def cleaned(text: str) -> dict:
    """Make case files: site_a.clean.pprl, the cleaned file that hash reads.

    The file holds the rows of the CSV ``text``.
    """
    return {"files": {CLEANED_FILE: _clean_file(text)}}


HASH = [
    *bundle_cases(),
    setting_case("hash"),
    *pprl_cases("hash", CLEANED_FILE, skip=("pprl-other-kind",)),
    Case(
        "hash",
        "pprl-other-kind",
        "gave its packed tables under the cleaned file's name",
        msg.FILE_OTHER_KIND,
        files={CLEANED_FILE: copied("site_a.tables.pprl")},
    ),
    Case(
        "hash",
        "input-missing",
        "has no cleaned file (pprl clean was not run)",
        (msg.FILE_NOT_FOUND, CLEANED_FILE),
        files={CLEANED_FILE: DROP},
    ),
    Case(
        "hash",
        "input-missing",
        "has no private key (it was deleted)",
        (msg.PRIVATE_KEY_MISSING, "site_a.private_key.pprl"),
        files={"site_a.private_key.pprl": DROP},
    ),
    Case(
        "hash",
        "input-empty",
        "gave an empty cleaned file",
        msg.NOT_A_PPRL_FILE,
        files={CLEANED_FILE: ""},
    ),
    Case(
        "hash",
        "header-only",
        "gave a cleaned file without rows",
        msg.FILE_NO_ROWS,
        **cleaned(CLEANED_HEADER),
    ),
    Case(
        "hash",
        "missing-column",
        "gave a cleaned file without the fields' columns",
        (msg.MISSING_COLUMNS, "missing the columns name, city, state, zip, dob"),
        **cleaned("study_id,nickname\n1,Jo\n"),
    ),
    Case(
        "hash",
        "missing-column",
        "gave a cleaned file without study_id",
        (msg.MISSING_COLUMNS, "missing the column study_id"),
        **cleaned(patients(JOHN)),
    ),
    Case(
        "hash",
        "duplicate-id",
        "gave two rows with the same study_id",
        (msg.DUPLICATE_IDS, "of study_id on more than one row"),
        **cleaned(cleaned_patients(JOHN, JANE_AS_1)),
    ),
    Case(
        "hash",
        "extra-columns",
        "gave a column that is not a field",
        (msg.UNEXPECTED_COLUMNS, "ward"),
        files={
            CLEANED_FILE: repacked(
                CLEANED_FILE, lambda df: df.assign(ward="7"), member="patients"
            )
        },
    ),
    *(
        Case("hash", "bad-format", did, says, **cleaned(text))
        for did, says, text in (
            (
                "wrote a date of birth as mm/dd/yyyy",
                (msg.BAD_FORMAT, "dob column", "row 2"),
                cleaned_patients(JOHN.replace("1990-01-01", "03/15/1990")),
            ),
            (
                "gave a date of birth that does not exist",
                (msg.BAD_FORMAT, "dob column", "row 2"),
                cleaned_patients(JOHN.replace("1990-01-01", "1990-02-30")),
            ),
            (
                "gave a ZIP code that lost its leading zero",
                (msg.BAD_FORMAT, "zip column", "row 2"),
                cleaned_patients(JOHN.replace("02101", "2101")),
            ),
            (
                "wrote a state in lowercase (pprl clean refuses it)",
                (msg.BAD_FORMAT, "state column", "row 2"),
                cleaned_patients(JOHN.replace(",MA,", ",ma,")),
            ),
            (
                "put spaces around a study_id",
                (msg.IDS_INVALID, "row 2"),
                cleaned_patients(" " + JOHN, JANE),
            ),
            (
                "gave a row with no identifying value (pprl clean sets it aside)",
                (msg.NO_IDENTIFIERS, "row 3"),
                cleaned_patients(JOHN, "3,,,,,"),
            ),
            (
                "listed every row in the wrong format, not just the first",
                (msg.BAD_FORMAT, "rows 2, 3"),
                cleaned_patients(
                    JOHN.replace("02101", "2101"), JANE.replace("01970", "1970")
                ),
            ),
        )
    ),
    Case(
        "hash",
        "bad-format",
        "left a date of birth empty (a missing value)",
        HASHED,
        **cleaned(cleaned_patients(JOHN.replace("1990-01-01", ""))),
        accepted=True,
    ),
    Case(
        "hash",
        "output-exists",
        "already has the hash file",
        (msg.OUTPUT_EXISTS, "outbox/link/site_a.hashes.pprl"),
        files={"outbox/link/site_a.hashes.pprl": "earlier output\n"},
    ),
    Case(
        "hash",
        "valid",
        "gave names with spaces, accents and odd characters (kept as they are)",
        HASHED,
        **cleaned(
            cleaned_patients(JOHN.replace("John Example", " José ??? O'Example "))
        ),
        accepted=True,
    ),
    Case(
        "hash",
        "valid",
        "hashed a cleaned file",
        HASHED,
        accepted=True,
        creates="outbox/link/site_a.hashes.pprl",
    ),
]

# ---------------------------------------------------------------------------
# pack
# ---------------------------------------------------------------------------

PACKED = (
    "Wrote the selected tables to outbox/merge/site_a.tables.pprl, with person "
    "keys in place of person_id."
)
LINKAGE_FILE = "site_a.linkage.pprl"
SENT_HASHES = "outbox/link/site_a.hashes.pprl"


def _selected_file(text: str) -> Callable[[Path], bytes]:
    """Make file bytes for site_a's selected tables file, as pprl select writes it.

    Its scores table holds the rows of the CSV ``text``.
    """

    def data(folder: Path) -> bytes:
        rows = read_strings_csv(io.StringIO(text))
        staged = Path(folder) / ".selected.pprl"
        write_selected(staged, "site_a", {"scores": rows})
        result = staged.read_bytes()
        staged.unlink()
        return result

    return data


def _recleaned(folder: Path) -> bytes:
    """Make file bytes for site_a's cleaned file, from the workspace's selected file.

    The file is written as clean writes it, but keeps the cleaned file's id,
    so that the linkage file still names it.
    """
    original = _pprl_file.read(Path(folder) / CLEANED_FILE)
    selected_file = _pprl_file.read(Path(folder) / SELECTED_FILE, lazy=True)
    staged = Path(folder) / ".cleaned.pprl"
    kept = ("kind", "project", "bundle_set", "site", "id")
    write_again(
        staged,
        original.members,
        {key: original.header[key] for key in kept}
        | {"inputs": [selected_file.lineage]},
    )
    result = staged.read_bytes()
    staged.unlink()
    return result


def selected(text: str) -> dict:
    """Make case files: site_a.selected.pprl, the selected tables that pack reads.

    It holds the rows of the CSV ``text``, and comes with the cleaned file
    made from it.
    """
    return {"files": {SELECTED_FILE: _selected_file(text), CLEANED_FILE: _recleaned}}


PACK = [
    setting_case("pack"),
    Case(
        "pack",
        "input-missing",
        "has no selected tables file (pprl select was not run)",
        (msg.FILE_NOT_FOUND, SELECTED_FILE),
        files={SELECTED_FILE: DROP},
    ),
    Case(
        "pack",
        "input-missing",
        "has no cleaned file (pprl clean was not run)",
        (msg.FILE_NOT_FOUND, CLEANED_FILE),
        files={CLEANED_FILE: DROP},
    ),
    Case(
        "pack",
        "input-missing",
        "has no private key (it was deleted)",
        (msg.PRIVATE_KEY_MISSING, "site_a.private_key.pprl"),
        files={"site_a.private_key.pprl": DROP},
    ),
    Case(
        "pack",
        "input-missing",
        "has no linkage file (the link agent has not sent it)",
        (msg.FILE_NOT_FOUND, LINKAGE_FILE),
        files={LINKAGE_FILE: DROP},
    ),
    Case(
        "pack",
        "input-missing",
        "has no hash file in its outbox (it was moved after it was sent)",
        (msg.FILE_NOT_FOUND, SENT_HASHES),
        files={SENT_HASHES: DROP},
    ),
    Case(
        "pack",
        "input-empty",
        "gave an empty selected tables file",
        msg.NOT_A_PPRL_FILE,
        files={SELECTED_FILE: ""},
    ),
    Case(
        "pack",
        "header-only",
        "gave a selected table without rows (written as it is)",
        PACKED,
        **selected("person_id,score\n"),
        accepted=True,
    ),
    Case(
        "pack",
        "output-exists",
        "already has the file it writes",
        (msg.OUTPUT_EXISTS, "outbox/merge/site_a.tables.pprl"),
        files={"outbox/merge/site_a.tables.pprl": "earlier output\n"},
    ),
    Case(
        "pack",
        "missing-column",
        "gave a selected table without its score column",
        (msg.FILE_DAMAGED, SELECTED_FILE),
        **selected("person_id\n1\n"),
    ),
    Case(
        "pack",
        "extra-columns",
        "gave a selected table with a column the bundle does not name",
        (msg.FILE_DAMAGED, SELECTED_FILE),
        **selected("person_id,score,ward\n1,5,7\n"),
    ),
    Case(
        "pack",
        "duplicate-id",
        "gave a selected table whose primary key repeats",
        (msg.PACK_NOT_SELECTED, "2 rows of the table scores"),
        **selected("person_id,score\n1,5\n1,7\n2,3\n"),
    ),
    Case(
        "pack",
        "selection",
        "gave a selected row that the project's rules leave out",
        (msg.PACK_NOT_SELECTED, "1 row of the table scores"),
        bundle={
            "tables": {
                "scores": SITE_TABLES["scores"] | {"keep": [{"not_empty": "score"}]}
            }
        },
        **selected("person_id,score\n1,5\n2,\n"),
    ),
    Case(
        "pack",
        "selection",
        "gave a selected row with a value in a censored column",
        (msg.PACK_NOT_SELECTED, "1 row of the table scores"),
        bundle={"tables": {"scores": SITE_TABLES["scores"] | {"censor": ["score"]}}},
        **selected("person_id,score\n1,\n2,3\n"),
    ),
    Case(
        "pack",
        "unknown-ids",
        "gave rows of patients whom the cleaned file does not list",
        (msg.PACK_UNKNOWN_PATIENTS, "2 rows of the tables"),
        **selected("person_id,score\n1,5\n999,7\n,3\n"),
    ),
    Case(
        "pack",
        "other-selection",
        "ran select again after clean",
        (msg.PACK_OTHER_SELECTION, "site_a.clean.pprl was not made from"),
        files={CLEANED_FILE: repacked(CLEANED_FILE, inputs=[])},
    ),
    Case(
        "pack",
        "other-linkage",
        "gave site_b's linkage file under its name",
        msg.FILE_OF_OTHER_SITE,
        files={LINKAGE_FILE: copied("site_b.linkage.pprl")},
    ),
    Case(
        "pack",
        "other-linkage",
        "gave a linkage file of another project",
        msg.FILE_OTHER_PROJECT,
        files={LINKAGE_FILE: repacked(LINKAGE_FILE, project=OTHER_PROJECT)},
    ),
    Case(
        "pack",
        "other-linkage",
        "gave a linkage file made with an earlier set of bundles",
        msg.FILE_OTHER_SET,
        files={LINKAGE_FILE: repacked(LINKAGE_FILE, bundle_set=OTHER_SET)},
    ),
    Case(
        "pack",
        "other-linkage",
        "ran pprl hash again after the hashes were sent",
        (msg.PACK_OTHER_HASHES, "site_a.linkage.pprl was not linked from"),
        files={SENT_HASHES: repacked("site_a.hashes.pprl")},
    ),
    Case(
        "pack",
        "other-linkage",
        "ran pprl clean again after the hashes were sent",
        (msg.FILE_OTHER_RUN, "site_a.clean.pprl and site_a.linkage.pprl"),
        files={CLEANED_FILE: repacked(CLEANED_FILE)},
    ),
    Case(
        "pack",
        "other-linkage",
        "gave a linkage file that leaves out a study_id",
        msg.PACK_LINKAGE_STUDY_IDS,
        files={LINKAGE_FILE: repacked(LINKAGE_FILE, lambda df: df.iloc[1:])},
    ),
    Case(
        "pack",
        "other-linkage",
        "gave a linkage file that repeats a study_id",
        msg.PACK_LINKAGE_STUDY_IDS,
        files={
            LINKAGE_FILE: repacked(
                LINKAGE_FILE, lambda df: pd.concat([df, df.iloc[:1]], ignore_index=True)
            )
        },
    ),
    Case(
        "pack",
        "valid",
        "packed the site's selected tables",
        PACKED,
        accepted=True,
        creates="outbox/merge/site_a.tables.pprl",
    ),
]

# ---------------------------------------------------------------------------
# unpack
# ---------------------------------------------------------------------------

MERGED_FILE = "merged.pprl"
PRIVATE_KEY = "recipient.private_key.pprl"

UNPACK = [
    Case(
        "unpack",
        "input-missing",
        "has no merged dataset file (the merge agent has not sent it)",
        (msg.FILE_NOT_FOUND, MERGED_FILE),
        files={MERGED_FILE: DROP},
    ),
    Case(
        "unpack",
        "input-missing",
        "has no private key (it was deleted)",
        (msg.PRIVATE_KEY_MISSING, PRIVATE_KEY),
        files={PRIVATE_KEY: DROP},
    ),
    Case(
        "unpack",
        "input-empty",
        "gave an empty merged dataset file",
        msg.NOT_A_PPRL_FILE,
        files={MERGED_FILE: ""},
    ),
    Case(
        "unpack",
        "output-exists",
        "already has a merged/ folder",
        (msg.OUTPUT_EXISTS, "merged"),
        files={"merged/scores.csv": "earlier output\n"},
    ),
    *(
        Case(
            "unpack",
            "not-recipient",
            f"ran it in {msg.owner(role, site)}'s workspace",
            (msg.UNPACK_NOT_RECIPIENT, "runs only in the recipient's workspace"),
            role=role,
        )
        for role, site in (("site", "site_a"), ("merge", None))
    ),
    Case(
        "unpack",
        "valid",
        "unpacked the merged dataset that the merge agent sent",
        f"Unlocked {MERGED_FILE}, and wrote its tables to merged/.",
        accepted=True,
        creates="merged/scores.csv",
    ),
]

# ---------------------------------------------------------------------------
# link and sweep, which both read hash files
# ---------------------------------------------------------------------------


LINKED = "Wrote each site's linkage file: outbox/site_a/site_a.linkage.pprl"
SITE_B_HASHES = "site_b.hashes.pprl"
LINK_PRIVATE_KEY = "link.private_key.pprl"


def site_b_hashes(data: object) -> dict:
    """Make case files: site_b.hashes.pprl, one of the two files that link reads."""
    return {"files": {SITE_B_HASHES: data}}


LINK = [
    setting_case("link"),
    Case(
        "link",
        "different-secrets",
        "linked a site's hashes made with another secret (nothing links)",
        LINKED,
        **site_b_hashes(copied(f"{LOCKED}other_secret.hashes.pprl")),
        accepted=True,
    ),
    Case(
        "link",
        "input-missing",
        "has no hash file from site_b",
        (msg.FILE_NOT_FOUND, SITE_B_HASHES),
        files={SITE_B_HASHES: DROP},
    ),
    Case(
        "link",
        "input-missing",
        "has no private key (it was deleted)",
        (msg.PRIVATE_KEY_MISSING, LINK_PRIVATE_KEY),
        files={LINK_PRIVATE_KEY: DROP},
    ),
    Case(
        "link",
        "input-empty",
        "gave an empty hash file",
        msg.NOT_A_PPRL_FILE,
        **site_b_hashes(""),
    ),
    Case(
        "link",
        "output-exists",
        "already has site_b's linkage file",
        (msg.OUTPUT_EXISTS, "outbox/site_b/site_b.linkage.pprl"),
        files={"outbox/site_b/site_b.linkage.pprl": "earlier output\n"},
    ),
    Case(
        "link",
        "hash-length",
        "linked 1024-bit hashes with 512-bit ones",
        (
            msg.HASH_LENGTH_MISMATCH,
            "site_a.hashes.pprl has 1024 bits, site_b.hashes.pprl has 512 bits",
        ),
        **site_b_hashes(copied(f"{LOCKED}512.hashes.pprl")),
    ),
    Case(
        "link",
        "valid",
        "linked two sites (a linkage file for each site)",
        LINKED,
        accepted=True,
        creates="outbox/site_b/site_b.linkage.pprl",
    ),
]

# ---------------------------------------------------------------------------
# merge
# ---------------------------------------------------------------------------

MERGED = "merged into 12 rows"
MERGE_PRIVATE_KEY = "merge.private_key.pprl"


def scores_config(score: dict) -> dict:
    """Make merge rules for the scores table, with ``score`` as its score rule."""
    return {
        "tables": {
            "scores": {
                "primary_key": ["person_id"],
                "columns": {"score": score},
            }
        }
    }


def site_table(site: str, change: Callable[[pd.DataFrame], pd.DataFrame]) -> dict:
    """Make case files: a site's packed tables, with its scores table changed.

    The scores table is passed through ``change``.
    """
    name = f"{site}.tables.pprl"
    return {name: repacked(name, change, member="scores")}


def _tables_without_scores(folder: Path) -> bytes:
    """Make file bytes for site_b's packed tables, without its scores table."""
    path = Path(folder) / "site_b.tables.pprl"
    original = _pprl_file.read(path)
    scores = packed_tables(path)["scores"]
    staged = Path(folder) / ".tables.pprl"
    write_locked_tables(
        staged,
        {"visits": scores.rename(columns={"score": "visit"})},
        provenance=provenance("site_b"),
        inputs=original.header["inputs"],
    )
    data = staged.read_bytes()
    staged.unlink()
    return data


def _tables_of_another_link(folder: Path) -> bytes:
    """Make file bytes for site_b's packed tables, as packed after another link.

    They are written as pack writes them, with a linkage file from a run of
    pprl link on another hash file of site_a's.
    """
    path = Path(folder) / "site_b.tables.pprl"
    original = _pprl_file.read(path)
    [linkage] = original.header["inputs"]
    hashes = [
        entry | {"id": OTHER_HASHES} if entry["site"] == "site_a" else entry
        for entry in linkage["inputs"]
    ]
    staged = Path(folder) / ".relinked.pprl"
    write_locked_tables(
        staged,
        packed_tables(path),
        provenance=provenance("site_b"),
        inputs=[linkage | {"inputs": hashes}],
    )
    data = staged.read_bytes()
    staged.unlink()
    return data


MERGE = [
    setting_case("merge"),
    Case(
        "merge",
        "other-run",
        "gave site_b's tables, packed with a linkage file of another run of link",
        (msg.MERGE_OTHER_LINKAGE, "The tables of site_b were packed"),
        files={"site_b.tables.pprl": _tables_of_another_link},
    ),
    Case(
        "merge",
        "merge-config",
        "asked for a strategy that does not exist",
        (msg.STRATEGY_UNKNOWN, "lowest"),
        bundle=scores_config({"prefer": [{"lowest": "score"}]}),
    ),
    Case(
        "merge",
        "merge-config",
        "used highest",
        MERGED,
        bundle=scores_config({"prefer": [{"highest": "score"}]}),
        accepted=True,
    ),
    Case(
        "merge",
        "merge-config",
        "used first_site",
        MERGED,
        bundle=scores_config({"prefer": ["first_site"]}),
        accepted=True,
    ),
    Case(
        "merge",
        "merge-config",
        "used latest",
        MERGED,
        files={
            **site_table("site_a", lambda df: df.assign(date="2024-01-01")),
            **site_table("site_b", lambda df: df.assign(date="2024-02-01")),
        },
        bundle={
            "tables": {
                "scores": {
                    "primary_key": ["person_id"],
                    "columns": {
                        "score": {"prefer": [{"latest": "date"}]},
                        "date": {"same_row_as": "score"},
                    },
                }
            }
        },
        accepted=True,
    ),
    Case(
        "merge",
        "merge-config",
        "used top_ordinal",
        MERGED,
        bundle=scores_config(
            {
                "prefer": [
                    {
                        "top_ordinal": {
                            "column": "score",
                            "scale": [str(n) for n in range(40)],
                        }
                    }
                ]
            }
        ),
        accepted=True,
    ),
    Case(
        "merge",
        "input-missing",
        "has not received site_b's tables",
        (msg.FILE_NOT_FOUND, "site_b.tables.pprl"),
        files={"site_b.tables.pprl": DROP},
    ),
    Case(
        "merge",
        "input-missing",
        "has no private key (it was deleted)",
        (msg.PRIVATE_KEY_MISSING, MERGE_PRIVATE_KEY),
        files={MERGE_PRIVATE_KEY: DROP},
    ),
    Case(
        "merge",
        "input-empty",
        "gave an empty tables file",
        msg.NOT_A_PPRL_FILE,
        files={"site_b.tables.pprl": ""},
    ),
    Case(
        "merge",
        "header-only",
        "gave site_b's table without rows",
        "merged into 10 rows",
        files=site_table("site_b", lambda df: df.iloc[0:0]),
        accepted=True,
    ),
    Case(
        "merge",
        "output-exists",
        "already has the merged dataset file",
        (msg.OUTPUT_EXISTS, "outbox/recipient/merged.pprl"),
        files={"outbox/recipient/merged.pprl": "earlier output\n"},
    ),
    Case(
        "merge",
        "missing-column",
        "gave one site's table without person_key",
        (msg.MISSING_COLUMNS, "scores is missing the column person_key"),
        files=site_table("site_a", lambda df: df.drop(columns="person_key")),
    ),
    Case(
        "merge",
        "extra-columns",
        "gave a site table with a column the merge rules do not declare",
        (msg.COLUMNS_UNDECLARED, "ward"),
        files=site_table("site_a", lambda df: df.assign(ward="7")),
    ),
    Case(
        "merge",
        "merge-config",
        "gave top_ordinal a scale that misses some values",
        (msg.VALUES_NOT_IN_SCALE, "site_a.tables.pprl, table scores"),
        bundle=scores_config(
            {"prefer": [{"top_ordinal": {"column": "score", "scale": ["Low", "High"]}}]}
        ),
    ),
    Case(
        "merge",
        "merge-config",
        "gave latest no column to compare",
        msg.STRATEGY_COLUMN,
        bundle=scores_config({"prefer": [{"latest": {}}]}),
    ),
    Case(
        "merge",
        "merge-config",
        "wrote prefer as one strategy, not a list",
        msg.PREFER_NOT_LIST,
        bundle=scores_config({"prefer": {"highest": "score"}}),
    ),
    Case(
        "merge",
        "merge-config",
        "named two strategies in one item of prefer",
        (msg.PREFER_ITEM, "Item 1"),
        bundle=scores_config(
            {
                "prefer": [
                    {
                        "highest": "score",
                        "latest": "score",
                    }
                ]
            }
        ),
    ),
    Case(
        "merge",
        "merge-config",
        "took score from the row of a column that does not exist",
        (msg.SAME_ROW_UNKNOWN, "nonexistent"),
        bundle=scores_config({"same_row_as": "nonexistent"}),
    ),
    Case(
        "merge",
        "merge-config",
        "used highest on text",
        (msg.VALUES_NOT_NUMBERS, "in site_a.tables.pprl, table scores."),
        files=site_table("site_a", lambda df: df.assign(score="text")),
    ),
    Case(
        "merge",
        "merge-config",
        "declared a column with no rule",
        (msg.COLUMN_RULE_INVALID, "none of them"),
        bundle=scores_config({}),
    ),
    Case(
        "merge",
        "merge-config",
        "gave a column rule an unknown key",
        (msg.SETTINGS_UNKNOWN, "strategy"),
        bundle=scores_config({"strategy": "highest"}),
    ),
    Case(
        "merge",
        "merge-config",
        "declared a column the data does not have",
        (msg.COLUMNS_NOT_IN_DATA, "ward"),
        bundle={
            "tables": {
                "scores": {
                    "primary_key": ["person_id"],
                    "columns": {
                        "score": {"prefer": [{"highest": "score"}]},
                        "ward": {"drop": True},
                    },
                }
            }
        },
    ),
    Case(
        "merge",
        "merge-config",
        "gave a table an unknown key",
        (msg.SETTINGS_UNKNOWN, "has the setting column,"),
        bundle={"tables": {"scores": {"primary_key": ["person_id"], "column": {}}}},
    ),
    Case(
        "merge",
        "bad-format",
        "used latest on dates written mm/dd/yyyy",
        (msg.VALUES_NOT_DATES, "in site_a.tables.pprl, table scores."),
        files={
            **site_table("site_a", lambda df: df.assign(date="01/02/2024")),
            **site_table("site_b", lambda df: df.assign(date="2024-02-01")),
        },
        bundle={
            "tables": {
                "scores": {
                    "primary_key": ["person_id"],
                    "columns": {
                        "score": {"prefer": [{"latest": "date"}]},
                        "date": {"same_row_as": "score"},
                    },
                }
            }
        },
    ),
    Case(
        "merge",
        "merge-config",
        "left out primary_key",
        msg.PRIMARY_KEY_INVALID,
        bundle={"tables": {"scores": {"columns": {"score": {"drop": True}}}}},
    ),
    Case(
        "merge",
        "merge-data",
        "has no scores table from site_b",
        (msg.SITE_TABLE_MISSING, "site_b.tables.pprl has no table scores"),
        files={"site_b.tables.pprl": _tables_without_scores},
    ),
    Case(
        "merge",
        "valid",
        "merged the scores table",
        MERGED,
        accepted=True,
        creates="outbox/recipient/merged.pprl",
    ),
]

# ---------------------------------------------------------------------------
# inspect
# ---------------------------------------------------------------------------

# Lines that inspect shows. A pprl file's labels line up after "Bundle set:",
# and a CSV file's line up after "Columns:".
DESCRIBED = "Bits:        1024"


def described(label: str, value: object) -> str:
    """Write a line that inspect shows for a pprl file."""
    return f"{label:<11}  {value}"


INSPECT = [
    Case(
        "inspect",
        "no-arguments",
        "gave no file name",
        (msg.MISSING_ARGUMENTS, "the file to describe"),
        argv=("inspect",),
    ),
    Case(
        "inspect",
        "outside-path",
        "gave file as an absolute path",
        msg.NAME_OUTSIDE,
        argv=("inspect", "{workspace}/site_a.hashes.pprl"),
    ),
    Case(
        "inspect",
        "outside-path",
        "gave file as ../outside.csv",
        msg.NAME_OUTSIDE,
        files={"../outside.csv": patients(JOHN)},
        argv=("inspect", "../outside.csv"),
    ),
    Case(
        "inspect",
        "input-missing",
        "named a file that is not there",
        (msg.FILE_NOT_FOUND, "missing.pprl"),
        argv=("inspect", "missing.pprl"),
    ),
    Case(
        "inspect",
        "input-empty",
        "gave an empty file",
        msg.FILE_EMPTY,
        files={"empty.csv": ""},
        argv=("inspect", "empty.csv"),
    ),
    Case(
        "inspect",
        "input-malformed",
        "gave a malformed CSV",
        msg.FILE_MALFORMED,
        files={"bad.csv": MALFORMED_CSV},
        argv=("inspect", "bad.csv"),
    ),
    Case(
        "inspect",
        "pprl-damaged",
        "gave a hash file opened and saved in a spreadsheet",
        msg.FILE_DAMAGED,
        files={"site_a.hashes.pprl": _resaved_file("site_a.hashes.pprl")},
        argv=("inspect", "site_a.hashes.pprl"),
    ),
    Case(
        "inspect",
        "pprl-other-release",
        "described a file written by another release",
        described("Release:", "0.0.1"),
        files={"old.pprl": repacked("site_a.hashes.pprl", release="0.0.1")},
        argv=("inspect", "old.pprl"),
        accepted=True,
    ),
    Case(
        "inspect",
        "valid",
        "described a hash file",
        (
            DESCRIBED,
            described("Type:", "hash file"),
            described("Site:", "site_a"),
            described("Made from:", "cleaned patient file (site_a)"),
        ),
        argv=("inspect", "site_a.hashes.pprl"),
        accepted=True,
    ),
    Case(
        "inspect",
        "valid",
        "described a cleaned patient file",
        described("Holds:", "patients: 10 rows"),
        argv=("inspect", "site_a.clean.pprl"),
        accepted=True,
    ),
    Case(
        "inspect",
        "valid",
        "described a linkage file",
        described("Type:", "linkage file"),
        argv=("inspect", "site_a.linkage.pprl"),
        accepted=True,
    ),
    Case(
        "inspect",
        "valid",
        "described a CSV file",
        ("Type:     a CSV file", "Rows:     10"),
        argv=("inspect", "patients_a.csv"),
        accepted=True,
    ),
]

NOT_UTF8 = (msg.FILE_NOT_UTF8, "latin.csv")
LATIN = {
    "latin.csv": patients(JOHN.replace("John Example", "José Last")).encode("cp1252")
}

NOT_UTF8_CASES = [
    Case(
        "inspect",
        "not-utf8",
        "gave a file saved in a Windows encoding",
        NOT_UTF8,
        files=LATIN,
        argv=("inspect", "latin.csv"),
    ),
    Case(
        "clean",
        "not-utf8",
        "gave a patient file saved in a Windows encoding",
        (msg.FILE_NOT_UTF8, "patients.csv"),
        files={"patients.csv": LATIN["latin.csv"]},
    ),
]


# ---------------------------------------------------------------------------
# How a file was saved, for every command that reads one
# ---------------------------------------------------------------------------


def as_saved(name: str, change: Callable[[str], str]) -> Callable[[Path], str]:
    """Make file text: the workspace file ``name``, with ``change`` applied to it."""

    def text(folder: Path) -> str:
        return change(read_text(Path(folder) / name))

    return text


def _blank_row(text: str) -> str:
    header, rest = text.split("\n", 1)
    return f"{header}\n\n{rest}"


def _short_row(text: str) -> str:
    lines = text.split("\n")
    lines[1] = lines[1].rsplit(",", 1)[0]
    return "\n".join(lines)


# For each command: the file it reads (its fixed name, or for inspect, the name
# it is given), the input file it is a copy of, and what the command says when
# it reads that file without problems. select and sweep read CSV files with
# the same code, so they have no cases here.
SAVED_FILES = (
    ("clean", "patients.csv", "patients_a.csv", ALL_CLEAR),
    ("inspect", "saved.csv", "patients_a.csv", "Rows:     10"),
)


def _naming(command: str, name: str, text: str | Callable[[Path], str]) -> dict:
    """Make case arguments that give the file ``name``, with ``text``, to a command.

    inspect gets the name on the command line. clean reads it by its fixed
    name.
    """
    files = {name: text}
    if command == "inspect":
        return {"files": files, "argv": ("inspect", name)}
    return {"files": files}


SAVED_CASES = [
    Case(
        command,
        input_key,
        did,
        success if says is None else says,
        **_naming(command, name, as_saved(source, change)),
        accepted=says is None,
    )
    for command, name, source, success in SAVED_FILES
    for input_key, did, change, says in (
        (
            "saved-variants",
            (
                "gave a file with a byte-order mark and Windows line endings, as "
                "Excel's CSV UTF-8 saves it (read as usual)"
            ),
            lambda text: ("\ufeff" + text.replace("\n", "\r\n")).encode(),
            None,
        ),
        (
            "blank-rows",
            "gave a file with an empty row after the header",
            _blank_row,
            (msg.BLANK_ROWS, "row 2"),
        ),
        (
            "ragged-rows",
            "gave a file whose first row lacks its last value",
            _short_row,
            (msg.RAGGED_ROWS, "row 2"),
        ),
        (
            "wrong-separator",
            "gave a file separated by semicolons",
            lambda text: text.replace(",", ";"),
            msg.WRONG_SEPARATOR,
        ),
    )
]

COLUMN_NAME_CASES = [
    Case(
        "clean",
        "column-names",
        "gave a file with two empty columns at the right, as a spreadsheet can "
        "leave (ignored)",
        msg.WROTE_CLEANED,
        **raw_file(patients(JOHN, JANE).replace("\n", ",,\n")),
        accepted=True,
    ),
    Case(
        "inspect",
        "column-names",
        "gave a file with two empty columns at the right",
        (msg.UNNAMED_COLUMNS, "2 columns without a name"),
        files={"odd.csv": patients(JOHN).replace("\n", ",,\n")},
        argv=("inspect", "odd.csv"),
    ),
    Case(
        "clean",
        "column-names",
        "gave a file with a column name written twice",
        (msg.DUPLICATE_COLUMNS, "named name"),
        **raw_file(patients(JOHN).replace("dob", "name", 1)),
    ),
    Case(
        "clean",
        "column-names",
        "gave a file with spaces after the commas of its header",
        (msg.SPACED_COLUMNS, '" name"'),
        **raw_file(patients(JOHN).replace(",", ", ", 5)),
    ),
]

GUIDES_WROTE = (
    "Wrote outbox/site_a/site_a.guide.pdf, outbox/site_b/site_b.guide.pdf, "
    "outbox/link/link.guide.pdf, outbox/merge/merge.guide.pdf"
)
GUIDES = [
    *config_cases("guides", missing=None, outside=None, absolute=None),
    Case(
        "guides",
        "config-missing",
        "has no project.yml",
        (msg.CONFIG_NOT_FOUND, "project.yml"),
        config_text=DROP,
    ),
    Case(
        "guides",
        "missing-key",
        "left out the people",
        (msg.SETTINGS_MISSING, "leaves out the setting people."),
        config={"people": DROP},
    ),
    Case(
        "guides",
        "missing-key",
        "named nobody as the merge agent",
        (msg.ROLE_MISSING, "role merge."),
        config={"people": _people_without("merge")},
    ),
    Case(
        "guides",
        "wrong-type",
        "gave a site's participant as a name alone",
        (msg.PERSON_NOT_BLOCK, "the person in entry 2 is Ana Example"),
        config={
            "people": [
                "Ana Example" if _holds(entry, "site_a") else entry
                for entry in people()
            ]
        },
    ),
    Case(
        "guides",
        "wrong-type",
        "gave the pprl version as a number",
        (msg.PPRL_VERSION_INVALID, "`pprl_version` is 5.0,"),
        config={"pprl_version": 5.0},
    ),
    Case(
        "guides",
        "too-few",
        "named one site",
        msg.SITES_TOO_FEW,
        config=with_sites(["site_a"]),
    ),
    Case(
        "guides",
        "project",
        "gave the merge agent the recipient's role too",
        msg.ROLES_COMBINED,
        config={
            "people": _people_with("merge", role=["merge", "recipient"])[:-1],
        },
    ),
    Case(
        "guides",
        "output-exists",
        "already has outbox/site_a/site_a.guide.pdf",
        (msg.GUIDE_EXISTS, "outbox/site_a/site_a.guide.pdf"),
        files={"outbox/site_a/site_a.guide.pdf": "an earlier guide\n"},
    ),
    Case(
        "guides",
        "valid",
        "wrote the guides for a project with two sites",
        (GUIDES_WROTE, "and coordinator.guide.pdf."),
        accepted=True,
        creates="coordinator.guide.pdf",
    ),
]

CASES = [
    *PPRL,
    *BUNDLES,
    *GUIDES,
    *SELECT,
    *CLEAN,
    *HASH,
    *PACK,
    *UNPACK,
    *LINK,
    *MERGE,
    *INSPECT,
    *NOT_UTF8_CASES,
    *SAVED_CASES,
    *COLUMN_NAME_CASES,
]


def write_doc() -> None:
    """Write the review table of the grid and every case."""
    write_text(DOC_PATH, render_markdown(CASES), replace=True)


if __name__ == "__main__":
    write_doc()
