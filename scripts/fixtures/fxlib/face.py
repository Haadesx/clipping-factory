"""Drawn people. Each head is a shaded height-field (no photo, no real person), pre-rendered per mouth state.

A sprite set holds premultiplied RGBA heads for MOUTHS x BLINKS; per frame we only warp and blend one sprite.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter

W, H = 560, 790                       # sprite canvas; the face is about 330 px wide, 450 px high
CX, CY = 280, 400
MOUTHS = 6                            # 0 closed .. 4 wide open, 5 laughing
FACE_H = 450


@dataclass(frozen=True)
class Look:
    skin: tuple[int, int, int]        # RGB
    hair: tuple[int, int, int]
    style: str = "short"              # short | long | bun | curly | beanie | buzz
    beard: float = 0.0
    glasses: bool = False
    eyes: tuple[int, int, int] = (92, 64, 40)
    jaw: float = 1.0                  # wider > 1
    top: tuple[int, int, int] = (70, 90, 120)
    lips: tuple[int, int, int] = (176, 92, 88)
    seed: int = 1


def _g(x, y, cx, cy, sx, sy):
    return np.exp(-(((x - cx) / sx) ** 2 + ((y - cy) / sy) ** 2))


def _noise(shape, sx, sy, rng):
    n = gaussian_filter(rng.standard_normal(shape), (sy, sx))
    return n / (np.abs(n).max() + 1e-6)


def _smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def render_head(k: Look, mouth: int, blink: int) -> np.ndarray:
    """One RGBA head, float32 0..1, premultiplied."""
    rng = np.random.default_rng(k.seed)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float64)
    x, y = (xx - CX) / 165.0, (yy - CY) / 225.0                # face spans about -1..1 on both axes
    openness = [0.0, 0.25, 0.5, 0.75, 1.0, 0.7][mouth]
    smile = 1.0 if mouth == 5 else 0.25
    drop = 0.055 * openness                                    # jaw drops as the mouth opens
    yj = np.where(y > 0.35, y - drop * _smooth(0.35, 0.95, y), y)
    # outline: cranium circle blending to a narrower jaw
    jaw = 0.80 * k.jaw
    half = np.where(yj < 0, np.sqrt(np.clip(1 - (yj / 1.08) ** 2, 0, 1)) * 0.96,
                    np.sqrt(np.clip(1 - np.clip(yj / 1.03, 0, 2) ** 3.2, 0, 1)) * (0.96 - (0.96 - jaw) * _smooth(0.0, 0.85, yj)))
    inside = np.where(half > 0, half, -1.0) - np.abs(x)
    a_head = _smooth(-0.012, 0.016, inside)
    u = np.clip(np.abs(x) / np.maximum(half, 1e-3), 0, 1)
    z = 0.95 * np.sqrt(np.clip(1 - u ** 2.3, 0, 1)) * np.sqrt(np.clip(1.12 - (yj / 1.12) ** 2, 0.02, 1))
    # features
    z += 0.10 * _g(x, y, 0, -0.30, 0.55, 0.12)                                     # brow
    for s in (-1, 1):
        z -= 0.15 * _g(x, y, s * 0.40, -0.10, 0.20, 0.13)                          # eye sockets
        z += 0.045 * _g(x, y, s * 0.40, -0.09, 0.15, 0.075)                        # eyeball bulge
        z += 0.07 * _g(x, y, s * 0.52, 0.22 - 0.03 * smile, 0.22, 0.17)            # cheeks
        z += 0.06 * _g(x, y, s * 0.105, 0.265, 0.06, 0.05)                         # nostril wings
        z -= 0.03 * smile * _g(x, y, s * (0.40 + 0.02 * smile), 0.40, 0.035, 0.12)  # smile fold
    ridge = np.exp(-(x / (0.07 + 0.05 * _smooth(-0.1, 0.28, y))) ** 2) * _smooth(-0.22, 0.22, y) * (1 - _smooth(0.27, 0.36, y))
    z += 0.21 * ridge + 0.08 * _g(x, y, 0, 0.23, 0.09, 0.075)
    my = 0.53
    mw = 0.30 + 0.05 * smile - 0.05 * openness * (mouth != 5)
    curve = -0.06 * smile * ((x / mw) ** 2 - 0.4)
    up = my + curve - 0.02 - 0.03 * openness
    lo = my + curve + 0.02 + 0.17 * openness
    z += 0.05 * np.exp(-((y - (up - 0.03)) / 0.035) ** 2) * (np.abs(x) < mw * 1.1) * np.cos(np.clip(x / mw, -1, 1) * 1.4)
    z += 0.07 * np.exp(-((y - (lo + 0.03)) / 0.045) ** 2) * (np.abs(x) < mw) * np.cos(np.clip(x / mw, -1, 1) * 1.5)
    z += 0.08 * _g(x, yj, 0, 0.88, 0.20, 0.11) - 0.03 * _g(x, yj, 0, 0.74, 0.22, 0.04)
    z = gaussian_filter(z, 2.2)
    gy, gx = np.gradient(z * 165)
    nrm = np.stack([-gx, -gy, np.ones_like(gx)])
    nrm /= np.linalg.norm(nrm, axis=0)

    def light(d, p=1.0):
        d = np.array(d, float)
        d /= np.linalg.norm(d)
        return np.clip(np.tensordot(d, nrm, 1), 0, 1) ** p

    shade = 0.34 + 0.62 * light((-0.45, -0.5, 0.95)) + 0.16 * light((0.9, -0.1, 0.5))
    skin = np.array(k.skin, float) / 255
    rgb = skin[:, None, None] * shade
    warm = 0.5 * (_g(x, y, -0.5, 0.2, 0.25, 0.2) + _g(x, y, 0.5, 0.2, 0.25, 0.2)) + 0.5 * _g(x, y, 0, 0.24, 0.12, 0.1)
    rgb *= 1 + np.array([0.05, -0.06, -0.07])[:, None, None] * warm
    rgb += 0.10 * light((-0.4, -0.5, 1.1), 40)
    rgb *= 1 + 0.02 * _noise((H, W), 1.2, 1.2, rng)
    rgb *= 1 - 0.55 * _g(np.abs(x), y, 0.055, 0.315, 0.032, 0.018)                 # nostrils

    def blend(mask, col):
        nonlocal rgb
        c = np.asarray(col, float)
        c = c[:, None, None] if c.ndim == 1 else c
        rgb = rgb * (1 - mask) + c * mask

    hair = np.array(k.hair, float) / 255
    # beard sits under the lips
    if k.beard:
        area = _smooth(0.30, 0.48, y + 0.55 * np.clip(np.abs(x) - 0.45, 0, 1)) * (1 - 0.95 * _g(x, y, 0, my, mw * 1.05, 0.085 + 0.1 * openness))
        tex = 0.75 + 0.25 * _noise((H, W), 1.0, 4.0, rng)
        blend(np.clip(area * k.beard * tex, 0, 1), hair[:, None, None] * (0.55 + 0.6 * shade))
    # lips and mouth
    lip = np.array(k.lips, float) / 255
    inx = np.clip(1 - (np.abs(x) / mw) ** 2.2, 0, 1)
    corner = _smooth(0.0, 0.22, inx)
    soft = 0.012
    upper = _smooth(-soft, soft, y - (up - 0.055 * inx * (1 - 0.25 * np.exp(-(x / 0.05) ** 2)))) * (1 - _smooth(-soft, soft, y - (my + curve + 0.01))) * (inx > 0)
    lower = _smooth(-soft, soft, y - (my + curve)) * (1 - _smooth(-soft, soft, y - (lo + 0.065 * inx))) * (inx > 0)
    blend(np.clip(upper, 0, 1) * corner * 0.85, lip[:, None, None] * (0.45 + 0.6 * shade))
    blend(np.clip(lower, 0, 1) * corner * 0.85, lip[:, None, None] * (0.6 + 0.62 * shade))
    if openness > 0:
        top, bot = my + curve - (0.02 + 0.03 * openness) * inx, my + curve + (0.02 + 0.17 * openness) * inx
        hole = _smooth(-0.008, 0.008, y - top) * (1 - _smooth(-0.008, 0.008, y - bot)) * (np.abs(x) < mw * 0.93)
        blend(hole, (0.20, 0.06, 0.06))
        teeth = hole * (1 - _smooth(-0.006, 0.006, y - (top + 0.052 * inx * min(1, openness * 1.6)))) * (np.abs(x) < mw * 0.78)
        blend(teeth, (0.93, 0.91, 0.87))
        tongue = hole * _g(x, y, 0, my + 0.03 + 0.17 * openness, mw * 0.6, 0.055)
        blend(tongue * 0.8, (0.72, 0.32, 0.32))
    else:
        blend(np.exp(-((y - (my + curve + 0.003)) / 0.009) ** 2) * (np.abs(x) < mw) * 0.75, (0.28, 0.10, 0.10))
    # eyes
    squint = 0.45 if mouth == 5 else 0.0
    for s in (-1, 1):
        ex, ey = (x - s * 0.40), (y + 0.10)
        lid = 0.0 if blink else (0.078 * (1 - squint))
        shape = np.clip(1 - (ex / 0.165) ** 2, 0, 1)
        eye = _smooth(0, 0.014, lid * shape ** 0.8 - np.abs(ey + 0.012 * (1 - shape))) if not blink else np.zeros_like(x)
        ball = 0.93 - 0.35 * np.clip(-ey / 0.08, 0, 1)
        blend(eye, np.stack([ball, ball * 0.985, ball * 0.96]))
        r = np.hypot(ex * 165, ey * 225 + 1)
        blend(eye * (1 - _smooth(14.5, 16.5, r)), np.array(k.eyes, float) / 255 * 0.9)
        blend(eye * (1 - _smooth(6.6, 8.2, r)), (0.03, 0.03, 0.04))
        blend(eye * (1 - _smooth(2.4, 4.0, np.hypot(ex * 165 + 4, ey * 225 + 5))), (1, 1, 1))
        lash = np.exp(-((ey + (lid * shape ** 0.8 if not blink else -0.03 * shape)) / 0.014) ** 2) * (np.abs(ex) < 0.18) * (shape > 0.02)
        blend(lash * 0.85, (0.10, 0.07, 0.06))
        crease = np.exp(-((ey + 0.115 * shape ** 0.6 + 0.01) / 0.012) ** 2) * (np.abs(ex) < 0.17) * 0.3
        blend(crease, skin * 0.45)
        by = -0.335 - 0.03 * smile * (mouth == 5) + 0.06 * (np.abs(ex) / 0.24) ** 2 - 0.02 * s * ex
        brow = np.exp(-((y - by) / (0.034 - 0.06 * np.clip(s * ex, 0, 0.24))) ** 2) * (1 - _smooth(0.19, 0.25, np.abs(ex)))
        blend(np.clip(brow * (0.85 + 0.3 * _noise((H, W), 3, 1, rng)), 0, 1) * 0.9, hair * 0.7)

    rgba = np.concatenate([rgb, a_head[None]])

    def over(layer_rgb, mask, behind=False):
        """Composite a layer in front of or behind the head."""
        nonlocal rgba
        c = np.asarray(layer_rgb, float)
        c = np.broadcast_to(c[:, None, None] if c.ndim == 1 else c, rgb.shape)
        if behind:
            a = rgba[3] + mask * (1 - rgba[3])
            col = (rgba[:3] * rgba[3] + c * mask * (1 - rgba[3])) / np.maximum(a, 1e-6)
        else:
            a = mask + rgba[3] * (1 - mask)
            col = (c * mask + rgba[:3] * rgba[3] * (1 - mask)) / np.maximum(a, 1e-6)
        rgba = np.concatenate([col, a[None]])

    # ears, neck
    for s in (-1, 1):
        ear = _smooth(0, 0.12, 1 - np.hypot((x - s * 0.985) / 0.13, (y - 0.02) / 0.24))
        over(skin[:, None, None] * (0.62 + 0.25 * _g(x, y, s * 1.02, 0.0, 0.05, 0.12)), ear, behind=True)
    neck = _smooth(0, 0.05, 0.60 * k.jaw + 0.05 * _smooth(1.1, 1.6, y) - np.abs(x)) * _smooth(0.45, 0.6, y)
    over(skin[:, None, None] * (0.70 - 0.32 * _g(x, y, 0, 0.98, 0.8, 0.20) - 0.12 * _smooth(0, 0.6, x)), neck, behind=True)
    # hair
    strand = 0.75 + 0.35 * _noise((H, W), 2.0, 26.0, rng) + 0.30 * _g(x, y, -0.35, -0.95, 0.5, 0.35)
    hcol = hair[:, None, None] * strand
    skull = lambda sx, sy, oy: 1 - ((np.abs(x) / sx) ** 2.2 + (np.abs(y - oy) / sy) ** 2.2)  # noqa: E731
    line = -0.62 + 0.10 * np.cos(x * 3.0) + 0.03 * _noise((H, W), 9, 2, rng)
    if k.style in ("short", "buzz"):
        cap = _smooth(0, 0.05, skull(1.05, 1.17, -0.02))
        front = 1 - _smooth(-0.03, 0.05, y - (line + 1.1 * np.clip(np.abs(x) - 0.72, 0, 1) * 2.0))
        over(hcol * (1.0 if k.style == "short" else 1.25), cap * front * (1 if k.style == "short" else 0.7))
    elif k.style in ("long", "bun"):
        if k.style == "long":
            back = _smooth(0, 0.06, 1.28 + 0.05 * np.sin(y * 7) - np.abs(x)) * (1 - _smooth(1.25, 1.42, y + 0.1 * np.abs(x))) * _smooth(-0.6, -0.4, y)
            back = np.maximum(back, _smooth(0, 0.05, skull(1.28, 1.24, -0.02)))
            over(hcol * 0.72, back, behind=True)
        else:
            over(hcol * 0.9, _smooth(0, 0.08, 1 - np.hypot(x / 0.42, (y + 1.22) / 0.30)), behind=True)
        cap = _smooth(0, 0.05, skull(1.10, 1.20, -0.02))
        part = -0.70 + 0.62 * np.clip(np.abs(x + 0.18), 0, 2) ** 1.7
        front = 1 - _smooth(-0.03, 0.05, y - part)
        over(hcol, cap * front * (1 - _smooth(0.35, 0.7, y)))
    elif k.style == "curly":
        blob = _noise((H, W), 13, 13, rng)
        cap = _smooth(0, 0.10, skull(1.22, 1.32, -0.06) + 0.28 * blob) * (y > -1.36)
        over(hcol * 0.55, _smooth(0, 0.10, skull(1.20, 1.12, -0.12) + 0.2 * blob), behind=True)
        front = 1 - _smooth(-0.05, 0.06, y - (line + 0.06 * blob + 1.0 * np.clip(np.abs(x) - 0.75, 0, 1) * 1.6))
        over(hair[:, None, None] * (0.75 + 0.55 * blob + 0.2 * _g(x, y, -0.3, -1, 0.6, 0.4)), cap * front)
    elif k.style == "beanie":
        back = _smooth(0, 0.06, 1.17 + 0.03 * np.sin(y * 9) - np.abs(x)) * (1 - _smooth(0.75, 0.95, y)) * _smooth(-0.6, -0.4, y)
        over(hcol * 0.75, back, behind=True)
        knit = 0.86 + 0.14 * np.sin(xx * 0.55) * np.cos(yy * 0.35)
        hat = _smooth(0, 0.04, skull(1.13, 1.28, -0.08)) * (1 - _smooth(-0.02, 0.02, y + 0.52 - 0.06 * x ** 2))
        over(np.array([0.80, 0.33, 0.25])[:, None, None] * knit * (0.7 + 0.4 * _g(x, y, -0.3, -0.9, 0.7, 0.5)), hat)
        rim = _smooth(0, 0.03, 1.10 - np.abs(x)) * np.exp(-((y + 0.56 - 0.06 * x ** 2) / 0.085) ** 6)
        over(np.array([0.93, 0.88, 0.78])[:, None, None] * knit, rim)
        over(np.array([0.93, 0.88, 0.78])[:, None, None] * (0.8 + 0.3 * _noise((H, W), 3, 3, rng)), _smooth(0, 0.1, 1 - np.hypot(x / 0.24, (y + 1.36) / 0.17)))
    if k.glasses:
        for s in (-1, 1):
            d = (np.abs((x - s * 0.40) / 0.265) ** 3 + np.abs((y + 0.09) / 0.175) ** 3) ** (1 / 3)
            over((0.10, 0.09, 0.10), np.exp(-((d - 1) / 0.075) ** 4) * 0.95)
        over((0.10, 0.09, 0.10), np.exp(-((y + 0.14 - 0.3 * x ** 2) / 0.02) ** 4) * (np.abs(x) < 0.145))
    out = np.clip(rgba, 0, 1)
    out[:3] *= out[3]
    return np.moveaxis(out, 0, -1).astype(np.float32)


def blend_premul(roi: np.ndarray, rgb: np.ndarray, inv: np.ndarray) -> None:
    """roi = roi * inv/255 + rgb, all uint8, in place."""
    out = cv2.multiply(np.ascontiguousarray(roi), cv2.merge([inv, inv, inv]), scale=1 / 255)
    roi[:] = cv2.add(out, np.ascontiguousarray(rgb))


class Head:
    """Sprite set at one display scale, plus the per-frame pose."""

    def __init__(self, look: Look, face_px: float):
        self.scale = face_px / FACE_H
        k = min(1.0, self.scale * 1.15)
        self.k = k
        self.sprites = {}
        for m in range(MOUTHS):
            for b in (0, 1):
                s = render_head(look, m, b)
                if k < 1:
                    s = cv2.resize(s, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
                self.sprites[m, b] = (np.clip(cv2.cvtColor(s, cv2.COLOR_RGBA2BGRA), 0, 1) * 255 + 0.5).astype(np.uint8)
        self.w, self.h = int(W * self.scale * 1.16), int(H * self.scale * 1.10)

    def draw(self, img: np.ndarray, cx: float, cy: float, rot: float, mouth: int, blink: int) -> tuple[float, float, float, float]:
        """Blend onto uint8 BGR image with the face centre at (cx, cy); returns the drawn face box in pixels."""
        f = self.scale / self.k
        x0, y0 = int(cx - self.w / 2), int(cy - self.h * 0.505)
        x1, y1 = x0 + self.w, y0 + self.h
        c, s = np.cos(np.radians(rot)) * f, np.sin(np.radians(rot)) * f
        ax, ay = CX * self.k, CY * self.k
        m = np.array([[c, -s, cx - x0 - c * ax + s * ay], [s, c, cy - y0 - s * ax - c * ay]])
        spr = cv2.warpAffine(self.sprites[mouth, blink], m, (self.w, self.h), flags=cv2.INTER_LINEAR)
        X0, Y0, X1, Y1 = max(0, x0), max(0, y0), min(img.shape[1], x1), min(img.shape[0], y1)
        spr = spr[Y0 - y0:Y1 - y0, X0 - x0:X1 - x0]
        blend_premul(img[Y0:Y1, X0:X1], spr[..., :3], 255 - spr[..., 3])
        fw, fh = 330 * self.scale, FACE_H * self.scale
        return cx - fw / 2, cy - fh / 2, fw, fh


def mouth_track(stem: np.ndarray, sr: int, fps: int, n: int, laughs: list[tuple[float, float]], seed: int) -> tuple[np.ndarray, np.ndarray]:
    """Mouth index and blink flag per frame, driven by that speaker's own dry audio."""
    hop = sr // fps
    x = stem[: n * hop]
    x = np.pad(x, (0, n * hop - len(x))).reshape(n, hop)
    e = np.sqrt((x ** 2).mean(1))
    peak = np.maximum(gaussian_filter(e, 20) * 2.2, 0.02)
    lvl = np.clip(e / peak, 0, 1.2)
    lvl = 0.75 * lvl + 0.25 * np.concatenate([[0], lvl[:-1]])
    rng = np.random.default_rng(seed)
    lvl = lvl * rng.uniform(0.8, 1.15, n)
    mouth = np.digitize(lvl, [0.14, 0.38, 0.68, 0.95]).astype(int)
    mouth[e < 0.004] = 0
    for a, b in laughs:
        i, j = int(a * fps), int(b * fps)
        mouth[i:j] = np.where(np.arange(max(0, min(j, n) - i)) % 7 < 5, 5, 4)
    blink = np.zeros(n, int)
    t = rng.integers(20, 90)
    while t < n:
        blink[t:t + 4] = 1
        t += int(rng.integers(55, 160))
    return mouth, blink
