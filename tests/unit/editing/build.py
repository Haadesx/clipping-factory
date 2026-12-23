"""Short builders for plan tests."""
from __future__ import annotations

from clipfactory.core.models import (
    Analysis,
    Box,
    Candidate,
    Region,
    Segment,
    Shot,
    Source,
    SourceUse,
    Track,
    TrackPoint,
    Transcript,
    Word,
)


def say(text: str, start: float = 0.5, rate: float = 0.3, speaker: str | None = None, gaps: dict[int, float] | None = None) -> list[Word]:
    """One word every ``rate`` seconds; ``gaps`` adds silence after a word index."""
    out, t = [], start
    for i, w in enumerate(text.split()):
        out.append(Word(text=w, start=round(t, 3), end=round(t + rate * 0.85, 3), speaker=speaker))
        t += rate + (gaps or {}).get(i, 0.0)
    return out


def tr(words: list[Word]) -> Transcript:
    return Transcript(source_id="s", engine="t", segments=[Segment(id=0, start=words[0].start, end=words[-1].end, text="", words=words)])


def src(dur: float = 60, w: int = 1920, h: int = 1080, fps: float = 30, **kw) -> Source:
    return Source(id="s", path="/nope.mp4", title="t", creator_id="c", acquisition_method="self_made", sha256="0" * 64, duration_s=dur, width=w, height=h, fps=fps, **kw)


def used(**kw) -> SourceUse:
    return SourceUse(id="u", source_id="s", **kw)


def cand(a: float, b: float, **kw) -> Candidate:
    return Candidate(id="c", source_id="s", start=a, end=b, **kw)


def face(id: int, x: float, y: float = 0.25, w: float = 0.1, h: float = 0.3, t0: float = 0, t1: float = 60, speaker: str | None = None, path=None) -> Track:
    pts, t = [], t0
    while t <= t1 + 1e-9:
        px = path(t) if path else x
        pts.append(TrackPoint(t=round(t, 3), box=Box(x=px, y=y, w=w, h=h)))
        t += 0.2
    return Track(id=id, speaker=speaker, points=pts)


def seen(kind: str, cam=None, screen=None, t1: float = 60, **kw) -> Analysis:
    """One classified shot, with the webcam window and the slide beside it as (x, y, w, h)."""
    spots = [("facecam", cam), ("screen" if kind == "screen_share" else "content", screen)]
    return ana(shots=[Shot(start=0, end=t1, kind=kind, confidence=0.9)],
               regions=[Region(start=0, end=t1, kind=k, box=Box(**dict(zip("xywh", b, strict=True))), conf=0.9) for k, b in spots if b], **kw)


def ana(**kw) -> Analysis:
    return Analysis(source_id="s", **kw)
