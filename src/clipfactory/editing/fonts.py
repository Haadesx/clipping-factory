"""Text measurement that agrees with libass to the pixel.

libass scales a font so that OS/2 winAscent + winDescent equals the ASS font size. With that
known we can place each word ourselves, which is what lets a word pop without its neighbours moving.
"""
from __future__ import annotations

import struct
from functools import lru_cache

from PIL import ImageFont

from .styles import Font


@lru_cache(maxsize=64)
def metrics(path: str) -> tuple[int, int, int]:
    """(units per em, winAscent, winDescent)"""
    with open(path, "rb") as f:
        d = f.read()
    tables = {}
    for i in range(struct.unpack(">H", d[4:6])[0]):
        tag, _, off, _ = struct.unpack(">4sIII", d[12 + 16 * i:28 + 16 * i])
        tables[tag] = off
    upem = struct.unpack(">H", d[tables[b"head"] + 18:tables[b"head"] + 20])[0]
    asc, desc = struct.unpack(">HH", d[tables[b"OS/2"] + 74:tables[b"OS/2"] + 78])
    return upem, asc, desc


@lru_cache(maxsize=64)
def _face(path: str) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, 1000)


@lru_cache(maxsize=65536)
def _advance(path: str, text: str) -> float:
    return _face(path).getlength(text) / 1000


def width(font: Font, text: str, em: float, tracking: float = 0.0) -> float:
    return _advance(str(font.path), text) * em + tracking * em * len(text)


@lru_cache(maxsize=64)
def _cap(path: str) -> float:
    return -_face(path).getbbox("H", anchor="ls")[1] / 1000


def cap_height(font: Font, em: float) -> float:
    return _cap(str(font.path)) * em


def ass_size(font: Font, em: float) -> float:
    u, a, d = metrics(str(font.path))
    return em * (a + d) / u


def box_centre_from_baseline(font: Font, em: float, baseline: float) -> float:
    """y of the centre of libass's line box (what \\an5 positions) for a given baseline."""
    u, a, d = metrics(str(font.path))
    return baseline - em * a / u + em * (a + d) / u / 2
