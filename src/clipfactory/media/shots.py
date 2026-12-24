"""What kind of picture this is: camera set-ups, webcam windows, and cuts that only change a slide or a game.

``LayoutScanner`` watches the frames once. ``finish`` then answers, for the whole file:

- which cuts are camera cuts. When a small face stays exactly where it was while the rest of the picture
  jumps, the camera did not cut: a still picture on both sides makes it a slide, otherwise content changed.
- where webcam windows are. A window is a rectangle around a small face that stays put. Its border is found as
  four straight lines that are there all the time and end at each other's corners; a door frame or a shelf edge
  runs on past the corner. The window counts once something shows that the rest is another picture: a cut it
  survived, a busy picture around a calm face, or, over a still screen, an unusually clean border.
- what each shot shows, from the above and the number of faces.

Everything here is a rule of thumb with a confidence, not a model.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import cv2
import numpy as np

from ..core.models import Box, Region, SceneCut, Shot
from .faces import Detection, FaceTrack

W = 320                                  # the frame is read at this width
EVERY_S = 0.25
MAP = (32, 18)                           # movement is kept this coarse, 2 kB a second
MAX_PLACES = 8
STILL = 0.35                             # mean grey levels per sample; a slide or an idle screen stays under it
CHANGED = 26                             # grey levels: compression noise on a still picture stays far below it
BUSY = 0.0012                            # share of the picture that must change for a look to count as movement; a cursor is smaller
MOSTLY = 2 / 3                           # share of the time beside one webcam that makes the whole of it a game; house rule
GAME_BUSY = 0.5                          # moves in more than half of the looks: it moves by itself, nobody is typing it
SCROLLED = 0.55                          # correlation of the fine detail with the page moved up; slides stay under 0.4, scrolls over 0.65
GROWN = 0.95                             # share of the old writing that is still there when something was only added
TYPED_ROWS = 2                           # rows of MAP: changes within so narrow a band are somebody typing


@dataclass(frozen=True)
class LayoutConfig:
    max_face_w: float = 0.16             # a face wider than this is not in a webcam window
    max_window: float = 0.30             # share of the frame
    min_border: float = 0.45             # border score with other evidence for a window
    min_border_alone: float = 0.70       # border score over a still picture with no cut to learn from
    min_seen_s: float = 4.0


@dataclass
class _Place:
    """A small face that stays in one spot, and the average picture around it while it is there. Pixels at ``W``."""
    faces: list[tuple[float, float, float, float]]       # x, y, w, h
    gx: np.ndarray
    gy: np.ndarray
    n: int = 0
    seen: list[float] = field(default_factory=list)      # times it was detected
    box: tuple[float, float, float, float] | None = None
    border: float = 0.0

    @property
    def face(self) -> np.ndarray:
        return np.median(np.array(self.faces[-200:]), axis=0)

    def holds(self, x: float, y: float, w: float, h: float) -> bool:
        a = self.face
        return bool(np.hypot(x + w / 2 - a[0] - a[2] / 2, y + h / 2 - a[1] - a[3] / 2) < 0.6 * a[2] and 0.6 < w / a[2] < 1.6)

    def present(self, a: float, b: float) -> bool:
        i = int(np.searchsorted(self.seen, a - 1e-3))
        return i < len(self.seen) and self.seen[i] <= b + 1e-3

    def share(self, a: float, b: float, scans: np.ndarray) -> float:
        """How many of the looks at the frame between two times found it."""
        looks = np.searchsorted(scans, b) - np.searchsorted(scans, a - 1e-3)
        return (np.searchsorted(self.seen, b) - np.searchsorted(self.seen, a - 1e-3)) / max(1, looks)


@dataclass(frozen=True)
class Layout:
    cuts: list[SceneCut]
    regions: list[Region]
    shots: list[Shot]


class LayoutScanner:
    """Push every frame in order with the faces found in it (None: not looked at), then call ``finish``."""

    def __init__(self, width: int, height: int, cfg: LayoutConfig | None = None):
        self.cfg = cfg or LayoutConfig()
        self.size = (W, max(2, round(W * height / width)))
        self.scale = width / W
        self.places: list[_Place] = []
        self.scans: list[float] = []
        self._next = 0.0
        self._prev: np.ndarray | None = None
        self.times: list[float] = []
        self._move: list[np.ndarray] = []
        self._changed: list[np.ndarray] = []             # pixels that changed, per cell of MAP
        self._went_on: list[tuple[float, float]] = []    # two looks between which a screen scrolled or only gained something

    def push(self, t: float, i420: np.ndarray, faces: Sequence[Detection] | None) -> None:
        if faces is not None:
            self._note(t, faces)
        if t < self._next - 1e-6:
            return
        self._next = t + EVERY_S
        self.sample(t, cv2.resize(i420[: i420.shape[0] * 2 // 3], self.size, interpolation=cv2.INTER_AREA))

    def _note(self, t: float, faces: Sequence[Detection]) -> None:
        self.scans.append(t)
        k = 1 / self.scale
        for d in faces:
            f = (d.x * k, d.y * k, d.w * k, d.h * k)
            if f[2] > self.cfg.max_face_w * W:
                continue
            p = next((p for p in self.places if p.holds(*f)), None)
            if p is None:
                if len(self.places) >= MAX_PLACES:       # forget the one that was seen least
                    self.places.remove(min(self.places, key=lambda q: len(q.seen)))
                p = _Place([], *(np.zeros((self.size[1], self.size[0]), np.float32) for _ in range(2)))
                self.places.append(p)
            p.faces.append(f)
            p.seen.append(t)

    def sample(self, t: float, grey: np.ndarray) -> None:
        g = grey.astype(np.float32)
        here = [p for p in self.places if p.seen and t - p.seen[-1] < 1.0]
        if here:
            gx, gy = np.zeros_like(g), np.zeros_like(g)
            gx[:, 1:], gy[1:] = np.diff(g, axis=1), np.diff(g, axis=0)
            for p in here:
                p.gx += gx
                p.gy += gy
                p.n += 1
        move = np.abs(g - self._prev) if self._prev is not None else np.zeros_like(g)
        self._move.append(np.clip(cv2.resize(move, MAP, interpolation=cv2.INTER_AREA) * 20 + 0.5, 0, 255).astype(np.uint8))
        new = (move > CHANGED).astype(np.float32)
        cell = new.size / (MAP[0] * MAP[1])
        self._changed.append(np.clip(cv2.resize(new, MAP, interpolation=cv2.INTER_AREA) * cell + 0.5, 0, 255).astype(np.uint8))
        if self._prev is not None and new.mean() > 0.004 and _went_on(self._prev, g):
            self._went_on.append((self.times[-1], t))
        self.times.append(t)
        self._prev = g

    # -------------------------------------------------------------- after the last frame
    def finish(self, cuts: Sequence[float], step: Callable[[float], np.ndarray | None], end: float,
               track: Callable[[Sequence[float]], Sequence[FaceTrack]]) -> Layout:
        """``step`` gives the 64x36 jump at a cut; ``track`` builds face tracks from the camera cuts."""
        times, scans = np.asarray(self.times), np.asarray(self.scans)
        move = np.asarray(self._move, np.float32) / 20 if self._move else np.zeros((0, MAP[1], MAP[0]), np.float32)
        for c in cuts:                                   # a cut is not movement
            move[np.searchsorted(times, c - 1e-3): np.searchsorted(times, c - 1e-3) + 1] = np.nan

        def level(a: float, b: float, mask: np.ndarray | None = None) -> float:
            """Middle value of movement between two times, inside a part of the picture."""
            part = move[np.searchsorted(times, a - 1e-3): np.searchsorted(times, b - 1e-3)]
            part = part[~np.isnan(part[:, 0, 0])] if len(part) else part
            return float(np.median(part[:, mask].mean(axis=1) if mask is not None else part.mean(axis=(1, 2)))) if len(part) else 0.0

        changed = np.asarray(self._changed, np.float32) if self._changed else np.zeros((0, MAP[1], MAP[0]), np.float32)
        cell = self.size[0] * self.size[1] / (MAP[0] * MAP[1])

        def moving(a: float, b: float, mask: np.ndarray) -> float:
            """Share of the looks at which something moved in a part of the picture, however small or dark."""
            part = changed[np.searchsorted(times, a - 1e-3): np.searchsorted(times, b - 1e-3)]
            if not len(part) or not mask.any():
                return 0.0
            part = part * mask
            return float(((part.sum(axis=(1, 2)) >= BUSY * mask.sum() * cell) & ((part.sum(axis=2) >= 2).sum(axis=1) > TYPED_ROWS)).mean())

        kinds, survived, went_on = [], [0] * len(self.places), []
        for c in cuts:
            d, stayed = step(c), []
            for i, p in enumerate(self.places):
                if d is None or not (p.present(c - 0.7, c - 1e-3) and p.present(c, c + 0.7)):
                    continue
                near = self._near(p, (64, 36))
                if d[near].mean() < min(6.0, 0.35 * d[~near].mean()):
                    stayed.append(i)
            away = ~self._near(self.places[stayed[0]], MAP) if stayed else None
            still = max(level(c - 1.25, c, away), level(c + 0.01, c + 1.5, away)) < STILL
            if still and any(a < c + 1e-3 and c - 1e-3 <= b for a, b in self._went_on):
                went_on.append(c)                        # a terminal that scrolls, a list that grows: the same screen
                for i in stayed:
                    survived[i] += 1
                continue
            if stayed:
                kinds.append(SceneCut(t=c, kind="slide" if still else "content"))
                for i in stayed:
                    survived[i] += 1
            else:                                        # nobody on screen, a still picture before and after: slides
                empty = not any(self._faces_near(c, scans))
                kinds.append(SceneCut(t=c, kind="slide" if still and empty and d is not None else "camera"))
        camera = [c.t for c in kinds if c.kind == "camera"]
        edges = [0.0, *camera, end]
        spans = [(a, b) for a, b in zip(edges, edges[1:], strict=False) if b - a > 1e-3]

        regions: list[Region] = []
        for p, cut_proof in zip(self.places, survived, strict=True):
            if p.n * EVERY_S < self.cfg.min_seen_s:
                continue
            where = [(a, b) for a, b in spans if p.share(a, b, scans) >= 0.6]
            if not where:
                continue
            near = self._near(p, MAP)
            calm = max(0.15, float(np.median([level(a, b, near) for a, b in where])))
            busy = float(np.median([level(a, b, ~near) for a, b in where]))
            box, border = self._window(p)
            inside = [(x, y, w, h) for q in self.places if q is not p for x, y, w, h in [q.face]
                      if box[0] <= x + w / 2 <= box[2] and box[1] <= y + h / 2 <= box[3]]
            area = (box[2] - box[0]) * (box[3] - box[1]) / (self.size[0] * self.size[1])
            proof = cut_proof > 0 or (busy > 0.8 and busy > 1.8 * calm)
            if area > self.cfg.max_window or inside or border < (self.cfg.min_border if proof else self.cfg.min_border_alone):
                continue
            if not proof:                                # over a still screen: four borders in sight and nobody beside it
                flush = box[0] <= 0 or box[1] <= 0 or box[2] >= self.size[0] or box[3] >= self.size[1]
                company = any(q.share(a, b, scans) >= 0.5 for q in self.places if q is not p for a, b in where)
                if flush or company:
                    continue
            conf = round(min(1.0, 0.35 + 0.4 * border + 0.25 * proof), 2)
            regions += [Region(start=round(a, 3), end=round(b, 3), kind="facecam", box=self._norm(box), conf=conf) for a, b in where]
        shots = [self._shot(a, b, regions, level, moving, tracks) for tracks in [track(camera)] for a, b in spans]
        self._one_game(shots, regions)
        shown: dict[tuple[float, str], list[tuple[Shot, np.ndarray, bool, float]]] = {}
        for s in shots:
            cam = next((r for r in regions if r.kind == "facecam" and r.start <= s.start + 1e-3 and s.end <= r.end + 1e-3), None)
            if cam and s.kind in ("gameplay_facecam", "screen_share"):
                inner = [d for c in kinds if c.kind != "camera" and s.start < c.t < s.end and (d := step(c.t)) is not None]
                part = move[np.searchsorted(times, s.start): np.searchsorted(times, s.end)]
                looks = changed[np.searchsorted(times, s.start): np.searchsorted(times, s.end)]
                shown.setdefault((cam.box.x, s.kind), []).append((s, self._active(cam.box, inner, part, looks), bool(inner), moving(s.start, s.end, self._beside(cam.box))))
        for (_, kind), rows in shown.items():            # one presenter's slides sit in one place, so shots share what they saw
            box = _bounds(np.any([a for _, a, *_ in rows], axis=0))
            conf = 0.9 if box and any(cut for _, _, cut, _ in rows) else 0.4   # movement alone may miss parts that never change
            regions += [Region(start=s.start, end=s.end, kind="content" if kind == "gameplay_facecam" else "screen",
                               box=box or Box(x=0, y=0, w=1, h=1), conf=conf, busy=round(busy, 3), is_game=kind == "gameplay_facecam") for s, _, _, busy in rows]
        regions.sort(key=lambda r: (r.start, r.kind))
        return Layout(kinds, regions, shots)

    @staticmethod
    def _one_game(shots: list[Shot], regions: Sequence[Region]) -> None:
        """A menu or a "game over" stands still, and is still the game: beside a webcam that keeps its place, the picture is
        what it is most of the time."""
        beside: dict[tuple[float, float], list[int]] = {}
        for i, s in enumerate(shots):
            cam = next((r for r in regions if r.kind == "facecam" and r.start <= s.start + 1e-3 and s.end <= r.end + 1e-3), None)
            if cam and s.kind in ("gameplay_facecam", "screen_share"):
                beside.setdefault((cam.box.x, cam.box.y), []).append(i)
        for group in beside.values():
            played = sum(shots[i].end - shots[i].start for i in group if shots[i].kind == "gameplay_facecam")
            if played >= MOSTLY * sum(shots[i].end - shots[i].start for i in group):
                for i in group:
                    shots[i] = shots[i].model_copy(update={"kind": "gameplay_facecam"})

    def _faces_near(self, t: float, scans: np.ndarray) -> list[bool]:
        return [p.present(t - 0.7, t + 0.7) for p in self.places]

    def _near(self, p: _Place, grid: tuple[int, int]) -> np.ndarray:
        """The cells of a coarse grid on and just around a face."""
        x, y, w, h = p.face
        kx, ky = grid[0] / self.size[0], grid[1] / self.size[1]
        m = np.zeros((grid[1], grid[0]), bool)
        m[max(0, int((y - 0.3 * h) * ky)): int((y + 1.3 * h) * ky) + 1, max(0, int((x - 0.3 * w) * kx)): int((x + 1.3 * w) * kx) + 1] = True
        return m

    def _beside(self, cam: Box) -> np.ndarray:
        """The cells of ``MAP`` that a webcam window does not touch."""
        m = np.ones((MAP[1], MAP[0]), bool)
        m[max(0, int(cam.y * MAP[1] - 0.2)): int((cam.y + cam.h) * MAP[1] + 0.2) + 1, max(0, int(cam.x * MAP[0] - 0.2)): int((cam.x + cam.w) * MAP[0] + 0.2) + 1] = False
        return m

    def _norm(self, b: Sequence[float]) -> Box:
        w, h = self.size
        return Box(x=round(b[0] / w, 4), y=round(b[1] / h, 4), w=round((b[2] - b[0]) / w, 4), h=round((b[3] - b[1]) / h, 4))

    def _window(self, p: _Place) -> tuple[tuple[int, int, int, int], float]:
        """The best rectangle around the face, and how clean its border is, 0..1."""
        w, h = self.size
        fx, fy, fw, fh = p.face
        ex, ey = (np.clip(np.abs(g) / max(1, p.n) / 12, 0, 1) for g in (p.gx, p.gy))
        ex, ey = np.maximum(ex, np.roll(ex, -1, 1)), np.maximum(ey, np.roll(ey, -1, 0))   # a border may straddle two pixels
        cx, cy = np.vstack([np.zeros(w), np.cumsum(ex, 0)]), np.hstack([np.zeros((h, 1)), np.cumsum(ey, 1)])

        def lines(total: np.ndarray, lo: int, hi: int, places: range) -> list[int]:
            """The strongest straight lines beside the face; the edge of the frame is always one of them."""
            s = {i: total[i] for i in places if lo <= i <= hi}
            return sorted(s, key=lambda i: -s[i])[:7]

        rows = (cx[min(h, int(fy + 1.2 * fh))] - cx[max(0, int(fy - 0.1 * fh))]) / (1.3 * fh)
        cols = (cy[:, min(w, int(fx + 1.2 * fw))] - cy[:, max(0, int(fx - 0.2 * fw))]) / (1.4 * fw)
        left = [0, *lines(rows, 1, w - 1, range(int(fx - 5 * fw), int(fx - 0.05 * fw)))]
        right = [w, *lines(rows, 1, w - 1, range(int(fx + 1.05 * fw), int(fx + 6 * fw)))]
        top = [0, *lines(cols, 1, h - 1, range(int(fy - 3 * fh), int(fy - 0.05 * fh)))]
        bottom = [h, *lines(cols, 1, h - 1, range(int(fy + 1.05 * fh), int(fy + 5 * fh)))]
        pad = 6
        best: tuple[float, tuple[int, int, int, int]] = (0.0, (int(fx - 0.6 * fw), int(fy - 0.4 * fh), int(fx + 1.6 * fw), int(fy + 1.6 * fh)))

        def side(total: np.ndarray, at: int, a: int, b: int, end: int) -> float:
            """How much of the line is there between two corners, less what runs on past them."""
            if at in (0, end):
                return 0.6                               # flush with the frame: likely, but nothing was seen
            run = (total[b] - total[a]) / (b - a)
            past = [(total[min(len(total) - 1, b + 2 + pad)] - total[min(len(total) - 1, b + 2)]) / pad,
                    (total[max(0, a - 1)] - total[max(0, a - 1 - pad)]) / pad]
            return float(run - 0.5 * np.mean(past))

        for x0 in left:
            for x1 in right:
                if x0 == 0 and x1 == w:
                    continue
                for y0 in top:
                    for y1 in bottom:
                        s = [side(cx[:, min(x0, w - 1)], x0, y0, y1, w), side(cx[:, min(x1, w - 1)], x1, y0, y1, w),
                             side(cy[min(y0, h - 1)], y0, x0, x1, h), side(cy[min(y1, h - 1)], y1, x0, x1, h)]
                        score = 0.5 * min(s) + 0.5 * float(np.mean(s))
                        if score > best[0]:
                            best = (score, (x0, y0, x1, y1))
        return best[1], round(min(1.0, best[0]), 3)

    def _active(self, cam: Box, jumps: Sequence[np.ndarray], part: np.ndarray, looks: np.ndarray) -> np.ndarray:
        """Which cells (64x36) beside the webcam window move or change with a new slide."""
        grid = (64, 36)
        part = part[~np.isnan(part[:, 0, 0])] if len(part) else part
        act = np.zeros(grid[::-1], bool)
        if len(part):
            act = cv2.resize((part > 0.5).mean(axis=0).astype(np.float32), grid, interpolation=cv2.INTER_NEAREST) > 0.02
        if len(looks):                                   # small bright things on a dark ground hardly move the mean
            act |= cv2.resize((looks >= 3).mean(axis=0).astype(np.float32), grid, interpolation=cv2.INTER_NEAREST) > 0.02
        for d in jumps:
            act |= d > 6
        x0, x1, y0, y1 = int(cam.x * grid[0]), int(np.ceil((cam.x + cam.w) * grid[0])), int(cam.y * grid[1]), int(np.ceil((cam.y + cam.h) * grid[1]))
        act[max(0, y0 - 1): y1 + 1, max(0, x0 - 1): x1 + 1] = False
        return act

    def _shot(self, a: float, b: float, regions: Sequence[Region], level: Callable[..., float], moving: Callable[..., float],
              tracks: Sequence[FaceTrack]) -> Shot:
        here = [t for t in tracks if min(t.end, b) - max(t.start, a) >= min(1.0, 0.5 * (b - a)) or (a <= t.start and t.end <= b)]
        ids = [t.id for t in here if min(t.end, b) - max(t.start, a) >= 0.5 * (b - a)]
        cam = next((r for r in regions if r.start <= a + 1e-3 and b <= r.end + 1e-3), None)
        if cam:
            place = max(self.places, key=lambda p: _inside(self._norm((p.face[0], p.face[1], p.face[0] + p.face[2], p.face[1] + p.face[3])), cam.box))
            busy = level(a, b, ~self._near(place, MAP)) > 0.8 or moving(a, b, self._beside(cam.box)) > GAME_BUSY
            return Shot(start=round(a, 3), end=round(b, 3), kind="gameplay_facecam" if busy else "screen_share", track_ids=ids, confidence=cam.conf)
        looks = [t for t in self.scans if a - 1e-3 <= t < b - 1e-3]
        counts = [sum(t.start - 1e-3 <= at <= t.end + 1e-3 for t in here) for at in looks]
        n = int(np.median(counts)) if counts else 0
        sure = round(float(np.mean(np.array(counts) == n)), 2) if counts else 0.2
        tall = max((float(np.median([d.h for d in t.points])) / (self.size[1] * self.scale) for t in here), default=0.0)
        if n == 0:
            still = level(a, b) < STILL
            kind, sure = ("screen_share", 0.6 * sure) if still else ("other", 0.5 * sure)
        elif n > 2 or tall < (0.12 if n == 1 else 0.08):
            kind = "wide"
        else:
            kind = "talking_head" if n == 1 else "two_shot"
        return Shot(start=round(a, 3), end=round(b, 3), kind=kind, track_ids=ids, confidence=round(sure, 2))


def _went_on(a: np.ndarray, b: np.ndarray) -> bool:
    """Is ``b`` the same screen as ``a``, moved up some lines or with something added? A new slide is neither."""
    new = np.abs(a - b) > CHANGED
    ink = cv2.morphologyEx(a.astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 60
    if ink.mean() > 0.004 and 1 - new[ink].mean() > GROWN:
        return True
    x, y = (cv2.GaussianBlur(k, (0, 0), 1.2) - cv2.GaussianBlur(k, (0, 0), 4) for k in (a, b))
    near = cv2.dilate(new.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    for s in range(3, len(a) // 2):
        on = near[:-s]
        if on.sum() < 0.3 * near.sum():
            break
        p, q = x[s:][on], y[:-s][on]
        p, q = p - p.mean(), q - q.mean()
        if float((p * q).sum()) > SCROLLED * float(np.sqrt((p * p).sum() * (q * q).sum()) + 1e-6):
            return True
    return False


def _bounds(act: np.ndarray) -> Box | None:
    rows, cols = np.flatnonzero(act.sum(axis=1) >= 2), np.flatnonzero(act.sum(axis=0) >= 2)
    if len(rows) < 6 or len(cols) < 6:
        return None
    h, w = act.shape
    return Box(x=round(cols[0] / w, 4), y=round(rows[0] / h, 4), w=round((cols[-1] + 1 - cols[0]) / w, 4), h=round((rows[-1] + 1 - rows[0]) / h, 4))


def _inside(face: Box, box: Box) -> float:
    """Share of a face that lies in a box."""
    w = min(face.x + face.w, box.x + box.w) - max(face.x, box.x)
    h = min(face.y + face.h, box.y + box.h) - max(face.y, box.y)
    return max(0.0, w) * max(0.0, h) / max(1e-9, face.w * face.h)
