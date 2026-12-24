"""One pass over every frame of the finished file, then a comparison of a few moments with the source.

The pass keeps nothing but small facts: is the frame black, did it change, how far did it shake, which letters are
there, where are the faces. The comparison takes the planned crop out of the source and lays it over the finished
frame. Only when the two agree may the plan's geometry be used to say where a face or a slide was cut.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

import cv2
import numpy as np

from ..core.models import Box, EditPlan, Panel, Source
from ..editing.framing import crop_at
from ..editing.timeline import Timeline
from ..media import ffmpeg as ff
from ..media.faces import FaceConfig, FaceModelMissing
from ..media.fingerprint import VideoHasher
from ..media.render import _even
from .overlay import Letters, Look

SMALL = 8                                                # change and black are judged on an eighth of the size
PATCH = 384                                              # px square watched for shake


# ---------------------------------------------------------------- geometry
def panel_px(p: Panel, w: int, h: int) -> tuple[int, int, int, int]:
    """Panel rectangle exactly as the renderer places it: x0, y0, width, height."""
    x0, y0 = round(p.dest.x * w / 2) * 2, round(p.dest.y * h / 2) * 2
    return x0, y0, _even((p.dest.x + p.dest.w) * w) - x0, _even((p.dest.y + p.dest.h) * h) - y0


def picture_px(p: Panel, crop: Box, source: Source, w: int, h: int, letterbox_y: float) -> tuple[int, int, int, int]:
    """Where the crop itself lands. In a blurred letterbox that is less than the panel."""
    x0, y0, dw, dh = panel_px(p, w, h)
    if p.fit == "cover":
        return x0, y0, dw, dh
    cw, ch = crop.w * source.width, crop.h * source.height
    k = min(dw / cw, dh / ch)
    fw, fh = min(_even(cw * k), dw), min(_even(ch * k), dh)
    top = min(max(round((dh * letterbox_y - fh / 2) / 2) * 2, 0), dh - fh)
    return x0 + (dw - fw) // 2 // 2 * 2, y0 + top, fw, fh


def layout_at(plan: EditPlan, t: float):
    return next((s for s in plan.layouts if s.out_start <= t + 1e-6 < s.out_end), plan.layouts[-1])


def main_panel(panels: Sequence[Panel]) -> Panel:
    own = [p for p in panels if p.role != "content"] or list(panels)
    return max(own, key=lambda p: p.dest.w * p.dest.h)


def take_crop(img: np.ndarray, crop: Box, w: int, h: int) -> np.ndarray:
    """The crop window of a source frame, resampled to w x h with sub-pixel edges."""
    sh, sw = img.shape[:2]
    kx, ky = crop.w * sw / w, crop.h * sh / h
    if kx > 1.5 or ky > 1.5:                             # shrink first, or fine detail turns into noise
        n = max(kx, ky)
        img = cv2.resize(img, (max(2, round(sw / n)), max(2, round(sh / n))), interpolation=cv2.INTER_AREA)
        sh, sw = img.shape[:2]
        kx, ky = crop.w * sw / w, crop.h * sh / h
    m = np.array([[kx, 0, crop.x * sw + kx / 2 - 0.5], [0, ky, crop.y * sh + ky / 2 - 0.5]], np.float32)
    return cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)


# ---------------------------------------------------------------- facts
@dataclass
class LetterFacts:
    frame: int
    page: int | None
    when: str
    group: str
    box: tuple[int, int, int, int]
    present: float                                       # share of letter pixels with the planned value
    contrast: dict[int, float]                           # word index (or -1) -> contrast ratio on the pixels


@dataclass
class Face:
    x: float                                             # px of the full frame; may reach outside it
    y: float
    w: float
    h: float
    eyes_y: float
    mouth_y: float
    conf: float


@dataclass
class PictureFacts:
    width: int
    height: int
    frames: int
    black: list[bool] = field(default_factory=list)
    change: list[float] = field(default_factory=list)    # largest change of any tile since the frame before
    shake: list[tuple[int, float, float, int, int, int]] = field(default_factory=list)   # frame, dx, dy, patch corner, camera run; output px
    letters: list[LetterFacts] = field(default_factory=list)
    faces: list[tuple[int, list[Face]]] = field(default_factory=list)
    kept: dict[int, np.ndarray] = field(default_factory=dict, repr=False)   # luma of the frames to compare
    video_hash: str = ""
    faces_skipped: str | None = None


class FaceFinder:
    def __init__(self, cfg: FaceConfig, conf: float = 0.6):
        if not cfg.path.is_file():
            raise FaceModelMissing(f"face model missing: {cfg.path}; run scripts/fetch_models.py")
        cv2.setNumThreads(cfg.threads)
        cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
        self._net = cv2.FaceDetectorYN.create(str(cfg.path), "", (320, 320), conf, 0.3, 50)
        self._size: tuple[int, int] | None = None

    def __call__(self, bgr: np.ndarray, scale: float) -> list[Face]:
        h, w = bgr.shape[:2]
        if self._size != (w, h):
            self._net.setInputSize((w, h))
            self._size = (w, h)
        rows = self._net.detect(bgr)[1]
        return [Face(*(float(v) * scale for v in r[:4]), float(r[5] + r[7]) / 2 * scale, float(r[11] + r[13]) / 2 * scale, float(r[14])) for r in (() if rows is None else rows)]


def _linear(rgb: np.ndarray) -> np.ndarray:
    c = np.clip(rgb, 0, 1)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _luminance(planes: tuple[np.ndarray, np.ndarray, np.ndarray], ys: np.ndarray, xs: np.ndarray) -> np.ndarray:
    """Relative luminance (WCAG 2.2) of single pixels of a BT.709 limited-range frame."""
    y = (planes[0][ys, xs].astype(np.float32) - 16) / 219
    u, v = ((planes[k][ys // 2, xs // 2].astype(np.float32) - 128) / 224 for k in (1, 2))
    rgb = np.stack([y + 1.5748 * v, y - 0.1873 * u - 0.4681 * v, y + 1.8556 * u])
    return np.array([0.2126, 0.7152, 0.0722]) @ _linear(rgb)


def read_letters(k: Look, x: Letters, planes: tuple[np.ndarray, np.ndarray, np.ndarray]) -> LetterFacts:
    got = planes[0][x.ys, x.xs].astype(np.int16)
    present = float(np.mean(np.abs(got - x.want) <= 26))
    ink, ground = _luminance(planes, x.ys, x.xs), _luminance(planes, x.ring_ys, x.ring_xs)
    ratios: dict[int, float] = {}
    for w in np.unique(x.word):
        a, b = ink[x.word == w], ground[x.ring_word == w]
        if len(a) >= 12 and len(b) >= 12:
            p, q = float(np.median(a)) + 0.05, float(np.median(b)) + 0.05
            ratios[int(w)] = max(p, q) / min(p, q)
    return LetterFacts(k.frame, k.page, k.when, x.group, x.box, present, ratios)


def _busiest(y: np.ndarray, area: tuple[int, int, int, int], block: Sequence[tuple[int, int, int, int]]) -> tuple[int, int] | None:
    """Corner of the patch with the most detail inside a panel, away from lettering."""
    x0, y0, w, h = area
    if w < PATCH or h < PATCH:
        return None
    best: tuple[float, tuple[int, int]] | None = None
    for ty in np.linspace(y0, y0 + h - PATCH, 5).astype(int):
        for tx in np.linspace(x0, x0 + w - PATCH, 3).astype(int):
            hide = sum(max(0, min(tx + PATCH, b[2]) - max(tx, b[0])) * max(0, min(ty + PATCH, b[3]) - max(ty, b[1])) for b in block)
            p = cv2.resize(y[ty:ty + PATCH, tx:tx + PATCH], (96, 96), interpolation=cv2.INTER_AREA).astype(np.float32)
            detail = float(np.minimum(np.abs(np.diff(p, axis=0)[:, 1:]), np.abs(np.diff(p, axis=1)[1:])).mean() + 0.2 * p.std()) * (1 - min(1.0, 3 * hide / PATCH ** 2))
            if best is None or detail > best[0]:
                best = (detail, (int(tx), int(ty)))
    return best[1] if best and best[0] > 1.0 else None


def watch(path: str, size: tuple[int, int], fps: float, plan: EditPlan, looks: Sequence[Look], keep: Sequence[int], boxes: Sequence[tuple[float, float, int, int, int, int]], *,
          face_every_s: float, black_luma: int, black_share: float, face_cfg: FaceConfig, threads: int = 2) -> PictureFacts:
    """``boxes`` are (from s, to s, x0, y0, x1, y1) of all lettering, which must not count as movement."""
    w, h = size
    W, H = plan.out_width, plan.out_height
    out = PictureFacts(w, h, 0)
    try:
        finder: FaceFinder | None = FaceFinder(face_cfg)
    except FaceModelMissing as e:
        finder, out.faces_skipped = None, str(e)
    at: dict[int, list[Look]] = {}
    for k in looks:
        at.setdefault(k.frame, []).append(k)
    keep_set, step = set(keep), max(1, round(face_every_s * fps))
    hasher = VideoHasher()
    sw, sh = W // SMALL, H // SMALL
    fs = 640 / max(W, H)
    fw, fh = round(W * fs / 2) * 2, round(H * fs / 2) * 2
    masks: dict[tuple, np.ndarray] = {}
    hann = cv2.createHanningWindow((PATCH // 2, PATCH // 2), cv2.CV_32F)
    corner: tuple[int, int] | None = None
    last_patch: np.ndarray | None = None
    prev: np.ndarray | None = None
    holds = _steady_runs(plan, fps)
    run = -1
    args = [*ff.SAFE_INPUT, "-threads", str(threads), "-xerror", "-i", ff.input_url(path), "-map", "0:v:0", "-an", "-fps_mode", "passthrough", "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"]
    n = w * h * 3 // 2
    for f, buf in enumerate(ff.stream(args, n, what="finished picture")):
        if len(buf) < n:
            break
        flat = np.frombuffer(buf, np.uint8)
        y = flat[:w * h].reshape(h, w)
        u, v = flat[w * h:w * h * 5 // 4].reshape(h // 2, w // 2), flat[w * h * 5 // 4:].reshape(h // 2, w // 2)
        if (w, h) != (W, H):                             # already reported as a wrong size; the rest is still looked at
            y, u, v = cv2.resize(y, (W, H)), cv2.resize(u, (W // 2, H // 2)), cv2.resize(v, (W // 2, H // 2))
        t = f / fps
        out.frames += 1
        small = cv2.resize(y, (sw, sh), interpolation=cv2.INTER_AREA)
        out.black.append(np.count_nonzero(small < black_luma) >= black_share * small.size)
        up = tuple(i for i, b in enumerate(boxes) if b[0] - 0.1 <= t <= b[1] + 0.1)
        if up not in masks:
            m = np.full((sh, sw), 255, np.uint8)
            for i in up:
                _, _, x0, y0, x1, y1 = boxes[i]
                m[max(0, y0 // SMALL - 1):y1 // SMALL + 2, max(0, x0 // SMALL - 1):x1 // SMALL + 2] = 0
            masks[up] = m
        out.change.append(float(cv2.minMaxLoc(cv2.absdiff(small, prev), masks[up])[1]) if prev is not None else 255.0)
        prev = small
        if f % max(1, round(fps)) == 0:
            hasher.push(len(hasher._codes), np.vstack([small, small[:sh // 2]]) if sh % 2 == 0 else np.vstack([small[:-1], small[:(sh - 1) // 2]]))
        for k in at.get(f, ()):
            out.letters += [read_letters(k, x, (y, u, v)) for x in k.letters]
        if f in keep_set:
            out.kept[f] = y.copy()
        if finder and (f % step == 0 or f in keep_set):
            i420 = np.vstack([cv2.resize(y, (fw, fh), interpolation=cv2.INTER_AREA).reshape(fh, fw),
                              np.concatenate([cv2.resize(u, (fw // 2, fh // 2), interpolation=cv2.INTER_AREA).ravel(), cv2.resize(v, (fw // 2, fh // 2), interpolation=cv2.INTER_AREA).ravel()]).reshape(fh // 2, fw)])
            out.faces.append((f, finder(cv2.cvtColor(i420, cv2.COLOR_YUV2BGR_I420), 1 / fs)))
        # Shake: how far one detailed patch moves from frame to frame, inside one camera set-up.
        r = next((i for i, (a, b) in enumerate(holds) if a <= f < b), -1)
        if r != run:
            run, last_patch = r, None
            corner = None
            if r >= 0:
                p = main_panel(layout_at(plan, t).panels)
                corner = _busiest(y, panel_px(p, W, H), [tuple(b[2:]) for b in boxes if b[0] < holds[r][1] / fps and b[1] > holds[r][0] / fps])   # type: ignore[misc]
        if corner:
            patch = cv2.resize(y[corner[1]:corner[1] + PATCH, corner[0]:corner[0] + PATCH], (PATCH // 2, PATCH // 2), interpolation=cv2.INTER_AREA).astype(np.float32)
            if last_patch is not None:
                (dx, dy), sure = cv2.phaseCorrelate(last_patch, patch, hann)
                if sure > 0.25:
                    out.shake.append((f, 2 * dx, 2 * dy, *corner, run))
            last_patch = patch
    out.video_hash = hasher.result()
    return out


def _steady_runs(plan: EditPlan, fps: float) -> list[tuple[int, int]]:
    """Frame runs of the main panel without a jump: between edit joins, layout changes and hold-to-new-key cuts."""
    tl = Timeline(plan.cuts, plan.fps)
    edges = {0, tl.frames, *(p.f0 for p in tl.pieces)}
    for s in plan.layouts:
        edges.add(tl.frame(s.out_start))
        for a, b in zip((k := main_panel(s.panels).keys), k[1:], strict=False):
            if a.ease == "hold":
                edges.add(tl.frame(b.out_t))
    e = sorted(x for x in edges if 0 <= x <= tl.frames)
    return list(zip(e, e[1:], strict=False))


# ---------------------------------------------------------------- reading the facts
def longest_true(mask: Sequence[bool]) -> tuple[int, int] | None:
    best, a = None, None
    for i, v in enumerate([*mask, False]):
        if v and a is None:
            a = i
        elif not v and a is not None:
            if best is None or i - a > best[1] - best[0]:
                best = (a, i)
            a = None
    return best


def still_runs(change: Sequence[float], eps: float, least: int) -> list[tuple[int, int]]:
    out, a = [], None
    for i, v in enumerate([*change, 255.0]):
        if v <= eps and a is None:
            a = i
        elif v > eps and a is not None:
            if i - a >= least:
                out.append((a - 1, i))                   # the frame before the first repeat belongs to it
            a = None
    return out


def _back_and_forth(steps: np.ndarray) -> float:
    """RMS of how far each step is from the mean of its neighbours, halved. A camera or a head moves smoothly, so the
    steps change slowly; shake, and a crop that can only move in whole pixels, go back and forth."""
    worst = 0.0
    for axis in (0, 1):
        s = steps[:, axis]
        pad = np.pad(s, 1, mode="edge")
        rest = s / 2 - (pad[:-2] + pad[2:]) / 4
        rest = rest[np.abs(rest) < 40]
        if len(rest) < 8 or rest.std() < 1e-3 or np.mean(np.abs(rest) > 0.12) <= 0.3:   # one hop is a cut or a blink
            continue
        if np.corrcoef(rest[:-1], rest[1:])[0, 1] < -0.15:
            worst = max(worst, float(np.sqrt(np.mean(np.clip(rest, -4, 4) ** 2))))
    return worst


def shaky_seconds(shake: Sequence[tuple[int, float, float, int, int, int]], fps: float, over: float) -> list[tuple[float, int, int]]:
    """(px, first index, last index + 1) of one-second windows above ``over``, worst first, without overlaps."""
    win, found = max(8, round(fps)), []
    for a in range(0, len(shake) - 8, max(1, win // 2)):
        b = min(a + win, len(shake))
        if b - a >= 8 and shake[b - 1][0] - shake[a][0] < 1.5 * win and len({x[3:] for x in shake[a:b]}) == 1:
            v = _back_and_forth(np.array([x[1:3] for x in shake[a:b]], float))
            if v > over:
                found.append((v, a, b))
    out: list[tuple[float, int, int]] = []
    for v, a, b in sorted(found, reverse=True):
        if all(b <= c or a >= d for _, c, d in out):
            out.append((v, a, b))
    return out


def moving_seconds(shake: Sequence[tuple[int, float, float, int, int, int]], plan: EditPlan, fps: float) -> list[tuple[int, int]]:
    """Up to two one-second windows of ``shake`` in which the plan moves the camera: slow moves are where steps show."""
    out: list[tuple[int, int]] = []
    win = max(8, round(fps))
    for a in range(0, len(shake) - win, win):
        f = shake[a][0]
        if shake[a][3:] != shake[a + win - 1][3:]:
            continue
        ks = main_panel(layout_at(plan, f / fps).panels).keys
        if crop_at(ks, f / fps) != crop_at(ks, shake[a + win - 1][0] / fps) and all(k.ease != "hold" for k in ks if f / fps <= k.out_t < shake[a + win - 1][0] / fps):
            out.append((a, a + win))
    return out[:: max(1, len(out) // 2)][:2]


def own_shake(path: str, shake: Sequence[tuple[int, float, float, int, int, int]], a: int, b: int, plan: EditPlan, source: Source, letterbox_y: float, threads: int = 2) -> float:
    """Shake of the finished picture against the planned camera path, over the frames of steps a..b.

    Each finished frame is laid over the same patch taken from the source along the planned path. Both hold the same
    picture, so what moves in it (a head, a game, a hand-held camera) does not matter; only a crop that is not where
    it should be does."""
    tl = Timeline(plan.cuts, plan.fps)
    fps = float(tl.fps)
    f0, f1, (cx, cy) = shake[a][0], shake[b - 1][0], shake[a][3:5]
    piece = next((p for p in tl.pieces if p.f0 <= f0 < p.f1), tl.pieces[-1])
    n0 = round((piece.src0 + (f0 - piece.f0) / fps * piece.speed) * fps)
    p = main_panel(layout_at(plan, (f0 + 0.5) / fps).panels)
    hann = cv2.createHanningWindow((PATCH // 2, PATCH // 2), cv2.CV_32F)
    W, H, h = plan.out_width, plan.out_height, source.height // 2 * 2
    secs = (f1 - f0 + 1.5) / fps
    ours = ff.video_frames(path, width=W, height=H, fps=fps, start_s=max(0.0, (f0 - 0.25) / fps), duration_s=secs, threads=threads)
    theirs = ff.video_frames(source.path, width=source.width // 2 * 2, height=h, fps=fps, start_s=max(0.0, (n0 - 0.25) / fps), duration_s=secs, threads=threads)
    off = []
    for i, ((_, y), (_, img)) in enumerate(zip(ours, theirs, strict=False)):
        if f0 + i > f1:
            break
        c = crop_at(p.keys, (f0 + i) / fps)
        x0, y0, w, hh = picture_px(p, c, source, W, H, letterbox_y)
        part = Box(x=c.x + (cx - x0) / w * c.w, y=c.y + (cy - y0) / hh * c.h, w=PATCH / w * c.w, h=PATCH / hh * c.h)
        want = take_crop(img[:h], part, PATCH // 2, PATCH // 2).astype(np.float32)
        real = cv2.resize(y[cy:cy + PATCH, cx:cx + PATCH], (PATCH // 2, PATCH // 2), interpolation=cv2.INTER_AREA).astype(np.float32)
        (dx, dy), sure = cv2.phaseCorrelate(want, real, hann)
        if sure > 0.2 and max(abs(dx), abs(dy)) < 12:
            off.append((2 * dx, 2 * dy))
    ours.close()                                         # type: ignore[attr-defined]
    theirs.close()                                       # type: ignore[attr-defined]
    return _back_and_forth(np.diff(np.array(off), axis=0)) if len(off) >= 9 else 0.0


# ---------------------------------------------------------------- against the source
@dataclass
class Moment:
    frame: int
    likeness: float                                      # correlation with the planned crop at the planned time, 0..1
    late_frames: float | None                            # + the picture shows a later source moment than planned
    clear: float                                         # how sharply one source frame wins over its neighbours
    detail: float | None                                 # fine detail kept, 1 is all of it


@dataclass
class SourceMatch:
    moments: list[Moment]
    frame_ms: float

    def offset_ms(self) -> float | None:
        """Picture time against the plan; + means the picture is ahead of the sound's clock."""
        ok = [m for m in self.moments if m.late_frames is not None and m.clear > 1.9]
        return float(np.median([m.late_frames for m in ok])) * self.frame_ms if len(ok) >= 2 else None


def choose_frames(plan: EditPlan, count: int) -> list[int]:
    """Spread over the clip, away from every kind of jump."""
    tl = Timeline(plan.cuts, plan.fps)
    fps = float(tl.fps)
    edges = sorted({0, tl.frames, *(p.f0 for p in tl.pieces), *(tl.frame(k.out_t) for s in plan.layouts for p in s.panels for k in p.keys), *(tl.frame(s.out_start) for s in plan.layouts)})
    gap = round(0.35 * fps)
    free = [f for f in range(tl.frames) if min(abs(f - e) for e in edges) >= gap] or [tl.frames // 2]
    want = [tl.frames * (k + 0.5) / count for k in range(count)]
    return sorted({min(free, key=lambda f: abs(f - x)) for x in want})


def _hide(shape: tuple[int, int], area: tuple[int, int, int, int], k: float, boxes, t: float) -> np.ndarray:
    m = np.ones(shape, np.uint8)
    for a, b, x0, y0, x1, y1 in boxes:
        if a - 0.1 <= t <= b + 0.1:
            m[max(0, int((y0 - area[1]) * k) - 1):max(0, int((y1 - area[1]) * k) + 2), max(0, int((x0 - area[0]) * k) - 1):max(0, int((x1 - area[0]) * k) + 2)] = 0
    return m


def _likeness(a: np.ndarray, b: np.ndarray, m: np.ndarray) -> float:
    x, y = a[m > 0].astype(np.float32), b[m > 0].astype(np.float32)
    if len(x) < 50:
        return 1.0
    x, y = x - x.mean(), y - y.mean()
    sx, sy = float(np.sqrt((x * x).mean())), float(np.sqrt((y * y).mean()))
    if sx < 2 and sy < 2:
        return 1.0                                       # both flat
    return max(0.0, float((x * y).mean()) / (sx * sy + 1e-6))


def compare_source(kept: dict[int, np.ndarray], plan: EditPlan, source: Source, boxes, letterbox_y: float, *, threads: int = 2, reach: int = 8) -> SourceMatch:
    tl = Timeline(plan.cuts, plan.fps)
    fps = float(tl.fps)
    lw = 640
    lh = round(source.height * lw / source.width / 2) * 2
    out = []
    for f, y in sorted(kept.items()):
        t = f / fps
        piece = next((p for p in tl.pieces if p.f0 <= f < p.f1), tl.pieces[-1])
        n = round((piece.src0 + (f - piece.f0) / fps * piece.speed) * fps)
        first = max(0, n - reach)
        near = [fr[:lh].copy() for _, fr in ff.video_frames(source.path, width=lw, height=lh, fps=fps, start_s=max(0.0, (first - 0.25) / fps), duration_s=(n + reach - first + 1) / fps, threads=threads)]
        if len(near) <= n - first:
            continue
        panels = [(p, crop_at(p.keys, t)) for p in layout_at(plan, t).panels]
        like, miss, area_all = 0.0, np.zeros(len(near)), 0
        for p, crop in panels:
            area = picture_px(p, crop, source, plan.out_width, plan.out_height, letterbox_y)
            k = 270 / max(area[2:])
            pw, ph = max(8, round(area[2] * k)), max(8, round(area[3] * k))
            real = cv2.resize(y[area[1]:area[1] + area[3], area[0]:area[0] + area[2]], (pw, ph), interpolation=cv2.INTER_AREA)
            m = _hide((ph, pw), area, k, boxes, t)
            made = [take_crop(s, crop, pw, ph) for s in near]
            like += _likeness(real, made[n - first], m) * pw * ph
            area_all += pw * ph
            gain = cv2.absdiff(real, made[n - first])[m > 0]
            off = float(np.median(gain)) if len(gain) else 0.0
            for i, s in enumerate(made):
                d = cv2.absdiff(real, s).astype(np.float32) * m
                miss[i] += float(np.sum(np.maximum(d - off, 0) ** 2)) / 100
        late, clear = _best(miss, n - first)
        p, crop = max(panels, key=lambda x: x[0].dest.w * x[0].dest.h * (0.3 if x[0].role == "content" else 1))
        out.append(Moment(f, like / max(1, area_all), late, clear, _detail(y, source, plan, p, crop, n / fps, fps, boxes, t, letterbox_y, threads)))
    return SourceMatch(out, 1000 / fps)


def _best(miss: np.ndarray, at: int) -> tuple[float | None, float]:
    i = int(np.argmin(miss))
    low = miss[i]
    typical = float(np.median(miss))
    if typical <= 1e-6:
        return None, 0.0                                 # nothing moves: any frame fits
    clear = typical / (low + 1e-6)
    x = float(i)
    if 0 < i < len(miss) - 1:
        a, b, c = miss[i - 1], miss[i], miss[i + 1]
        if a + c - 2 * b > 0:
            x += 0.5 * (a - c) / (a + c - 2 * b)
    return x - at, float(min(clear, 99.0))


def _detail(y: np.ndarray, source: Source, plan: EditPlan, p: Panel, crop: Box, src_t: float, fps: float, boxes, t: float, letterbox_y: float, threads: int) -> float | None:
    """Fine detail in the finished panel as a share of what the same crop of the source holds."""
    frame = next(iter(ff.video_frames(source.path, width=source.width // 2 * 2, height=source.height // 2 * 2, fps=fps, start_s=max(0.0, src_t - 0.25 / fps), duration_s=2 / fps, threads=threads)), None)
    if frame is None:
        return None
    area = picture_px(p, crop, source, plan.out_width, plan.out_height, letterbox_y)
    want = take_crop(frame[1][:source.height // 2 * 2], crop, area[2], area[3])
    real = y[area[1]:area[1] + area[3], area[0]:area[0] + area[2]]
    m = _hide(want.shape, area, 1.0, boxes, t)

    def edges(img: np.ndarray) -> np.ndarray:
        g = img.astype(np.float32)
        return g - cv2.GaussianBlur(g, (0, 0), 2.0)

    a, b = edges(want), edges(real)
    size, reach = 96, 8                                  # each block finds its own place: a head that moved a pixel is not blur
    spots = []
    for y0 in range(reach, a.shape[0] - size - reach, size):
        for x0 in range(reach, a.shape[1] - size - reach, size):
            if m[y0 - reach:y0 + size + reach, x0 - reach:x0 + size + reach].all():
                spots.append((float(np.sum(a[y0:y0 + size, x0:x0 + size] ** 2)), y0, x0))
    # Starved encoders drop soft texture (hair, cloth) long before hard edges, so blocks of middling detail tell most.
    soft = sorted(x for x in spots if 1.0 <= x[0] / size ** 2 < 10.0)
    if len(soft) < 3:
        soft = sorted(x for x in spots if x[0] / size ** 2 >= 1.0)
    kept = []
    for power, y0, x0 in soft[:: max(1, -(-len(soft) // 16))]:
        c = cv2.matchTemplate(b[y0 - reach:y0 + size + reach, x0 - reach:x0 + size + reach], a[y0:y0 + size, x0:x0 + size], cv2.TM_CCORR)
        kept.append(float(c.max()) / power)              # the detail that agrees with the source; noise and blocks do not count
    return float(np.clip(np.median(kept), 0, 1.5)) if len(kept) >= 3 else None


# ---------------------------------------------------------------- where things land
def project(face: Box, crop: Box, area: tuple[int, int, int, int]) -> tuple[float, float, float, float]:
    """A source box in output pixels, not clamped: x0, y0, x1, y1."""
    kx, ky = area[2] / crop.w, area[3] / crop.h
    x0, y0 = area[0] + (face.x - crop.x) * kx, area[1] + (face.y - crop.y) * ky
    return x0, y0, x0 + face.w * kx, y0 + face.h * ky


def inside(box: tuple[float, float, float, float], area: tuple[int, int, int, int]) -> float:
    x0, y0, x1, y1 = box
    w = max(0.0, min(x1, area[0] + area[2]) - max(x0, area[0]))
    h = max(0.0, min(y1, area[1] + area[3]) - max(y0, area[1]))
    return w * h / max((x1 - x0) * (y1 - y0), 1e-6)


def screen_ink(source: Source, region: Box, src_t: float, threads: int = 2) -> np.ndarray | None:
    """Where a shared screen has drawing or lettering at a source time: a small map of the whole frame, 1 at edges."""
    w = 960
    h = round(source.height * w / source.width / 2) * 2
    frame = next(iter(ff.video_frames(source.path, width=w, height=h, fps=10, start_s=src_t, duration_s=0.2, threads=threads)), None)
    if frame is None:
        return None
    e = (cv2.morphologyEx(frame[1][:h], cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 28).astype(np.uint8)
    pad = 0.012                                          # a window's own border is not content
    keep = np.zeros_like(e)
    keep[max(0, math.floor((region.y + pad) * h)):math.ceil((region.y + region.h - pad) * h), max(0, math.floor((region.x + pad) * w)):math.ceil((region.x + region.w - pad) * w)] = 1
    return e * keep


def _part(ink: np.ndarray, b: Box) -> np.ndarray:
    h, w = ink.shape
    return ink[max(0, round(b.y * h)):max(0, round((b.y + b.h) * h)), max(0, round(b.x * w)):max(0, round((b.x + b.w) * w))]


def ink_outside(ink: np.ndarray, crop: Box) -> float | None:
    """Share of a shared screen's drawing and lettering that lies outside the crop."""
    total = int(np.count_nonzero(ink))
    return None if total < 200 else 1 - np.count_nonzero(_part(ink, crop)) / total


def ink_under(ink: np.ndarray, crop: Box, area: tuple[int, int, int, int], box: tuple[int, int, int, int]) -> float:
    """How densely the screen itself is written on beneath a block of our lettering (output pixels)."""
    x0, y0, x1, y1 = max(box[0], area[0]), max(box[1], area[1]), min(box[2], area[0] + area[2]), min(box[3], area[1] + area[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    kx, ky = crop.w / area[2], crop.h / area[3]
    part = _part(ink, Box(x=crop.x + (x0 - area[0]) * kx, y=crop.y + (y0 - area[1]) * ky, w=(x1 - x0) * kx, h=(y1 - y0) * ky))
    share = (x1 - x0) * (y1 - y0) / max(1, (box[2] - box[0]) * (box[3] - box[1]))
    return float(part.mean()) * share if part.size else 0.0
