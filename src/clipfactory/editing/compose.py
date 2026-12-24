"""Plan geometry -> pixels, one frame at a time, in the planes of the video itself (4:2:0, BT.709, limited range).

ffmpeg's ``crop`` and ``scale`` can only place a window on whole pixels, so a slow push shakes, and its
``perspective`` filter is slow. Here a window that rests on whole source pixels (the planner puts every hold there) is a
plain resize, and any other is an affine sample at the exact position the plan gives for that frame, so going from one to
the other does not show. Measured on slow pushes: docs/EDITING.md, "Camera smoothness".

What the plan leaves free is filled as the style asks: the picture's own edge carried on and darkened (``extend``),
or the style's flat canvas.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import ceil, floor, sqrt

import cv2
import numpy as np

from clipfactory.core.models import Box, EditPlan, LayoutSpan, Panel, Source

from .framing import crop_at
from .styles import Style

INTERP = {"linear": cv2.INTER_LINEAR, "cubic": cv2.INTER_CUBIC, "lanczos": cv2.INTER_LANCZOS4}
Planes = tuple[np.ndarray, np.ndarray, np.ndarray]


def even(v: float) -> int:
    return max(2, int(round(v / 2)) * 2)


def panel_px(d: Box, w: int, h: int) -> tuple[int, int, int, int]:
    """x0, y0, width, height of a panel, all even so that the colour planes line up."""
    x0, y0 = round(d.x * w / 2) * 2, round(d.y * h / 2) * 2
    return x0, y0, even((d.x + d.w) * w) - x0, even((d.y + d.h) * h) - y0


def yuv(hexa: str) -> tuple[int, int, int]:
    """#RRGGBB -> limited range BT.709."""
    r, g, b = (int(hexa.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4))
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return round(16 + 219 * y), round(128 + 224 * (b - y) / 1.8556), round(128 + 224 * (r - y) / 1.5748)


def sample(plane: np.ndarray, sx: float, ox: float, sy: float, oy: float, dw: int, dh: int, flags: int, roam: tuple[int, ...] | None = None) -> np.ndarray:
    """dst(x, y) = src(sx * x + ox, sy * y + oy). Shrinking is filtered first, or small type would sparkle.

    ``roam`` is the part of the plane a move passes through. It is enlarged once per frame on a grid that does not change
    during the move, then read with linear interpolation, which OpenCV computes exactly; its cubic sampler rounds
    positions to 1/32 px and takes four times as long."""
    h, w = plane.shape
    m = max(sx, sy)
    pad = 4 + ceil(m)
    x0, x1 = max(0, floor(ox) - pad), min(w, ceil(ox + sx * dw) + pad)
    y0, y1 = max(0, floor(oy) - pad), min(h, ceil(oy + sy * dh) + pad)
    if roam and m < 0.95 and flags != cv2.INTER_LINEAR:
        x0, y0, x1, y1, gw, gh = roam
        part = cv2.resize(plane[y0:y1, x0:x1], (gw, gh), interpolation=flags)
        kx, ky = gw / (x1 - x0), gh / (y1 - y0)
        at = np.array([[sx * kx, 0, (ox - x0 + 0.5) * kx - 0.5], [0, sy * ky, (oy - y0 + 0.5) * ky - 0.5]], np.float64)
        return cv2.warpAffine(part, at, (dw, dh), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
    part = plane[y0:y1, x0:x1]
    if m > 1.05:
        part = cv2.GaussianBlur(part, (0, 0), 0.40 * sqrt(m * m - 1), borderType=cv2.BORDER_REPLICATE)
    at = np.array([[sx, 0, ox - x0], [0, sy, oy - y0]], np.float64)
    return cv2.warpAffine(part, at, (dw, dh), flags=flags | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)


def window(src: Planes, box: Box, sw: float, sh: float, dw: int, dh: int, flags: int, roam: tuple[int, ...] | None = None) -> Planes:
    """The crop window of a source frame at dw x dh. Colour samples sit on the left of their pixel pair (MPEG-2 siting)."""
    sx, sy = box.w * sw / dw, box.h * sh / dh
    ox, oy = 0.5 * sx + box.x * sw - 0.5, 0.5 * sy + box.y * sh - 0.5
    x, y, w, h = box.x * sw, box.y * sh, box.w * sw, box.h * sh
    if max(abs(v - round(v)) for v in (x, y, w, h)) < 0.02:
        part = src[0][round(y):round(y) + round(h), round(x):round(x) + round(w)]
        luma = cv2.resize(part, (dw, dh), interpolation=cv2.INTER_AREA if max(sx, sy) > 1.05 else flags)
    else:
        luma = sample(src[0], sx, ox, sy, oy, dw, dh, flags, roam)
    u, v = (sample(p, sx, ox / 2, sy, (sy + y - 1) / 2, dw // 2, dh // 2, cv2.INTER_LINEAR) for p in src[1:])   # exact and quick
    return luma, u, v


def smooth(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


@dataclass
class _Band:
    """A free strip above or below a panel, filled from the panel's edge."""
    x0: int
    y0: int
    w: int
    h: int
    up: bool                                             # above the panel
    seam: np.ndarray                                     # weight of the bare edge itself, by distance
    near: np.ndarray                                     # weight of the edge, softened along its length
    keep: np.ndarray                                     # light left, by distance


class Composer:
    def __init__(self, plan: EditPlan, source: Source, style: Style, interp: str = "cubic"):
        self.plan, self.style, self.W, self.H = plan, style, plan.out_width, plan.out_height
        self.sw, self.sh, self.flags = source.width, source.height, INTERP[interp]
        self.unit = min(self.W, self.H) / 1080
        self.canvas = yuv(style.palette.get("canvas", style.palette.get("ink", "#0B0B0F")))
        g = style.framing.grade
        x = np.arange(256, dtype=np.float32)
        self.grade = None
        if (g.contrast, g.saturation, g.warmth) != (1.0, 1.0, 0.0):
            curve = 112 + 112 * np.tanh((x - 112) / 112 * g.contrast * 1.15) / np.tanh(1.15)     # bends at the ends instead of clipping
            line = 112 + (x - 112) * g.contrast
            y = np.clip(0.5 * curve + 0.5 * line, 16, 235)
            u, v = (128 + (x - 128) * g.saturation + k * g.warmth for k in (-34, 26))
            self.grade = [np.clip(np.rint(t), 0, 255).astype(np.uint8) for t in (y, u, v)]
        rng = np.random.default_rng(7)
        self.noise = rng.random((self.H, self.W), dtype=np.float32) - 0.5     # dither, or slow dark gradients show steps
        self._cache: dict[int, tuple] = {}
        self._roam: dict[tuple[int, float], tuple] = {}

    # ---------------------------------------------------------------- set-up of one layout
    def _setup(self, i: int, s: LayoutSpan) -> tuple:
        got = self._cache.get(i)
        if got:
            return got
        W, H = self.W, self.H
        rects = [panel_px(p.dest, W, H) for p in s.panels]
        base = [np.full((H, W), self.canvas[0], np.uint8), np.full((H // 2, W // 2), self.canvas[1], np.uint8), np.full((H // 2, W // 2), self.canvas[2], np.uint8)]
        if "rule" in self.style.palette:                 # squared paper
            step, line = round(54 * self.unit), np.uint8(yuv(self.style.palette["rule"])[0])
            base[0][step // 2::step] = line
            base[0][:, step // 2::step] = line
        fr = self.style.framing
        screens = s.layout in ("stack_screen", "screen")
        bands: list[_Band] = []
        if fr.surround == "extend" and not screens:
            for x0, y0, w, h in rects:
                if w < W * 0.98 and s.layout != "split2":
                    continue
                if y0 > 0 and not any(b[1] < y0 and b[0] < x0 + w and b[0] + b[2] > x0 for b in rects if b[1] != y0):
                    bands.append(self._band(x0, 0, w, y0, True))
                if y0 + h < H and not any(b[1] > y0 and b[0] < x0 + w and b[0] + b[2] > x0 for b in rects if b[1] != y0):
                    bands.append(self._band(x0, y0 + h, w, H - y0 - h, False))
        masks: list[list[tuple] | None] = []
        r = round(fr.corner * self.unit)
        for x0, y0, w, h in rects:
            inset = r and screens and w < W
            masks.append(self._corners(x0, y0, w, h, r) if inset else None)
            if inset:
                self._shadow(base, x0, y0, w, h, r)
        self._cache = {i: (rects, base, bands, masks)}   # layouts come in order: one is enough
        return self._cache[i]

    def _band(self, x0: int, y0: int, w: int, h: int, up: bool) -> _Band:
        d = np.arange(h, dtype=np.float32) + 0.5
        d = d[::-1] if up else d
        u = self.unit
        return _Band(x0, y0, w, h, up, (1 - smooth(d / (30 * u)))[:, None], (1 - smooth(d / (170 * u)))[:, None], (1 - 0.72 * smooth(d / (520 * u)))[:, None])

    @staticmethod
    def _corners(x0: int, y0: int, w: int, h: int, r: int) -> list[tuple]:
        """(slices, slices, alpha) of the rounded corners, for full and half size planes."""
        big = np.zeros((4 * r, 4 * r), np.uint8)
        cv2.circle(big, (4 * r, 4 * r), 4 * r, 255, -1)
        out = []
        for k in (1, 2):
            n = r // k
            a = cv2.resize(big, (n, n), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
            for right in (0, 1):
                for low in (0, 1):
                    m = a[:: -1 if low else 1, :: -1 if right else 1]
                    X, Y = (x0 + w) // k - n if right else x0 // k, (y0 + h) // k - n if low else y0 // k
                    out.append((k, slice(Y, Y + n), slice(X, X + n), m))
        return out

    def _shadow(self, base: list[np.ndarray], x0: int, y0: int, w: int, h: int, r: int) -> None:
        """A sheet lying on the canvas: one soft shadow, a little lower than the sheet."""
        a = np.zeros((self.H, self.W), np.float32)
        cv2.rectangle(a, (x0, y0 + round(10 * self.unit)), (x0 + w, min(self.H, y0 + h + round(10 * self.unit))), 1.0, -1)
        a = cv2.GaussianBlur(a, (0, 0), 16 * self.unit)
        base[0][:] = np.rint(16 + (base[0] - 16.0) * (1 - 0.30 * a) + self.noise * 0.8).astype(np.uint8)

    # ---------------------------------------------------------------- drawing
    def frame(self, f: int, src: Planes) -> list[np.ndarray]:
        """Output frame ``f`` as three planes."""
        t = f / self.plan.fps
        spans = self.plan.layouts
        i = next((k for k, s in enumerate(spans) if t < s.out_end - 0.5 / self.plan.fps), len(spans) - 1)
        s = spans[i]
        rects, base, bands, masks = self._setup(i, s)
        whole = len(rects) == 1 and rects[0] == (0, 0, self.W, self.H) and s.panels[0].fit == "cover"
        out: list[np.ndarray] = [] if whole else [p.copy() for p in base]
        if s.layout in ("stack_screen", "screen") and self.style.framing.surround == "extend":
            self._ambient(out, src, crop_at(next(p for p in s.panels if p.role == "content").keys[:1], 0.0), 0.24 if s.layout == "stack_screen" else 0.15, 0.4)
        for p, rect, mask in zip(s.panels, rects, masks, strict=True):
            pic = self._panel(p, rect, src, t)
            if whole:
                return list(pic)
            x0, y0, w, h = rect
            old = [out[0 if k == 1 else c][ys, xs].copy() for k, ys, xs, _ in mask for c in ((0,) if k == 1 else (1, 2))] if mask else []
            for c, q in enumerate(pic):
                k = 2 if c else 1
                out[c][y0 // k:(y0 + h) // k, x0 // k:(x0 + w) // k] = q
            n = 0
            for k, ys, xs, m in mask or ():
                for c in (0,) if k == 1 else (1, 2):
                    out[c][ys, xs] = np.rint(out[c][ys, xs] * m + old[n] * (1 - m)).astype(np.uint8)
                    n += 1
        for b in bands:
            self._extend(out, b)
        return out

    def _panel(self, p: Panel, rect: tuple[int, int, int, int], src: Planes, t: float) -> Planes:
        _, _, dw, dh = rect
        box = crop_at(p.keys, t)
        if p.fit == "cover":
            pic = window(src, box, self.sw, self.sh, dw, dh, self.flags, self._path(p, t, dw, dh))
            if self.grade and p.role in ("speaker", "group", "facecam"):
                pic = tuple(cv2.LUT(a, g) for a, g in zip(pic, self.grade, strict=True))   # type: ignore[assignment]
            return pic
        cw, ch = box.w * self.sw, box.h * self.sh
        k = min(dw / cw, dh / ch)
        fw, fh = min(even(cw * k), dw), min(even(ch * k), dh)
        top = min(max(round((dh * self.style.framing.letterbox_y - fh / 2) / 2) * 2, 0), dh - fh)
        left = (dw - fw) // 2 // 2 * 2
        out = [np.empty((dh, dw), np.uint8), np.empty((dh // 2, dw // 2), np.uint8), np.empty((dh // 2, dw // 2), np.uint8)]
        self._ambient(out, src, box, 0.40)
        for c, q in enumerate(window(src, box, self.sw, self.sh, fw, fh, self.flags)):
            k2 = 2 if c else 1
            out[c][top // k2:(top + fh) // k2, left // k2:(left + fw) // k2] = q
        return out[0], out[1], out[2]

    def _path(self, p: Panel, t: float, dw: int, dh: int) -> tuple | None:
        """What the current move passes through: x0, y0, x1, y1 in source px, and the size of its enlargement."""
        i = max((n for n, k in enumerate(p.keys) if k.out_t <= t + 1e-6), default=0)
        if p.keys[i].ease == "hold" or i + 1 >= len(p.keys):
            return None
        key = (id(p), p.keys[i].out_t)
        if key not in self._roam:
            a, b = p.keys[i].box, p.keys[i + 1].box
            x0, y0 = max(0, floor(min(a.x, b.x) * self.sw) - 4), max(0, floor(min(a.y, b.y) * self.sh) - 4)
            x1, y1 = min(self.sw, ceil(max(a.x + a.w, b.x + b.w) * self.sw) + 4), min(self.sh, ceil(max(a.y + a.h, b.y + b.h) * self.sh) + 4)
            k = 1.5 * max(dw / (min(a.w, b.w) * self.sw), dh / (min(a.h, b.h) * self.sh))
            self._roam[key] = (x0, y0, x1, y1, min(round((x1 - x0) * k), 4096), min(round((y1 - y0) * k), 4096))
        return self._roam[key]

    def _ambient(self, out: list[np.ndarray], src: Planes, box: Box, light: float, colour: float = 0.75) -> None:
        """Fill with a soft, dark enlargement of the picture itself."""
        dh, dw = out[0].shape
        aspect = dw / dh * self.sh / self.sw             # cover: the part of the box that has the frame's shape
        w, h = min(box.w, box.h * aspect), min(box.h, box.w / aspect)
        b = Box(x=box.x + (box.w - w) / 2, y=box.y + (box.h - h) / 2, w=w, h=h)
        for c, plane in enumerate(src):
            k = 2 if c else 1
            ph, pw = plane.shape
            part = plane[int(b.y * ph):max(int((b.y + b.h) * ph), int(b.y * ph) + 2), int(b.x * pw):max(int((b.x + b.w) * pw), int(b.x * pw) + 2)]
            tiny = cv2.GaussianBlur(cv2.resize(part, (dw // 24, dh // 24), interpolation=cv2.INTER_AREA).astype(np.float32), (0, 0), 3.0)
            tiny = 16 + (tiny - 16) * light if c == 0 else 128 + (tiny - 128) * colour
            big = cv2.resize(tiny, (dw // k, dh // k), interpolation=cv2.INTER_CUBIC)
            cv2.add(big, self.noise[:dh // k, :dw // k], dst=big)
            out[c][:] = cv2.convertScaleAbs(big)

    def _extend(self, out: list[np.ndarray], b: _Band) -> None:
        """Carry the panel's edge on into the free strip: first the edge itself, then a soft mirror of it, going dark.
        Worked out at a quarter of the size, where it is smooth anyway."""
        for c, plane in enumerate(out):
            k = 2 if c else 1
            x0, y0, w, h = b.x0 // k, b.y0 // k, b.w // k, b.h // k
            if h < 1:
                continue
            reach = min(h, plane.shape[0] - h, (24 if b.up else 300) // k)   # never far enough to mirror hair or a face
            strip = plane[y0 + h:y0 + h + reach, x0:x0 + w] if b.up else plane[y0 - reach:y0, x0:x0 + w]
            edge = strip[:3] if b.up else strip[-3:]
            n, m = max(2, w // 4), max(2, h // 4)
            line = cv2.GaussianBlur(cv2.resize(edge, (n, 1), interpolation=cv2.INTER_AREA).astype(np.float32), (0, 0), 1.0)
            wide = cv2.GaussianBlur(line, (0, 0), 16.0 / k)   # small bright things on the edge must not run down as streaks
            tiny = cv2.resize(strip, (max(2, w * k // 24), max(2, reach * k // 24)), interpolation=cv2.INTER_AREA).astype(np.float32)[::-1]
            far = cv2.resize(cv2.GaussianBlur(tiny, (0, 0), 2.5, borderType=cv2.BORDER_REPLICATE), (n, m), interpolation=cv2.INTER_CUBIC)
            at = ((np.arange(m) + 0.5) * h / m).astype(int)
            near, keep = b.near[::k][at], b.keep[::k][at]
            z = far + (wide + (line - wide) * b.seam[::k][at] - far) * near
            z = 16 + (z - 16) * keep if c == 0 else 128 + (z - 128) * (0.45 + 0.55 * keep)
            z = cv2.resize(z, (w, h), interpolation=cv2.INTER_LINEAR)
            cv2.add(z, self.noise[:h, :w], dst=z)
            plane[y0:y0 + h, x0:x0 + w] = cv2.convertScaleAbs(z)


def split_planes(buf: bytes | bytearray | memoryview, w: int, h: int) -> Planes:
    a = np.frombuffer(buf, np.uint8)
    n, c = w * h, (w // 2) * (h // 2)
    return a[:n].reshape(h, w), a[n:n + c].reshape(h // 2, w // 2), a[n + c:n + 2 * c].reshape(h // 2, w // 2)
