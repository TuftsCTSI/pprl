"""Run ``pprl link``: link every site's hashes into groups, one group per patient.

Each group gets a random group id, and so does each record that links to
no other. Link writes a linkage file for each site, which gives each of the
site's study_ids its group id (see ``_write_linkages``). Each site's hash
file is locked to the link agent's public key, and link unlocks it with the
link agent's private key. Link locks each site's linkage file to that
site's public key, from the link agent's bundle.

The command checks all of its inputs before it writes any output. It reads
input files from ``data_folder`` and writes output to ``output_folder``.
The CLI passes the workspace for both.
"""

import contextlib
from array import array
from functools import partial
from itertools import combinations, permutations, repeat
from multiprocessing import shared_memory
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from . import _histogram, _locking, _pprl_file, _quality, _wording
from . import _messages as msg
from ._inputs import (
    check_hash_files,
    check_number_in_range,
    check_output,
    check_pprl_input,
    check_workers,
    checked_hash_files,
    opened_bundle,
)
from ._io import display_name, for_writing_together, remove, scratch
from ._messages import Label
from ._shared import GROUP_ID, LINKAGE_COLUMNS, STUDY_ID, Member, Role, present
from ._ui import (
    ValidationContext,
    advance,
    fact,
    finish_progress,
    info_log,
    logged_only,
    note_user,
    ok_user,
    plan_steps,
    show,
    step,
    stoppable,
    warn_user,
)
from ._workers import worker_pool
from .derived.data61.anonlink import probabilistic_greedy_solve, split_to_chunks

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from pathlib import Path

    from bitarray import bitarray

    from ._inputs import HashFile

# Linkage compares each record with every record in the other files, in
# chunks of about CHUNK_COMPARISONS comparisons. When the total reaches
# PARALLEL_MIN_COMPARISONS, the chunks run in worker processes. Starting the
# workers takes about a second, so this only saves time at roughly 17,000
# records per site (with two sites). The results are the same either way.
PARALLEL_MIN_COMPARISONS = 300_000_000
CHUNK_COMPARISONS = 25_000_000

# The time that grouping and writing take per record, expressed as the
# number of pairs that could be compared in the same time. Measured at
# 100,000 records per site on 8 cores.
GROUPING_PAIRS_PER_RECORD = 2_800
WRITING_PAIRS_PER_RECORD = 350

# Each file's hashes in the form _dice takes: one row of bytes per record,
# plus each row's count of set bits. In a worker process, _attach_hashes sets
# this to (the shared memory, the datasets).
_datasets: tuple[shared_memory.SharedMemory, list] | None = None


def _layout(hashes: list[list[bitarray]]) -> tuple[list[int], int]:
    """Return the files' sizes and the number of bytes in each hash.

    Every hash has the same length, which is a whole number of bytes (see
    check_hash_files).
    """
    sizes = [len(h) for h in hashes]
    nbytes = next((len(h[0]) // 8 for h in hashes if h), 0)
    return sizes, nbytes


def _rows(
    buffer: memoryview | bytearray | None, sizes: list[int], nbytes: int
) -> np.ndarray:
    """View ``buffer`` as one row of bytes for each hash in every file."""
    return np.ndarray((sum(sizes), nbytes), np.int8, buffer)


def _fill_rows(hashes: list[list[bitarray]], rows: np.ndarray) -> None:
    """Write each file's hashes into ``rows``, one file after the other.

    Each row holds the bytes of one bitarray.
    """
    start = 0
    for h in hashes:
        rows[start : start + len(h)] = np.frombuffer(b"".join(h), np.int8).reshape(
            len(h), rows.shape[1]
        )
        start += len(h)


def _datasets_of(
    rows: np.ndarray, sizes: list[int]
) -> list[tuple[np.ndarray, np.ndarray]]:
    """Return each file's rows with each row's count of set bits: [(rows, counts)]."""
    datasets, start = [], 0
    for size in sizes:
        part = rows[start : start + size]
        counts = np.bitwise_count(part.view(np.uint8)).sum(axis=1, dtype=np.uintc)
        datasets.append((part, counts))
        start += size
    return datasets


def _hashes_in_process(
    hashes: list[list[bitarray]],
) -> list[tuple[np.ndarray, np.ndarray]]:
    """Pack each file's hashes in this process (see _datasets)."""
    sizes, nbytes = _layout(hashes)
    rows = _rows(bytearray(sum(sizes) * nbytes), sizes, nbytes)
    _fill_rows(hashes, rows)
    return _datasets_of(rows, sizes)


@contextlib.contextmanager
def _shared_hashes(
    hashes: list[list[bitarray]],
) -> Generator[tuple[str, list[int], int]]:
    """Pack each file's hashes into shared memory for the worker processes.

    Each worker attaches to the memory once, instead of receiving a copy of
    the hashes with every chunk. Yield (name, sizes, nbytes) for
    _attach_hashes.
    """
    sizes, nbytes = _layout(hashes)
    memory = shared_memory.SharedMemory(create=True, size=max(1, sum(sizes) * nbytes))
    try:
        _fill_rows(hashes, _rows(memory.buf, sizes, nbytes))
        yield memory.name, sizes, nbytes
    finally:
        memory.close()
        memory.unlink()


def _attach_hashes(name: str, sizes: list[int], nbytes: int) -> None:
    """Attach a worker process to the hashes that the main process shares.

    See _shared_hashes. The worker stays attached until it stops.
    """
    global _datasets  # noqa: PLW0603 (set once per worker process, as it starts)
    # track=False, because the main process frees the memory, not each worker.
    memory = shared_memory.SharedMemory(name, track=False)
    _datasets = (memory, _datasets_of(_rows(memory.buf, sizes, nbytes), sizes))


def _in_worker(task: Callable, *arguments: object) -> object:
    """Run ``task`` on the hashes this worker process is attached to."""
    if _datasets is None:  # Never: the worker attached as it started.
        raise AssertionError
    return task(_datasets[1], *arguments)


def comparisons(sizes: list[int]) -> int:
    """Count the pairs of records that a linkage of files of ``sizes`` compares.

    Each record is compared with every record in the other files.

    >>> comparisons([3, 4, 5])
    47
    """
    return sum(a * b for a, b in combinations(sizes, 2))


def _sampled_pairs(sizes: list[int]) -> int:
    """Count the pairs compared when finding the sample's best scores."""
    return sum(min(a, _quality.SAMPLE) * b for a, b in permutations(sizes, 2))


def work(sizes: list[int], *, summary: bool) -> list:
    """List the steps link takes after reading files of ``sizes``.

    Each step is (words, pairs compared or the equivalent in time). Only a
    link with a summary finds the sample's best scores.
    """
    records = sum(sizes)
    return [
        (msg.STEP_COMPARING, comparisons(sizes)),
        (msg.STEP_GROUPING, GROUPING_PAIRS_PER_RECORD * records),
        *([(msg.STEP_BEST_SCORES, _sampled_pairs(sizes))] if summary else []),
        (msg.STEP_WRITING_LINKAGE, WRITING_PAIRS_PER_RECORD * records),
    ]


@contextlib.contextmanager
def _comparing(
    hashes: list[list[bitarray]],
    workers: int,
    min_comparisons: int = PARALLEL_MIN_COMPARISONS,
) -> Generator[Callable]:
    """Yield a map(task, *arguments) function for comparing the packed hashes.

    The function runs a comparison ``task`` (see _hashes_in_process). It uses
    ``workers`` processes when there are at least ``min_comparisons``
    comparisons, and this process otherwise. The processes start once and
    serve every comparison in a linkage.
    """
    if workers == 1 or comparisons([len(h) for h in hashes]) < min_comparisons:
        datasets = _hashes_in_process(hashes)
        # zip is not strict here: a task's arguments may come from an endless
        # repeat().
        yield lambda task, *arguments: map(
            partial(task, datasets), *arguments, strict=False
        )
        return
    with (
        _shared_hashes(hashes) as shared,
        worker_pool(workers, (_attach_hashes, *shared)) as pool,
    ):
        yield lambda task, *arguments: pool.map(partial(_in_worker, task), *arguments)


# _dice compares tiles of rows: up to _TILE_ROWS rows of one file with as
# many rows of the other as keep the tile within _TILE_WORDS 64-bit words, so
# that its working arrays stay in the processor's cache.
_TILE_ROWS = 64
_TILE_WORDS = 1 << 15


def _words(rows: np.ndarray) -> np.ndarray:
    """View ``rows`` as 64-bit words, or as bytes if a row is not whole words."""
    rows = np.ascontiguousarray(rows)
    return rows.view(np.uint64 if rows.shape[1] % 8 == 0 else np.uint8)


def _possible_counts(counts: np.ndarray, threshold: float) -> tuple[float, float]:
    """Return the fewest and most set bits a row may have to reach ``threshold``.

    Two rows with p and q set bits have a Dice coefficient of at most
    2 × min(p, q) / (p + q). So a row with p bits can only reach a threshold
    t > 0 with a row of p × t / (2 - t) to p × (2 - t) / t bits. The range
    is widened by one bit at each end, so that rounding never drops a pair.
    """
    if threshold <= 0:
        return -np.inf, np.inf
    low, high = int(counts.min()), int(counts.max())
    return low * threshold / (2 - threshold) - 1, high * (2 - threshold) / threshold + 1


def _dice_tiles(
    rows0: np.ndarray, rows1: np.ndarray, counts1: np.ndarray, threshold: float
) -> Generator[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """Compute the Dice coefficient between rows0 and rows1, a tile at a time.

    Yield (row numbers in rows0, row numbers in rows1, similarities), where
    the similarities are a matrix with a row for each of the first and a
    column for each of the second. Tiles whose pairs can't reach
    ``threshold`` are skipped (see _possible_counts), so a pair missing from
    every tile scores below it.

    The Dice coefficient of two rows is 2 × (bits set in both) / (bits set in
    one + bits set in the other), and 0 when neither has any bit set.
    """
    words0, words1 = _words(rows0), _words(rows1)
    counts0 = np.bitwise_count(words0).sum(axis=1, dtype=np.int64)
    counts1 = counts1.astype(np.int64)
    # Sorting both by their count of set bits gives each tile a narrow range
    # of counts, so more tiles can be skipped.
    order0 = np.argsort(counts0, kind="stable")
    order1 = np.argsort(counts1, kind="stable")
    sorted1 = counts1[order1]
    width = words0.shape[1]
    tile0 = max(1, min(_TILE_ROWS, _TILE_WORDS // max(1, width)))
    tile1 = max(1, _TILE_WORDS // max(1, width * tile0))
    for start0 in range(0, len(order0), tile0):
        at0 = order0[start0 : start0 + tile0]
        block0 = words0[at0]
        low, high = _possible_counts(counts0[at0], threshold)
        first = int(np.searchsorted(sorted1, low, side="left"))
        last = int(np.searchsorted(sorted1, high, side="right"))
        for start1 in range(first, last, tile1):
            at1 = order1[start1 : min(start1 + tile1, last)]
            both = np.bitwise_and(block0[:, None, :], words1[at1][None, :, :])
            shared = np.bitwise_count(both).sum(axis=2, dtype=np.int64)
            total = counts0[at0][:, None] + counts1[at1][None, :]
            sims = np.divide(
                (2 * shared).astype(np.float64),
                total.astype(np.float64),
                out=np.zeros(shared.shape),
                where=total > 0,
            )
            yield at0, at1, sims


def _dice(
    rows0: np.ndarray, rows1: np.ndarray, counts1: np.ndarray, threshold: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Find the pairs of rows0 and rows1 whose Dice coefficient reaches ``threshold``.

    Return (similarities, row in rows0, row in rows1) for each such pair, in
    no particular order. ``counts1`` is each row of rows1's count of set
    bits.
    """
    sims, i0, i1 = [np.empty(0)], [np.empty(0, np.uintc)], [np.empty(0, np.uintc)]
    for at0, at1, tile in _dice_tiles(rows0, rows1, counts1, threshold):
        found0, found1 = np.nonzero(tile >= threshold)
        sims.append(tile[found0, found1])
        i0.append(at0[found0].astype(np.uintc))
        i1.append(at1[found1].astype(np.uintc))
    return np.concatenate(sims), np.concatenate(i0), np.concatenate(i1)


def _best_dice(rows0: np.ndarray, rows1: np.ndarray, counts1: np.ndarray) -> np.ndarray:
    """Return each row of rows0's highest Dice coefficient with any row of rows1.

    A row's best is 0 when rows1 has no rows. ``counts1`` is each row of
    rows1's count of set bits.
    """
    best = np.zeros(len(rows0))
    for at0, _, tile in _dice_tiles(rows0, rows1, counts1, 0.0):
        np.maximum.at(best, at0, tile.max(axis=1))
    return best


def _compare_chunk(  # noqa: PLR0917 (a pool maps it, passing arguments by position)
    datasets: list[tuple[np.ndarray, np.ndarray]],
    first: int,
    a0: int,
    a1: int,
    second: int,
    b0: int,
    b1: int,
    threshold: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Find the candidate pairs between two chunks of records.

    The chunks are records a0 to a1 of file ``first`` and records b0 to b1
    of file ``second``. Return (similarities, records, records).
    """
    rows0, _ = datasets[first]
    rows1, counts1 = datasets[second]
    sims, r0, r1 = _dice(rows0[a0:a1], rows1[b0:b1], counts1[b0:b1], threshold)
    return sims, r0 + np.uintc(a0), r1 + np.uintc(b0)


def _candidate_pairs(
    compare: Callable,
    sizes: list[int],
    threshold: float,
    chunk_comparisons: int = CHUNK_COMPARISONS,
) -> tuple:
    """Find every pair of records from different files with similarity >= threshold.

    The pairs are sorted by similarity, highest first, then by file and
    record. The comparison runs in chunks, using ``compare`` (see
    _comparing).
    """
    arguments = list(split_to_chunks(chunk_comparisons, sizes))
    sims, d0, d1, r0, r1 = [np.empty(0)], *([np.empty(0, np.uintc)] for _ in range(4))
    for (first, a0, a1, second, b0, b1), (s, rows0, rows1) in zip(
        arguments,
        compare(_compare_chunk, *zip(*arguments, strict=True), repeat(threshold)),
        strict=True,
    ):
        sims.append(s)
        d0.append(np.full(len(s), first, np.uintc))
        d1.append(np.full(len(s), second, np.uintc))
        r0.append(rows0)
        r1.append(rows1)
        advance((a1 - a0) * (b1 - b0))
    sims, d0, d1, r0, r1 = map(np.concatenate, (sims, d0, d1, r0, r1))
    order = np.lexsort((r1, r0, d1, d0, np.negative(sims)))
    return (
        array("d", sims[order].tobytes()),
        (array("I", d0[order].tobytes()), array("I", d1[order].tobytes())),
        (array("I", r0[order].tobytes()), array("I", r1[order].tobytes())),
    )


# The chain rule: two groups of linked records join when at least this share
# of the pairs between them score above the threshold. For example, with
# three or more sites, records at A and C that each match B but not each
# other are grouped (1 of 2 pairs). A fourth record that matches only C is not
# (1 of 3 pairs).
CHAIN_AGREEMENT = 0.5


def link(
    hashes: list[str] | None = None,
    threshold: float | None = None,
    outputs: list[str] | None = None,
    workers: int | None = None,
    sites: list[str] | None = None,
    *,
    summary: bool = False,
    secret_check: bool = True,
    expected_overlap: float | None = None,
    provenance: dict | None = None,
    delete_hashes: bool = False,
    private_key: str | None = None,
    bundle: str | None = None,
    data_folder: Path | str,
    output_folder: Path | str,
) -> int:
    """Link hashes across multiple sites using Dice similarity.

    Read two or more hash files and compute the similarities between records
    at different sites. Resolve groups with probabilistic greedy solving.
    Write a linkage file for each site, which names every hash file as an
    input. With ``summary``, also write the linkage summary to the log, for
    the coordinator.

    Parameters
    ----------
    hashes : list of str
        List of 2 or more hash file names (in data_folder).
    threshold : float
        Minimum Dice similarity for a match (0.0 to 1.0).
    outputs : list of str
        The filename of each site's linkage file, one for each hash file, in
        the same order.
    workers : int, optional
        The number of processes to compare records in. Defaults to all CPU
        cores. Large linkages are split across them, with the same result.
    sites : list of str, optional
        The site each hash file must be, in order.
    summary : bool, optional
        Whether to write the linkage summary to the link agent's log:
        what link found around the threshold, its findings, and a histogram
        of best scores (see ``_log_quality``). It is logged only, and the
        receipt carries it to the coordinator. It holds only counts, never a
        record. A sweep writes none.
    secret_check : bool, optional
        Whether a link with a summary runs the same-secret check first. The
        link agent's bundle says; a project that uses ``record_salt``
        turns it off, since salting each record makes the check fail.
    expected_overlap : float, optional
        The coordinator's guess at the share of the smaller site's records
        that link. A link with a summary writes it into the summary.
    provenance : dict, optional
        The ``project`` and bundle ``set`` that every hash file must belong
        to, and that the linkage files are written for. Without it (as in a
        sweep on its own hash files), any files are linked, and the linkage
        files are written for the first hash file's provenance.
    delete_hashes : bool, optional
        Whether to delete every hash file once every output is written, as
        pprl link does in the link agent's workspace. A link that stops
        deletes nothing. A sweep keeps its hash files.
    private_key : str, optional
        Filename of the link agent's private key file (in data_folder). With
        it, as in pprl link, every hash file must be locked to the link
        agent's public key, and is unlocked with it. Without it, as in a
        sweep on its own hash files, no hash file may be locked.
    bundle : str, optional
        Filename of the link agent's bundle (in data_folder), which is opened
        with the private key. It holds each site's public key, and each
        site's linkage file is locked to it. It is needed with
        ``private_key``. Without either, the linkage files are not locked.

    Returns
    -------
    int
        0 on success, 1 on validation failure.

    Output schema
    -------------
    Each site's linkage file is for that site, and its ``linkage`` member,
    locked to the site's public key if there is a bundle, has the columns
    study_id and group_id. It has one row for each of the
    site's hashes, in study_id order. A group id is 128 random bits, drawn
    anew for each group of linked records and for each record that links to
    no other, so linked records at different sites share a group id and no
    other records do.

    A group holds at most one record from each site, because each row of a
    site's file is a different patient. When two records from one site both
    match a third record, only the closer pair is grouped. Groups join by the
    chain rule (see CHAIN_AGREEMENT).
    """
    ctx = ValidationContext()
    check_number_in_range(ctx, Label.THRESHOLD, msg.THRESHOLD_INVALID, threshold)
    workers = check_workers(ctx, workers)
    linkage_paths = _linkage_outputs(ctx, outputs, hashes, output_folder)
    private_file = None
    if private_key is not None:
        private_file = check_pprl_input(
            ctx,
            Label.PRIVATE_KEY,
            private_key,
            data_folder,
            "private_key",
            provenance=provenance,
        )
    link_bundle = None
    if private_key is not None or bundle is not None:
        link_bundle = opened_bundle(
            ctx,
            bundle,
            private_file,
            data_folder,
            provenance or {},
            owner=Role.LINK,
            check=lambda opened: _check_site_keys(opened, sites),
        )
    hash_files = check_hash_files(
        ctx,
        hashes,
        data_folder,
        sites,
        provenance,
        private_key=private_file,
        locked=private_key is not None,
    )
    if ctx.conclude():
        return 1
    # These are None only after a failure, which conclude has reported.
    threshold, linkage_paths = present(threshold), present(linkage_paths)
    hash_files = checked_hash_files(hash_files)
    files = [hash_file.file for hash_file in hash_files]
    site_values = [hash_file.site for hash_file in hash_files]
    valid_hashes = [hash_file.hashes for hash_file in hash_files]
    provenance = provenance or {
        "project": files[0].header["project"],
        "bundle_set": files[0].header["bundle_set"],
    }

    sizes = [len(h) for h in valid_hashes]
    correlations = None
    if summary and secret_check:
        correlations = _quality.bit_correlations(valid_hashes)
        _check_secrets(ctx, correlations, site_values)
        if ctx.conclude():
            return 1
    plan_steps(work(sizes, summary=summary))
    stoppable("link", comparisons(sizes))
    [(candidate_pairs, groups, best)] = _grouped(
        hash_files, [threshold], workers, sample=summary
    )
    linked = [_quality.datasets_in(group) for group in groups]
    quality = None
    if summary:
        quality = _quality.summary(
            site_values,
            sizes,
            threshold,
            candidate_pairs,
            groups,
            linked=linked,
            best=best,
            correlations=correlations,
            secret_check=secret_check,
            expected_overlap=expected_overlap,
        )
    step(msg.STEP_WRITING_LINKAGE)
    with for_writing_together(*linkage_paths):
        if link_bundle is None:
            _write_linkages(linkage_paths, hash_files, groups, provenance, None)
        else:
            with scratch(output_folder) as working:
                _write_linkages(
                    linkage_paths,
                    hash_files,
                    groups,
                    provenance,
                    (link_bundle, working),
                )
    finish_progress()
    ok_user(
        msg.WROTE_LINKAGES(
            names=_wording.listed([display_name(p) for p in linkage_paths])
        )
    )
    if quality is not None:
        _log_quality(quality)
    if delete_hashes:
        _delete_hashes(files)
    return 0


def _delete_hashes(files: list[_pprl_file.PprlFile]) -> None:
    """Permanently delete each of the hash files ``files``, as pprl destroy does.

    Warn of any that could not be deleted, and log the rest.
    """
    left = []
    for file in files:
        try:
            remove(file.path)
        except OSError:
            left.append(file.path)
    if left:
        warn_user(
            msg.HASHES_LEFT(names=_wording.listed([display_name(p) for p in left]))
        )
    else:
        names = _wording.listed([display_name(f.path) for f in files])
        info_log(msg.DELETED_HASHES(names=names))


def _linkage_outputs(
    ctx: ValidationContext,
    outputs: object,
    hashes: object,
    output_folder: Path | str,
) -> list[Path] | None:
    """Check where each site's linkage file goes: one for each of ``hashes``.

    None of the files may exist yet. Return their paths, in order, or None.
    """
    count = len(hashes) if isinstance(hashes, list) else None
    if not isinstance(outputs, list) or (count is not None and len(outputs) != count):
        ctx.fail(
            Label.OUTPUT_FILE, msg.LINK_OUTPUTS_NOT_LIST(value=_wording.shown(outputs))
        )
        return None
    paths = [
        check_output(ctx, Label.OUTPUT_FILE, "outputs", name, output_folder)
        for name in outputs
    ]
    found = [path for path in paths if path is not None]
    return found if len(found) == len(paths) else None


def _check_secrets(
    ctx: ValidationContext, correlations: dict, sites: list[str]
) -> None:
    """Check whether every pair of sites hashed with the same secret."""
    for (i, j), correlation in correlations.items():
        if not _quality.same_secret(correlation):
            ctx.fail(
                Label.SAME_SECRET,
                msg.LINK_OTHER_SECRET(
                    first=sites[i], second=sites[j], correlation=correlation
                ),
            )


def _grouped(
    hash_files: list[HashFile],
    thresholds: list[float],
    workers: int,
    *,
    sample: bool,
) -> list[tuple]:
    """Compare each file's hashes once, and link them into groups at each threshold.

    The comparison keeps every pair at or above the lowest of ``thresholds``.
    The pairs come sorted by similarity, highest first, so each threshold's
    pairs are the ones at the start of the list (see _at_least), exactly
    those a comparison at that threshold would find.

    Return, for each threshold in order, the candidate pairs (see
    _candidate_pairs) and the groups of two or more records. If ``sample``
    is set, also return the sample for near misses (see _sampled_best);
    otherwise None. Any worker processes start once and serve every
    comparison.
    """
    hashes = [hash_file.hashes for hash_file in hash_files]
    sizes = [len(h) for h in hashes]
    step(msg.STEP_COMPARING, comparisons(sizes))
    results = []
    with _comparing(hashes, workers) as compare:
        every_pair = _candidate_pairs(compare, sizes, min(thresholds))
        for threshold in thresholds:
            step(msg.STEP_GROUPING)
            candidate_pairs = _at_least(every_pair, threshold)
            groups = _solved(candidate_pairs)
            best = None
            if sample:
                step(msg.STEP_BEST_SCORES, _sampled_pairs(sizes))
                best = _sampled_best(compare, sizes, groups, workers)
            results.append((candidate_pairs, groups, best))
    return results


def _at_least(candidate_pairs: tuple, threshold: float) -> tuple:
    """Keep the ``candidate_pairs`` whose similarity is at least ``threshold``.

    The pairs are sorted by similarity, highest first (see _candidate_pairs),
    so these are the pairs at the start.
    """
    sims, (d0, d1), (r0, r1) = candidate_pairs
    kept = int(np.count_nonzero(np.frombuffer(sims, np.float64) >= threshold))
    return sims[:kept], (d0[:kept], d1[:kept]), (r0[:kept], r1[:kept])


def _solved(candidate_pairs: tuple) -> list:
    """Link the ``candidate_pairs`` into groups, and keep those of two or more records.

    The solver returns groups in an order that depends on how its groups
    merged. Sort records within each group, then the groups themselves, so
    that each group's number depends only on its records.
    """
    groups = probabilistic_greedy_solve(
        candidate_pairs, merge_threshold=CHAIN_AGREEMENT, deduplicated=True
    )
    return sorted(tuple(sorted(group)) for group in groups if len(group) > 1)


def _group_numbers(groups: list, sizes: list[int]) -> list[np.ndarray]:
    """Give each record of each file the number of its group, or -1 if it has none.

    A group's number is its place in ``groups``. Return each file's numbers,
    in its order.
    """
    numbers, datasets, records = _quality.group_members(groups)
    places = [np.full(size, -1, np.int64) for size in sizes]
    for dataset, found in enumerate(places):
        at = datasets == dataset
        found[records[at]] = numbers[at]
    return places


def _group_ids(hash_files: list[HashFile], groups: list) -> list[np.ndarray]:
    """Give every record of every file its group id, file by file.

    The records of a group share one random group id. Each record in no
    group gets one of its own. Return each file's group ids, in its order.
    """
    places = _group_numbers(groups, [len(hash_file.rows) for hash_file in hash_files])
    count = len(groups)
    for found in places:
        unlinked = found < 0
        found[unlinked] = np.arange(count, count + int(unlinked.sum()))
        count += int(unlinked.sum())
    ids = np.array(_locking.group_ids(count), dtype=object)
    return [ids[found] for found in places]


def _study_id_order(study_ids: pd.Series) -> pd.Series:
    """Return the sort key of ``study_ids``: as numbers, if every one is a number.

    >>> list(_study_id_order(pd.Series(["10", "9"])))
    [10, 9]
    """
    numbers = pd.to_numeric(study_ids, errors="coerce")
    return study_ids if numbers.isna().any() else numbers


def _check_site_keys(link_bundle: _pprl_file.PprlFile, sites: object) -> None:
    """Check that the opened ``link_bundle`` holds a usable key for each of ``sites``.

    Raise PprlFileError if not.
    """
    for site in sites if isinstance(sites, list) else []:
        _locking.check_public_key(link_bundle, site)


def _write_linkages(
    paths: list[Path],
    hash_files: list[HashFile],
    groups: list,
    provenance: dict,
    locking: tuple[_pprl_file.PprlFile, Path] | None,
) -> None:
    """Write each site's linkage file, at its place in ``paths``.

    Each file is for its hash file's site. Its ``linkage`` member gives each
    of the site's study_ids its group id (see _group_ids), in study_id
    order. With ``locking``, the opened link agent's bundle and a working
    folder, it is locked to the site's public key in the bundle. Every file
    names every hash file as an input.
    """
    files = [hash_file.file for hash_file in hash_files]
    for path, hash_file, rows in zip(
        paths, hash_files, _linkage_rows(hash_files, groups), strict=True
    ):
        of_site = {**provenance, "site": hash_file.site}
        if locking is None:
            _pprl_file.write(
                path,
                "linkage",
                {Member.LINKAGE: rows},
                provenance=of_site,
                inputs=files,
            )
            continue
        link_bundle, working = locking
        compressed = _locking.compress_frame(rows, working, hash_file.site)
        _locking.write_linkage(
            path, compressed, link_bundle, provenance=of_site, inputs=files
        )


def _linkage_rows(hash_files: list[HashFile], groups: list) -> list[pd.DataFrame]:
    """Return each site's linkage rows, as its linkage file's member holds them.

    Each gives every one of the site's study_ids its group id (see
    _group_ids), in study_id order.
    """
    return [
        pd.DataFrame(
            {STUDY_ID: hash_file.rows[STUDY_ID].to_numpy(), GROUP_ID: ids},
            columns=list(LINKAGE_COLUMNS),
        ).sort_values(STUDY_ID, key=_study_id_order, kind="stable")
        for hash_file, ids in zip(
            hash_files, _group_ids(hash_files, groups), strict=True
        )
    ]


def _linked(linkages: list[pd.DataFrame], sites: list[str]) -> pd.DataFrame:
    """Join each of ``sites``' ``linkages`` rows into the records that link.

    Return one row for each record whose group holds records at two or more
    of the sites, with the columns group_id, site and study_id.
    """
    frames = [
        rows.assign(site=site) for rows, site in zip(linkages, sites, strict=True)
    ]
    rows = pd.concat(frames, ignore_index=True)[[GROUP_ID, "site", STUDY_ID]]
    return rows[rows.duplicated(GROUP_ID, keep=False)].reset_index(drop=True)


def sweep_work(sizes: list[int], thresholds: int) -> list:
    """List the steps of ``linked_at`` for files of ``sizes``, as ``work`` does.

    One comparison serves every one of the ``thresholds``, each of which is
    then grouped.
    """
    grouping = (msg.STEP_GROUPING, GROUPING_PAIRS_PER_RECORD * sum(sizes))
    return [(msg.STEP_COMPARING, comparisons(sizes)), *[grouping] * thresholds]


def linked_at(
    hash_files: list[HashFile], thresholds: list[float], workers: int
) -> list[pd.DataFrame]:
    """Link the checked ``hash_files`` at each of ``thresholds``, as a sweep does.

    Compare the records once, then group them at each threshold. Return, for
    each threshold in order, the records that link, as _linked gives them
    for the linkage files that link would write at that threshold.
    Nothing is written.
    """
    sites = [hash_file.site for hash_file in hash_files]
    return [
        _linked(_linkage_rows(hash_files, groups), sites)
        for _, groups, _ in _grouped(hash_files, thresholds, workers, sample=False)
    ]


def _sampled_best(
    compare: Callable, sizes: list[int], groups: list, workers: int
) -> dict:
    """Sample each site's records, with their best scores at each other site.

    For each site and each other site, take a random sample of the site's
    records: up to _quality.SAMPLE records, drawn afresh on each run. For each
    sampled record, find its best score at the other site, and whether it
    is linked to a record there. Return {(site, other): (records, scores,
    linked)}.
    """
    places = _group_numbers(groups, sizes)
    # held[g, d] tells whether group g has a record in dataset d. The last
    # row, which group number -1 picks, is for the records in no group.
    numbers, datasets, _ = _quality.group_members(groups)
    held = np.zeros((len(groups) + 1, len(sizes)), bool)
    held[numbers, datasets] = True
    rng = np.random.default_rng()
    best = {}
    for a, b in permutations(range(len(sizes)), 2):
        size = sizes[a]
        records = np.sort(rng.choice(size, min(size, _quality.SAMPLE), replace=False))
        scores = best_scores(compare, a, records, b, sizes[b], workers=workers)
        linked = held[places[a][records], b]
        best[(a, b)] = (records, scores, linked)
    return best


def _best_chunk(  # noqa: PLR0917 (a pool maps it, passing arguments by position)
    datasets: list[tuple[np.ndarray, np.ndarray]],
    first: int,
    records: np.ndarray,
    second: int,
    b0: int,
    b1: int,
) -> np.ndarray:
    """Find the best score for each of ``records`` within a chunk of another file.

    ``records`` are in file ``first``. The chunk is records b0 to b1 of file
    ``second``.
    """
    rows0, _ = datasets[first]
    rows1, counts1 = datasets[second]
    return _best_dice(rows0[records], rows1[b0:b1], counts1[b0:b1])


def best_scores(
    compare: Callable,
    first: int,
    records: np.ndarray,
    second: int,
    size: int,
    *,
    workers: int,
    chunk_comparisons: int = CHUNK_COMPARISONS,
) -> np.ndarray:
    """Find the best score in file ``second`` for each of ``records`` in file ``first``.

    A record's best score is its highest Dice similarity with any of the
    ``size`` records of file ``second``. The comparison runs over chunks of
    ``second``, using ``compare`` (see _comparing).
    """
    best = np.zeros(len(records))
    if not len(records) or not size:
        return best
    # Make chunks of at least chunk_comparisons, and a few per worker. Each
    # chunk sends the sample's record numbers to its worker.
    rows = max(1, chunk_comparisons // len(records), -(-size // (4 * workers)))
    starts = range(0, size, rows)
    for start, found in zip(
        starts,
        compare(
            _best_chunk,
            repeat(first, len(starts)),
            repeat(records),
            repeat(second),
            starts,
            (min(start + rows, size) for start in starts),
        ),
        strict=True,
    ):
        np.maximum(best, found, out=best)
        advance(len(records) * (min(start + rows, size) - start))
    return best


def _log_quality(quality: dict) -> None:
    """Write the linkage summary to the link agent's log, and show nothing.

    The summary is a checklist of what link found (see
    ``_quality.show_checklist``), then the text histogram of best scores. The
    link agent can act on none of it, so it is never shown. The
    receipt carries the log to the coordinator. The run's data line holds
    the summary's figures, without the wording of its findings.
    """
    with logged_only():
        note_user(msg.LINKAGE_SUMMARY)
        _quality.show_checklist(quality)
        note_user(msg.HISTOGRAM_TEXT_TITLE)
        show(_histogram.histogram_text(quality))
    fact("linkage", {k: v for k, v in quality.items() if k != "findings"})
