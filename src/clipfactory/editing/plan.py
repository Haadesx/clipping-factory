"""build_plan: everything the renderer needs, decided once and reproducibly."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence

from clipfactory.core.models import (
    Analysis,
    Box,
    Candidate,
    CaptionWord,
    EditPlan,
    Overlay,
    Source,
    Transcript,
)

from . import fonts
from .boundaries import clean_words, refine_window, tighten
from .captions import paginate
from .emphasis import choose, score_words
from .framing import Camera, shots, turns, zoom_steps
from .styles import Profile, Style, load_profile, load_style
from .textrules import core, ends_sentence, low
from .timeline import Timeline, output_fps

HOOK_READ_S = 0.30           # seconds per word, as in the BBC subtitle guidance quoted in RETENTION-TARGETS
HOOK_SETTLE_S = 0.7          # house rule: time to find the card before reading it
HOOK_AIR_PX = 64             # room above the first line for a card edge or accent rule
DISCLOSURE = "Ad \u00b7 Paid partnership"   # FTC, Disclosures 101: plain words such as "ad"; in the video, not only the caption


def build_plan(candidate: Candidate, transcript: Transcript, analysis: Analysis, source: Source, style: str | Style,
               profile: str | Profile, seed: int = 0, *, emphasis: Sequence[str] = (), disclosure: str | None = None) -> EditPlan:
    """Same inputs, same plan. ``emphasis`` is an optional list of words or phrases a model or person marked.

    ``disclosure`` is the on-screen label. Left out, a clip made for a campaign gets the default label:
    a missing label is the more expensive mistake.
    """
    prof = load_profile(profile)
    st = load_style(style, prof.aspect)
    fps = output_fps(source.fps, prof.max_fps)
    words = clean_words(transcript.words)
    start, end, i, j, notes = refine_window(candidate, words, sorted(analysis.scene_cuts), source.duration_s, st.tighten)
    edit = tighten(words[i:j], start, min(end, source.duration_s), analysis, st.tighten, fps)
    tl = Timeline(edit.cuts, float(fps))
    scores = score_words(edit.words, analysis, emphasis)
    flags = choose(edit.words, scores, st.emphasis)
    cap_words = []
    for w, f in zip(edit.words, flags, strict=True):
        a, b = tl.to_out(w.start), tl.to_out(w.end)
        if a is None:
            a = b
        if a is None:
            continue
        b = min(b if b is not None and b > a else a + (w.end - w.start), tl.duration)
        cap_words.append(CaptionWord(text=w.text, out_start=round(a, 4), out_end=round(max(b, a + 0.02), 4), emphasis=f, speaker=w.speaker))

    all_shots = shots(tl, analysis)
    accents = _accents(cap_words)
    zooms = zoom_steps(all_shots, tl, st.framing, accents)
    joins = zoom_steps(all_shots, tl, st.framing, ())
    cam = Camera(tl, analysis, source, prof, st.framing)
    beats = cam.beats(all_shots, turns(edit.words, tl))
    layouts = cam.spans(all_shots, beats, zooms, joins)
    pages = paginate(cap_words, st, prof, float(tl.fps), tl.duration, [s.out_start for s in layouts[1:]])

    overlays: list[Overlay] = []
    label = disclosure or source.meta.get("disclosure") or (DISCLOSURE if source.campaign_id else None)
    label_box = _band(prof, prof.safe.top / prof.height, 58 * prof.unit / prof.height)
    top = label_box.y + label_box.h + 0.5 * HOOK_AIR_PX * prof.unit / prof.height if label else 0.0
    hook = _hook(candidate, st, prof, tl, top)
    if hook:
        overlays.append(hook)
    overlays += _cards(cap_words, st, prof, tl, hook.out_end if hook else 0.0, top)
    if label:
        overlays.append(Overlay(kind="disclosure", out_start=0, out_end=tl.duration, text=str(label), box=label_box))
    if st.progress:
        overlays.append(Overlay(kind="progress", out_start=0, out_end=tl.duration, box=Box(x=0, y=0, w=1, h=round(6 * prof.unit / prof.height, 6))))

    notes += [f"cut {why} {a:.2f}-{b:.2f}s" for a, b, why in edit.removed]
    if tl.duration > prof.max_duration_s:
        notes.append(f"longer than {prof.id} allows: {tl.duration:.1f}s > {prof.max_duration_s:.0f}s")
    plan = EditPlan(
        id="", candidate_id=candidate.id, source_id=source.id, style=st.id, profile=prof.id, out_width=prof.width, out_height=prof.height,
        fps=float(tl.fps), cuts=edit.cuts, layouts=layouts, captions=pages, overlays=overlays, seed=seed, notes=notes,
        audio={"lufs": prof.lufs, "true_peak": prof.true_peak, "crossfade_ms": st.audio.crossfade_ms, "cleanup": st.audio.cleanup})
    body = json.dumps({"plan": plan.model_dump(mode="json", exclude={"id"}), "style": st.model_dump(mode="json")}, sort_keys=True)
    plan.id = "plan_" + hashlib.sha256(body.encode()).hexdigest()[:16]
    return plan


def _band(p: Profile, y: float, h: float) -> Box:
    x = p.safe.left / p.width
    return Box(x=x, y=min(y, 1 - h), w=1 - x - p.safe.right / p.width, h=h)


def _accents(words: Sequence[CaptionWord]) -> list[tuple[float, float]]:
    out = []
    for i, w in enumerate(words):
        if w.emphasis and not (i and words[i - 1].emphasis):
            k = next((k for k in range(i, len(words)) if ends_sentence(words[k].text)), len(words) - 1)
            out.append((w.out_start, words[k].out_end + 0.1))
    return out


def wrap(text: str, font, em: float, limit: float, max_chars: int) -> list[str]:
    """Fewest lines that fit, then the most even split; never strands one short word."""
    ws = text.split()
    fits = lambda s: fonts.width(font, s, em) <= limit and len(s) <= max_chars + 6  # noqa: E731
    for n in range(1, len(ws) + 1):
        best = None
        for cut in _splits(len(ws), n):
            lines = [" ".join(ws[a:b]) for a, b in zip((0, *cut), (*cut, len(ws)), strict=True)]
            if all(fits(x) for x in lines):
                w = [fonts.width(font, x, em) for x in lines]
                cost = max(w) - min(w) + (limit * 0.2 if any(low(x.split()[-1]) in {"the", "a", "an", "of", "to", "and"} for x in lines[:-1]) else 0)
                if best is None or cost < best[0]:
                    best = (cost, lines)
        if best:
            return best[1]
        if n >= 4:
            break
    return [text]


def _splits(n: int, parts: int):
    from itertools import combinations
    return combinations(range(1, n), parts - 1)


def _hook(c: Candidate, st: Style, p: Profile, tl: Timeline, top: float) -> Overlay | None:
    text = " ".join((c.hook or c.title or "").split()).rstrip(".")
    if st.hook.design == "none" or not text:
        return None
    n = len(text.split())
    secs = min(max(n * HOOK_READ_S + HOOK_SETTLE_S, st.hook.min_s), st.hook.max_s, tl.duration)
    em, limit = st.hook.size * p.unit, p.width - p.safe.left - p.safe.right - 2 * 36 * p.unit
    if st.hook.design == "slam":
        text = text.upper()
    while True:
        lines = wrap(text, st.fonts.title, em, limit, st.hook.max_chars_line)
        if (len(lines) <= 3 and max(fonts.width(st.fonts.title, x, em) for x in lines) <= limit) or em < st.hook.size * p.unit * 0.55:
            break
        em *= 0.94
    h = (len(lines) * em * 1.16) / p.height
    return Overlay(kind="text", out_start=0.0, out_end=tl.t(tl.frame(secs)), text="\n".join(lines),
                   box=_band(p, max(st.hook.y, max(p.safe.top / p.height, top) + 0.5 * HOOK_AIR_PX * p.unit / p.height), h), style={"role": "hook", "design": st.hook.design, "em": round(em, 2)})


def _cards(words: Sequence[CaptionWord], st: Style, p: Profile, tl: Timeline, after: float, top: float) -> list[Overlay]:
    """Keyword cards: the emphasised number or term, held until its sentence is over."""
    if not st.cards.enabled:
        return []
    out: list[Overlay] = []
    i = 0
    while i < len(words):
        if not words[i].emphasis:
            i += 1
            continue
        k = i
        while k + 1 < len(words) and words[k + 1].emphasis and not ends_sentence(words[k].text):
            k += 1
        text = " ".join(core(w.text) for w in words[i:k + 1])
        end = next((w.out_end for w in words[k:] if ends_sentence(w.text)), words[-1].out_end) + 0.35
        a = tl.t(max(0, tl.frame(words[i].out_start) - 2))
        b = min(max(end, a + 1.4), a + 3.6, tl.duration)
        if a >= after + 0.2 and (not out or a - out[-1].out_start >= st.cards.min_gap_s) and len(out) < st.cards.max_count and b - a >= 1.0:
            if out and out[-1].out_end > a:
                out[-1].out_end = a
            out.append(Overlay(kind="text", out_start=a, out_end=tl.t(tl.frame(b)), text=text[:1].upper() + text[1:],
                               box=_band(p, max(st.cards.y, p.safe.top / p.height, top), st.cards.size * p.unit * 1.5 / p.height),
                               style={"role": "card", "n": len(out) + 1}))
        i = k + 1
    return out
