"""Encode a record's fields as one Bloom filter hash (a CLK).

Adapted from clkhash, Copyright 2017 CSIRO (Data61), licensed under the
Apache License, Version 2.0.

A record's CLK is made in four steps:

1. Each field's value is split into bigrams: pairs of neighbouring
   characters, with a space added at each end.
2. The field's bits are shared among its bigrams (see ``bits_per_token``).
3. Each bigram sets that many bits, chosen by keyed BLAKE2b with the field's
   own key (see ``token_bits``).
4. The filter, ``length`` × 2 ** ``xor_folds`` bits long, is folded in half
   ``xor_folds`` times (see ``fold_xor``).

The keys come from the secret by HKDF-SHA256 (see ``field_keys``).
"""

import struct
from functools import lru_cache
from hashlib import blake2b
from typing import TYPE_CHECKING

from bitarray import bitarray, frozenbitarray
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

if TYPE_CHECKING:
    from collections.abc import Sequence

# HKDF derives this many keys for each field, one after the other, and the
# field uses the first of them.
KEYS_PER_FIELD = 2
# Each BLAKE2b digest gives 32 bit positions, as 16-bit numbers. So a filter
# can be at most MAX_LENGTH bits long: longer, and its later bits would never
# be set.
_POSITIONS_PER_DIGEST = 32
MAX_LENGTH = 2**16
# How many bigrams, and how many fields' values, keep their bits in memory, so
# that a value seen again is not hashed again.
_TOKEN_CACHE_SIZE = 2**15
_FIELD_CACHE_SIZE = 2**13


def field_keys(
    secret: bytes, places: int, *, key_size: int, salt: bytes | None, info: bytes
) -> tuple[bytes, ...]:
    """Derive the key for each of ``places`` fields from ``secret``, with HKDF-SHA256.

    HKDF derives KEYS_PER_FIELD keys of ``key_size`` bytes for each place, in
    order, and each place uses the first of its keys.

    >>> keys = field_keys(b"secret", 3, key_size=64, salt=None, info=b"test")
    >>> [len(key) for key in keys]
    [64, 64, 64]
    >>> len(set(keys))
    3
    """
    material = HKDF(
        algorithm=hashes.SHA256(),
        length=places * KEYS_PER_FIELD * key_size,
        salt=salt,
        info=info,
    ).derive(secret)
    step = KEYS_PER_FIELD * key_size
    return tuple(
        material[start : start + key_size] for start in range(0, len(material), step)
    )


def bigrams(value: str) -> tuple[str, ...]:
    """Split ``value`` into bigrams, with a space added at each end.

    >>> bigrams("ANN")
    (' A', 'AN', 'NN', 'N ')
    >>> bigrams("")
    ()
    """
    if not value:
        return ()
    padded = f" {value} "
    return tuple(padded[i : i + 2] for i in range(len(padded) - 1))


def bits_per_token(bits: int, tokens: int) -> tuple[int, ...]:
    """Share a field's ``bits`` among its ``tokens``, as evenly as possible.

    The first tokens take one bit more when the bits don't divide evenly.

    >>> bits_per_token(10, 4)
    (3, 3, 2, 2)
    >>> bits_per_token(2, 4)
    (1, 1, 0, 0)
    """
    each, extra = divmod(bits, tokens)
    return (each + 1,) * extra + (each,) * (tokens - extra)


@lru_cache(maxsize=_TOKEN_CACHE_SIZE)
def token_bits(token: bytes, k: int, key: bytes, length: int) -> tuple[int, ...]:
    """Return the ``k`` bit positions, below ``length``, that ``token`` sets.

    Each keyed BLAKE2b digest of the token, salted with its number (0, 1,
    ...), gives 32 positions, read as little-endian 16-bit numbers and taken
    modulo ``length``. There are as many digests as ``k`` needs.

    >>> positions = token_bits(b"AN", 40, b"key", 1024)
    >>> len(positions), all(0 <= p < 1024 for p in positions)
    (40, True)
    """
    positions: list[int] = []
    for number in range(-(-k // _POSITIONS_PER_DIGEST)):
        digest = blake2b(token, key=key, salt=str(number).encode()).digest()
        positions.extend(struct.unpack(f"<{_POSITIONS_PER_DIGEST}H", digest))
    return tuple(position % length for position in positions[:k])


@lru_cache(maxsize=_FIELD_CACHE_SIZE)
def _field_filter(value: str, key: bytes, bits: int, length: int) -> frozenbitarray:
    """Return the bits that one field's ``value`` sets in a filter of ``length``."""
    found = bitarray(length)
    found.setall(0)
    tokens = bigrams(value)
    for token, k in zip(tokens, bits_per_token(bits, len(tokens)), strict=True):
        for position in token_bits(token.encode("utf-8"), k, key, length):
            found[position] = 1
    return frozenbitarray(found)


def fold_xor(bits: bitarray, folds: int) -> bitarray:
    """Fold ``bits`` in half ``folds`` times, XOR-ing the halves.

    >>> fold_xor(bitarray("11000110"), 1)
    bitarray('1010')
    >>> fold_xor(bitarray("11000110"), 2)
    bitarray('00')
    """
    for _ in range(folds):
        middle = len(bits) // 2
        bits = bits[:middle] ^ bits[middle:]
    return bits


def encode(
    values: Sequence[str],
    keys: Sequence[bytes],
    bits: Sequence[int],
    *,
    length: int,
    xor_folds: int,
) -> bitarray:
    """Return the CLK of a record whose fields have ``values``.

    Each field has its own key from ``keys`` and sets ``bits`` bits, shared
    among its bigrams. An empty value sets none. The filter is ``length`` ×
    2 ** ``xor_folds`` bits long, which must be a power of 2 up to
    MAX_LENGTH, and is folded to ``length`` bits.

    Raise ValueError if the filter's length is not a power of 2, or is above
    MAX_LENGTH.

    >>> keys = field_keys(b"secret", 2, key_size=64, salt=None, info=b"test")
    >>> clk = encode(["ANN", ""], keys, [20, 10], length=64, xor_folds=1)
    >>> len(clk), 0 < clk.count() <= 20
    (64, True)
    """
    full = length * 2**xor_folds
    if full < 1 or full & (full - 1) or full > MAX_LENGTH:
        msg = (
            f"A CLK's filter must be a power of 2 bits long, up to {MAX_LENGTH}, "
            f"not {full}."
        )
        raise ValueError(msg)
    clk = bitarray(full)
    clk.setall(0)
    for value, key, field_bits in zip(values, keys, bits, strict=True):
        if value:
            clk |= _field_filter(value, key, field_bits, full)
    return fold_xor(clk, xor_folds)
