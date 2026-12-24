"""Where the clip starts and ends, and which dead air comes out of the middle.

House rules, each a number in the style's ``tighten`` block:
- the clip opens on a sentence start and closes on a sentence end, with a breath on both sides;
- a pause is shortened, never removed;
- a pause that carries a joke, a question or a short punchline keeps ``dramatic_keep_s``;
- nothing is ever cut inside a word, and sound that is not silence (laughter, action) stays;
- a laugh after the last line is part of the joke: the clip runs on through it, up to ``REACTION_TAIL_S``;
- when two people talk at once, one of them is captioned: whoever has the longer line.
"""
from __future__ import annotations

from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from math import ceil, floor

from clipfactory.core.models import COLD_OPEN as COLD
from clipfactory.core.models import Analysis, Candidate, Cut, Word

from .styles import Tighten
from .textrules import STUTTERS, VAGUE, WEAK, ends_sentence, is_filler, low, sentence_starts

SNAP_BACK_S = 4.0       # house rule: how far to reach back for the start of the sentence
SNAP_FORWARD_S = 4.0    # house rule: how far to run on so the sentence can finish
REACTION_TAIL_S = 2.2   # house rule: how long a reaction after the last word may run
REACTION_MIN_S = 0.6    # house rule: shorter sounds are breaths and chair creaks
LEANS = {"it", "that", "this", "these", "those", "and", "but", "so", "or", "because", "he", "she", "they", "then", "which", "it's", "that's", "he's", "she's", "they're",
         "there", "there's", "here", "yes", "no", "not"}
L_LEAD_S = 0.1          # house rule: at a join inside one shot the picture changes three frames (at 30) before the sound
J_LEAD_S = 0.25         # house rule: at a join to another camera the next voice is heard this much before it is seen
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
        if out and out[-1].speaker != w.speaker and w.start < out[-1].end:
            out.append(w.model_copy(update={"text": w.text.strip(), "end": max(w.end, w.start + 0.04)}))
            continue                                     # two people at once: both times are true
        start = max(w.start, out[-1].end if out else 0.0)
        if out and w.start < out[-1].end and w.start > out[-1].start + 0.04:
            out[-1] = out[-1].model_copy(update={"end": w.start})
            start = w.start
        out.append(w.model_copy(update={"text": w.text.strip(), "start": start, "end": max(w.end, start + 0.04)}))
    return out


def lead_voice(words: Sequence[Word]) -> tuple[list[Word], list[Word]]:
    """(captioned words, words spoken underneath). Lines that overlap would otherwise be shuffled into each other."""
    lines: list[list[Word]] = []
    last: dict[str | None, list[Word]] = {}
    for w in words:
        ln = last.get(w.speaker)
        if ln and w.start - ln[-1].end < 0.6 and not (ends_sentence(ln[-1].text) and any(x is not ln and x[-1].start > ln[0].start and x[-1].end <= w.start for x in lines[-3:])):
            ln.append(w)
        else:
            ln = last[w.speaker] = [w]
            lines.append(ln)
    under: set[int] = set()
    for i, a in enumerate(lines):
        for b in lines[i + 1:i + 6]:
            if a[0].speaker == b[0].speaker or min(a[-1].end, b[-1].end) - max(a[0].start, b[0].start) < 0.12:
                continue
            x, y = (a, b) if len(a) >= len(b) else (b, a)
            if id(x) not in under:
                under.add(id(y))
    top = sorted((w for ln in lines if id(ln) not in under for w in ln), key=lambda w: w.start)
    low_ = [w for ln in lines if id(ln) in under for w in ln]
    return [w for k, w in enumerate(top) if not k or w.start >= top[k - 1].start], low_


def reactions(words: Sequence[Word], analysis: Analysis, a: float, b: float) -> list[tuple[float, float]]:
    """Sound between ``a`` and ``b`` that nobody's words explain: a laugh, a gasp, a crowd. Needs measured silences."""
    out: list[tuple[float, float]] = []
    edges = [(a, a), *((w.start, w.end) for w in words if w.end > a and w.start < b), (b, b)]
    end = a
    for x, y in edges:
        if x - end >= REACTION_MIN_S:
            spans = [(end + 0.06, x)]
            for p, q in analysis.silences:
                spans = [(max(u, lo), min(v, hi)) for u, v in spans for lo, hi in ((u, p), (q, v)) if min(v, hi) - max(u, lo) > 0.02]
            out += [(u, v) for u, v in spans if v - u >= REACTION_MIN_S and (analysis.silences or _laughs(analysis, u, v))]
        end = max(end, y)
    return out


def refine_window(cand: Candidate, words: list[Word], cuts: Sequence[float], duration: float, cfg: Tighten,
                  analysis: Analysis | None = None) -> tuple[float, float, int, int, list[str]]:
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
    if analysis:
        laugh = next(((x, y) for x, y in reactions([], analysis, last, min(after, last + REACTION_TAIL_S + 0.4)) if x - last < 0.5), None)
        if laugh:
            end = max(end, min(laugh[1] + 0.15, last + REACTION_TAIL_S, after - 0.05, duration))
            notes.append(f"end held {end - last:.2f}s after the last word for the reaction")
    # A picture cut inside the breath would leave a sliver of the neighbouring shot: start or stop on it.
    for c in cuts:
        if start < c <= first:
            start = c
    for c in cuts:
        if last <= c < end:
            end = c
            break
    return start, end, i, j, notes


def split_edits(cuts: Sequence[Cut], spoken: Sequence[Word], analysis: Analysis, fps: Fraction) -> list[Cut]:
    """Let picture and sound change a few frames apart where a pause was shortened, as an editor would.

    Inside one shot the picture goes first, into the breath before the next word: the jump then hides in the pause and does
    not land on the change of room tone. To another camera, when somebody else speaks next, the voice goes first. Both only
    where the borrowed frames show nobody talking and no picture cut; everywhere else the join stays straight."""
    f, out = float(fps), list(cuts)
    starts, ends = [w.start for w in spoken], [w.end for w in spoken]

    def quiet(a: float, b: float) -> bool:
        return not any(w.start < b - 0.01 and w.end > a + 0.01 for w in spoken)

    for k in range(1, len(out)):
        a, b = out[k - 1], out[k]
        if b.reason != "pause" or a.cold or a.speed != 1.0 or b.speed != 1.0 or b.start <= a.end:
            continue
        if not [c for c in analysis.scene_cuts if a.end - 1e-3 <= c <= b.start + 1e-3]:
            lead = round(L_LEAD_S * f) / f
            if b.start - lead >= a.end and quiet(b.start - lead, b.start):
                out[k] = b.model_copy(update={"picture_lead_s": round(lead, 5)})
            continue
        first = next((c for c in analysis.camera_cuts if c > a.end), b.start)
        i, j = bisect_left(ends, a.end + 0.02) - 1, bisect_left(starts, b.start - 0.02)
        new_voice = 0 <= i and j < len(spoken) and spoken[i].speaker != spoken[j].speaker
        late = round(J_LEAD_S * f) / f
        if new_voice and a.end + late <= first - 1 / f and quiet(a.end, a.end + late) and b.start + late < b.end - 0.5:
            out[k] = b.model_copy(update={"picture_lead_s": round(-late, 5)})
    return out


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


def cold_open(cand: Candidate, words: Sequence[Word], start: float, cfg: Tighten, fps: Fraction,
              under: Sequence[Word] = ()) -> tuple[Cut, list[Word]] | None:
    """A line of the pay-off to put in front of the clip, or None, which is the usual answer.

    House rules: the line is a whole sentence of ``cold_open_s`` or less and four words or more; it comes at least ten seconds
    in; it is about something the clip has named, does not lean on something said before (no "it", "that", "but") and does not repeat the opening; and it is never the punchline of a joke or the
    end of a sad story, because hearing those first takes them away."""
    if cfg.cold_open_s <= 0 or cand.payoff_start is None or cand.payoff_end is None or (cand.category or "") in {"humor", "emotional"}:
        return None
    f = float(fps)
    best: tuple[float, list[Word]] | None = None
    sent: list[Word] = []
    starts = sentence_starts(words)
    plain = lambda ws: {low(x.text) for x in ws} - WEAK - VAGUE  # noqa: E731
    opening = plain([w for w in words if w.start < start + 5])
    subject = {low(t) for t in f"{cand.hook or ''} {cand.title or ''}".split()} | plain([w for w in words if w.start < cand.payoff_start])
    for k, w in enumerate(words):
        sent = [w] if starts[k] else [*sent, w]
        if not ends_sentence(w.text) or not starts[k - len(sent) + 1]:
            continue
        a, b = sent[0].start, sent[-1].end
        if a < cand.payoff_start - 0.05 or b > cand.payoff_end + 0.05 or b - a > cfg.cold_open_s - 0.3 or a - start < 10 or len(sent) < 4:
            continue
        t = [low(x.text) for x in sent]
        if t[0] in LEANS or w.text.endswith("?") or any(x in {"it", "that", "this", "them", "those", "he", "she", "they"} for x in t):
            continue
        said = plain(sent)
        if not said & subject or len(said & opening) >= 0.5 * len(said):
            continue                                     # about nothing we know, or the same thing the clip opens with
        before = words[k - len(sent)].end if k >= len(sent) else 0.0
        after = words[k + 1].start if k + 1 < len(words) else b + 1
        if a - before < 0.03 or after - b < 0.03 or any(w.start < a - 0.02 < w.end or w.start < b + 0.02 < w.end for w in under):
            continue                                     # no clean place to cut the sound
        score = len(sent) + (3 if w.text.endswith("!") else 0)
        if best is None or score > best[0]:
            best = (score, sent)
    if best is None:
        return None
    s = best[1]
    k = next(i for i, w in enumerate(words) if w is s[0])
    before = words[k - 1].end if k else 0.0
    after = words[k + len(s)].start if k + len(s) < len(words) else s[-1].end + 0.3
    f0, f1 = floor(max(s[0].start - 0.08, (before + s[0].start) / 2) * f), ceil(min(s[-1].end + 0.25, (s[-1].end + after) / 2) * f)
    return Cut(start=f0 / f, end=f1 / f, reason=COLD), list(s)


def tighten(words: list[Word], start: float, end: float, analysis: Analysis, cfg: Tighten, fps: Fraction, under: Sequence[Word] = (),
            payoff: float | None = None, keep_ranges: Sequence[tuple[float, float]] = ()) -> Edit:
    """Shorten dead air and drop fillers. Cuts land on the frame grid and never inside a kept word, nor one in ``under``,
    nor in one of ``keep_ranges``."""
    f = float(fps)
    lo, hi = max(0, floor(start * f + 1e-6)), ceil(end * f - 1e-6)
    drops: list[tuple[int, int, float, str]] = []        # frame range, seconds saved, reason
    gone: set[int] = set()
    cutset = sorted(analysis.scene_cuts)
    starts = sentence_starts(words)

    def add(a: float, b: float, why: str, idx: Sequence[int] = ()) -> None:
        if any(w.start < b and w.end > a for w in under) or any(x < b and y > a for x, y in keep_ranges):
            return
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
            before_payoff = payoff is not None and abs(b - payoff) < 0.12
            keep = cfg.dramatic_keep_s if before_payoff or _dramatic(words, i, starts) else cfg.keep_gap_s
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
