"""A HEURISTIC for laughter, applause and crowd noise. It is not a trained classifier.

It looks for loud, noise-like sound that lasts: either steady (applause, cheering) or pulsing at
the rate people laugh. Music with heavy cymbals, wind and game explosions can fool it, so treat
the value as a hint for ranking and never as proof that somebody laughed.
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import maximum_filter1d, percentile_filter, uniform_filter1d
from scipy.signal import butter, sosfiltfilt

from .audio import HOP_S, Features, to_hop

IS_HEURISTIC = True


def _smooth(x: np.ndarray, seconds: float) -> np.ndarray:
    return uniform_filter1d(x.astype(np.float64), max(1, round(seconds / HOP_S)), mode="nearest")


def laughter_score(f: Features, hop_s: float = 0.25) -> np.ndarray:
    """0..1 per hop."""
    n = len(f.rms_db)
    if n * HOP_S < 1.5:
        return np.zeros(len(to_hop(f.rms_db, hop_s)), np.float32)
    # How far the band sits above the file's quiet level: room hiss is noisy too, but not loud.
    step = 50
    floor = percentile_filter(f.band_db[::step], 10, size=61, mode="nearest")
    level = _smooth(f.band_db, 0.6)
    above = np.clip((level - np.interp(np.arange(n), np.arange(len(floor)) * step, floor) - 8) / 14, 0, 1)
    if np.percentile(f.band_db, 90) < -60:
        above = np.zeros(n)
    # Weight flatness by energy. In speech the energy is in tonal vowels, so its noisy consonants
    # hardly count; laughter and crowds are noisy where they are loud.
    power = 10 ** (f.band_db.astype(np.float64) / 10)
    noisy = np.clip((_smooth(f.flatness * power, 0.7) / (_smooth(power, 0.7) + 1e-12) - 0.06) / 0.2, 0, 1)
    # Pulse at 3.5-8 Hz in the level, against all movement in the level.
    sos = butter(2, [3.5, 8.0], btype="band", fs=1 / HOP_S, output="sos")
    env = f.band_db - _smooth(f.band_db, 1.5)
    pulse = np.sqrt(_smooth(sosfiltfilt(sos, env) ** 2, 1.0)) / (np.sqrt(_smooth(env ** 2, 1.0)) + 1.0)
    pulsing = np.clip((pulse - 0.45) / 0.35, 0, 1)
    steady = np.clip(1 - (np.sqrt(_smooth(env ** 2, 1.0)) - 6.0) / 8.0, 0, 1)
    score = above * noisy * np.maximum(pulsing, steady)
    # Keep only what lasts most of a second, then restore its full width.
    k = max(1, round(0.6 / HOP_S))
    score = np.minimum(score, maximum_filter1d(_smooth(score, 0.6), k))
    return np.clip(to_hop(score, hop_s), 0, 1)
