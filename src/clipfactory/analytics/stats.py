"""The few statistics we need, on numpy alone. Seeded, so the same data give the same answer."""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import NormalDist

import numpy as np

_Z = NormalDist().inv_cdf


def wilson(hits: int, n: int, level: float = 0.95) -> tuple[float, float]:
    """Interval for a share. Stays sensible near 0 and 1 and at small n."""
    if n <= 0 or not 0 <= hits <= n:
        raise ValueError("hits must lie between 0 and n, and n above 0")
    z = _Z(0.5 + level / 2)
    p, d = hits / n, 1 + z * z / n
    mid, half = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, mid - half), min(1.0, mid + half)


def t_quantile(p: float, df: float) -> float:
    """Student's t, by the Cornish-Fisher expansion; within 1% from 5 degrees of freedom up at the levels used here."""
    z = _Z(p)
    return z + (z**3 + z) / (4 * df) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * df**2) + (3 * z**7 + 19 * z**5 + 17 * z**3 - 15 * z) / (384 * df**3)


@dataclass(frozen=True)
class Effect:
    ratio: float                                         # typical outcome of the arm over that of the control
    low: float
    high: float


def compare_logs(arm: Sequence[float], control: Sequence[float], level: float) -> Effect:
    """Welch's interval on log(1 + outcome). Views are lopsided; averages of raw views follow one lucky post."""
    a, b = np.log1p(np.asarray(arm, float)), np.log1p(np.asarray(control, float))
    if min(len(a), len(b)) < 5:
        raise ValueError("at least five on each side")
    va, vb = a.var(ddof=1) / len(a), b.var(ddof=1) / len(b)
    diff, se = float(a.mean() - b.mean()), math.sqrt(va + vb)
    if se == 0:
        return Effect(math.exp(diff), math.exp(diff), math.exp(diff))
    df = (va + vb) ** 2 / (va**2 / (len(a) - 1) + vb**2 / (len(b) - 1))
    half = t_quantile(0.5 + level / 2, max(df, 4.0)) * se
    return Effect(math.exp(diff), math.exp(diff - half), math.exp(diff + half))


@dataclass(frozen=True)
class Shrunk:
    raw_ratio: float                                     # as observed, before shrinking
    ratio: float                                         # pulled towards the overall level by as much as the data are thin
    low: float
    high: float


def shrink(groups: Mapping[str, Sequence[float]], level: float = 0.9, seed: int = 0, draws: int = 20_000) -> dict[str, Shrunk]:
    """Partial pooling of group means of log(1 + outcome), against the mean of the groups.

    A hierarchical normal model with a half-Cauchy prior on the spread between groups, averaged over that spread on a
    grid (Gelman et al., Bayesian Data Analysis, section 5.4). The best of ten thin groups looks good by luck; this is
    what takes the luck out. One value per independent unit: pass source averages, not clips, when clips share a source.
    """
    names = [k for k, v in groups.items() if len(v) >= 2]
    if len(names) < 2:
        raise ValueError("at least two groups with two values each")
    logs = [np.log1p(np.asarray(groups[k], float)) for k in names]
    y, n = np.array([x.mean() for x in logs]), np.array([len(x) for x in logs])
    pooled = sum(((x - x.mean()) ** 2).sum() for x in logs) / (n.sum() - len(names))
    var = max(float(pooled), 1e-9) / n
    scale = max(math.sqrt(float(pooled)) / 2, 1e-3)
    tau = np.concatenate([[1e-6], np.geomspace(scale / 100, max(6 * float(y.std()), 6 * scale), 300)])
    w = 1 / (var[None, :] + tau[:, None] ** 2)
    vmu = 1 / w.sum(1)
    mu = (w * y).sum(1) * vmu
    logp = 0.5 * np.log(vmu) + 0.5 * np.log(w).sum(1) - 0.5 * (w * (y - mu[:, None]) ** 2).sum(1) - np.log1p((tau / scale) ** 2)
    step = np.gradient(tau)
    p = np.exp(logp - logp.max()) * step
    rng = np.random.default_rng(seed)
    at = rng.choice(len(tau), size=draws, p=p / p.sum())
    m = rng.normal(mu[at], np.sqrt(vmu[at]))
    t2 = tau[at, None] ** 2
    v = 1 / (1 / var[None, :] + 1 / t2)
    theta = rng.normal(v * (y / var + m[:, None] / t2), np.sqrt(v))
    rel = theta - theta.mean(1, keepdims=True)
    lo, mid, hi = np.quantile(rel, [0.5 - level / 2, 0.5, 0.5 + level / 2], axis=0)
    return {k: Shrunk(float(math.exp(y[i] - y.mean())), float(math.exp(mid[i])), float(math.exp(lo[i])), float(math.exp(hi[i]))) for i, k in enumerate(names)}


def median_until(times: Sequence[tuple[float, bool]]) -> float | None:
    """Kaplan-Meier median of (time, happened). None: fewer than half happened while we watched, so it is later than
    anything we can say. Leaving the unfinished ones out would make everything look faster than it is."""
    alive, s = len(times), 1.0
    for t in sorted({t for t, _ in times}):
        s *= 1 - sum(1 for x, ok in times if x == t and ok) / alive if alive else 1
        if s <= 0.5:
            return t
        alive -= sum(1 for x, _ in times if x == t)
    return None


def cramers_v(a: Sequence[str], b: Sequence[str]) -> float:
    """0: two labels vary freely of each other; 1: one tells you the other, so their effects cannot be told apart."""
    ra, rb = sorted(set(a)), sorted(set(b))
    if len(ra) < 2 or len(rb) < 2:
        return 0.0
    table = np.zeros((len(ra), len(rb)))
    for x, y in zip(a, b, strict=True):
        table[ra.index(x), rb.index(y)] += 1
    expected = table.sum(1, keepdims=True) * table.sum(0, keepdims=True) / table.sum()
    chi2 = ((table - expected) ** 2 / expected).sum()
    return float(math.sqrt(chi2 / table.sum() / (min(table.shape) - 1)))
