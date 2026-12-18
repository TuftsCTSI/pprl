"""Test how the final report shows counts."""

import pytest

from pprl_kit import _report
from pprl_kit._messages import REPORT_NOT_HASHED
from pprl_kit._people import read_people
from tests.helpers import people, with_sites

pytestmark = pytest.mark.reliability

SITES = ["site_a", "site_b"]


def _linked(linked: int, weak: int, records: tuple[int, int]) -> _report._Data:
    """Make a report's data for two sites, of which ``linked`` patients are at both."""
    of_site = dict(zip(SITES, records, strict=True))
    pair = {
        "sites": SITES,
        "linked": linked,
        "linked_pairs": linked,
        "weak": weak,
        "bit_correlation": None,
        "records": of_site,
        "candidates": dict.fromkeys(SITES, linked),
        "ambiguous": dict.fromkeys(SITES, 0),
        "near": {
            site: {"sample": count, "in_sample": 0, "estimate": 0}
            for site, count in of_site.items()
        },
        "false": {"estimate": 0, "low": 0, "high": 1},
    }
    linkage = {
        "threshold": 0.9,
        "review_band": [0.85, 0.95],
        "pairs": [pair],
        "rare_combinations": {"combinations": 0, "groups": 0},
        "groups_by_sites": {"1": sum(records) - 2 * linked, "2": linked},
        "best": [0] * 99 + [sum(records)],
    }
    known: dict[str, dict] = {
        site: {
            "cohort": count,
            "kept": count,
            "not_hashed": dict.fromkeys(REPORT_NOT_HASHED, 0),
            "records": count,
        }
        for site, count in of_site.items()
    }
    return _report._Data(
        project={"output": "merged_dataset", "tables": {}},
        people=read_people(with_sites(SITES)),
        known={**known, "link": {"linkage": linkage}},
        received=_report._Received({}, [], []),
        coordinator=_report._read_runs([]),
    )


def _sections(linked: int, weak: int, records: tuple[int, int]) -> dict[str, str]:
    data = _linked(linked, weak, records)
    return _report._write_sections(
        data, _report._Cells(_report._facts.counts(data.known), set())
    )


def test_exact_counts() -> None:
    """Every count is exact, however small or close to its total.

    The share and the warnings follow from them.
    """
    sections = _sections(3, 2, (9, 3000))
    for shown in (
        '"site_a, site_b", "3", "33.3%", flag("2"), flag("66.7%")',
        '"3,003"',
    ):
        assert shown in sections["link"], (shown, sections["link"])
    link = _sections(1495, 0, (1500, 3000))["link"]
    assert 'flag("1,495"), flag("99.7%")' in link, link


def test_none_linked() -> None:
    """A pair of sites that links no records is marked."""
    assert 'flag("0")' in _sections(0, 0, (9, 3000))["link"]


def test_check_is_not_hashing() -> None:
    """A run of pprl hash that only checked the exports is not counted as hashing.

    The report reads the site's hashing from its last run that hashed.
    """
    run = {"participant": "site_a", "command": "hash", "exit_code": 0}
    hashed = run | {"kept": 9, "records": 9}
    checked = run | {"kept": 8, "checked": True}
    runs = _report._Runs()
    _report._read_run(runs, checked)
    assert "hash" not in runs.ran, runs.ran
    _report._read_run(runs, hashed)
    _report._read_run(runs, checked)
    assert runs.ran["hash"] == hashed, runs.ran


def test_participant_with_roles() -> None:
    """A participant's one receipt gives the counts of every role they hold.

    The report finds them under the participant, whose label names each
    role as the diagram does.
    """
    entries = [p for p in people(SITES) if p.get("role") != "recipient"]
    [merge_agent] = [p for p in entries if p.get("role") == "merge"]
    merge_agent["role"] = ["merge", "recipient"]
    known = {
        "merge": {
            "merge": {"scores": [{"partition": None, "columns": {}}]},
            "people_by_sites": {"1": 5, "2": 7},
            "tables": {"scores": 12},
        }
    }
    data = _report._Data(
        project={"output": "merged_dataset", "tables": {}},
        people=read_people({"people": entries}),
        known=known,
        received=_report._Received({}, ["merge"], []),
        coordinator=_report._read_runs([]),
    )
    cells = _report._Cells(_report._facts.counts(data.known), set())
    merged = _report._merged(data, cells)
    assert '"scores", "12"' in merged, "The recipient's rows unpacked"
    assert "#missing" not in merged, merged
    summary = _report._summary(data)
    assert summary["not_received"] == 'flag("Merge agent / Recipient")', summary
