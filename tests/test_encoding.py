"""Test that the hash scheme is behind one interface.

Hashing and linking run here with another scheme in its place, which has its
own setting, its own keys and its own scores.
"""

import hashlib
import sys
from types import SimpleNamespace
from typing import TYPE_CHECKING

import numpy as np
import pytest
from bitarray import bitarray

from pprl_kit import _encoding, _link
from pprl_kit._pprl_file import file_name
from pprl_kit._ui import ValidationContext, held
from tests.helpers import (
    SITES,
    SYNTH_FIELDS,
    SYNTH_SECRET,
    call_kwargs,
    hash_records,
    linkage_names,
    linked_groups,
    provenance,
    records_name,
    synthesize_sites,
    two_site_scenario,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    import pandas as pd

pytestmark = pytest.mark.reliability

SHARED = 40


def _check_settings(ctx: ValidationContext, config: dict, _share_sets: list) -> None:
    if config["digest_bytes"] < 1:
        ctx.fail("digest_bytes", "Too short.")


def _keyed_records(rows: pd.DataFrame, secret: str, fields: tuple) -> Iterator[tuple]:
    records = list(rows[list(fields[1:])].itertuples(index=False, name=None))
    yield range(len(records)), records, secret.encode()


def _encode_chunk(records: list, key: bytes, fields: tuple) -> list[bitarray]:
    return [
        bitarray(
            hashlib.blake2b(
                "\0".join(record).encode(), key=key, digest_size=fields[0]
            ).digest()
        )
        for record in records
    ]


def _scores(rows0: np.ndarray, rows1: np.ndarray) -> np.ndarray:
    return (rows0[:, None, :] == rows1[None, :, :]).all(axis=2).astype(float)


def _similar_pairs(rows0: np.ndarray, rows1: np.ndarray, threshold: float) -> tuple:
    scores = _scores(rows0, rows1)
    found = np.nonzero(scores >= threshold)
    return scores[found], *(places.astype(np.uintc) for places in found)


# Two records score 1 if all their fields agree, and 0 otherwise. Anything
# else that hash and link use from _encoding is missing here, so that using
# it fails.
WHOLE_RECORD = SimpleNamespace(
    check_settings=_check_settings,
    settle=lambda fields, config: (config["digest_bytes"], *fields),
    keyed_records=_keyed_records,
    encode_chunk=_encode_chunk,
    hash_text=lambda value: value.tobytes().hex(),
    hash_from_text=lambda text: bitarray(bytes.fromhex(text)),
    similar_pairs=_similar_pairs,
    highest_similarities=lambda rows0, rows1: _scores(rows0, rows1).max(axis=1),
    bit_correlations=lambda _hashes: {(0, 1): None},
    same_secret=lambda correlation: correlation is None,
)


def _hash_site(folder: Path, site: str, hashing: dict) -> int:
    return hash_records(
        patients=records_name(site),
        secret=SYNTH_SECRET,
        fields=SYNTH_FIELDS,
        output=file_name("hashes", site),
        hashing=hashing,
        provenance=provenance(site),
        **call_kwargs(folder),
    )


def test_another_scheme(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Hash and link work with another scheme behind the same interface.

    The scheme checks and uses its own setting, and link links the records
    that it scores alike, with a linkage summary.
    """
    for name, module in list(sys.modules.items()):
        ours = name.startswith("pprl_kit.") or name == "tests.helpers"
        if ours and vars(module).get("_encoding") is _encoding:
            monkeypatch.setattr(module, "_encoding", WHOLE_RECORD)
    synthesize_sites(tmp_path, two_site_scenario(shared=SHARED, only_a=10, only_b=5))
    assert _hash_site(tmp_path, SITES[0], {"digest_bytes": 0}) == 1
    for site in SITES:
        assert _hash_site(tmp_path, site, {"digest_bytes": 24}) == 0
    with held():
        rc = _link.link(
            hashes=[file_name("hashes", site) for site in SITES],
            threshold=0.95,
            outputs=linkage_names(),
            sites=list(SITES),
            summary=True,
            provenance=provenance(),
            **call_kwargs(tmp_path),
        )
    assert rc == 0
    groups = linked_groups(tmp_path)
    assert groups["group_id"].nunique() == SHARED
    assert set(groups.groupby("group_id")["site"].nunique()) == {len(SITES)}
