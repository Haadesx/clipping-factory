"""The selector of last resort: windows that start and end on whole sentences, ranked by what can be measured.

It knows nothing about meaning. It exists so that the pipeline finishes with no model and no other selector; everything
it returns is marked ``degraded``.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from clipfactory.core.ids import content_hash
from clipfactory.core.models import Analysis, Candidate, ScorePart, Source, Transcript

METHOD = "windows"
MIN_S, WANT_S, MAX_S = 18.0, 36.0, 58.0                  # house rule
WHY = "chosen by the built-in rules, which do not understand what is said"
_LEANS = re.compile(r"(?i)^(and|but|so|because|or|then|also|he|she|they|it|that|this|those|these|which|yeah|yes|no|right|okay|ok|well|exactly|mm|uh|um)\b")
_FACT = re.compile(r"(?i)\d|\b(never|always|nobody|everybody|worst|best|secret|mistake|problem|wrong|why|how|truth|actually|first|only)\b")
_WEIGHTS = {"opening": 0.30, "content": 0.25, "energy": 0.20, "laughter": 0.10, "length": 0.15}


@dataclass(frozen=True)
class Sentence:
    id: int
    start: float
    end: float
    text: str


def sentences(transcript: Transcript) -> list[Sentence]:
    rows: dict[int, list] = {}
    for n, s in enumerate(transcript.segments):
        rows.setdefault(s.sentence_id if s.sentence_id is not None else -1 - n, []).append(s)
    return sorted((Sentence(k, v[0].start, v[-1].end, " ".join(s.text.strip() for s in v)) for k, v in rows.items() if v[-1].end > v[0].start), key=lambda s: s.start)


def _mean(analysis: Analysis, name: str, a: float, b: float) -> float | None:
    s = analysis.signal(name)
    x = s.values[int(a / s.hop_s):max(int(a / s.hop_s) + 1, int(b / s.hop_s))] if s else []
    return float(np.clip(np.mean(x), 0, 1)) if len(x) else None


def _score(parts: dict[str, float | None]) -> float:
    known = {k: v for k, v in parts.items() if v is not None}
    return sum(_WEIGHTS[k] * v for k, v in known.items()) / sum(_WEIGHTS[k] for k in known)


def _candidate(source: Source, a: float, b: float, parts: dict[str, float | None], transcript: Transcript, hook: str | None) -> Candidate:
    c = Candidate(id="cand_" + content_hash([source.sha256, round(a, 2), round(b, 2), METHOD])[:16], source_id=source.id, start=a, end=b, method=METHOD,
                  score=round(_score(parts), 4), degraded=[WHY], title=hook,
                  parts=[ScorePart(name=k, value=None if v is None else round(v, 4), weight=_WEIGHTS[k], source="deterministic") for k, v in parts.items()])
    return c.with_bounds(a, b, transcript)


def _title(text: str) -> str | None:
    """The first sentence, when it is short enough to be read as a title."""
    text = " ".join(text.split()).rstrip(".,;: ")
    return text if 2 <= len(text.split()) <= 9 else None


def select(transcript: Transcript, analysis: Analysis, source: Source, k: int = 3) -> list[Candidate]:
    rows = sentences(transcript)
    found = _spoken(rows, transcript, analysis, source) if rows else []
    if not found:
        found = _silent(transcript, analysis, source)
    found.sort(key=lambda c: (-c.score, c.start))
    kept: list[Candidate] = []
    for c in found:
        if all(min(c.end, o.end) - max(c.start, o.start) <= 0 for o in kept):
            kept.append(c.model_copy(update={"ranks": {METHOD: len(kept) + 1}}))
        if len(kept) == k:
            break
    return kept


def _spoken(rows: Sequence[Sentence], transcript: Transcript, analysis: Analysis, source: Source) -> list[Candidate]:
    out = []
    for i, first in enumerate(rows):
        best = None
        for j in range(i, len(rows)):
            length = rows[j].end - first.start
            if length > MAX_S:
                break
            if j > i and rows[j].start - rows[j - 1].end > 4.0:   # a long silence is another topic
                break
            pause = rows[j + 1].start - rows[j].end if j + 1 < len(rows) else 2.0
            fit = 1 - abs(length - WANT_S) / WANT_S + min(pause, 1.0) * 0.3
            if length >= MIN_S and (best is None or fit > best[0]):
                best = (fit, j)
        if best is None:
            continue
        j = best[1]
        a, b = max(0.0, first.start - 0.05), min(source.duration_s, rows[j].end + 0.25)
        text = " ".join(r.text for r in rows[i:j + 1])
        opening = 0.15 if _LEANS.match(first.text) else 1.0 if first.text.rstrip().endswith("?") else 0.75 if _FACT.search(first.text) else 0.5
        parts = {"opening": opening, "content": min(1.0, len(_FACT.findall(text)) / max(4.0, (b - a) / 5)), "energy": _mean(analysis, "energy", a, b),
                 "laughter": _mean(analysis, "laughter", a, b), "length": max(0.0, 1 - abs(b - a - WANT_S) / WANT_S)}
        out.append(_candidate(source, a, b, parts, transcript, _title(first.text)))
    return out


def _silent(transcript: Transcript, analysis: Analysis, source: Source) -> list[Candidate]:
    """No speech: even windows that start at a camera cut when one is near, ranked by movement and sound."""
    total, size = source.duration_s, min(30.0, source.duration_s)
    out, at = [], 0.0
    while at + min(size, 5.0) <= total + 1e-6:
        near = [c for c in analysis.camera_cuts if abs(c - at) < 3 and c + size <= total]
        a = min(near, key=lambda c: abs(c - at)) if near else at
        b = min(a + size, total)
        if b - a < 3 and out:
            break
        parts = {"energy": _mean(analysis, "energy", a, b), "content": _mean(analysis, "motion", a, b), "length": 1.0}
        out.append(_candidate(source, a, b, parts, transcript, None))
        at += size
    return out
