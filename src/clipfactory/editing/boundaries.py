"""Where the clip starts and ends, and which dead air comes out of the middle.

House rules, each a number in the style's ``tighten`` block:
- the clip opens on a sentence start and closes on a sentence end, with a breath on both sides;
- a pause is shortened, never removed;
- a pause that carries a joke, a question or a short punchline keeps ``dramatic_keep_s``;
- nothing is ever cut inside a word, and sound that is not silence (laughter, action) stays.
"""
from __future__ import annotations

from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from math import ceil, floor

from clipfactory.core.models import Analysis, Candidate, Cut, Word

from .styles import Tighten
from .textrules import STUTTERS, ends_sentence, is_filler, low, sentence_starts

SNAP_BACK_S = 4.0       # house rule: how far to reach back for the start of the sentence
SNAP_FORWARD_S = 4.0    # house rule: how far to run on so the sentence can finish
FLASH_FRAMES = 6        # house rule: a sliver of another shot shorter than this reads as a glitch


@dataclass
class Edit:
    cuts: list[Cut]
    words: list[Word]                       # spoken words that survive, on the source clock
    removed: list[tuple[float, float, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def clean_words(words: Sequence[Word]) -> list[Word]:
    """Sorted, positive length, not overlapping. ASR output breaks all three now and then."""
    out: list[Word] = []
    for w in sorted((w for w in words if w.text.strip()), key=lambda w: (w.start, w.end)):
        start = max(w.start, out[-1].end if out else 0.0)
        if out and w.start < out[-1].end and w.start > out[-1].start + 0.04:
            out[-1] = out[-1].model_copy(update={"end": w.start})
            start = w.start
        out.append(w.model_copy(update={"text": w.text.strip(), "start": start, "end": max(w.end, start + 0.04)}))
    return out


def refine_window(cand: Candidate, words: list[Word], cuts: Sequence[float], duration: float, cfg: Tighten) -> tuple[float, float, int, int, list[str]]:
    """Return (start, end, first word, last word + 1, notes)."""
    notes: list[str] = []
    inside = [i for i, w in enumerate(words) if w.end > cand.start + 0.05 and w.start < cand.end - 0.05]
    if not inside:
        return cand.start, min(cand.end, duration), 0, 0, ["no speech in the window: candidate times kept"]
    i, j = inside[0], inside[-1] + 1
    starts = sentence_starts(words)
    k = i
    while k > 0 and not starts[k]:
        k -= 1
    if not starts[i]:
        ahead = next((n for n in range(i, j) if starts[n]), None)
        if words[i].start - words[k].start <= SNAP_BACK_S:
            notes.append(f"start moved back {words[i].start - words[k].start:.2f}s to the sentence start")
            i = k
        elif ahead is not None and words[ahead].start - words[i].start <= SNAP_FORWARD_S:
            notes.append(f"start moved on {words[ahead].start - words[i].start:.2f}s to the next sentence")
            i = ahead
        else:
            notes.append("start is mid-sentence: no sentence edge near")
    if not ends_sentence(words[j - 1].text):
        n = j
        while n < len(words) and not ends_sentence(words[n - 1].text) and words[n].end - words[j - 1].end <= SNAP_FORWARD_S:
            n += 1
        back = next((m for m in range(j, i, -1) if ends_sentence(words[m - 1].text)), None)
        if ends_sentence(words[n - 1].text):
            notes.append(f"end moved on {words[n - 1].end - words[j - 1].end:.2f}s to finish the sentence")
            j = n
        elif back and words[j - 1].end - words[back - 1].end <= SNAP_FORWARD_S:
            notes.append(f"end moved back {words[j - 1].end - words[back - 1].end:.2f}s to the last full sentence")
            j = back
        else:
            notes.append("end is mid-sentence: no sentence edge near")
    while j - i > 1 and is_filler(words[i].text):
        i += 1
    before = words[i - 1].end if i else 0.0
    after = words[j].start if j < len(words) else duration
    first, last = words[i].start, words[j - 1].end
    start = max(first - cfg.lead_s, (before + first) / 2 if i else 0.0, 0.0)
    end = min(last + cfg.tail_s, (last + after) / 2 if j < len(words) else duration, duration)
    # A picture cut inside the breath would leave a sliver of the neighbouring shot: start or stop on it.
    for c in cuts:
        if start < c <= first:
            start = c
    for c in cuts:
        if last <= c < end:
            end = c
            break
    return start, end, i, j, notes


def _laughs(analysis: Analysis, a: float, b: float) -> bool:
    s = analysis.signal("laughter")
    if not s or not s.values:
        return False
    lo, hi = max(0, floor(a / s.hop_s)), min(len(s.values), ceil(b / s.hop_s) + 1)
    return any(v > 0.5 for v in s.values[lo:hi])


def _silent_share(analysis: Analysis, a: float, b: float) -> float:
    if b <= a:
        return 0.0
    return sum(max(0.0, min(b, y) - max(a, x)) for x, y in analysis.silences) / (b - a)


def _dramatic(words: list[Word], i: int, starts: list[bool]) -> bool:
    """The gap after word i sets something up: a question, or a punchline of four words or fewer."""
    if words[i].text.rstrip("\"'\u201d").endswith("?"):
        return True
    if not ends_sentence(words[i].text) or i + 1 >= len(words):
        return False
    n = 1
    while i + n < len(words) and not ends_sentence(words[i + n].text) and n <= 4:
        n += 1
    return n <= 4


def tighten(words: list[Word], start: float, end: float, analysis: Analysis, cfg: Tighten, fps: Fraction) -> Edit:
    """Shorten dead air and drop fillers. Cuts land on the frame grid and never inside a kept word."""
    f = float(fps)
    lo, hi = max(0, floor(start * f + 1e-6)), ceil(end * f - 1e-6)
    drops: list[tuple[int, int, float, str]] = []        # frame range, seconds saved, reason
    gone: set[int] = set()
    cutset = sorted(analysis.scene_cuts)
    starts = sentence_starts(words)

    def add(a: float, b: float, why: str, idx: Sequence[int] = ()) -> None:
        fa, fb = ceil(a * f - 1e-6), floor(b * f + 1e-6)
        k = bisect_left(cutset, a)                       # a picture cut near an edge: land on it, no sliver
        while k < len(cutset) and cutset[k] <= b:
            c = round(cutset[k] * f)
            if 0 < c - fa <= FLASH_FRAMES:
                fa = c
            elif 0 < fb - c <= FLASH_FRAMES:
                fb = c
            k += 1
        if fb - fa >= 3:
            drops.append((fa, fb, (fb - fa) / f, why))
            gone.update(idx)

    if cfg.enabled and words:
        skip: set[int] = set()
        if cfg.remove_fillers:
            for i, w in enumerate(words):
                prev = words[i - 1].end if i else start
                nxt = words[i + 1].start if i + 1 < len(words) else end
                room = (w.start - prev) + (nxt - w.end)
                stutter = (i + 1 < len(words) and low(w.text) == low(words[i + 1].text) and low(w.text) in STUTTERS
                           and not ends_sentence(w.text))
                # Word times are good to a few hundredths; without air on the sides a cut would clip a neighbour.
                guessed = any(x.timing == "interpolated" for x in words[max(0, i - 1):i + 2])
                if (is_filler(w.text) or stutter) and room >= 0.08 and i + 1 < len(words) and not guessed:
                    before = min(w.start - prev, cfg.keep_gap_s * 0.55)
                    lead = min(nxt - w.end, cfg.keep_gap_s * 0.45)
                    add(prev + max(before, 0.02), nxt - max(lead, 0.02), "filler" if is_filler(w.text) else "stutter", [i])
                    skip.update((i - 1, i))
        for i in range(len(words) - 1):
            if i in skip:
                continue
            a, b = words[i].end, words[i + 1].start
            if b - a <= cfg.max_gap_s:
                continue
            if _laughs(analysis, a - 0.3, b + 0.3):
                continue
            if (analysis.silences or "interpolated" in (words[i].timing, words[i + 1].timing)) and _silent_share(analysis, a, b) < 0.6:
                continue
            keep = cfg.dramatic_keep_s if _dramatic(words, i, starts) else cfg.keep_gap_s
            if b - a - keep >= 0.12:
                add(a + keep * 0.55, b - keep * 0.45, "pause")

    kept: list[tuple[int, int]] = [(lo, hi)]
    removed = []
    min_len = max(1, round(cfg.min_piece_s * f))
    for fa, fb, _, why in sorted(drops, key=lambda d: (d[3] == "pause", -d[2], d[0])):
        n = next((k for k, (x, y) in enumerate(kept) if x <= fa and fb <= y), None)
        # Two joins closer than min_piece_s make a stutter of their own, whatever they save.
        if n is None or fa - kept[n][0] < min_len or kept[n][1] - fb < min_len:
            if why != "pause":
                gone -= {i for i, w in enumerate(words) if w.start * f >= fa - 1 and w.end * f <= fb + 1}
            continue
        x, y = kept[n]
        kept[n:n + 1] = [(x, fa), (fb, y)]
        removed.append((fa / f, fb / f, why))
    left = [w for i, w in enumerate(words) if i not in gone and not is_filler(w.text)]
    why = {b: reason for _, b, reason in removed}
    return Edit([Cut(start=a / f, end=b / f, reason=why.get(a / f)) for a, b in kept], left, sorted(removed))
