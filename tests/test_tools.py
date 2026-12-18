"""Test that the developer tools refuse settings they cannot use."""

from typing import TYPE_CHECKING

import pytest

from pprl_kit import _messages as pprl_msg
from tests.helpers import (
    HASHING,
    SITES,
    SYNTH_FIELDS,
    SYNTH_ID,
    files_in,
    run_in,
    run_scenario,
    shows,
    two_site_scenario,
    write_yaml,
)
from tools import messages as msg

if TYPE_CHECKING:
    from pathlib import Path

    from pprl_kit._wording import Message

pytestmark = pytest.mark.reliability

SCENARIO = {
    "seed": 2026,
    "sites": ["site_a", "site_b"],
    "outputs": ["patients"],
    "generated_individuals": [{"sites": ["site_a", "site_b"], "count": 5}],
}


def _individual(**details: object) -> dict:
    return {"individuals": [{"source_value": "a"} | details]}


def _group(**details: object) -> dict:
    return {"generated_individuals": [{"sites": ["site_a"], "count": 1} | details]}


# Each mistake in a scenario: what is changed, where it is found, and the message.
SCENARIO_MISTAKES: list[tuple[dict, str, Message]] = [
    ({"seed": [1, 2]}, "seed:", msg.SCENARIO_BAD_SEED),
    ({"outputs": ["pii"]}, "outputs:", msg.SCENARIO_UNKNOWN_OUTPUT),
    ({"sites": ["has spaces"]}, "sites:", pprl_msg.NAMES_BAD_CHARACTERS),
    ({"colour": "teal"}, "colour:", msg.SCENARIO_UNKNOWN_KEY),
    (
        {"condition_occurrence": []},
        "write `condition`",
        msg.SCENARIO_SHORT_TABLE_NAME,
    ),
    (
        _individual(person_source_value="b"),
        "person_source_value",
        msg.SCENARIO_SHORT_COLUMN_NAME,
    ),
    (_group(count="ten"), "[1].count", msg.SCENARIO_WRONG_TYPE),
    (_group(sites=["site_z"]), "[1].sites", msg.SCENARIO_UNKNOWN_SITE),
    (
        _group(modules={"flu": {}}) | {"measurement_years": [2023, 2024]},
        "modules.flu",
        msg.SCENARIO_UNKNOWN_MODULE,
    ),
    (
        _group(modules={"hypertension": {}}),
        "`measurement_years`",
        msg.SCENARIO_MISSING,
    ),
    (
        _group(modules={"hypertension": {}}) | {"measurement_years": [2025, 2023]},
        "measurement_years:",
        msg.SCENARIO_YEAR_SPAN,
    ),
    ({"pii": {"name": {"missing": 1.5}}}, "pii.name.missing", msg.SCENARIO_RATE),
    (
        _individual(at_sites={"site_b": {"nickname": "Jo"}}),
        "at_sites.site_b.nickname",
        msg.SCENARIO_NOT_PII_OR_PERSON,
    ),
    (
        _individual(at_sites={"site_b": {"year_of_birth": 1990}}),
        "at_sites.site_b.year_of_birth",
        msg.SCENARIO_FIXED_PERSON_COLUMN,
    ),
    (
        {"event_sharing": {"one_site": 0.5, "all_sites": 0.4}},
        "not 0.9",
        msg.SCENARIO_SHARING_TOTAL,
    ),
    (
        {"relatives": {"family": 1, "twin": 0.5}},
        "up to 1.5",
        msg.SCENARIO_RELATIVES_TOTAL,
    ),
    (
        {"site_coverage": {"site_z": ["hypertension"]}},
        "site_coverage.site_z",
        msg.SCENARIO_UNKNOWN_SITE,
    ),
    ({"person_ids": "random"}, "person_ids:", msg.SCENARIO_PERSON_IDS),
    (
        {"care_site": [{"source_value": "chc", "sites": ["site_z"]}]},
        "care_site[1].sites",
        msg.SCENARIO_UNKNOWN_SITE,
    ),
]
# Each mistake in a sweep's settings, in the same way.
SWEEP_MISTAKES: list[tuple[dict, str, Message]] = [
    ({"colour": "teal"}, "colour", pprl_msg.CONFIG_UNKNOWN_KEYS),
    ({"thresholds": [0.9, 1.5]}, "[0.9, 1.5]", msg.THRESHOLDS_INVALID),
    ({"patients": ["sites/site_a/patients.csv"]}, "", msg.SWEEP_PATIENTS_NOT_LIST),
    (
        {"patients": ["sites/site_a/patients.csv", "missing.csv"]},
        "missing.csv",
        pprl_msg.FILE_NOT_FOUND,
    ),
    ({"assessment": "yes"}, "`assessment`", msg.CONFIG_NOT_TRUE_FALSE),
    ({"fields": [SYNTH_FIELDS, "name"]}, "", pprl_msg.FIELDS_NOT_SETTINGS),
    (
        {"hashing": HASHING | {"fill": 5}},
        "is 5",
        pprl_msg.FILL_INVALID,
    ),
    ({"output": "../sweep.csv"}, "output", pprl_msg.NAME_OUTSIDE),
]


def _refused(folder: Path, tool: str, where: str, message: Message) -> None:
    """Run ``tool``, which should show ``message`` and ``where``, and write nothing."""
    before = files_in(folder)
    rc, output = run_in(folder, [tool, f"{tool}.yml"])
    assert rc == 1, output
    assert shows(message, output), output
    assert where in " ".join(output.split()), output
    assert files_in(folder) == before


class TestTools:
    """The developer tools, given settings they cannot use."""

    @pytest.mark.parametrize(("changes", "where", "message"), SCENARIO_MISTAKES)
    def test_scenario_mistakes(
        self, tmp_path: Path, changes: dict, where: str, message: Message
    ) -> None:
        """Synth refuses a scenario with a mistake, and says where it is."""
        write_yaml(tmp_path / "synth.yml", SCENARIO | changes)
        _refused(tmp_path, "synth", where, message)

    def test_sweep_mistakes(self, tmp_path: Path) -> None:
        """Sweep refuses settings with a mistake, and says what it is."""
        assert run_scenario(tmp_path, two_site_scenario(shared=5), "sites") == 0
        settings = {
            "patients": [f"sites/{site}/patients.csv" for site in SITES],
            "patient_id": SYNTH_ID,
            "fields": SYNTH_FIELDS,
            "hashing": HASHING,
            "thresholds": [0.9],
            "assessment": True,
        }
        for changes, where, message in SWEEP_MISTAKES:
            (tmp_path / "sweep.yml").unlink(missing_ok=True)
            write_yaml(tmp_path / "sweep.yml", settings | changes)
            _refused(tmp_path, "sweep", where, message)
        for left_out in settings:
            (tmp_path / "sweep.yml").unlink()
            rest = {k: v for k, v in settings.items() if k != left_out}
            write_yaml(tmp_path / "sweep.yml", rest)
            rc, output = run_in(tmp_path, ["sweep", "sweep.yml"])
            assert rc == 1, output
            assert f"`{left_out}`" in output

    def test_sweep_of_shares(self, tmp_path: Path) -> None:
        """Sweep tries every set of shares, and suggests settings."""
        assert run_scenario(tmp_path, two_site_scenario(shared=5), "sites") == 0
        name, city = SYNTH_FIELDS["name"], SYNTH_FIELDS["city"]
        write_yaml(
            tmp_path / "sweep.yml",
            {
                "patients": [f"sites/{site}/patients.csv" for site in SITES],
                "patient_id": SYNTH_ID,
                "fields": [
                    {"name": name | {"share": 1}},
                    {"name": name | {"share": 0.7}, "city": city | {"share": 0.3}},
                ],
                "hashing": HASHING,
                "thresholds": [0.9, 0.95],
                "assessment": False,
            },
        )
        rc, output = run_in(tmp_path, ["sweep", "sweep.yml"])
        assert rc == 0, output
        assert "Configuration 2/2 (name=0.7, city=0.3): done" in output
        assert shows(msg.SWEEP_SUGGESTED, output), output

    @pytest.mark.parametrize("tool", ["synth", "sweep"])
    def test_no_file(self, tmp_path: Path, tool: str) -> None:
        """A tool says when it is given no file, or one that is not there."""
        for argv, message in (
            ([tool], msg.TOOL_USAGE),
            ([tool, "missing.yml"], msg.INPUT_NOT_FOUND),
        ):
            rc, output = run_in(tmp_path, argv)
            assert rc == 1, output
            assert shows(message, output), output
