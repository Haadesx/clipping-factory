"""Where something happens on a shared screen: the line that was just typed, the box that just lit up.

One light look at the source, two small grey frames a second, only for the seconds that are kept and only when a
screen or a game is on show. No model. The same file gives the same answer. Without the file there is no answer, and
the screen is shown whole.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from clipfactory.core.models import Box, Source

W, H, RATE = 640, 360, 2.0
CHANGED = 26                  # grey levels: compression noise on a still screen stays far below it
TINY = 0.0002                 # share of the screen: less than this is dirt
BUSY = 0.0012                 # share of the screen that must move for a look to count as movement; a cursor is smaller
MARKS = (32, 18)              # cells
FIXED = 0.05                  # share of a cell with an edge that is there in nearly every look
BLINK = 3                     # changes at one spot in seven looks: a cursor, not news


@dataclass(frozen=True)
class Event:
    t: float                  # source time: the first look at which the change is there
    box: Box                  # what is new, in shares of the source frame
    whole: bool               # most of the screen changed: a new slide
    rows: tuple[float, ...] = ()   # after the change: how far to the right the ink goes, for every row; 0 is an empty row


@dataclass
class Activity:
    events: list[Event] = field(default_factory=list)
    busy: float = 0.0         # share of looks at which something moved; a game is near 1, a slide near 0
    ink: Box | None = None    # where there is anything to read at all
    rows: tuple[float, ...] = ()   # at the start, as in Event
    marks: np.ndarray | None = None   # MARKS cells: share of the writing or drawing in a cell that never moves

    def fixed(self, x0: float, x1: float, cam: Box) -> bool:
        """Is there something that stays put, such as a score or a row of hearts, at the top between ``x0`` and ``x1``?
        Only over a webcam in the lower half: what lies under one at the top is as often a chat."""
        if self.marks is None or cam.y < 0.4:
            return False
        h, w = self.marks.shape
        part = self.marks[:max(1, round(0.16 * h)), round(x0 * w):max(round(x1 * w), round(x0 * w) + 1)]
        return bool((part > FIXED).sum() >= 2)


def _hide(img: np.ndarray, cam: Box | None) -> np.ndarray:
    if cam:
        x0, y0 = int((cam.x - 0.01) * W), int((cam.y - 0.01) * H)
        img = img.copy()
        img[max(0, y0):int((cam.y + cam.h + 0.01) * H) + 1, max(0, x0):int((cam.x + cam.w + 0.01) * W) + 1] = 0
    return img


def _scrolled(a: np.ndarray, b: np.ndarray, area: np.ndarray) -> int:
    """Rows the picture moved up between two looks, 0 when it did not."""
    x, y = (cv2.GaussianBlur(k, (0, 0), 1.2).astype(np.int16) for k in (a, b))
    on = area > 0
    best = (float(np.abs(x - y)[on].mean()) * 0.8, 0)    # a scroll explains a good part of the difference
    for s in range(3, H // 3):
        d = float(np.abs(x[s:] - y[:-s])[on[:-s]].mean())
        if d < best[0]:
            best = (d, s)
    return best[1]


def _ink(frame: np.ndarray, area: np.ndarray) -> np.ndarray:
    return (cv2.morphologyEx(frame, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 60).astype(np.uint8) * area


def _rows(frame: np.ndarray, area: np.ndarray) -> tuple[float, ...]:
    on = _ink(frame, area)
    return tuple(np.where(on.any(axis=1), (W - np.argmax(on[:, ::-1], axis=1)) / W, 0.0).tolist())


def below_cut_lines(rows: tuple[float, ...], y0: float, right: float) -> float:
    """The first height at or under ``y0`` from which no line is cut: not lengthways by the top edge, nor by ``right``."""
    n = len(rows)
    a = min(max(round(y0 * n), 0), n)
    long = [i for i in range(a, n) if rows[i] > right]
    a = long[-1] + 1 if long else a
    while 0 < a < n and rows[a] and rows[a - 1] and a - round(y0 * n) < (0.09 * n if not long else n):
        a += 1
    return a / n if n else y0


def scan(source: Source, a: float, b: float, cam: Box | None, screen: Box | None = None, ffmpeg: str = "ffmpeg") -> Activity | None:
    if b - a < 1 or not Path(source.path).is_file():
        return None
    r = subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-threads", "2", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", source.path, "-an", "-vf",
                        f"fps={RATE},scale={W}:{H}:flags=area,format=gray", "-f", "rawvideo", "-"], capture_output=True, timeout=600, stdin=subprocess.DEVNULL)
    f = np.frombuffer(r.stdout[:len(r.stdout) // (W * H) * W * H], np.uint8).reshape(-1, H, W)
    if len(f) < 3:
        return None
    area = np.zeros((H, W), np.uint8)
    s = screen or Box(x=0, y=0, w=1, h=1)
    area[int(s.y * H):int(np.ceil((s.y + s.h) * H)), int(s.x * W):int(np.ceil((s.x + s.w) * W))] = 1
    area = _hide(area, cam)
    total = max(1, int(area.sum()))
    out, moved = Activity(), 0
    diff = np.stack([(cv2.absdiff(f[k], f[k - 1]) > CHANGED).astype(np.uint8) * area for k in range(1, len(f))])
    for k in range(1, len(f)):
        new = diff[k - 1].copy()
        n = int(new.sum())
        moved += n >= BUSY * total
        if n < TINY * total:
            continue
        new[diff[max(0, k - 4):k + 3].sum(axis=0) >= BLINK] = 0
        n = int(new.sum())
        if n < TINY * total:
            continue
        whole = n > 0.25 * total
        up = _scrolled(f[k - 1], f[k], area) if n > 0.01 * total else 0
        if up:                                           # a terminal: what is new is at the bottom, not everywhere
            foot = int(np.nonzero(area.any(axis=1))[0][-1]) + 1
            keep = np.zeros_like(new)
            keep[max(0, foot - 2 * up - 8):foot] = 1
            grey = int(np.median(f[k][area > 0]))
            new = (cv2.absdiff(f[k], np.full_like(f[k], grey)) > CHANGED).astype(np.uint8) * area * keep
            whole = False
        new = cv2.morphologyEx(new, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
        ys, xs = np.nonzero(new)
        if len(xs) < TINY * total / 2:
            continue
        x0, x1, y0, y1 = np.percentile(xs, 1), np.percentile(xs, 99) + 1, np.percentile(ys, 1), np.percentile(ys, 99) + 1
        out.events.append(Event(round(a + k / RATE, 3), Box(x=float(x0 / W), y=float(y0 / H), w=float((x1 - x0) / W), h=float((y1 - y0) / H)), whole, _rows(f[k], area)))
    out.busy = moved / (len(f) - 1)
    looks = f[:: max(1, len(f) // 40)]
    stays = (np.mean([_ink(x, area) for x in looks], axis=0) > 0.85).astype(np.float32)
    out.marks = cv2.resize(stays, MARKS, interpolation=cv2.INTER_AREA)
    out.rows = _rows(f[0], area)
    ys, xs = np.nonzero(_ink(f[0], area))
    if len(xs) > 40:
        x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
        out.ink = Box(x=float(x0 / W), y=float(y0 / H), w=float((x1 - x0) / W), h=float((y1 - y0) / H))
    return out
