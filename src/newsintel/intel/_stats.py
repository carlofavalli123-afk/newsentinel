"""Small, dependency-free significance helpers shared by the intelligence modules."""

from __future__ import annotations

import math


def z_one_proportion(successes: int, n: int, p0: float = 0.5) -> float | None:
    if n == 0:
        return None
    p = successes / n
    return (p - p0) / math.sqrt(p0 * (1 - p0) / n)


def z_two_proportions(s1: int, n1: int, s2: int, n2: int) -> float | None:
    if n1 == 0 or n2 == 0:
        return None
    pooled = (s1 + s2) / (n1 + n2)
    se = math.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n2))
    if se == 0:
        return None
    return (s1 / n1 - s2 / n2) / se


def welch_t(a: list[float], b: list[float]) -> float | None:
    if len(a) < 2 or len(b) < 2:
        return None
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    va = sum((x - ma) ** 2 for x in a) / (len(a) - 1)
    vb = sum((x - mb) ** 2 for x in b) / (len(b) - 1)
    se = math.sqrt(va / len(a) + vb / len(b))
    return None if se == 0 else (ma - mb) / se


def wilson_lower(successes: int, n: int, z: float = 1.96) -> float | None:
    """Lower bound of the Wilson score interval: ranks a rate while penalising small samples."""
    if n == 0:
        return None
    p = successes / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (centre - margin) / (1 + z * z / n)
