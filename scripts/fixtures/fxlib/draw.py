"""Painting helpers: text, gradients, bodies, alpha layers."""
from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .face import blend_premul

FONTS = {
    "bold": ["Inter-Bold", "LiberationSans-Bold", "DejaVuSans-Bold"],
    "regular": ["Inter-Regular", "LiberationSans-Regular", "DejaVuSans"],
    "mono": ["DejaVuSansMono", "LiberationMono-Regular"],
}


@lru_cache(maxsize=64)
def font(kind: str, size: int):
    for name in FONTS[kind]:
        try:
            return ImageFont.truetype(name + ".ttf", size)
        except OSError:
            continue
    return ImageFont.load_default(size)


class Text:
    """Draws text on a uint8 BGR array through one PIL round trip."""

    def __init__(self, img: np.ndarray):
        self.img = img
        self.pil = Image.fromarray(img[..., ::-1])
        self.d = ImageDraw.Draw(self.pil)

    def put(self, xy, s, size=40, color=(255, 255, 255), kind="bold", anchor="la"):
        self.d.text(xy, s, font=font(kind, size), fill=tuple(color), anchor=anchor)
        return self

    def done(self) -> None:
        self.img[:] = np.asarray(self.pil)[..., ::-1]


@lru_cache(maxsize=512)
def text_sprite(s: str, size: int, color: tuple, kind: str = "bold") -> tuple[np.ndarray, np.ndarray]:
    """(premultiplied BGR float32, inverse alpha) for text that changes often."""
    f = font(kind, size)
    x0, y0, x1, y1 = f.getbbox(s)
    im = Image.new("L", (int(x1) + 6, int(y1) + 6), 0)
    ImageDraw.Draw(im).text((2, 2), s, font=f, fill=255)
    a = np.asarray(im, np.float32)[..., None] / 255
    return a * np.array(color[::-1], np.float32), 1 - a


def stamp(img: np.ndarray, spr: tuple[np.ndarray, np.ndarray], x: int, y: int) -> None:
    rgb, inv = spr
    h, w = rgb.shape[:2]
    X0, Y0, X1, Y1 = max(0, x), max(0, y), min(img.shape[1], x + w), min(img.shape[0], y + h)
    if X1 <= X0 or Y1 <= Y0:
        return
    sl = (slice(Y0 - y, Y1 - y), slice(X0 - x, X1 - x))
    roi = img[Y0:Y1, X0:X1]
    roi[:] = (roi * inv[sl] + rgb[sl]).astype(np.uint8)


def vgrad(w, h, top, bot) -> np.ndarray:
    t = np.linspace(0, 1, h)[:, None, None]
    c = np.array(top[::-1], float) * (1 - t) + np.array(bot[::-1], float) * t
    return np.broadcast_to(c, (h, w, 3)).astype(np.uint8).copy()


def glow(img, cx, cy, r, color, amount=0.6) -> None:
    yy, xx = np.ogrid[0:img.shape[0], 0:img.shape[1]]
    m = np.exp(-((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * r * r))[..., None] * amount
    img[:] = np.clip(img + m * np.array(color[::-1], float), 0, 255).astype(np.uint8)


class Layer:
    """A full-frame foreground with alpha, blended only where asked."""

    def __init__(self, w, h):
        self.rgb = np.zeros((h, w, 3), np.uint8)
        self.a = np.zeros((h, w), np.float32)

    def paint(self, mask: np.ndarray, color, shade: np.ndarray | None = None) -> None:
        """mask float 0..1 full frame, colour RGB."""
        c = np.array(color[::-1], np.float32)
        col = np.broadcast_to(c, self.rgb.shape) if shade is None else c * shade[..., None]
        m = mask[..., None]
        a = np.maximum(self.a, 1e-6)[..., None]
        out = m + a * (1 - m)
        self.rgb = np.clip((col * m + self.rgb * a * (1 - m)) / out, 0, 255).astype(np.uint8)
        self.a = (mask + self.a * (1 - mask)).astype(np.float32)

    def bake(self) -> None:
        a3 = self.a[..., None]
        self.pre = np.clip(self.rgb * a3 + 0.5, 0, 255).astype(np.uint8)
        self.inv = np.clip(255 * (1 - self.a) + 0.5, 0, 255).astype(np.uint8)

    def blend(self, img, box=None) -> None:
        """Blend the layer (or just ``box``) over img. The layer must not be painted on afterwards."""
        if not hasattr(self, "inv"):
            self.bake()
        x0, y0, x1, y1 = box or (0, 0, img.shape[1], img.shape[0])
        x0, y0, x1, y1 = max(0, int(x0)), max(0, int(y0)), min(img.shape[1], int(x1)), min(img.shape[0], int(y1))
        if x1 <= x0 or y1 <= y0:
            return
        rows = np.flatnonzero(self.inv[y0:y1, x0:x1].min(axis=1) < 255)
        if not len(rows):
            return
        y1, y0 = y0 + int(rows[-1]) + 1, y0 + int(rows[0])
        blend_premul(img[y0:y1, x0:x1], self.pre[y0:y1, x0:x1], self.inv[y0:y1, x0:x1])


def poly_mask(w, h, pts, soft=1.2) -> np.ndarray:
    m = np.zeros((h, w), np.uint8)
    cv2.fillPoly(m, [np.round(np.array(pts) * 16).astype(np.int32)], 255, cv2.LINE_AA, 4)
    m = m.astype(np.float32) / 255
    return cv2.GaussianBlur(m, (0, 0), soft) if soft else m


def body(layer: Layer, cx: float, neck_y: float, s: float, color) -> None:
    """Shoulders, chest and a collar. ``s`` = face height in px."""
    h, w = layer.a.shape
    sh = 1.02 * s
    left = [(-0.24, 0.0), (-0.36, 0.10), (-0.70, 0.22), (-0.94, 0.42), (-1.04, 0.80), (-1.10, 1.6), (-1.12, 4.0)]
    pts = [(cx + a * sh, neck_y + b * sh) for a, b in left]
    pts += [(cx - a * sh, neck_y + b * sh) for a, b in reversed(left)]
    pts.append((cx, neck_y + 0.20 * sh))
    m = poly_mask(w, h, pts, 1.6)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u = (xx - cx) / (1.1 * sh)
    v = (yy - neck_y) / (2.5 * sh)
    shade = 0.98 - 0.42 * np.clip(u + 0.25, -1, 1) ** 2 - 0.25 * np.clip(v, 0, 1)
    for a in (-0.62, 0.62):                                    # arm seam
        shade -= 0.16 * np.exp(-((u - a - 0.06 * v) / 0.018) ** 2) * (v > 0.17)
    shade -= 0.10 * np.exp(-((u - 0.02) / 0.012) ** 2) * (v > 0.09)
    layer.paint(m, color, shade)
    col = [(cx + a * sh, neck_y + b * sh) for a, b in ((-0.25, -0.02), (-0.37, 0.12), (0, 0.33), (0.37, 0.12), (0.25, -0.02), (0, 0.21))]
    layer.paint(poly_mask(w, h, col, 1.0), [c * 0.72 for c in color])


def mic(layer: Layer, x: float, y: float, s: float, side: int) -> None:
    """A desk microphone on a boom arm; (x, y) is the head of the mic."""
    h, w = layer.a.shape
    m = np.zeros((h, w), np.uint8)
    p = lambda a, b: (int(x + side * a * s), int(y + b * s))  # noqa: E731
    cv2.line(m, p(0.18, 0.06), p(1.05, 0.55), 255, max(2, int(0.045 * s)), cv2.LINE_AA)
    cv2.line(m, p(1.05, 0.55), p(0.85, 2.6), 255, max(2, int(0.05 * s)), cv2.LINE_AA)
    layer.paint(m.astype(np.float32) / 255, (52, 52, 58))
    m[:] = 0
    cv2.ellipse(m, (int(x), int(y)), (int(0.19 * s), int(0.115 * s)), side * 28, 0, 360, 255, -1, cv2.LINE_AA)
    yy = np.mgrid[0:h, 0:w][0]
    layer.paint(m.astype(np.float32) / 255, (74, 74, 82), 1.15 - 0.5 * np.clip((yy - y) / (0.12 * s), -1, 1))


def pose(t: np.ndarray, seed: int, talk: np.ndarray) -> np.ndarray:
    """Head motion per frame: columns dx, dy (fractions of face height) and rotation in degrees."""
    rng = np.random.default_rng(seed)
    f = rng.uniform(0.07, 0.55, (3, 4))
    ph = rng.uniform(0, 6.28, (3, 4))
    base = np.sin(2 * np.pi * t[:, None, None] * f + ph).mean(-1)
    k = np.convolve(talk, np.ones(9) / 9, "same")
    nod = np.sin(2 * np.pi * 1.7 * t + rng.uniform(0, 6)) * k
    return np.stack([0.06 * base[:, 0], 0.028 * base[:, 1] + 0.014 * nod, 4.2 * base[:, 2] + 0.8 * nod], 1)
