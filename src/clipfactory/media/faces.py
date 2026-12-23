"""Faces: YuNet detection at an adaptive rate, tracks with stable ids, and facecam windows.

One pass over frames collects detections and mouth movement (``FaceScanner``). Tracks are joined
afterwards (``build_tracks``), when the shot boundaries are known. A track never crosses a cut.
"""
from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import linear_sum_assignment

from . import ffmpeg as ff
from .asr import default_models_dir

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class FaceConfig:
    model: str = "face_detection_yunet_2023mar.onnx"
    long_side: int = 640                  # analysis frame size
    slow_s: float = 0.4                   # between detections while faces hold still
    fast_s: float = 0.16                  # while something moves or a face just appeared
    keep_conf: float = 0.55               # enough to continue a track
    start_conf: float = 0.75              # needed to begin one
    min_face_px: int = 12
    max_gap_s: float = 1.5
    min_track_s: float = 0.5
    mouth_min_px: int = 22                # below this face width the mouth is too small to read
    max_faces: int = 12
    threads: int = 2
    models_dir: Path = field(default_factory=default_models_dir)

    @property
    def path(self) -> Path:
        return self.models_dir / self.model


class FaceModelMissing(ff.MediaError):
    """The YuNet model is not installed."""


@dataclass(slots=True)
class Detection:
    """One face in one frame, in pixels of the analysis frame."""
    t: float
    x: float
    y: float
    w: float
    h: float
    conf: float
    mouth: tuple[float, float]
    look: np.ndarray                      # colour histogram of the face and what is just around it
    mouth_t: list[float] = field(default_factory=list)
    mouth_v: list[float] = field(default_factory=list)

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


class YuNet:
    def __init__(self, cfg: FaceConfig):
        if not cfg.path.is_file():
            raise FaceModelMissing(f"face model missing: {cfg.path}; run scripts/fetch_models.py")
        cv2.setNumThreads(cfg.threads)
        level = cv2.utils.logging.getLogLevel() if hasattr(cv2, "utils") else None
        if level is not None:                             # OpenCV 5 prints a harmless backend warning
            cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
        self._net = cv2.FaceDetectorYN.create(str(cfg.path), "", (320, 320), cfg.keep_conf, 0.3, 200)
        if level is not None:
            cv2.utils.logging.setLogLevel(level)
        self._size: tuple[int, int] | None = None
        self._cfg = cfg

    def __call__(self, t: float, bgr: np.ndarray) -> list[Detection]:
        h, w = bgr.shape[:2]
        if self._size != (w, h):
            self._net.setInputSize((w, h))
            self._size = (w, h)
        rows = self._net.detect(bgr)[1]
        out = []
        for r in ([] if rows is None else rows):
            x, y, bw, bh = (float(v) for v in r[:4])
            x0, y0, x1, y1 = max(0.0, x), max(0.0, y), min(w, x + bw), min(h, y + bh)
            if x1 - x0 < self._cfg.min_face_px or y1 - y0 < self._cfg.min_face_px or (x1 - x0) * (y1 - y0) < 0.4 * bw * bh:
                continue
            mouth = (float(r[10] + r[12]) / 2, float(r[11] + r[13]) / 2)
            out.append(Detection(t, x0, y0, x1 - x0, y1 - y0, float(r[14]), mouth, _look(bgr, x0, y0, x1 - x0, y1 - y0)))
        out.sort(key=lambda d: d.conf * d.w * d.h, reverse=True)
        return out[: self._cfg.max_faces]


def _look(bgr: np.ndarray, x: float, y: float, w: float, h: float) -> np.ndarray:
    """Face, hair and collar colours: enough to tell two people apart inside one shot."""
    fh, fw = bgr.shape[:2]
    crop = bgr[max(0, int(y - 0.25 * h)): min(fh, int(y + 1.5 * h)), max(0, int(x - 0.15 * w)): min(fw, int(x + 1.15 * w))]
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    hist = np.concatenate([cv2.calcHist([hsv], [0, 1], None, [12, 4], [0, 180, 0, 256]).ravel(),
                           cv2.calcHist([hsv], [2], None, [12], [0, 256]).ravel()])
    return np.sqrt(hist / (hist.sum() + 1e-9)).astype(np.float32)


def look_distance(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.sqrt(max(0.0, 1.0 - float(a @ b))))


def analysis_size(width: int, height: int, long_side: int) -> tuple[int, int]:
    k = min(1.0, long_side / max(width, height))
    return max(2, round(width * k / 2) * 2), max(2, round(height * k / 2) * 2)


class FaceScanner:
    """Push every frame in order. Detection runs on some of them; mouth movement is read more often."""

    def __init__(self, fps: float, cfg: FaceConfig | None = None, detector: YuNet | None = None):
        self.cfg = cfg or FaceConfig()
        self._detect = detector or YuNet(self.cfg)
        self.detections: list[list[Detection]] = []       # one list per frame looked at
        self.scan_times: list[float] = []
        self._mouth_every = max(1, round(fps / 15))
        self._n = 0
        self._next = 0.0
        self._cut_echo = 0
        self._change: list[float] = []
        self._prev_y: np.ndarray | None = None

    def push(self, t: float, i420: np.ndarray, change: float = 0.0) -> list[Detection] | None:
        """``change`` is SceneDetector.push's result; a jump forces a look at the new shot's first frame."""
        jump = change > 7.0 and change > 2.5 * (np.mean(self._change[-8:]) if self._change else 0.0)
        self._change = [*self._change[-8:], change]
        h = i420.shape[0] * 2 // 3
        found = None
        if jump:
            self._cut_echo = 2                            # the frame after, too: the first may be blended
            self._prev_y = None
        if jump or self._cut_echo or t >= self._next - 1e-6:
            self._cut_echo = max(0, self._cut_echo - 1)
            found = self._detect(t, cv2.cvtColor(i420, cv2.COLOR_YUV2BGR_I420))
            fast = self._moving(found) or jump
            self._next = t + (self.cfg.fast_s if fast else self.cfg.slow_s)
            self.detections.append(found)
            self.scan_times.append(t)
        if self._n % self._mouth_every == 0:
            y = i420[:h]
            if self._prev_y is not None and self.detections:
                self._read_mouths(t, y)
            self._prev_y = y.copy()
        self._n += 1
        return found

    def _moving(self, now: list[Detection]) -> bool:
        if not self.detections:
            return bool(now)
        last = self.detections[-1]
        if len(last) != len(now):
            return True
        for d in now:
            step = min((np.hypot(d.cx - p.cx, d.cy - p.cy) / d.w for p in last), default=1.0)
            if step > 0.10:
                return True
        return False

    def _read_mouths(self, t: float, y: np.ndarray) -> None:
        assert self._prev_y is not None
        fh, fw = y.shape
        for d in self.detections[-1]:
            if d.w < self.cfg.mouth_min_px:
                continue
            mx, my = d.mouth
            a, b = max(0, int(my - 0.16 * d.h)), min(fh, int(my + 0.24 * d.h) + 1)
            left, right = max(0, int(mx - 0.28 * d.w)), min(fw, int(mx + 0.28 * d.w) + 1)
            ua, ub = max(0, int(d.y + 0.12 * d.h)), max(1, int(d.y + 0.48 * d.h))
            ul, ur = max(0, int(d.x + 0.12 * d.w)), min(fw, int(d.x + 0.88 * d.w))
            if b - a < 3 or right - left < 3 or ub - ua < 3 or ur - ul < 3:
                continue
            low = _patch_change(y[a:b, left:right], self._prev_y[a:b, left:right])
            top = _patch_change(y[ua:ub, ul:ur], self._prev_y[ua:ub, ul:ur])
            contrast = float(y[ua:ub, ul:ur].std()) + 8.0
            d.mouth_t.append(t)
            d.mouth_v.append(max(0.0, low - 1.2 * top) / contrast)   # the head moving moves both patches


def _patch_change(a: np.ndarray, b: np.ndarray) -> float:
    d = a.astype(np.int16) - b.astype(np.int16)
    return float(np.mean(np.abs(d - int(round(float(d.mean()))))))    # a lighting shift is not movement


# ---------------------------------------------------------------- tracks
@dataclass
class FaceTrack:
    id: int
    shot: int
    points: list[Detection]

    @property
    def start(self) -> float:
        return self.points[0].t

    @property
    def end(self) -> float:
        return self.points[-1].t

    def mouth(self) -> tuple[np.ndarray, np.ndarray]:
        return (np.array([t for d in self.points for t in d.mouth_t]),
                np.array([v for d in self.points for v in d.mouth_v]))

    def look(self) -> np.ndarray:
        m = np.mean([d.look for d in self.points], axis=0)
        return m / (np.linalg.norm(m) + 1e-9)


def _predict(tr: list[Detection], t: float) -> tuple[float, float]:
    a = tr[-1]
    if len(tr) < 2:
        return a.cx, a.cy
    b = next((d for d in reversed(tr[:-1]) if a.t - d.t >= 0.12), tr[-2])
    dt = max(a.t - b.t, 1e-3)
    ahead = min(t - a.t, 0.5)                             # do not extrapolate far through a gap
    return a.cx + (a.cx - b.cx) / dt * ahead, a.cy + (a.cy - b.cy) / dt * ahead


def _cost(tr: list[Detection], look: np.ndarray, d: Detection) -> float:
    """Lower is a better match; 9 means impossible."""
    a, gap = tr[-1], d.t - tr[-1].t
    size = np.sqrt(a.w * a.h * d.w * d.h) ** 0.5
    px, py = _predict(tr, d.t)
    off = min(np.hypot(d.cx - px, d.cy - py), np.hypot(d.cx - a.cx, d.cy - a.cy)) / size
    if off > 0.9 + 0.9 * min(gap, 1.0):
        return 9.0
    ratio = abs(np.log((d.w * d.h) / (a.w * a.h))) / 2
    if ratio > 0.45 + 0.3 * gap:
        return 9.0
    differ = look_distance(look, d.look)
    if differ > 0.55:
        return 9.0
    return 0.5 * off + 0.5 * ratio + 1.2 * differ


def build_tracks(scans: Sequence[Sequence[Detection]], times: Sequence[float], cuts: Sequence[float],
                 cfg: FaceConfig | None = None) -> list[FaceTrack]:
    """Join detections into tracks inside each shot. Ids are in order of first appearance."""
    cfg = cfg or FaceConfig()
    edges = np.asarray(sorted(cuts))
    done: list[tuple[int, list[Detection]]] = []
    live: list[tuple[list[Detection], np.ndarray]] = []
    shot = 0
    for t, found in zip(times, scans, strict=True):
        s = int(np.searchsorted(edges, t + 1e-4, side="right"))
        if s != shot:
            done += [(shot, tr) for tr, _ in live]
            live, shot = [], s
        old = [x for x in live if t - x[0][-1].t > cfg.max_gap_s]
        done += [(shot, tr) for tr, _ in old]
        live = [x for x in live if t - x[0][-1].t <= cfg.max_gap_s]
        used: set[int] = set()
        if live and found:
            cost = np.array([[_cost(tr, look, d) for d in found] for tr, look in live])
            for i, j in zip(*linear_sum_assignment(cost), strict=True):
                if cost[i, j] < 9.0:
                    tr, look = live[i]
                    tr.append(found[j])
                    mix = 0.85 * look + 0.15 * found[j].look
                    live[i] = (tr, mix / (np.linalg.norm(mix) + 1e-9))
                    used.add(j)
        live += [([d], d.look) for j, d in enumerate(found) if j not in used and d.conf >= cfg.start_conf]
    done += [(shot, tr) for tr, _ in live]
    bounds = [0.0, *edges.tolist(), (times[-1] if len(times) else 0.0) + cfg.slow_s]
    keep = []
    for s, tr in done:
        shot_len = bounds[s + 1] - bounds[s]
        if len(tr) >= 2 and tr[-1].t - tr[0].t >= min(cfg.min_track_s, 0.5 * shot_len):
            keep.append((s, tr))
    keep.sort(key=lambda x: (x[1][0].t, x[1][0].cx))
    return [FaceTrack(i + 1, s, tr) for i, (s, tr) in enumerate(keep)]


# ---------------------------------------------------------------- facecam over gameplay
@dataclass(frozen=True)
class Facecam:
    """A small, still camera window over moving content. Geometry is normalised."""
    start: float
    end: float
    x: float
    y: float
    w: float
    h: float
    conf: float
    edges_found: int                      # of four; a low count means the window was partly guessed


class FacecamFinder:
    """Looks at 20 s at a time: is there one small, still face over a busy picture, and where is its frame?"""
    W, WINDOW_S, EVERY_S = 320, 20.0, 0.25

    def __init__(self, width: int, height: int):
        self.size = (self.W, max(2, round(self.W * height / width)))
        self.scale = width / self.W
        self.found: list[Facecam] = []
        self._reset(0.0)
        self._next = 0.0

    def _reset(self, t: float) -> None:
        shape = (self.size[1], self.size[0])
        self._t0, self._n, self._last_t = t, 0, t
        self._gx, self._gy, self._move = (np.zeros(shape, np.float32) for _ in range(3))
        self._prev: np.ndarray | None = None
        self._faces: list[list[Detection]] = []

    def push(self, t: float, i420: np.ndarray, faces: list[Detection] | None) -> None:
        if faces is not None:
            self._faces.append(faces)
        if t < self._next - 1e-6:
            return
        self._next = t + self.EVERY_S
        g = cv2.resize(i420[: i420.shape[0] * 2 // 3], self.size, interpolation=cv2.INTER_AREA).astype(np.float32)
        self._gx[:, 1:] += np.diff(g, axis=1)
        self._gy[1:] += np.diff(g, axis=0)
        if self._prev is not None:
            self._move += np.abs(g - self._prev)
        self._prev, self._n, self._last_t = g, self._n + 1, t
        if t - self._t0 >= self.WINDOW_S:
            self.close(t)

    def close(self, t: float) -> None:
        """Judge the current window. Call once more after the last frame."""
        if self._n >= 12 and self._last_t - self._t0 >= 4:
            hit = self._judge()
            if hit:
                self.found.append(hit)
        self._reset(t)

    def _judge(self) -> Facecam | None:
        w, h = self.size
        scans = [f for f in self._faces if f is not None]
        flat = [d for f in scans for d in f]
        if not flat:
            return None
        # The face must sit in one place for most of the window.
        best: list[Detection] = []
        for d in flat[:: max(1, len(flat) // 12)]:
            near = [e for e in flat if np.hypot(e.cx - d.cx, e.cy - d.cy) < 0.6 * d.w and 0.6 < e.w / d.w < 1.6]
            best = max(best, near, key=len)
        if len(best) < 0.6 * len(scans):
            return None
        k = 1 / self.scale
        fx, fy, fw, fh = (float(np.median([getattr(d, a) for d in best])) * k for a in ("x", "y", "w", "h"))
        if fw > 0.16 * w or np.std([d.cx * k for d in best]) > 0.03 * w:
            return None
        move = self._move / max(1, self._n - 1)
        px, py = np.abs(self._gx) / self._n, np.abs(self._gy) / self._n
        near = np.zeros((h, w), bool)
        near[max(0, int(fy - fh)): int(fy + 2.2 * fh), max(0, int(fx - 1.2 * fw)): int(fx + 2.2 * fw)] = True
        busy, calm = float(np.median(move[~near])), float(np.median(move[near]))
        if busy < 2.0 or busy < 1.8 * calm:               # not a moving picture behind a still window
            return None
        box, sides = self._frame(px, py, move, fx, fy, fw, fh)
        x0, y0, x1, y1 = box
        conf = min(1.0, 0.35 + 0.12 * sides + 0.2 * min(1.0, busy / max(calm, 0.5) / 5))
        return Facecam(self._t0, self._last_t, x0 / w, y0 / h, (x1 - x0) / w, (y1 - y0) / h, round(conf, 2), sides)

    def _frame(self, px: np.ndarray, py: np.ndarray, move: np.ndarray, fx: float, fy: float, fw: float,
               fh: float) -> tuple[tuple[int, int, int, int], int]:
        """Find four straight edges that stay put, with movement outside them and calm inside."""
        h, w = move.shape
        x0, x1 = max(0, int(fx - 0.6 * fw)), min(w, int(fx + 1.6 * fw))
        y0, y1 = max(0, int(fy - 0.4 * fh)), min(h, int(fy + 1.6 * fh))
        sides = 0

        def search(edge: np.ndarray, moving: np.ndarray, start: int, stop: int, step: int, limit: int) -> tuple[int, bool]:
            """Walk outward from the face. ``edge[i]`` lies between lines i-1 and i."""
            best_i, best = None, 0.0
            for i in range(start, stop, step):
                out = moving[max(0, i - 4):i] if step < 0 else moving[i:i + 4]
                ins = moving[i:i + 4] if step < 0 else moving[max(0, i - 4):i]
                if not len(out) or not len(ins):
                    continue
                score = edge[i] * max(0.0, float(out.mean() - ins.mean()))
                if score > best:
                    best_i, best = i, score
            if best_i is not None and best > 4.0:
                return best_i, True
            return (limit, True) if abs(limit - start) < 2.5 * max(fw, fh) else (start, False)

        for _ in range(3):
            sides = 0
            ex, mx = np.median(px[y0:y1], axis=0), np.mean(move[y0:y1], axis=0)
            x0n, ok = search(ex, mx, max(1, int(fx - 0.05 * fw)), max(0, int(fx - 5 * fw)), -1, 0)
            sides += ok
            x1n, ok = search(ex, mx, min(w - 1, int(fx + 1.05 * fw)), min(w, int(fx + 6 * fw)), 1, w)
            sides += ok
            ey, my = np.median(py[:, x0n:x1n], axis=1), np.mean(move[:, x0n:x1n], axis=1)
            y0n, ok = search(ey, my, max(1, int(fy - 0.05 * fh)), max(0, int(fy - 3 * fh)), -1, 0)
            sides += ok
            y1n, ok = search(ey, my, min(h - 1, int(fy + 1.05 * fh)), min(h, int(fy + 5 * fh)), 1, h)
            sides += ok
            if (x0, y0, x1, y1) == (x0n, y0n, x1n, y1n):
                break
            x0, y0, x1, y1 = x0n, y0n, x1n, y1n
        return (x0, y0, x1, y1), sides

    def spans(self) -> list[Facecam]:
        """Join neighbouring windows that show the same frame."""
        out: list[Facecam] = []
        for f in self.found:
            p = out[-1] if out else None
            if p and f.start - p.end < 2.0 and _iou(p, f) > 0.6:
                better = f if (f.edges_found, f.conf) > (p.edges_found, p.conf) else p
                out[-1] = Facecam(p.start, f.end, better.x, better.y, better.w, better.h, better.conf, better.edges_found)
            else:
                out.append(f)
        return out


def _iou(a: Facecam, b: Facecam) -> float:
    ix = max(0.0, min(a.x + a.w, b.x + b.w) - max(a.x, b.x))
    iy = max(0.0, min(a.y + a.h, b.y + b.h) - max(a.y, b.y))
    return ix * iy / (a.w * a.h + b.w * b.h - ix * iy + 1e-9)
