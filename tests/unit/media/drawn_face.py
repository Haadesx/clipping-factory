"""A drawn face with a mouth that opens. Not a picture of anyone.

The NASA photo is only ever moved and scaled as a whole: we do not animate a real person's face.
"""
from __future__ import annotations

import cv2
import numpy as np


def draw_face(size: int = 200, mouth: float = 0.0, skin=(150, 180, 224), hair=(40, 50, 70), seed: int = 0) -> np.ndarray:
    """BGR plus alpha, ``size`` px tall. ``mouth`` is 0 (closed) to 1 (wide open)."""
    s = 2                                                 # draw at twice the size, then shrink, for smooth edges
    n = size * s
    img = np.zeros((n, n, 3), np.float32)
    alpha = np.zeros((n, n), np.float32)
    c = n // 2

    def ell(cx, cy, rx, ry, color, a0=0, a1=360, th=-1, blur=0, strength=1.0):
        nonlocal img
        m = np.zeros((n, n), np.float32)
        cv2.ellipse(m, (int(cx), int(cy)), (int(rx), int(ry)), 0, a0, a1, 1.0, th, cv2.LINE_AA)
        if blur:
            m = cv2.GaussianBlur(m, (0, 0), blur)
        m = (m * strength)[..., None]
        img = img * (1 - m) + np.array(color, np.float32) * m

    u = n / 200
    dark = tuple(v * 0.62 for v in skin)
    ell(c, 88 * u, 66 * u, 76 * u, hair)
    cv2.ellipse(alpha, (c, int(88 * u)), (int(66 * u), int(76 * u)), 0, 0, 360, 1.0, -1)
    cv2.ellipse(alpha, (c, int(105 * u)), (int(56 * u), int((74 + 8 * mouth) * u)), 0, 0, 360, 1.0, -1)
    ell(c, 105 * u, 55 * u, (72 + 8 * mouth) * u, skin)
    ell(c - 40 * u, 118 * u, 18 * u, 45 * u, dark, blur=9 * u, strength=0.5)       # cheek shading
    ell(c + 40 * u, 118 * u, 18 * u, 45 * u, dark, blur=9 * u, strength=0.5)
    ell(c, 50 * u, 52 * u, 22 * u, hair, 180, 360)
    for sx in (-1, 1):
        x = c + sx * 23 * u
        ell(x, 92 * u, 14 * u, 10 * u, dark, blur=4 * u, strength=0.7)
        ell(x, 93 * u, 10 * u, 5.5 * u, (238, 238, 238))
        ell(x, 93 * u, 4.6 * u, 5 * u, (60, 45, 35))
        ell(x, 93 * u, 2 * u, 2.2 * u, (5, 5, 5))
        ell(x, 89.5 * u, 11 * u, 4 * u, (35, 35, 45), 190, 350, int(2.2 * u))
        ell(x, 80 * u, 14 * u, 5 * u, hair, 200, 340, int(4 * u), blur=u)
    ell(c, 112 * u, 6 * u, 16 * u, tuple(min(255, v * 1.12) for v in skin), blur=3 * u, strength=0.8)
    ell(c - 6 * u, 124 * u, 5 * u, 3 * u, dark, blur=1.5 * u)
    ell(c + 6 * u, 124 * u, 5 * u, 3 * u, dark, blur=1.5 * u)
    ell(c, 131 * u, 8 * u, 3 * u, dark, blur=2 * u, strength=0.6)
    open_u = 13 * mouth
    ell(c, (146 + open_u / 2) * u, 20 * u, (5.5 + open_u) * u, (95, 90, 190))      # lips
    if mouth > 0.05:
        ell(c, (146 + open_u / 2) * u, 15 * u, max(1, open_u) * u, (30, 20, 60))
    else:
        ell(c, 146 * u, 17 * u, 1.2 * u, (50, 40, 110))
    out = np.dstack([img, cv2.GaussianBlur(alpha, (0, 0), 1.2 * u)[..., None] * 255])
    return cv2.resize(out, (size, size), interpolation=cv2.INTER_AREA)


def paste(frame: np.ndarray, face: np.ndarray, x: float, y: float) -> None:
    """Blend a BGRA picture with its top-left at (x, y), sub-pixel, clipped at the frame edge."""
    h, w = face.shape[:2]
    x0, y0 = int(np.floor(x)), int(np.floor(y))
    pre = np.zeros((h + 1, w + 1, 4), np.float32)
    pre[:h, :w] = face
    pre[..., :3] *= pre[..., 3:] / 255
    pre = cv2.warpAffine(pre, np.float32([[1, 0, x - x0], [0, 1, y - y0]]), (w + 1, h + 1))
    a0, b0 = max(0, -y0), max(0, -x0)
    a1, b1 = min(h + 1, frame.shape[0] - y0), min(w + 1, frame.shape[1] - x0)
    if a1 <= a0 or b1 <= b0:
        return
    part, there = pre[a0:a1, b0:b1], frame[y0 + a0:y0 + a1, x0 + b0:x0 + b1]
    there[:] = np.clip(there * (1 - part[..., 3:] / 255) + part[..., :3], 0, 255).astype(np.uint8)
