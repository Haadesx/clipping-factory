"""Putting candidates in order: a pairwise judge asked in both orders, rank fusion, and spread over the recording."""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass


def pairs(n: int, each: int) -> list[tuple[int, int]]:
    """Every item meets about ``each`` others: first its neighbours in the list, where the order matters most."""
    out = []
    for step in range(1, n):
        if step > max(1, math.ceil(each / 2)) and each < n - 1:
            break
        out += [(i, i + step) for i in range(n - step)]
    return out


@dataclass(frozen=True)
class Vote:
    a: int
    b: int
    share: float                                         # of the win that goes to a: 1, 0 or 0.5


def strengths(n: int, votes: Sequence[Vote], prior: float = 0.3, steps: int = 200) -> list[float]:
    """Bradley-Terry log-strengths, pulled to zero by ``prior`` so few or one-sided votes stay finite."""
    x = [0.0] * n
    for _ in range(steps):
        grad, curve = [-prior * v for v in x], [prior] * n
        for v in votes:
            p = 1 / (1 + math.exp(x[v.b] - x[v.a]))
            grad[v.a] += v.share - p
            grad[v.b] -= v.share - p
            curve[v.a] += p * (1 - p)
            curve[v.b] += p * (1 - p)
        x = [xi + 0.5 * g / c for xi, g, c in zip(x, grad, curve, strict=True)]
        if max(map(abs, grad), default=0) < 1e-6:
            break
    return x


def places(scores: Sequence[float]) -> list[int]:
    """1 for the highest. Equal scores share the better place."""
    order = sorted(scores, reverse=True)
    return [order.index(s) + 1 for s in scores]


def fuse(lists: Mapping[str, Sequence[int | None]], weights: Mapping[str, float], k: float) -> list[float]:
    """Weighted reciprocal-rank fusion, scaled so that first place everywhere is 1. An item a list left out counts as
    one place behind its last. Only places are used, so a model that scores everything 8 of 10 does no harm."""
    lists = {name: r for name, r in lists.items() if weights.get(name, 0) > 0 and any(x is not None for x in r)}
    if not lists:
        return []
    n = len(next(iter(lists.values())))
    best = sum(weights[name] / (k + 1) for name in lists)
    out = [0.0] * n
    for name, row in lists.items():
        behind = max(x for x in row if x is not None) + 1
        for i, place in enumerate(row):
            out[i] += weights[name] / (k + (place if place is not None else behind))
    return [round(x / best, 6) for x in out]
