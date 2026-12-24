"""Which word carries the line. No model: a number, a name or the word the line turns on, one to a sentence, or none."""
from __future__ import annotations

from collections.abc import Sequence
from statistics import median

from clipfactory.core.models import Analysis, Word

from .styles import Emphasis
from .textrules import (
    CONTRAST,
    SCALES,
    UNITS,
    VAGUE,
    WEAK,
    bonds,
    core,
    ends_clause,
    ends_sentence,
    is_name,
    is_number,
    is_strong_number,
    low,
    same_figure,
    sentence_starts,
)

LOUDNESS_NAMES = ("loudness", "loudness_db", "rms_db", "rms", "energy")


def loudness_z(words: Sequence[Word], analysis: Analysis) -> list[float]:
    sig = next((s for n in LOUDNESS_NAMES if (s := analysis.signal(n)) and s.values), None)
    if not sig:
        return [0.0] * len(words)
    peaks = []
    for w in words:
        a, b = int(w.start / sig.hop_s), int(w.end / sig.hop_s) + 1
        peaks.append(max(sig.values[a:b], default=min(sig.values)))
    mid = median(peaks) if peaks else 0.0
    mad = median(abs(p - mid) for p in peaks) * 1.4826 if peaks else 0.0
    return [(p - mid) / mad if mad > 1e-6 else 0.0 for p in peaks]


def contrast_words(words: Sequence[Word], starts: Sequence[bool]) -> set[int]:
    """The word a line turns on: a word of extremes, or the X of "X, not Y" and "not Y, X" inside one sentence."""
    out = {i for i, w in enumerate(words) if low(w.text) in CONTRAST}
    for i, w in enumerate(words):
        if low(w.text) != "not" or starts[i] or not ends_clause(words[i - 1].text):
            continue
        k = i - 1                                        # "in twos, not in tens"
        if low(words[k].text) not in WEAK and low(words[k].text) not in VAGUE:
            out.add(k)
    return out


def score_words(words: Sequence[Word], analysis: Analysis, supplied: Sequence[str] = ()) -> list[float]:
    """Zero for every word that is not a number, a name, the contrast word or one that was asked for."""
    starts, loud = sentence_starts(words), loudness_z(words, analysis)
    turn = contrast_words(words, starts)
    wanted = {low(t) for s in supplied for t in s.split()} - WEAK
    out = []
    for i, w in enumerate(words):
        c = low(w.text)
        s = 0.0
        if c in wanted:
            s += 6.0
        if is_strong_number(w.text) or (is_number(w.text) and c not in {"one", "zero"} and i + 1 < len(words) and low(words[i + 1].text) in UNITS):
            s += 3.6 + (0.6 if i + 1 < len(words) and low(words[i + 1].text) in UNITS else 0.0)
        elif c in SCALES or (c in UNITS and i and is_strong_number(words[i - 1].text)):
            s += 3.0
        elif i in turn:
            s += 2.6
        elif is_name(words, i, starts) and not _called(words, i, starts):
            s += 2.2
        if s:
            s += max(0.0, min(loud[i] - 0.5, 2.0)) * 0.4 + (0.4 if ends_sentence(w.text) else 0.0)   # English puts the news last
        out.append(0.0 if c in WEAK and c not in wanted else round(s, 4))
    return out


def _called(words: Sequence[Word], i: int, starts: Sequence[bool]) -> bool:
    """"Oh, Theo." calls somebody; it does not tell us anything."""
    return ends_sentence(words[i].text) and bool(i) and ends_clause(words[i - 1].text)


def choose(words: Sequence[Word], scores: Sequence[float], cfg: Emphasis) -> list[bool]:
    """At most one emphasis in a sentence, and never the same word twice unless it is a number. A number takes its unit
    and a name its other half with it. ``min_gap_s`` keeps two short sentences from both shouting."""
    flags = [False] * len(words)
    b = [x or same_figure(words, i) for i, x in enumerate(bonds(words))]
    sentence, n = [], -1
    for s in sentence_starts(words):
        n += s
        sentence.append(n)
    picked: list[float] = []
    done: set[int] = set()
    said: set[str] = set()
    for i in sorted(range(len(words)), key=lambda k: (-scores[k], words[k].start)):
        c = low(words[i].text)
        if scores[i] < cfg.min_score or not core(words[i].text):
            break
        if sentence[i] in done or (c in said and not is_strong_number(words[i].text)) or any(abs(words[i].start - t) < cfg.min_gap_s for t in picked):
            continue
        lo, hi = i, i
        while lo > 0 and b[lo - 1]:
            lo -= 1
        while b[hi]:
            hi += 1
        for k in range(lo, hi + 1):
            flags[k] = True
        picked.append(words[i].start)
        done.add(sentence[i])
        said.add(c)
    return flags
