"""Worked bench example: naive vs optimized checksum, same spec.

Spec (the contract): given a size in bytes, build the deterministic
payload bytes(range(256)) repeated and truncated to size, and return
the sum of all byte values. Both implementations must return the
identical integer for every size; rattle-kit bench checks that
before it reports any speed.

This is the shape of a verified-vs-unverified comparison too: put
the Rattle implementation's command next to the reference one, and
the correctness gate keeps the speed claim honest.
"""

_PATTERN = bytes(range(256))


def _payload(size: int) -> bytes:
    return (_PATTERN * (size // len(_PATTERN) + 1))[:size]


def naive(size: int) -> int:
    total = 0
    for byte in _payload(size):
        total += byte
    return total


def fast(size: int) -> int:
    return sum(_payload(size))
