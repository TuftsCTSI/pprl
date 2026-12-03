"""Compute linkage quality metrics: density, precision, recall and F1.

These are plain numeric computations on hash and linkage DataFrames. The
module imports nothing from pprl, so any module can use it.
"""

import numpy as np
import pandas as pd
from clkhash.serialization import deserialize_bitarray


def hash_bits(encoded: str) -> int:
    """Count the bits in a hash (a serialized CLK).

    >>> from bitarray import bitarray
    >>> from clkhash.serialization import serialize_bitarray
    >>> hash_bits(serialize_bitarray(bitarray("10101010")))
    8
    """
    return len(deserialize_bitarray(encoded))


def density_stats(hash_df: pd.DataFrame) -> dict[str, float]:
    """Compute Bloom filter density statistics from a hash DataFrame.

    Density is the proportion of bits set to 1 in each hash.
    Filters that are too sparse expose individual bigram contributions
    to frequency attacks; filters that are too saturated carry little
    discriminative information.

    Parameters
    ----------
    hash_df : DataFrame
        Hash output with a 'hash' column containing serialized bitarrays.

    Returns
    -------
    dict with keys: density_mean, density_min, density_max

    Examples
    --------
        >>> import pandas as pd
        >>> from clkhash.serialization import serialize_bitarray
        >>> from bitarray import bitarray
        >>> ba = bitarray('10101010')
        >>> df = pd.DataFrame({'hash': [serialize_bitarray(ba)]})
        >>> result = density_stats(df)
        >>> result['density_mean']
        0.5
        >>> result['density_min']
        0.5
        >>> result['density_max']
        0.5
    """
    hashes = hash_df["hash"]
    if len(hashes) == 0:
        return {"density_mean": 0.0, "density_min": 0.0, "density_max": 0.0}

    n_bits = hash_bits(hashes.iloc[0])
    densities = (
        np.array([deserialize_bitarray(s).count(1) for s in hashes], dtype=np.float64)
        / n_bits
    )

    return {
        "density_mean": float(densities.mean()),
        "density_min": float(densities.min()),
        "density_max": float(densities.max()),
    }


def count_true_pairs(record_dfs: list[pd.DataFrame], column: str = "study_id") -> int:
    """Count the true matching pairs across sites, which is the ground truth.

    Two records at different sites belong to the same person exactly when
    they share an id in ``column``. This holds only for test data whose ids
    mean the same person at every site. Such ids are the person_ids that
    synth writes with ``person_ids: shared``, or study_ids made from them.
    Two records from the same site are never counted as a pair.

    Parameters
    ----------
    record_dfs : list of DataFrame
        One patient or hash DataFrame per site, each with ``column``.
    column : str
        The id column.

    Examples
    --------
        >>> import pandas as pd
        >>> a = pd.DataFrame({"study_id": ["1", "2", "3"]})
        >>> b = pd.DataFrame({"study_id": ["2", "3"]})
        >>> c = pd.DataFrame({"study_id": ["3", "9"]})
        >>> count_true_pairs([a, b, c])
        4
    """
    if not record_dfs:
        return 0
    rows = pd.concat(
        [
            pd.DataFrame({"record_id": df[column].astype(str), "site": site})
            for site, df in enumerate(record_dfs)
        ]
    )
    # An id that k sites hold gives k(k-1)/2 true pairs.
    sites_per_id = rows.drop_duplicates()["record_id"].value_counts()
    return int((sites_per_id * (sites_per_id - 1) // 2).sum())


def precision_recall(
    linkage_df: pd.DataFrame, n: int, column: str = "study_id"
) -> dict:
    """Compute precision and recall from a linkage DataFrame.

    Ground truth: records at different sites with the same id in ``column``
    are the same person (see ``count_true_pairs``). Every cross-site pair
    in a linkage group is a true positive if the two records share an id,
    and a false positive otherwise.

    Parameters
    ----------
    linkage_df : DataFrame
        Linkage output in long format with columns: group_id, site, and
        ``column``.
    n : int
        Total number of true matching pairs (from ``count_true_pairs``).
    column : str
        The id column.

    Returns
    -------
    dict with keys: precision, recall, tp, fp, fn

    Examples
    --------
        >>> import pandas as pd
        >>> linkages = pd.DataFrame({
        ...     "group_id": ["1", "1", "2", "2"],
        ...     "site": ["a", "b", "a", "b"],
        ...     "study_id": ["2", "2", "1", "3"],
        ... })
        >>> result = precision_recall(linkages, n=2)
        >>> result["tp"], result["fp"], result["fn"]
        (1, 1, 1)
    """
    rows = linkage_df[["group_id", "site"]].assign(
        record_id=linkage_df[column].astype(str)
    )
    rows = rows.drop_duplicates()

    # An id that k sites hold in a group gives k(k-1)/2 true pairs.
    sites_per_id = rows.groupby(["group_id", "record_id"]).size()
    tp = int((sites_per_id * (sites_per_id - 1) // 2).sum())

    # A group with n_s ids at site s, T in all, has (T² - Σ n_s²)/2
    # cross-site pairs.
    ids_per_site = rows.groupby(["group_id", "site"]).size()
    ids_per_group = ids_per_site.groupby(level="group_id").sum()
    pairs = int(((ids_per_group**2).sum() - (ids_per_site**2).sum()) // 2)
    fp = pairs - tp

    fn = n - tp
    precision = tp / (tp + fp) if (tp + fp) > 0 else 1.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 1.0
    return {"precision": precision, "recall": recall, "tp": tp, "fp": fp, "fn": fn}


def f1_score(precision: float, recall: float) -> float:
    """Return the harmonic mean of precision and recall.

    Examples
    --------
        >>> f1_score(1.0, 1.0)
        1.0
        >>> f1_score(0.0, 0.0)
        0.0
        >>> f1_score(0.5, 0.5)
        0.5
    """
    return (
        (2 * precision * recall / (precision + recall))
        if (precision + recall) > 0
        else 0.0
    )
