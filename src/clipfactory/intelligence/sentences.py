"""Numbered sentences: the only units a model may point at, and the windows it reads them in."""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from math import ceil, floor, log, sqrt

from ..core.models import Analysis, SignalSeries, Transcript, Word

MIN_WORDS = 3                                            # a shorter piece joins the sentence of the same speaker before it
_END = re.compile(r"[.!?\u2026\u3002\uff01\uff1f][\"')\]\u201d]*$")
_ABBREVIATION = re.compile(r"\b(mr|mrs|ms|dr|st|vs|e\.g|i\.e)\.$", re.I)
STOP = frozenset("""a about after again all also am an and any are as at back be because been before being but by came can come could did do does
doing don done down even every few for from get gets getting go goes going gonna gone good got had has have he her here hers him his how i if in
into is it its just know let like little ll look made make many maybe me mean more most much my no not now of off oh ok okay on one only or other
our out over own put re really right s said same say says see she should so some something still such t take than that the their them then there
these they thing things think this those though through time to too two um uh up us ve very want was way we well went were what when where which
while who why will with would yeah yes yet you your d m""".split())


@dataclass(frozen=True)
class Sentence:
    sid: int                                             # position in this list; what the prompt shows
    start: float
    end: float
    text: str
    speaker: str | None
    words: tuple[Word, ...]
    finished: bool                                       # ends with a full stop, question or exclamation mark

    @property
    def duration(self) -> float:
        return self.end - self.start


def _finished(text: str) -> bool:
    return bool(_END.search(text)) and not _ABBREVIATION.search(text)


def split(transcript: Transcript, *, max_gap_s: float = 1.2, max_s: float = 14.0) -> list[Sentence]:
    """Sentences in time order. Works for any segmentation: one segment a sentence, a phrase or a whole turn."""
    runs: list[list[Word]] = []
    for w in sorted((w for w in transcript.words if w.text.strip()), key=lambda w: (w.start, w.end)):
        last = runs[-1][-1] if runs else None
        if last is None or _finished(last.text) or w.speaker != last.speaker or w.start - last.end > max_gap_s \
                or last.end - runs[-1][0].start > max_s:
            runs.append([w])
        else:
            runs[-1].append(w)
    joined: list[list[Word]] = []
    for r in runs:
        near = joined and joined[-1][-1].speaker == r[0].speaker and r[0].start - joined[-1][-1].end < 0.6
        if near and (len(r) < MIN_WORDS or len(joined[-1]) < MIN_WORDS) and r[-1].end - joined[-1][0].start <= max_s:
            joined[-1] += r
        else:
            joined.append(list(r))
    return [Sentence(i, r[0].start, max(w.end for w in r), " ".join(w.text.strip() for w in r), r[0].speaker, tuple(r),
                     _finished(r[-1].text)) for i, r in enumerate(joined)]


@dataclass(frozen=True)
class Window:
    index: int
    sentences: tuple[Sentence, ...]


def windows(sentences: Sequence[Sentence], *, max_sentences: int = 60, max_s: float = 570.0, overlap_s: float = 75.0) -> list[Window]:
    """Stretches of at most ``max_s`` and ``max_sentences``. Each begins ``overlap_s`` before the last one ended, so a
    moment that long is whole in at least one of them."""
    out: list[Window] = []
    i, n = 0, len(sentences)
    while i < n:
        j = i + 1
        while j < n and j - i < max_sentences and sentences[j].end - sentences[i].start <= max_s:
            j += 1
        out.append(Window(len(out), tuple(sentences[i:j])))
        if j >= n:
            break
        k = j
        while k > i + max(1, (j - i) // 2) and sentences[j - 1].end - sentences[k - 1].start <= overlap_s:
            k -= 1
        i = k
    return out


def stamp(t: float) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02d}"


def cues(s: Sentence, after: Sentence | None, analysis: Analysis | None, *, laugh: float = 0.5, pause_s: float = 1.5) -> list[str]:
    """What was heard around a sentence and a transcript does not show. Both are heuristics; the prompt says so."""
    if analysis is None:
        return []
    out = []
    gap_end = min(after.start if after else s.end + 3, s.end + 3)
    laughter = peak(analysis.signal("laughter"), max(s.end - 0.5, s.start), max(gap_end, s.end + 0.5))
    if laughter is not None and laughter > laugh:
        out.append("laughter or crowd noise")
    if after and after.start - s.end >= pause_s:
        out.append(f"{after.start - s.end:.0f} s without speech")
    return out


def numbered(sentences: Sequence[Sentence], analysis: Analysis | None = None, following: Sentence | None = None) -> str:
    """``[12] 3:41 S1: text {laughter or crowd noise}``, one line a sentence."""
    out = []
    for s, after in zip(sentences, [*sentences[1:], following], strict=True):
        heard = cues(s, after, analysis)
        out.append(f"[{s.sid}] {stamp(s.start)} {s.speaker + ': ' if s.speaker else ''}{s.text}{' {' + '; '.join(heard) + '}' if heard else ''}")
    return "\n".join(out)


# ---------------------------------------------------------------- signals over a stretch of time
def values(series: SignalSeries | None, start: float, end: float) -> list[float]:
    if series is None or not series.values or end <= start:
        return []
    lo, hi = max(0, floor(start / series.hop_s)), min(len(series.values), ceil(end / series.hop_s))
    return series.values[lo:hi]


def mean(series: SignalSeries | None, start: float, end: float) -> float | None:
    v = values(series, start, end)
    return sum(v) / len(v) if v else None


def peak(series: SignalSeries | None, start: float, end: float) -> float | None:
    v = values(series, start, end)
    return max(v) if v else None


# ---------------------------------------------------------------- words as content
def tokens(text: str) -> list[str]:
    """Lower-case content words, plural endings removed."""
    out = []
    for w in re.findall(r"[^\W_]+(?:'[^\W_]+)?", text.lower().replace("\u2019", "'")):
        w = w.split("'")[0]
        if len(w) > 2 and w not in STOP:
            out.append(w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w)
    return out


class Lexicon:
    """How rare each word is inside this recording, counted over blocks of sentences."""

    def __init__(self, sentences: Sequence[Sentence], block: int = 6) -> None:
        self.bags = [Counter(tokens(s.text)) for s in sentences]
        blocks = [set().union(*(b.keys() for b in self.bags[i:i + block])) for i in range(0, len(self.bags), block)]
        seen = Counter(w for b in blocks for w in b)
        self.idf = {w: log((1 + len(blocks)) / (0.5 + n)) for w, n in seen.items()}

    def vector(self, first: int, last: int) -> dict[str, float]:
        bag: Counter[str] = Counter()
        for b in self.bags[max(0, first):last + 1]:
            bag.update(b)
        return {w: (1 + log(n)) * self.idf[w] for w, n in bag.items()}

    def similarity(self, a: tuple[int, int], b: tuple[int, int]) -> float | None:
        """Cosine of two ranges of sentences; None when one holds no content words."""
        return cosine(self.vector(*a), self.vector(*b))


def cosine(x: dict[str, float], y: dict[str, float]) -> float | None:
    nx, ny = (sqrt(sum(v * v for v in d.values())) for d in (x, y))
    if not nx or not ny:
        return None
    return min(1.0, sum(v * y[w] for w, v in x.items() if w in y) / (nx * ny))
