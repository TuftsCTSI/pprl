"""Test how strong a linkage is: weak pairs, near misses and findings.

The linkage report holds these around the threshold, within the project's
review band.
Only `threshold` decides which records link. The review band only reports.
"""

import shutil
import uuid
from typing import TYPE_CHECKING
from xml.etree import ElementTree as ET

import numpy as np
import pytest
from bitarray import bitarray
from clkhash.serialization import deserialize_bitarray

from pprl import _hash, _histogram, _link, _pprl_file, _quality
from pprl import _messages as msg
from pprl._bundle import bundle_name
from pprl._commands import HISTOGRAM
from pprl._io import read_text
from pprl._link import _comparing, best_scores
from pprl._pprl_file import file_name
from pprl._shared import outbox
from pprl._ui import TEXT_COLUMN, held
from tests.helpers import (
    HASH_SIZES,
    SITES,
    SYNTH_FIELDS,
    SYNTH_SECRET,
    THRESHOLD,
    call_kwargs,
    hash_both_sites,
    linkage_names,
    linked_groups,
    make_workspace,
    provenance,
    run_in,
    shows,
    synthesize_sites,
    two_site_scenario,
)
from tests.test_usability import style_problems

if TYPE_CHECKING:
    from pathlib import Path

    from pprl._pprl_file import PprlFile
    from pprl._wording import Message

pytestmark = pytest.mark.quality


def _quality_found(threshold: float = THRESHOLD) -> dict:
    """Make a linkage's ``quality``, with an estimate and a finding."""
    pair = {
        "sites": list(SITES),
        "linked": 120,
        "linked_pairs": 100,
        "weak": 60,
        "bit_correlation": 0.998,
        "records": {"site_a": 1000, "site_b": 2000},
        "candidates": {"site_a": 107, "site_b": 107},
        "ambiguous": {"site_a": 1, "site_b": 0},
        "false": {"estimate": 7, "low": 2, "high": None},
        "near": {"site_a": {"sample": 57}, "site_b": {"sample": 57}},
    }
    quality = {
        "threshold": threshold,
        "review_band": list(_quality.band(threshold)),
        "secret_check": True,
        "expected_overlap": 0.2,
        "pairs": [pair],
        "rare_combinations": {"combinations": 1, "groups": 3},
        "best": [0] * 82 + [8] * 5 + [0] * 8 + [15] * 5,
    }
    quality["findings"] = _quality.findings(quality)
    return quality


def _pairs(*rows: tuple) -> tuple:
    """Make candidate pairs in the form anonlink returns them.

    Each row is (score, dataset, record, dataset, record). The result is
    (scores, (datasets, datasets), (records, records)).
    """
    scores, d0, r0, d1, r1 = zip(*rows, strict=True) if rows else ((), (), (), (), ())
    return list(scores), (list(d0), list(d1)), (list(r0), list(r1))


class TestStrength:
    """A linkage's strength, as link finds it."""

    def test_group_strengths(self) -> None:
        """A group's strength is the score of its weakest pair.

        That is the lowest score among the candidate pairs between its
        records. A pair between two groups, or with a record in no group,
        holds no group together.
        """
        pairs = _pairs(
            (0.99, 0, 0, 1, 0),
            (0.97, 0, 1, 1, 2),  # site_a's record 1 and site_b's 2: not grouped
            (0.96, 0, 1, 1, 1),
            (0.95, 0, 2, 1, 0),  # A pair between two groups
        )
        groups = [((0, 0), (1, 0)), ((0, 1), (1, 1)), ((0, 2), (1, 3))]
        strengths, (within, _, _) = _quality.group_strengths(pairs, groups, [3, 4])
        assert strengths.tolist()[:2] == [0.99, 0.96]
        assert sorted(within.tolist()) == [0.96, 0.99]

    def test_summary(self) -> None:
        """Weak pairs, near misses and multiple candidates are counted.

        Weak pairs are counted exactly, and near misses are estimated from the
        sample. Records with several candidates at one site are counted too.
        """
        pairs = _pairs(
            (1.0, 0, 0, 1, 0),
            (0.96, 0, 1, 1, 1),  # A weak pair: below the band's top, 1.0
            (0.955, 0, 1, 1, 2),  # site_a's record 1 has two candidates
        )
        groups = [((0, 0), (1, 0)), ((0, 1), (1, 1))]
        linked = [{0, 1}, {0, 1}]
        best = {  # A sample of 4 of site_a's 8 records, and all 3 of site_b's
            (0, 1): (
                np.array([0, 1, 5, 6]),
                np.array([0.99, 0.96, 0.92, 0.80]),
                np.array([True, True, False, False]),
            ),
            (1, 0): (
                np.array([0, 1, 2]),
                np.array([0.99, 0.96, 0.955]),
                np.array([True, True, False]),
            ),
        }
        quality = _quality.summary(
            ["site_a", "site_b"],
            [8, 3],
            0.95,
            pairs,
            groups,
            linked=linked,
            best=best,
            correlations={(0, 1): 0.9},
        )
        [pair] = quality["pairs"]
        assert (pair["linked"], pair["linked_pairs"], pair["weak"]) == (2, 2, 1)
        assert pair["candidates"] == {"site_a": 2, "site_b": 3}
        assert pair["ambiguous"] == {"site_a": 1, "site_b": 0}
        assert pair["false"]["estimate"] == 0, "under one, among so few records"
        near_a, near_b = pair["near"]["site_a"], pair["near"]["site_b"]
        assert (near_a["in_sample"], near_a["estimate"]) == (1, 2), "1 of 4, of 8"
        assert (near_b["in_sample"], near_b["estimate"]) == (0, 0), "0.955: linkable"
        assert pair["bit_correlation"] == 0.9
        assert pair["records"] == {"site_a": 8, "site_b": 3}
        assert sum(quality["best"]) == 7, "one histogram: every site's sample"
        assert (quality["best"][99], quality["best"][96]) == (2, 2)

    def test_rare_combinations(self) -> None:
        """The report counts the combinations of sites that few groups share.

        Of three sites, two link in 12 groups, which isn't rare, and every
        other combination in fewer than 10. A group at one site isn't
        counted.
        """
        linked = [{0, 1}] * 12 + [{0, 2}] * 9 + [{1, 2}] * 2 + [{0, 1, 2}] + [{2}]
        assert _quality.rare_combinations(linked) == {"combinations": 3, "groups": 12}
        alone = _quality.rare_combinations([{0}, {1}])
        assert alone == {"combinations": 0, "groups": 0}

    @pytest.mark.parametrize(("groups", "rare"), [(9, 1), (10, 0)])
    def test_rare_with_two_sites(self, groups: int, rare: int) -> None:
        """With two sites, the one combination is rare if fewer than 10 groups link."""
        found = _quality.rare_combinations([{0, 1}] * groups)
        assert found == {"combinations": rare, "groups": groups * rare}

    @pytest.mark.parametrize(
        ("change", "message"),
        [
            ({"linked": 0}, msg.NOTHING_LINKED_PAIR),
            ({"linked": 97}, msg.LINK_MOST),
            ({"false": {"estimate": 11}}, msg.LINK_MANY_FALSE),
            ({"false": {"estimate": None}}, msg.LINK_MOSTLY_FALSE),
            ({"weak": 60}, msg.LINK_MOSTLY_WEAK),
        ],
    )
    def test_findings(self, change: dict, message: str) -> None:
        """Link finds what may be wrong with a linkage, for the coordinator.

        A finding is a pair that links no records, nearly all of the smaller
        site, many false pairs, or mostly weak pairs. It has no fix, since it
        stops nothing.
        """
        pair = {
            "sites": ["site_a", "site_b"],
            "linked": 50,
            "linked_pairs": 100,
            "weak": 10,
            "false": {"estimate": 10},
            "records": {"site_a": 100, "site_b": 200},
        }
        assert _quality.findings({"pairs": [pair]}) == []
        [finding] = _quality.findings({"pairs": [pair | change]})
        assert shows(message, finding), finding
        assert "\n" not in finding, f"No fix: {finding}"


class TestBestScores:
    """Each sampled record's best score at another site."""

    def test_against_every_pair(self) -> None:
        """Each sampled hash's best score is its highest Dice similarity.

        The highest is taken over all of the other site's hashes, whether
        compared in chunks or not.
        """
        rng = np.random.default_rng(1)

        def hashes(n: int) -> list[bitarray]:
            found = []
            for _ in range(n):
                bits = bitarray()
                bits.frombytes(rng.integers(0, 256, 16, dtype=np.uint8).tobytes())
                found.append(bits)
            return found

        site, others = hashes(40), hashes(50)
        records = np.sort(rng.choice(40, 30, replace=False))

        def dice(a: bitarray, b: bitarray) -> float:
            return 2 * (a & b).count() / (a.count() + b.count())

        expected = [max(dice(site[r], b) for b in others) for r in records]
        # One chunk; chunks of 13 hashes; chunks of 7 in worker processes
        for workers, chunk in ((1, 10**9), (1, 100), (2, 100)):
            with _comparing([site, others], workers, min_comparisons=0) as compare:
                found = best_scores(
                    compare, 0, records, 1, 50, workers=workers, chunk_comparisons=chunk
                )
            assert np.allclose(found, expected), f"{workers} worker(s), {chunk}"


REPORT = file_name("linkage_report")


def _linked(
    tmp_path: Path, *, report: bool, shared: int = 490, delete_hashes: bool = False
) -> list[PprlFile]:
    """Link two synthetic sites' hashes, and return each site's linkage file.

    Each site has ``shared`` patients in common, and 10 of its own. With
    ``report``, link also writes its linkage report (see ``_reported``) and
    its histogram. With ``delete_hashes``, link deletes the hashes, as pprl
    link does.
    """
    synthesize_sites(tmp_path, two_site_scenario(shared=shared, only_a=10, only_b=10))
    assert hash_both_sites(tmp_path) == [0, 0]
    rc = _link.link(
        hashes=[file_name("hashes", s) for s in SITES],
        threshold=0.95,
        outputs=linkage_names(),
        sites=list(SITES),
        report=REPORT if report else None,
        histogram=HISTOGRAM if report else None,
        expected_overlap=0.2 if report else None,
        provenance=provenance(),
        delete_hashes=delete_hashes,
        **call_kwargs(tmp_path),
    )
    assert rc == 0
    return [_pprl_file.read(tmp_path / name) for name in linkage_names()]


def _reported(folder: Path) -> dict:
    """Return the ``quality`` of the linkage report in ``folder``."""
    report = _pprl_file.read(folder / REPORT, "linkage_report")
    return report.members["quality"]


def _save_report(folder: Path, quality: dict | None = None) -> None:
    """Save a linkage report in the coordinator's workspace ``folder``.

    It is as the integration agent sends it, for this workspace's project.
    """
    _pprl_file.write(
        folder / REPORT,
        "linkage_report",
        {"quality": quality or _quality_found()},
        provenance=provenance(),
    )


class TestLinkageFile:
    """The groups each site's linkage file keeps, and the quality the report keeps."""

    def test_groups_and_quality(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Each linkage file gives its study_ids' groups; the report, what link found.

        No linkage file holds a strength or a quality, and the report no
        record. Link links nearly every record of each site here, which is a
        finding in the report, never a warning at link.
        """
        files = _linked(tmp_path, report=True)
        for linkage in files:
            assert list(linkage.members) == ["linkage"]
            rows = linkage.members["linkage"]
            assert list(rows.columns) == ["study_id", "group_id"], "No strength"
        report = _pprl_file.read(tmp_path / REPORT, "linkage_report")
        assert list(report.members) == ["quality"], "Counts only"
        for linkage in files:
            assert report.header["project"] == linkage.header["project"]
            assert report.header["set"] == linkage.header["set"]
        quality = _reported(tmp_path)
        assert quality["review_band"] == [0.9, 1.0]
        [pair] = quality["pairs"]
        assert pair["linked"] == linked_groups(tmp_path)["group_id"].nunique()
        assert pair["near"]["site_a"]["sample"] == 500, "every record of a small site"
        assert quality["expected_overlap"] == 0.2
        [finding] = quality["findings"]
        assert shows(msg.LINK_MOST, finding), finding
        captured = capsys.readouterr()
        for output in (captured.out, captured.err):
            assert "[WARN]" not in output, output
            assert not shows(msg.LINK_MOST, output), output

    def test_summary_logged(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Link logs the linkage summary and its text histogram, and shows neither.

        The summary is the checklist that pprl inspect shows of the report.
        Every line of the histogram fits in 80 columns, and none holds a hash.
        """
        with held() as lines:
            _linked(tmp_path, report=True)
        shown = capsys.readouterr().out
        logged = "\n".join(lines)
        with held() as checklist:
            _quality.show_checklist(_reported(tmp_path))
        capsys.readouterr()
        assert "\n".join(checklist) in logged, logged
        histogram = _histogram.histogram_text(_reported(tmp_path))
        assert histogram.split("\n")[0] in logged, logged
        for text in (msg.LINKAGE_SUMMARY, msg.HISTOGRAM_TEXT_TITLE):
            assert shows(text, logged), logged
            assert not shows(text, shown), shown
        assert "[WARN]" in logged, "The finding is logged"
        assert "[WARN]" not in shown, shown
        for line in histogram.split("\n"):
            assert f"{' ' * TEXT_COLUMN}{line}" in logged, line
            assert TEXT_COLUMN + len(line) <= 80, line
        for site in SITES:
            hashes = _pprl_file.read(tmp_path / file_name("hashes", site))
            for value in hashes.members["hashes"]["hash"]:
                assert str(value) not in histogram, "A hash"

    def test_histogram_text(self) -> None:
        """The text histogram's rows, markers and counts, for a known linkage.

        Rows are one bin wide from 0.05 below the review band to 0.05 above
        it, and five bins wide below that, down to the lowest score found.
        """
        best = [0] * 70 + [3] + [0] * 16 + [4, 0, 0, 12] + [0] * 4
        best += [145, 0, 0, 0, 188]
        quality = {"best": best, "review_band": [0.85, 0.95], "threshold": 0.9}
        *rows, key = _histogram.histogram_text(quality).split("\n")
        edges = [row[:4] for row in rows]
        assert edges == ["0.70", "0.75", *(f"0.{n}" for n in range(80, 100))], edges
        marks = {row[:4]: row[6] for row in rows}
        assert marks["0.90"] == _histogram.THRESHOLD_MARK, marks
        for n in (*range(85, 90), *range(91, 95)):
            assert marks[f"0.{n}"] == _histogram.BAND_MARK, marks
        for edge in ("0.70", "0.75", "0.80", "0.84", "0.95", "0.99"):
            assert marks[edge] == " ", marks
        counts = [int(row.split()[-1].replace(",", "")) for row in rows]
        assert counts[0] == 3, rows
        assert sum(counts) == sum(best), rows
        assert rows[1].split()[-1] == "0", "An empty row has no bar"
        assert "█" not in rows[1], rows[1]
        longest = max(row.count("█") for row in rows)
        assert rows[-1].count("█") == longest, "The largest count's bar"
        assert key == msg.HISTOGRAM_TEXT_KEY(
            threshold_mark=_histogram.THRESHOLD_MARK,
            threshold=0.9,
            band_mark=_histogram.BAND_MARK,
            low=0.85,
            high=0.95,
        )

    def test_histogram(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Link writes the report's histogram beside it, as SVG, holding counts only.

        It is drawn from the report alone, which holds no record, so it holds
        no study id. It holds no hash of either site.
        """
        _linked(tmp_path, report=True)
        assert shows(msg.WROTE_HISTOGRAM, capsys.readouterr().out)
        svg = ET.parse(tmp_path / HISTOGRAM).getroot()  # noqa: S314 (pprl wrote it)
        assert svg.tag == "{http://www.w3.org/2000/svg}svg", svg.tag
        drawn = read_text(tmp_path / HISTOGRAM)
        assert drawn == _histogram.histogram_svg(_reported(tmp_path))
        assert msg.HISTOGRAM_RECORDS(sample=_quality.SAMPLE) in drawn
        assert "10,000" not in drawn
        for site in SITES:
            hashes = _pprl_file.read(tmp_path / file_name("hashes", site))
            for value in hashes.members["hashes"]["hash"]:
                assert str(value) not in drawn, "A hash"

    def test_without_report(self, tmp_path: Path) -> None:
        """Without a report (as in a sweep), link writes no linkage report.

        Nor does it write a histogram. It still writes each site's linkage
        file.
        """
        files = _linked(tmp_path, report=False)
        assert not (tmp_path / REPORT).exists()
        assert not (tmp_path / HISTOGRAM).exists()
        assert [linkage.header["site"] for linkage in files] == list(SITES)
        for site in SITES:
            assert (tmp_path / file_name("hashes", site)).is_file(), (
                "A sweep keeps them"
            )

    def test_hashes_deleted(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Once every output is written, link deletes every site's hashes.

        It says so in one line, and every output stays.
        """
        _linked(tmp_path, report=True, delete_hashes=True)
        captured = capsys.readouterr()
        for site in SITES:
            assert not (tmp_path / file_name("hashes", site)).exists(), site
        for name in (*linkage_names(), REPORT, HISTOGRAM):
            assert (tmp_path / name).is_file(), name
        assert shows(msg.DELETED_HASHES, captured.out), captured.out
        assert not style_problems(captured.out, rejected=False), captured.out

    def test_hashes_left(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A hashes file that link can't delete is named in a warning.

        Link still deletes the others, and succeeds, since its outputs are
        written.
        """
        real = _link.remove
        kept = file_name("hashes", SITES[0])

        def in_use(path: Path) -> None:
            if path.name == kept:
                raise PermissionError(13, "in use")
            real(path)

        monkeypatch.setattr(_link, "remove", in_use)
        _linked(tmp_path, report=True, delete_hashes=True)
        captured = capsys.readouterr()
        assert (tmp_path / kept).is_file()
        assert not (tmp_path / file_name("hashes", SITES[1])).exists()
        assert shows(msg.HASHES_LEFT, captured.out), captured.out
        assert kept in captured.out, captured.out
        assert not shows(msg.DELETED_HASHES, captured.out), captured.out

    def test_rare_combination_not_stopped(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A linkage whose combination of sites is rare is counted, not stopped.

        The two sites share 5 patients, fewer than RARE_COMBINATION, so link
        counts their combination in the report, and warns of nothing.
        """
        _linked(tmp_path, report=True, shared=5)
        assert _reported(tmp_path)["rare_combinations"] == {
            "combinations": 1,
            "groups": linked_groups(tmp_path)["group_id"].nunique(),
        }
        captured = capsys.readouterr()
        assert not shows(msg.REPORT_RARE, captured.out), "Only inspect shows it"


class TestFalsePairs:
    """False-pair estimates, checked against counts worked out by hand.

    Each of two sites has 100,000 records, with 400 false pairs and 4,100
    true ones. So a share 400 / 95,900 of records finds a false candidate.
    Of the records with a true counterpart, that is 4,100 * 400 / 95,900 =
    17 at each site.
    """

    CANDIDATES, WITHOUT = [4_500, 4_500], [95_500, 95_500]

    def test_estimate(self) -> None:
        """The count of records with several candidates gives the false pairs.

        A count of zero means no false pairs.
        """
        found = _quality.false_pairs(self.CANDIDATES, self.WITHOUT, 2 * 17)
        assert found is not None
        assert abs(found - 400) <= 3, found
        assert _quality.false_pairs(self.CANDIDATES, self.WITHOUT, 0) == 0

    def test_too_many(self) -> None:
        """Too many records with several candidates for any share gives no answer.

        This shows that many pairs are false.
        """
        assert _quality.false_pairs(self.CANDIDATES, self.WITHOUT, 2_000) is None

    def test_sites_of_different_sizes(self) -> None:
        """A site's records find fewer false candidates at a small site.

        400 false pairs between sites of 1,000,000 and 100,000 records, as each
        site sees them, give the same answer as they would separately.
        """
        linked = [5_400, 5_400]
        without = [994_600, 94_600]
        several = 5_000 * 400 / 995_000 + 5_000 * 400 / 95_000
        found = _quality.false_pairs(linked, without, several)
        assert found is not None
        assert abs(found - 400) <= 2, found

    def test_interval(self) -> None:
        """The interval contains the estimate, and may have no upper limit."""
        found = _quality.false_estimate(self.CANDIDATES, self.WITHOUT, 34)
        assert found["low"] < found["estimate"] < found["high"]
        none = _quality.false_estimate(self.CANDIDATES, self.WITHOUT, 0)
        assert none["estimate"] == none["low"] == 0 < none["high"]
        wide = _quality.false_estimate([500, 500], [99_000, 99_000], 2)
        assert wide["low"] is not None
        assert wide["high"] is None


@pytest.fixture(scope="module")
def cleaned(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Make two sites' cleaned patient files, with few patients in common."""
    folder = tmp_path_factory.mktemp("same_secret")
    synthesize_sites(folder, two_site_scenario(shared=40, only_a=960, only_b=960))
    return folder


class TestSameSecret:
    """The check that sites hashed with one secret."""

    def _correlation(
        self, folder: Path, other_site_hash: dict, xor_folds: int = 0
    ) -> float:
        """Correlate the bits of site_a's hashes with site_b's.

        site_a's are hashed with SYNTH_SECRET and SYNTH_FIELDS. site_b's are
        hashed as ``other_site_hash`` says.
        """
        for site, settings in (("site_a", {}), ("site_b", other_site_hash)):
            rc = _hash.hash_records(
                patients=file_name("clean", site),
                secret=settings.get("secret", SYNTH_SECRET),
                fields=settings.get("fields", SYNTH_FIELDS),
                xor_folds=xor_folds,
                output=file_name("hashes", site),
                **HASH_SIZES,
                provenance=provenance(site),
                **call_kwargs(folder),
            )
            assert rc == 0
        clks = [
            [
                deserialize_bitarray(clk)
                for clk in _pprl_file.read(folder / file_name("hashes", site)).members[
                    "hashes"
                ]["hash"]
            ]
            for site in SITES
        ]
        for site in SITES:
            (folder / file_name("hashes", site)).unlink()
        return _quality.bit_correlations(clks)[(0, 1)]

    def test_same_secret(self, cleaned: Path) -> None:
        """Sites with the same secret agree on how often each bit is set.

        This holds even though they share few patients.
        """
        correlation = self._correlation(cleaned, {})
        assert correlation > 0.9, correlation
        assert _quality.same_secret(correlation), correlation

    def test_different_secret(self, cleaned: Path) -> None:
        """Sites with different secrets do not agree."""
        correlation = self._correlation(cleaned, {"secret": "fedcba9876543210" * 4})
        assert abs(correlation) < 0.15
        assert not _quality.same_secret(correlation)

    def test_different_weights(self, cleaned: Path) -> None:
        """Different weights lower the correlation, but it still shows a shared secret.

        The check is about the secret only. A bundle set's header is what keeps
        the weights the same.
        """
        fields = {
            name: {**spec, "weight": 100} if isinstance(spec, dict) else 100
            for name, spec in SYNTH_FIELDS.items()
        }
        correlation = self._correlation(cleaned, {"fields": fields})
        assert _quality.same_secret(correlation), correlation
        assert correlation < self._correlation(cleaned, {}), correlation

    @pytest.mark.parametrize("xor_folds", [1, 2, 3])
    def test_folded(self, cleaned: Path, xor_folds: int) -> None:
        """With folds and new weights, the check still tells one secret from two."""
        fields = {
            name: {**spec, "weight": 100} if isinstance(spec, dict) else 100
            for name, spec in SYNTH_FIELDS.items()
        }
        for other_site_hash, same in (
            ({}, True),
            ({"fields": fields}, True),
            ({"secret": "fedcba9876543210" * 4}, False),
        ):
            correlation = self._correlation(
                cleaned, other_site_hash, xor_folds=xor_folds
            )
            assert _quality.same_secret(correlation) == same, correlation

    def test_too_few_records(self) -> None:
        """Nothing is checked if a site has too few records or bits that never vary.

        No warning is given.
        """
        rng = np.random.default_rng(5)

        def hashes(n: int) -> list[bitarray]:
            found = []
            for _ in range(n):
                bits = bitarray()
                bits.frombytes(rng.integers(0, 256, 128, dtype=np.uint8).tobytes())
                found.append(bits)
            return found

        few = hashes(_quality.SAME_SECRET_RECORDS - 1)
        enough = _quality.SAME_SECRET_RECORDS
        empty = [bitarray("0" * 1024)] * enough
        found = _quality.bit_correlations([few, hashes(enough), empty])
        assert found[(0, 1)] is None
        assert found[(0, 2)] is None
        assert found[(1, 2)] is None, "hashes with no bit set: no share varies"
        assert _quality.same_secret(None)

    def test_link_stops(
        self, cleaned: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Link stops before comparing a pair of sites with different secrets.

        It says which pair, writes nothing, and deletes no hashes.
        """
        for site, secret in zip(
            SITES, (SYNTH_SECRET, "fedcba9876543210" * 4), strict=True
        ):
            assert (
                _hash.hash_records(
                    patients=file_name("clean", site),
                    secret=secret,
                    fields=SYNTH_FIELDS,
                    output=file_name("hashes", site),
                    **HASH_SIZES,
                    provenance=provenance(site),
                    **call_kwargs(cleaned),
                )
                == 0
            )
        capsys.readouterr()
        rc = _link.link(
            hashes=[file_name("hashes", s) for s in SITES],
            threshold=0.95,
            outputs=linkage_names(),
            sites=list(SITES),
            report=REPORT,
            histogram=HISTOGRAM,
            provenance=provenance(),
            delete_hashes=True,
            **call_kwargs(cleaned),
        )
        captured = capsys.readouterr()
        assert rc == 1
        assert shows(msg.LINK_OTHER_SECRET, captured.err), captured.err
        assert shows(msg.NOTHING_WRITTEN, captured.err), captured.err
        assert not any((cleaned / name).exists() for name in linkage_names())
        assert not (cleaned / REPORT).exists()
        assert not (cleaned / HISTOGRAM).exists()
        assert not shows(msg.DELETED_HASHES, captured.out), "Nothing is deleted"
        for site in SITES:
            (cleaned / file_name("hashes", site)).unlink()  # Each is still there

    def test_turned_off(
        self, cleaned: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A bundle can turn the check off, for sites that salt each record.

        With `record_salt`, the check fails even with one secret, so link
        stops. Turned off, link compares the sites, keeps no correlation, and
        pprl inspect of the report says the check did not run.
        """
        for site in SITES:
            assert (
                _hash.hash_records(
                    patients=file_name("clean", site),
                    secret=SYNTH_SECRET,
                    fields=SYNTH_FIELDS,
                    record_salt={"field": "zip", "length": 3},
                    output=file_name("hashes", site),
                    **HASH_SIZES,
                    provenance=provenance(site),
                    **call_kwargs(cleaned),
                )
                == 0
            )
        capsys.readouterr()
        for secret_check in (True, False):
            rc = _link.link(
                hashes=[file_name("hashes", s) for s in SITES],
                threshold=0.95,
                outputs=linkage_names(),
                sites=list(SITES),
                report=REPORT,
                secret_check=secret_check,
                provenance=provenance(),
                **call_kwargs(cleaned),
            )
            captured = capsys.readouterr()
            assert rc == (1 if secret_check else 0), captured.err
            assert shows(msg.LINK_OTHER_SECRET, captured.err) == secret_check
        quality = _reported(cleaned)
        assert quality["secret_check"] is False
        assert quality["pairs"][0]["bit_correlation"] is None
        for name in (
            *linkage_names(),
            REPORT,
            *(file_name("hashes", s) for s in SITES),
        ):
            (cleaned / name).unlink()
        make_workspace(tmp_path, role="coordinator")
        _save_report(tmp_path, quality)
        rc, output = run_in(tmp_path, ["inspect", REPORT])
        assert rc == 0, output
        assert shows(msg.REPORT_SECRET_OFF, output), output
        assert not shows(msg.REPORT_SAME_SECRET, output), output


def _inspect_refused(folder: Path, says: Message | str) -> str:
    """Run pprl inspect on the linkage report in ``folder``, and check it is refused.

    The output shows ``says`` and follows the rules for messages. Return the
    output.
    """
    rc, output = run_in(folder, ["inspect", REPORT])
    assert rc == 1, output
    assert shows(says, output), output
    assert not style_problems(output, rejected=True), output
    assert not shows(msg.REPORT_PAIR_EXPECTED, output), "No checklist"
    return output


def _agent_bundle(folder: Path, set_id: str) -> None:
    """Leave the integration agent's bundle, of the set ``set_id``, in the outbox."""
    bundle = folder / outbox("integration", bundle_name("integration"))
    bundle.parent.mkdir(parents=True)
    _pprl_file.write(
        bundle,
        "bundle",
        {"settings": {"name": "Test project"}},
        provenance={**provenance(), "set": set_id},
        role="integration",
    )


class TestInspectReport:
    """Pprl inspect's checklist of a linkage report."""

    def test_checklist(self, tmp_path: Path) -> None:
        """Pprl inspect shows the report's checklist, and writes nothing.

        Each item comes from the linkage report: the linked pairs beside the
        expected overlap, and each finding as a [WARN] line with no fix.
        """
        make_workspace(tmp_path, role="coordinator")
        _save_report(tmp_path)
        rc, output = run_in(tmp_path, ["inspect", REPORT])
        assert rc == 0, output
        assert msg.FILE_KINDS["linkage_report"] in output, output
        for message in (
            msg.REPORT_SAME_SECRET,
            msg.REPORT_PAIR_EXPECTED,
            msg.REPORT_BEST,
            msg.REPORT_FALSE_OPEN,
            msg.REPORT_FINDING,
            msg.REPORT_RARE,
        ):
            assert shows(message, output), (message, output)
        for text in (
            "bit correlation 1.00",
            (
                "site_a-site_b 120 (site_a 12.0%, site_b 6.0%; expected 20% of "
                "the smaller site)"
            ),
            "Best scores at each other site, 115",
            "site_a-site_b 7 (95% range 2 or more)",
            "[WARN] Finding:",
            "scored just above the threshold",
            "shared by fewer than 10 groups: 1, holding 3 groups",
        ):
            assert text in " ".join(output.split()), (text, output)
        assert output.index("Finding:") < output.index("Rare combinations"), output
        assert "[IDEA]" not in output, output
        assert not (tmp_path / HISTOGRAM).exists(), "Inspect writes nothing"

    def test_unchecked_and_mostly_false(self, tmp_path: Path) -> None:
        """Inspect plainly says what the report could not find.

        A check that could not run, an estimate with no answer, an overlap
        that was not expected, and the lack of findings are each stated.
        """
        make_workspace(tmp_path, role="coordinator")
        quality = _quality_found()
        pair = quality["pairs"][0]
        pair |= {"weak": 1}
        pair["false"] = {"estimate": 0, "low": 0, "high": 3}
        unchecked = {
            **pair,
            "sites": ["site_a", "site_c"],
            "linked": 5,
            "records": {"site_a": 1000, "site_c": 10},
            "bit_correlation": None,
            "candidates": {"site_a": 5, "site_c": 5},
            "ambiguous": {},
            "false": {"estimate": None, "low": None, "high": None},
            "near": {},
        }
        quality["pairs"].append(unchecked)
        quality |= {"expected_overlap": None, "findings": []}
        _save_report(tmp_path, quality)
        rc, output = run_in(tmp_path, ["inspect", REPORT])
        assert rc == 0, output
        assert shows(msg.REPORT_SECRET_UNCHECKED, output), output
        assert shows(msg.REPORT_MOSTLY_FALSE, output), output
        assert shows(msg.REPORT_PAIR, output), output
        assert not shows(msg.REPORT_PAIR_EXPECTED, output), output
        assert shows(msg.REPORT_NO_FINDINGS, output), output

    def test_other_project(self, tmp_path: Path) -> None:
        """A report from another project is refused, with no checklist."""
        make_workspace(tmp_path, role="coordinator")
        _pprl_file.write(
            tmp_path / REPORT,
            "linkage_report",
            {"quality": _quality_found()},
            provenance={**provenance(), "project": str(uuid.uuid4())},
        )
        _inspect_refused(tmp_path, msg.FILE_OTHER_PROJECT)

    def test_other_set(self, tmp_path: Path) -> None:
        """A report from another set of bundles than the integration agent's is refused.

        The set is checked only while the integration agent's bundle is still
        in the coordinator's outbox.
        """
        make_workspace(tmp_path, role="coordinator")
        _save_report(tmp_path)
        assert run_in(tmp_path, ["inspect", REPORT])[0] == 0, "No bundle to check"
        _agent_bundle(tmp_path, str(uuid.uuid4()))
        _inspect_refused(tmp_path, msg.FILE_OTHER_SET)

    def test_same_set(self, tmp_path: Path) -> None:
        """A report from the integration agent's own set of bundles is shown."""
        make_workspace(tmp_path, role="coordinator")
        _agent_bundle(tmp_path, provenance()["set"])
        _save_report(tmp_path)
        rc, output = run_in(tmp_path, ["inspect", REPORT])
        assert rc == 0, output
        assert shows(msg.REPORT_SAME_SECRET, output), output

    def test_agent_workspace(self, tmp_path: Path) -> None:
        """In the integration agent's workspace, the report must be of its set."""
        make_workspace(tmp_path, role="integration")
        _save_report(tmp_path)
        rc, output = run_in(tmp_path, ["inspect", REPORT])
        assert rc == 0, output
        (tmp_path / REPORT).unlink()
        _pprl_file.write(
            tmp_path / REPORT,
            "linkage_report",
            {"quality": _quality_found()},
            provenance={**provenance(), "set": str(uuid.uuid4())},
        )
        _inspect_refused(tmp_path, msg.FILE_OTHER_SET)

    def test_unreadable(self, tmp_path: Path) -> None:
        """A report whose quality pprl cannot read is refused, as sent wrongly."""
        make_workspace(tmp_path, role="coordinator")
        _save_report(tmp_path, {"pairs": []})
        _inspect_refused(tmp_path, msg.REPORT_UNREADABLE)

    def test_review_is_gone(self, tmp_path: Path) -> None:
        """Pprl review is an unknown command, in the coordinator's workspace too."""
        make_workspace(tmp_path, role="coordinator")
        _save_report(tmp_path)
        rc, output = run_in(tmp_path, ["review"])
        assert rc == 1, output
        assert shows(msg.UNKNOWN_COMMAND, output), output
        assert not (tmp_path / HISTOGRAM).exists()

    def test_end_to_end(self, tmp_path: Path) -> None:
        """What link reports is what pprl inspect reads, from a real run.

        The sites are just large enough for the same-secret check.
        """
        records = _quality.SAME_SECRET_RECORDS
        _linked(tmp_path, report=True, shared=records - 10)
        quality = _reported(tmp_path)
        assert sum(quality["best"]) == 2 * records, "every record of both sites"
        correlation = quality["pairs"][0]["bit_correlation"]
        assert correlation > _quality.SAME_SECRET
        coordinator = tmp_path / "coordinator"
        make_workspace(coordinator, role="coordinator")
        shutil.copy(tmp_path / REPORT, coordinator / REPORT)
        rc, output = run_in(coordinator, ["inspect", REPORT])
        assert rc == 0, output
        assert shows(msg.REPORT_SAME_SECRET, output), output
        assert shows(msg.REPORT_PAIR_EXPECTED, output), output
