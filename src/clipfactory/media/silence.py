"""Quiet spans, measured against this file's own noise floor."""
from __future__ import annotations

import numpy as np

from .audio import HOP_S, Features


def threshold_db(rms_db: np.ndarray) -> float:
    """A level between room tone and speech. Fixed thresholds fail on hissy or very clean recordings."""
    if not len(rms_db):
        return -50.0
    floor, speech = np.percentile(rms_db, [5, 90])
    if speech - floor < 10:                              # constant level: all quiet, or never quiet
        return -50.0
    return float(np.clip(floor + 0.3 * (speech - floor), -60.0, speech - 12.0))


def runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Half-open index ranges where ``mask`` is true."""
    edge = np.flatnonzero(np.diff(np.concatenate([[False], mask.astype(bool), [False]]).astype(np.int8)))
    return [(int(a), int(b)) for a, b in zip(edge[::2], edge[1::2], strict=True)]


def find_silences(f: Features, *, min_s: float = 0.30, bridge_s: float = 0.06,
                  thresh_db: float | None = None) -> list[tuple[float, float]]:
    """Spans at least ``min_s`` long. A click shorter than ``bridge_s`` does not split a silence."""
    limit = threshold_db(f.rms_db) if thresh_db is None else thresh_db
    quiet = f.rms_db < limit
    for a, b in runs(~quiet):
        if (b - a) * HOP_S <= bridge_s and a > 0 and b < len(quiet):
            quiet[a:b] = True
    return [(round(a * HOP_S, 3), round(b * HOP_S, 3)) for a, b in runs(quiet) if (b - a) * HOP_S >= min_s]
