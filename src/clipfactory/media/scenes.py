"""Shot boundaries and motion, from one pass over small frames.

- Hard cut: a frame change far above its neighbours. Steady motion raises the neighbours too, so it
  does not trigger. In a still picture a small jump is enough: the next slide often looks much like the last.
- Flash: the picture returns to what it was, so it is not a cut.
- Dissolve: the middle frame is the average of the two ends. A pan is not.
- Fade through black: the cut is where the picture returns.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import cv2
import numpy as np
from scipy.ndimage import maximum_filter1d, uniform_filter1d

W, H = 64, 36


@dataclass(frozen=True)
class SceneConfig:
    min_change: float = 7.0                              # 0-255, mean over the small frame
    ratio: float = 3.2                                   # against the mean of the neighbours
    still_change: float = 1.2                            # the same two, for a jump in an otherwise still picture
    still_ratio: float = 15.0
    window_s: float = 0.6
    flash_s: float = 0.25
    dissolve: bool = True
    dissolve_half_s: tuple[float, ...] = (0.3, 0.6)
    min_shot_s: float = 0.2
    black_level: float = 24.0                            # limited-range luma; black is 16


def small(i420: np.ndarray) -> np.ndarray:
    """A 64x36 luma plane with both chroma planes beneath it, as float."""
    h = i420.shape[0] * 2 // 3
    w = i420.shape[1]
    chroma = i420[h:].reshape(2, h // 2, w // 2)
    parts = [cv2.resize(i420[:h], (W, H), interpolation=cv2.INTER_AREA)]
    parts += [cv2.resize(np.ascontiguousarray(c), (W, H // 2), interpolation=cv2.INTER_AREA) for c in chroma]
    return np.vstack(parts).astype(np.float32)


def _dist(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.mean(np.abs(a - b)))


class SceneDetector:
    """Push frames in order, then call ``finish``. Memory is about 2 s of small frames plus a few floats a frame."""

    def __init__(self, fps: float, cfg: SceneConfig | None = None):
        self.fps, self.cfg = fps, cfg or SceneConfig()
        self._flash = max(1, round(self.cfg.flash_s * fps))
        self._half = [max(2, round(s * fps)) for s in self.cfg.dissolve_half_s]
        self._buf: deque[np.ndarray] = deque(maxlen=max(2 * max(self._half) + 1, self._flash + 2))
        self.times: list[float] = []
        self._change: list[float] = []                   # against the previous frame
        self._luma: list[float] = []
        self._mean: list[float] = []
        self._back: list[list[float]] = []               # against the frame before a flash would have begun
        self._mix: list[tuple[int, float]] = []          # dissolve midpoints
        self._steps: dict[int, np.ndarray] = {}          # where the picture jumped, for frames that may be cuts

    def push(self, t: float, i420: np.ndarray) -> float:
        """Add a frame. Returns its change from the previous frame (0-255)."""
        f, buf = small(i420), self._buf
        n = len(self.times)
        change = _dist(f, buf[-1]) if buf else 0.0
        self.times.append(t)
        self._change.append(change)
        self._luma.append(_dist(f[:H], buf[-1][:H]) if buf else 0.0)
        self._mean.append(float(f[:H].mean()))
        # Only spikes need the comparison further back; look for one within the flash window.
        near = self._change[-self._flash - 1:]
        self._back.append([_dist(f, buf[-1 - j]) for j in range(1, min(self._flash, len(buf) - 1) + 1)]
                          if max(near) > self.cfg.still_change else [])
        if change > self.cfg.still_change and change > 2.5 * float(np.mean(self._change[-9:-1] or [0.0])):
            self._steps[n] = np.clip(np.abs(f[:H] - buf[-1][:H]) + 0.5, 0, 255).astype(np.uint8)
        buf.append(f)
        if self.cfg.dissolve and n % 2 == 0:
            self._try_dissolve(n)
        return change

    def _try_dissolve(self, n: int) -> None:
        for half in self._half:
            if len(self._buf) < 2 * half + 1:
                continue
            a, mid, b = self._buf[-1 - 2 * half], self._buf[-1 - half], self._buf[-1]
            gap = _dist(a, b)
            if gap < 2 * self.cfg.min_change:
                continue
            q1, q3 = self._buf[-1 - 2 * half + half // 2], self._buf[-1 - half // 2]
            # Each inner frame must be the matching blend of the ends; a cut or a pan is far off.
            worst = max(_dist(mid, (a + b) / 2), _dist(q1, a + (b - a) * (half // 2) / (2 * half)),
                        _dist(q3, b - (b - a) * (half // 2) / (2 * half)))
            if worst > 0.16 * gap:
                continue
            ya, yb = a[:H].ravel(), b[:H].ravel()
            alike = np.corrcoef(ya, yb)[0, 1] if ya.std() > 2 and yb.std() > 2 else 0.0
            if alike < 0.6:                              # else only the light changed
                self._mix.append((n - half, gap))
                return

    def finish(self) -> list[float]:
        """Times of the first frame of each new shot."""
        c, n = self.cfg, len(self.times)
        if n < 3:
            return []
        x = np.asarray(self._change)
        k = max(2, round(c.window_s * self.fps))
        total = uniform_filter1d(x, 2 * k + 1, mode="reflect") * (2 * k + 1)
        around = (total - x) / (2 * k)
        spike = (x > c.min_change) & (x > c.ratio * np.maximum(around, 0.6))
        spike |= (x > c.still_change) & (x > c.still_ratio * np.maximum(around, 0.05))
        spike &= x >= maximum_filter1d(x, 3)
        picks: list[tuple[int, float]] = []
        skip_until = -1
        for i in np.flatnonzero(spike):
            i = int(i)
            if i <= skip_until:
                continue
            returned = next((i + j for j in range(1, self._flash + 1) if i + j < n and len(self._back[i + j]) >= j
                             and self._back[i + j][j - 1] < 0.35 * x[i]), None)
            if returned is not None:
                skip_until = returned
                continue
            picks.append((i, float(x[i])))
        dark = np.asarray(self._mean) < c.black_level
        for i in range(1, n):
            if dark[i - 1] and not dark[i] and i > 2:
                start = i - 1
                while start > 0 and dark[start - 1]:
                    start -= 1
                if start > 0:
                    picks.append((i, 100.0))
        for i, gap in self._mix:
            if not any(abs(i - p) < k for p, s in picks if s != gap):
                picks.append((i, gap))
        out: list[tuple[int, float]] = []
        gap_frames = max(1, round(c.min_shot_s * self.fps))
        for i, s in sorted(picks):
            if out and i - out[-1][0] < gap_frames:
                if s > out[-1][1]:
                    out[-1] = (i, s)
            else:
                out.append((i, s))
        return [round(self.times[i], 4) for i, _ in out]

    def step(self, cut: float) -> np.ndarray | None:
        """How much each part of the picture (64x36) jumped at a cut from ``finish``. None for a fade or dissolve."""
        return self._steps.get(int(np.searchsorted(np.asarray(self.times), cut - 1e-3)))

    def motion(self, hop_s: float, cuts: list[float]) -> np.ndarray:
        """0..1 per hop: mean luma change per 1/30 s, times 20, with cut frames left out."""
        y = np.asarray(self._luma, np.float64)
        t = np.asarray(self.times)
        if not len(y):
            return np.zeros(0)
        ok = np.ones(len(y), bool)
        ok[0] = False
        for c in cuts:
            i = int(np.searchsorted(t, c - 1e-6))
            ok[max(0, i - 1): i + 2] = False
        y = np.clip(y / 255 * (self.fps / 30) * 20, 0, 1)
        idx = ((t - t[0]) / hop_s + 1e-6).astype(int)
        total, count = np.bincount(idx, y * ok), np.bincount(idx, ok)
        out = np.where(count > 0, total / np.maximum(count, 1), np.nan)
        good = np.flatnonzero(~np.isnan(out))
        return np.interp(np.arange(len(out)), good, out[good]) if len(good) else np.zeros(len(out))
