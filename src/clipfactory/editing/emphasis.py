"""Which words carry the line. No model: numbers, names, contrast and how loudly it was said."""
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
    ends_sentence,
    is_name,
    is_strong_number,
    low,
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


def score_words(words: Sequence[Word], analysis: Analysis, supplied: Sequence[str] = ()) -> list[float]:
    starts, loud = sentence_starts(words), loudness_z(words, analysis)
    wanted = {low(t) for s in supplied for t in s.split()} - WEAK
    out = []
    for i, w in enumerate(words):
        c = low(w.text)
        s = 0.0
        if c in wanted:
            s += 5.0
        if is_strong_number(w.text):
            s += 3.6
        if c in SCALES or (c in UNITS and i and is_strong_number(words[i - 1].text)):
            s += 1.0
        if is_name(words, i, starts):
            s += 2.2
        if c in CONTRAST:
            s += 2.0
        if c not in WEAK and c not in VAGUE and len(c) >= 4:
            s += 0.4 + min(len(c), 10) * 0.06            # content words win ties over short glue
            if ends_sentence(w.text):
                s += 0.7                                 # English puts the new information last
            s += max(0.0, min(loud[i] - 1.0, 2.0)) * 0.6
        out.append(0.0 if c in WEAK and c not in wanted else round(s, 4))
    return out


def choose(words: Sequence[Word], scores: Sequence[float], cfg: Emphasis) -> list[bool]:
    """Best first, at least ``min_gap_s`` apart; a number takes its unit and a name its other half with it."""
    flags = [False] * len(words)
    b = bonds(words)
    picked: list[float] = []
    for i in sorted(range(len(words)), key=lambda k: (-scores[k], words[k].start)):
        if scores[i] < cfg.min_score or not core(words[i].text):
            break
        if flags[i] or any(abs(words[i].start - t) < cfg.min_gap_s for t in picked):
            continue
        lo, hi = i, i
        while lo > 0 and b[lo - 1]:
            lo -= 1
        while b[hi]:
            hi += 1
        for k in range(lo, hi + 1):
            flags[k] = True
        picked.append(words[i].start)
    return flags
