"""Test hashing and linkage against the answers of clkhash and anonlink.

pprl's hashing and grouping are adapted from clkhash and anonlink (see
src/pprl_kit/derived/data61), and its Dice coefficient is its own. The answers in
tests/expected/known_answers were made with clkhash 0.18.3+tufts.3 and
anonlink 0.16.0+tufts.4, so that pprl gives the same hashes and the same
links as those libraries, bit for bit:

- clkhash.json: records, and their hashes under several settings. Besides
  names, the records hold artificial values: one repeated bigram,
  repeated words, more bigrams than bits, characters outside ASCII and
  outside the Basic Multilingual Plane, spaces, and single characters.
- anonlink.json: three files of hashes; for each of several thresholds, the
  candidate pairs between them, in order, and the groups the probabilistic
  greedy solver makes of them; and each record's best score at each other
  file.
"""

import json
import math

import numpy as np
import pandas as pd
import pytest

from pprl_kit import _encoding
from pprl_kit._encoding import hash_from_text, hash_text
from pprl_kit._hash import hash_all
from pprl_kit._link import _candidate_pairs, _comparing, _solved, best_scores
from pprl_kit._shared import STUDY_ID
from tests.helpers import EXPECTED_DIR, HASHING

pytestmark = pytest.mark.reliability

ANSWERS = EXPECTED_DIR / "known_answers"
CLKHASH = json.loads((ANSWERS / "clkhash.json").read_text("utf-8"))
ANONLINK = json.loads((ANSWERS / "anonlink.json").read_text("utf-8"))
HASHES = [[hash_from_text(h) for h in file] for file in ANONLINK["hashes"]]
SIZES = [len(file) for file in HASHES]
# Tiles of the default size, and tiles so small that every file takes many of
# them, which skips more of them.
TILES = {"default tiles": {}, "small tiles": {"_TILE_ROWS": 3, "_TILE_WORDS": 20}}


# Every case is hashed in this process. The cases with a record salt, which
# hashes the records out of order, are also hashed by two worker processes.
HASH_RUNS = [
    pytest.param(workers, case, id=f"{workers}-{case}")
    for case, answer in CLKHASH["cases"].items()
    for workers in ((1, 2) if "record_salt" in answer["settings"] else (1,))
]


@pytest.mark.parametrize(("workers", "case"), HASH_RUNS)
def test_hashes(workers: int, case: str) -> None:
    """Records hash to clkhash's hashes, with and without folds and salts.

    Hashed in worker processes, each record's hash is still in its place.
    """
    # The answers give each field a weight, and the positions that all fields
    # write as a multiple of the hash length (fill_ratio). A field's share is
    # its weight over all weights, and fill is the share of bits that those
    # positions set.
    weights = {
        name: spec["weight"] if isinstance(spec, dict) else spec
        for name, spec in CLKHASH["fields"].items()
    }
    fields = {
        name: {"share": weight / sum(weights.values())}
        for name, weight in weights.items()
    }
    # The answers give only the settings that a case uses.
    settings = dict(CLKHASH["cases"][case]["settings"])
    fill_ratio = settings.pop("fill_ratio")
    hashing: dict = HASHING | settings | {"fill": 1 - math.exp(-fill_ratio)}
    if hashing["record_salt"] is not None:
        hashing["record_salt"] = {"length": None} | hashing["record_salt"]
    rows = pd.DataFrame(CLKHASH["records"], columns=list(fields))
    rows.insert(0, STUDY_ID, [str(i) for i in range(len(rows))])
    hashed = hash_all(
        rows,
        CLKHASH["secret"],
        _encoding.settle(fields, hashing),
        workers,
        chunk_rows=3,
    )
    assert [hash_text(h) for h in hashed] == CLKHASH["cases"][case]["hashes"]


@pytest.mark.parametrize("tiles", TILES)
@pytest.mark.parametrize("run", ANONLINK["runs"], ids=lambda run: str(run["threshold"]))
def test_candidate_pairs_and_groups(
    run: dict, tiles: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Link finds anonlink's candidate pairs, in its order, and groups them alike.

    The pairs include ties, empty hashes, and chains of records across three
    files.
    """
    for name, value in TILES[tiles].items():
        monkeypatch.setattr(_encoding, name, value)
    with _comparing(HASHES, 1) as compare:
        pairs = _candidate_pairs(
            compare, SIZES, run["threshold"], chunk_comparisons=200
        )
    sims, datasets, records = pairs
    assert list(sims) == run["sims"]
    assert [list(d) for d in datasets] == run["datasets"]
    assert [list(r) for r in records] == run["records"]
    groups = [[list(record) for record in group] for group in _solved(pairs)]
    assert groups == run["groups"]


@pytest.mark.parametrize("tiles", TILES)
def test_best_scores(tiles: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each record's best score at each other file is anonlink's best score."""
    for name, value in TILES[tiles].items():
        monkeypatch.setattr(_encoding, name, value)
    with _comparing(HASHES, 1) as compare:
        for pair, expected in ANONLINK["best"].items():
            first, second = map(int, pair.split(","))
            records = np.arange(SIZES[first])
            scores = best_scores(
                compare, first, records, second, SIZES[second], workers=1
            )
            assert list(scores) == expected, pair
