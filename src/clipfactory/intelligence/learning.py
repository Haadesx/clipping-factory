"""Learning the deterministic weights from what people preferred.

In: pairs "this clip rather than that one", from blind comparisons (``Preference``) and from approvals and rejections of
clips of the same recording. Out: new weights for ``stages.select.weights``, or a refusal that says why.

Method: Bradley-Terry with the clip's strength = sum of weight x signal, fitted by penalised logistic regression. The
penalty pulls towards the defaults, not towards zero, so little evidence means little change. Below ``MIN_PAIRS`` pairs it
refuses, and it refuses new weights that do not predict the pairs of held-out recordings better than the defaults do.
Nothing here changes a setting: a person puts the result into the config.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import product
from statistics import median
from typing import Literal

import numpy as np

from ..core.models import Candidate, Preference
from .config import WEIGHTS

MIN_PAIRS = 100
MIN_SOURCES = 5
MIN_TRIMS = 20
FOLDS = 5


@dataclass(frozen=True)
class Pair:
    winner: Candidate
    loser: Candidate
    share: float = 1.0                                   # how much it counts; pairs from one decision share one vote
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class Review:
    """What a person did with a proposed clip. ``start_moved`` and ``end_moved``: seconds, positive is later."""
    candidate: Candidate
    outcome: Literal["approved", "rejected"]
    reasons: tuple[str, ...] = ()
    start_moved: float | None = None
    end_moved: float | None = None


@dataclass
class Update:
    accepted: bool
    why: str
    weights: dict[str, float] = field(default_factory=dict)    # the ones to use: the defaults when refused
    pairs: int = 0
    sources: int = 0
    held_out: dict[str, float] = field(default_factory=dict)   # log loss and accuracy, defaults against new
    reasons: dict[str, int] = field(default_factory=dict)


def from_preferences(prefs: Sequence[Preference], clips: Mapping[str, Candidate]) -> list[Pair]:
    """``clips`` maps clip ids to candidates. Only blind answers count; pairs with an unknown clip are left out."""
    return [Pair(clips[p.winner], clips[p.loser], reasons=tuple(p.reasons)) for p in prefs if p.blind and p.winner in clips and p.loser in clips]


def from_reviews(reviews: Sequence[Review]) -> list[Pair]:
    """Approved beats rejected inside the same recording. One rejection against five approvals is one vote, not five."""
    out = []
    for sid in dict.fromkeys(r.candidate.source_id for r in reviews):
        good, bad = ([r for r in reviews if r.candidate.source_id == sid and r.outcome == o] for o in ("approved", "rejected"))
        votes = max(len(good), len(bad))
        out += [Pair(g.candidate, b.candidate, votes / (len(good) * len(bad)), b.reasons) for g, b in product(good, bad)]
    return out


def _difference(p: Pair, names: Sequence[str]) -> np.ndarray:
    """Winner minus loser. A signal that one of them lacks says nothing about this pair."""
    w, x = ({s.name: s.value for s in c.parts} for c in (p.winner, p.loser))
    return np.array([0.0 if w.get(n) is None or x.get(n) is None else w[n] - x[n] for n in names])      # type: ignore[operator]


def fit(x: np.ndarray, share: np.ndarray, start: np.ndarray, penalty: float) -> tuple[np.ndarray, float]:
    """Newton steps for log-loss + penalty/2 x |beta - scale x start|^2. ``scale`` is how steep the defaults are: it is
    fitted first, alone, because weights only matter relative to each other."""
    scale = 1.0
    z = x @ start
    for _ in range(50):
        p = 1 / (1 + np.exp(-np.clip(scale * z, -30, 30)))
        step = (share @ ((1 - p) * z) - 0.1 * (scale - 1)) / (share @ (p * (1 - p) * z * z) + 0.1)
        scale = float(np.clip(scale + step, 0.05, 20))
        if abs(step) < 1e-8:
            break
    base = scale * start
    b = base.copy()
    for _ in range(100):
        p = 1 / (1 + np.exp(-np.clip(x @ b, -30, 30)))
        grad = x.T @ (share * (1 - p)) - penalty * (b - base)
        hess = (x * (share * p * (1 - p))[:, None]).T @ x + penalty * np.eye(len(b))
        step = np.linalg.solve(hess, grad)
        b += step
        if np.abs(step).max() < 1e-9:
            break
    return b, scale


def _loss(x: np.ndarray, share: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    z = x @ b
    return float(share @ np.logaddexp(0, -z) / share.sum()), float(share @ ((z > 0) + 0.5 * (z == 0)) / share.sum())


def learn(pairs: Sequence[Pair], defaults: Mapping[str, float] | None = None, *, penalty: float = 8.0) -> Update:
    start = dict(WEIGHTS if defaults is None else defaults)
    said = dict(Counter(r for p in pairs for r in p.reasons).most_common())
    pairs = [p for p in pairs if p.winner.source_id == p.loser.source_id]                # relative signals are ranks inside one recording
    sources = sorted({p.winner.source_id for p in pairs})
    refuse = lambda why, **kw: Update(False, why, start, len(pairs), len(sources), reasons=said, **kw)  # noqa: E731
    votes = sum(p.share for p in pairs)
    if votes < MIN_PAIRS:
        return refuse(f"{votes:.0f} pairs inside one recording, {MIN_PAIRS} are needed; the defaults stay")
    if len(sources) < MIN_SOURCES:
        return refuse(f"the pairs come from {len(sources)} recordings, {MIN_SOURCES} are needed to hold some back; the defaults stay")
    names = list(start)
    x, share, b0 = np.array([_difference(p, names) for p in pairs]), np.array([p.share for p in pairs]), np.array([start[n] for n in names])
    fold = {s: i % FOLDS for i, s in enumerate(sources)}
    of = np.array([fold[p.winner.source_id] for p in pairs])
    old, new = np.zeros(3), np.zeros(3)
    for f in range(FOLDS):
        train, test = of != f, of == f
        if not test.any() or not train.any():
            continue
        b, scale = fit(x[train], share[train], b0, penalty)
        b = np.maximum(b, 0)
        for total, beta in ((old, scale * b0), (new, b)):
            loss, right = _loss(x[test], share[test], beta)
            n = share[test].sum()
            total += np.array([loss * n, right * n, n])
    held = {"log_loss_defaults": old[0] / old[2], "log_loss_new": new[0] / new[2], "accuracy_defaults": old[1] / old[2], "accuracy_new": new[1] / new[2]}
    held = {k: round(float(v), 4) for k, v in held.items()}
    if not (held["log_loss_new"] < held["log_loss_defaults"] - 0.005 and held["accuracy_new"] >= held["accuracy_defaults"]):
        return refuse("on recordings held back, the new weights predict no better than the defaults; the defaults stay", held_out=held)
    b = np.maximum(fit(x, share, b0, penalty)[0], 0)     # a negative weight is noise or a broken signal
    weights = {n: round(float(v), 3) for n, v in zip(names, b * b0.sum() / b.sum(), strict=True)}
    return Update(True, "better than the defaults on recordings held back", weights, len(pairs), len(sources), held, said)


@dataclass
class EdgeAdvice:
    lead_s: float | None                                 # None: not enough evidence, keep the setting
    tail_s: float | None
    trims: int
    why: str


def edges_from_trims(reviews: Sequence[Review], lead_s: float = 0.15, tail_s: float = 0.5) -> EdgeAdvice:
    """When people keep moving the edges by a breath in the same direction, move the settings half of the way.
    Moves of more than a second changed what is said and are about selection, not about air."""
    def advise(now: float, moves: list[float], low: float, high: float) -> float | None:
        return round(min(high, max(low, now + 0.5 * median(moves))), 2) if len(moves) >= MIN_TRIMS else None
    starts = [-r.start_moved for r in reviews if r.start_moved is not None and abs(r.start_moved) <= 1]
    ends = [r.end_moved for r in reviews if r.end_moved is not None and abs(r.end_moved) <= 1]
    lead, tail = advise(lead_s, starts, 0, 1), advise(tail_s, ends, 0.3, 0.8)
    n = max(len(starts), len(ends))
    return EdgeAdvice(lead, tail, n, "median of the moves, halved" if lead is not None or tail is not None else f"{n} trims, {MIN_TRIMS} are needed")


def learned_signals(update: Update, defaults: Mapping[str, float] | None = None) -> list[str]:
    """What changed, in words, largest first."""
    base = WEIGHTS if defaults is None else defaults
    rows = sorted(((update.weights[n] - base[n], n) for n in update.weights), key=lambda r: -abs(r[0]))
    return [f"{n}: {base[n]:g} -> {update.weights[n]:g}" for d, n in rows if abs(d) >= 0.05]
