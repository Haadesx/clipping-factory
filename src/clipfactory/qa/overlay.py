"""What the plan says is written on the picture, as pixels to look for in the finished file.

The plan's ASS script is drawn twice at the frames we want to test: once as it is, on black, to learn the value
each lettering pixel must have, and once with only the letter shapes, one colour channel per kind of text, to learn
where the letters are. The finished file is then asked, pixel by pixel, whether they are there.
"""
from __future__ import annotations

import re
import shutil
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from ..core.models import EditPlan
from ..editing import ass
from ..editing.captions import PlacedPage, anchor_at, place
from ..editing.styles import Profile, Style
from ..editing.timeline import rational_fps
from ..media import ffmpeg as ff

GROUPS = ("caption", "title", "label")                   # red, green, blue in the letter drawing
_PAINT = {"caption": "0000FF", "title": "00FF00", "label": "FF0000"}   # ASS writes blue first
_COLOUR = re.compile(r"\\([1-4]?)c&H[0-9A-Fa-f]+&")
_POINTS = 900


@dataclass
class Letters:
    """One kind of text in one frame: where its pixels are and what they should be."""
    group: str
    box: tuple[int, int, int, int]                       # x0, y0, x1, y1 of the ink
    ys: np.ndarray
    xs: np.ndarray
    want: np.ndarray                                     # luma
    word: np.ndarray                                     # index into the page's words; -1 for other text
    ring_ys: np.ndarray
    ring_xs: np.ndarray
    ring_word: np.ndarray


@dataclass
class Look:
    """A frame to be tested, with the caption page that should be up."""
    frame: int
    page: int | None
    when: str                                            # early | middle | late
    letters: list[Letters] = field(default_factory=list)


def group_of(layer: int) -> str:
    return "caption" if layer == 20 else "label" if layer == 41 else "title"


def letter_events(events: Sequence[str]) -> list[str]:
    """Only the visible letters: no shapes, outlines, shadows or halos, painted in the colour of their kind."""
    out = []
    for e in events:
        head, tags, text = re.match(r"(Dialogue: [^{]*)\{(.*?)\}(.*)$", e, re.S).groups()   # type: ignore[union-attr]
        layer = int(re.match(r"Dialogue: (\d+)", head)[1])   # type: ignore[index]
        if r"\p4" in tags or (layer != 20 and r"\bord0" not in tags) or r"\blur" in tags:
            continue
        paint = _PAINT[group_of(layer)]
        tags = _COLOUR.sub(lambda m, paint=paint: rf"\{m[1]}c&H{'000000' if m[1] in ('3', '4') else paint}&", tags)
        tags = re.sub(r"\\bord[\d.]+", r"\\bord0", tags)
        out.append(f"{head}{{{tags}}}{text}")
    return out


def _draw(script: ass.Script, events: list[str], frames: Sequence[int], fps, fmt: str, fonts: Path, work: Path, threads: int) -> np.ndarray:
    kept, script.events = script.events, events
    f = work / f"{fmt}.ass"
    f.write_text(script.render(), encoding="utf-8")
    script.events = kept
    pick = "+".join(f"eq(n,{k})" for k in frames)
    w, h = script.w, script.h
    chain = f"select='{pick}',format={fmt},ass=filename='{f}':fontsdir='{fonts}'" + (",extractplanes=y" if fmt == "yuv420p" else ",format=rgb24")
    deep = 1 if fmt == "yuv420p" else 3
    size = w * h * deep
    args = ["-f", "lavfi", "-threads", str(threads), "-i", f"color=c=black:s={w}x{h}:r={fps.numerator}/{fps.denominator}:d={(max(frames) + 2) / float(fps):.4f}",
            "-vf", chain, "-fps_mode", "passthrough", "-f", "rawvideo", "-"]
    for buf in ff.stream(args, size, what="caption drawing"):
        if len(buf) == size:
            yield np.frombuffer(buf, np.uint8).reshape((h, w) if deep == 1 else (h, w, 3))


def _pick(ys: np.ndarray, xs: np.ndarray, n: int) -> np.ndarray:
    return np.arange(len(ys)) if len(ys) <= n else np.linspace(0, len(ys) - 1, n).astype(int)


def _words_at(placed: PlacedPage | None, ys: np.ndarray, xs: np.ndarray) -> np.ndarray:
    out = np.full(len(ys), -1)
    for i, p in enumerate(placed.words if placed else ()):
        hit = (np.abs(xs - p.cx) <= p.width / 2 + 0.1 * p.em) & (ys <= p.baseline + 0.4 * p.em) & (ys >= p.baseline - p.em)
        out[hit & (out < 0)] = i
    return out


def _lines_at(solid: np.ndarray, *rows: np.ndarray) -> list[np.ndarray]:
    """Which line of a title or label each pixel row belongs to: two lines may have opposite colours."""
    full = np.flatnonzero(np.diff(np.concatenate([[0], solid.any(axis=1).astype(np.int8), [0]])))
    mids = (full[::2] + full[1::2]) / 2
    return [np.abs(r[:, None] - mids[None]).argmin(axis=1) if len(mids) else np.full(len(r), -1) for r in rows]


def draw(plan: EditPlan, style: Style, profile: Profile, looks: Sequence[Look], *, threads: int = 2) -> list[Look]:
    """Fill in ``letters`` for every look."""
    looks = sorted(looks, key=lambda x: x.frame)
    if not looks:
        return []
    fps, script = rational_fps(plan.fps), ass.build(plan, style, profile)
    frames = sorted({k.frame for k in looks})
    pages = [place(p, style, profile, anchor_at(plan, style, p)) for p in plan.captions]
    by_frame: dict[int, list[Look]] = {}
    for k in looks:
        by_frame.setdefault(k.frame, []).append(k)
    with tempfile.TemporaryDirectory(prefix="cf-qa-") as d:
        work = Path(d)
        fonts = work / "fonts"
        fonts.mkdir()
        for f in script.used.values():
            shutil.copy(f.path, fonts / Path(f.file).name)
        real = _draw(script, script.events, frames, fps, "yuv420p", fonts, work, threads)
        ink = _draw(script, letter_events(script.events), frames, fps, "gbrp", fonts, work, threads)
        for frame, luma, rgb in zip(frames, real, ink, strict=True):
            for look in by_frame[frame]:
                look.letters = [x for c, g in enumerate(GROUPS) if (x := _letters(g, rgb[:, :, c], luma, pages[look.page] if look.page is not None and g == "caption" else None))]
    return looks


def _letters(group: str, alpha: np.ndarray, luma: np.ndarray, placed: PlacedPage | None) -> Letters | None:
    x, y, w, h = cv2.boundingRect((alpha > 128).view(np.uint8))
    if not w:
        return None
    pad = 14
    y0, x0 = max(0, y - pad), max(0, x - pad)
    a = alpha[y0:y + h + pad, x0:x + w + pad]
    solid = (a >= 250).view(np.uint8)
    core = cv2.erode(solid, np.ones((3, 3), np.uint8))   # chroma and ringing blur the very edge
    ys, xs = np.nonzero(core if np.count_nonzero(core) > 200 else solid)
    if len(ys) < 40:
        return None
    k = _pick(ys, xs, _POINTS)
    ys, xs = ys[k] + y0, xs[k] + x0
    some = (a > 12).view(np.uint8)
    oval = lambda n: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (n, n))  # noqa: E731
    ry, rx = np.nonzero(cv2.dilate(some, oval(15)) & ~cv2.dilate(some, oval(5)) & 1)
    k = _pick(ry, rx, _POINTS)
    ry, rx = ry[k] + y0, rx[k] + x0
    mine, near = (_words_at(placed, ys, xs), _words_at(placed, ry, rx)) if group == "caption" else _lines_at(solid, ys - y0, ry - y0)
    return Letters(group, (x, y, x + w, y + h), ys, xs, luma[ys, xs].astype(np.int16), mine, ry, rx, near)


def plan_looks(plan: EditPlan, fps: float, total: int, most: int) -> list[Look]:
    """Early, middle and late in each page, and through the time a label or title is up."""
    pages = range(len(plan.captions))
    if len(pages) > most:
        pages = sorted({round(i * (len(plan.captions) - 1) / (most - 1)) for i in range(most)})   # type: ignore[assignment]
    out: list[Look] = []

    def put(frame: float, page: int | None, when: str) -> None:
        f = min(max(0, round(frame)), total - 1)
        if not any(k.frame == f and k.page == page for k in out):
            out.append(Look(f, page, when))

    for i in pages:
        a, b = plan.captions[i].out_start * fps, plan.captions[i].out_end * fps
        put(min(a + max(2, 0.14 * fps), (a + b) / 2), i, "early")
        if b - a > 0.9 * fps:
            put((a + b) / 2, i, "middle")
        put(max(b - max(2, 0.1 * fps), (a + b) / 2), i, "late")
    for o in plan.overlays:
        if o.kind in ("text", "disclosure"):
            n = max(3, round((o.out_end - o.out_start) / 1.5)) if o.kind == "disclosure" else 3
            for j in range(n):
                t = o.out_start + (o.out_end - o.out_start) * (j + 0.5) / n
                put(t * fps, next((i for i, p in enumerate(plan.captions) if p.out_start <= t < p.out_end), None), "middle")
    return out
