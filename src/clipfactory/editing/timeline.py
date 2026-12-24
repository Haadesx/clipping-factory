"""Kept source pieces on a whole-frame grid, and the map between source and output time.

Every kept piece is a whole number of output frames. Sound and picture have the same length after any number of joins
and cannot drift. ``pieces`` is how the sound is cut. ``shown`` is how the picture is cut: the same, except that a join may
come a few frames earlier or later (``Cut.picture_lead_s``), while each side stays in step with its own sound.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction

from clipfactory.core.models import Cut

STANDARD = [Fraction(24000, 1001), Fraction(24), Fraction(25), Fraction(30000, 1001), Fraction(30),
            Fraction(48), Fraction(50), Fraction(60000, 1001), Fraction(60)]


def rational_fps(fps: float) -> Fraction:
    """The exact rate behind a rounded float (29.97 -> 30000/1001)."""
    best = min(STANDARD, key=lambda f: abs(float(f) - fps))
    return best if abs(float(best) - fps) < 0.02 else Fraction(fps).limit_denominator(1001)


def output_fps(source_fps: float | Fraction, max_fps: float) -> Fraction:
    """Keep the source rate; halve it when the platform's ceiling is lower."""
    if source_fps < 15 or source_fps > 240:
        return Fraction(30)
    f = rational_fps(float(source_fps))
    while float(f) > max_fps + 0.01:
        f /= 2
    return f


@dataclass(frozen=True)
class Piece:
    src0: float
    src1: float
    f0: int                         # first output frame
    f1: int                         # one past the last output frame
    speed: float = 1.0
    cold: bool = False              # a line replayed in front of the clip


class Timeline:
    def __init__(self, cuts: list[Cut], fps: float):
        self.fps = rational_fps(fps)
        self.pieces: list[Piece] = []
        f = 0
        for c in cuts:
            n = round((c.end - c.start) / c.speed * float(self.fps))
            self.pieces.append(Piece(c.start, c.end, f, f + n, c.speed, c.cold))
            f += n
        self.frames = f
        self.shown: list[Piece] = list(self.pieces)
        for k, c in enumerate(cuts):
            n = round(c.picture_lead_s * float(self.fps)) if k else 0
            if not n:
                continue
            s = n / float(self.fps)
            a, b = self.shown[k - 1], self.shown[k]
            self.shown[k - 1] = replace(a, src1=a.src1 - s, f1=a.f1 - n)
            self.shown[k] = replace(b, src0=b.src0 - s, f0=b.f0 - n)

    def t(self, frame: int) -> float:
        return float(frame / self.fps)

    def frame(self, out_t: float) -> int:
        return round(out_t * float(self.fps))

    @property
    def duration(self) -> float:
        return self.t(self.frames)

    def to_out(self, src: float) -> float | None:
        """Output time of a source instant, or None when it was cut away. A cold open plays a line twice: this is its real place."""
        for p in (p for p in self.pieces if not p.cold):
            if p.src0 - 1e-6 <= src <= p.src1 + 1e-6:
                return self.t(p.f0) + (src - p.src0) / p.speed
        return None

    def to_src(self, out_t: float) -> float:
        """The source moment that is on screen."""
        for p in self.shown:
            if out_t < self.t(p.f1) or p is self.shown[-1]:
                return min(p.src1, p.src0 + max(0.0, out_t - self.t(p.f0)) * p.speed)
        raise ValueError("empty timeline")
