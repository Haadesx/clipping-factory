"""build_plan: everything the renderer needs, decided once and reproducibly."""
from __future__ import annotations

from collections.abc import Callable, Sequence

from clipfactory.core.ids import Stage, meaning_hash
from clipfactory.core.models import (
    Analysis,
    AudioPlan,
    Box,
    Candidate,
    CaptionPage,
    CaptionWord,
    EditPlan,
    LayoutSpan,
    Overlay,
    Source,
    SourceUse,
    Transcript,
    Word,
)

from . import fonts
from .boundaries import (
    clean_words,
    cold_open,
    lead_voice,
    reactions,
    refine_window,
    split_edits,
    tighten,
)
from .captions import GRIP, LABEL_EM, anchor, block_height, paginate, place
from .emphasis import choose, score_words
from .framing import (
    Camera,
    face_cover,
    faces_on_screen,
    free_y,
    name_speakers,
    shots,
    zoom_steps,
)
from .styles import Profile, Style, load_profile, load_style
from .textrules import core, deserves_a_card, ends_sentence, is_filler, leans_on, low, readable, seam
from .timeline import Timeline, output_fps
from .tweaks import Tweaks, tweaked

STAGE = Stage("plan", 5)     # inputs: candidate, transcript, analysis, source, use, Style, Profile, seed, emphasis, tweaks
HOOK_READ_S = 0.30           # seconds per word, as in the BBC subtitle guidance quoted in RETENTION-TARGETS
HOOK_SETTLE_S = 0.7          # house rule: time to find the card before reading it
_LEAD = {"none": 1.16, "scrim_left": 1.18, "slam": 1.13, "chapter": 1.18, "tag": 1.42, "paper": 1.16}   # line spacing drawn by ass.py
_PAD = {"none": (0, 0), "scrim_left": (36, 10), "slam": (12, 12), "chapter": (0, 24), "tag": (26, 22), "paper": (36, 36)}   # px that rules and cards add around the type
DISCLOSURE = "Ad \u00b7 Paid partnership"   # FTC, Disclosures 101: plain words such as "ad"; in the video, not only the caption


def build_plan(candidate: Candidate, transcript: Transcript, analysis: Analysis, source: Source, style: str | Style,
               profile: str | Profile, seed: int = 0, *, use: SourceUse | None, emphasis: Sequence[str] = (),
               tweaks: Tweaks | None = None) -> EditPlan:
    """Same inputs, same plan. ``emphasis`` is an optional list of words or phrases a model or person marked.

    ``use`` has no default because it decides the on-screen ad label: a use for a campaign gets the default label
    when it names none. A missing label is the more expensive mistake. ``tweaks`` are corrections to this one clip.
    """
    prof, tw = load_profile(profile), tweaks or Tweaks()
    plain = load_style(style, prof.aspect)
    st = tweaked(plain, tw)
    fps = output_fps(source.rate or source.fps, prof.max_fps)
    words, under = lead_voice(clean_words(transcript.words))
    start, end, i, j, notes = refine_window(candidate, words, sorted(analysis.scene_cuts), source.duration_s, st.tighten, analysis)
    under = [w for w in under if w.end > start and w.start < end]
    if under:
        notes.append(f"{len(under)} words spoken over somebody else are not captioned")
    edit = tighten(words[i:j], start, min(end, source.duration_s), analysis, st.tighten, fps, under, candidate.payoff_start, tw.keep)
    edit.cuts = split_edits(edit.cuts, sorted([*words[i:j], *under], key=lambda w: w.start), analysis, fps)
    named = [t for t in analysis.turns if t.end > start and t.start < end]
    edit.words = name_speakers(edit.words, named)
    cold = cold_open(candidate, edit.words, start, st.tighten, fps, under)
    if cold:
        edit.cuts.insert(0, cold[0])
        notes.append(f"opens on a line from the pay-off: {' '.join(w.text for w in cold[1])}")
    tl = Timeline(edit.cuts, float(fps))
    scores = score_words(edit.words, analysis, emphasis)
    flags = choose(edit.words, scores, st.emphasis)
    cap_words = [CaptionWord(text=w.text, out_start=round(w.start - cold[0].start, 4), out_end=round(w.end - cold[0].start, 4), speaker=w.speaker)
                 for w in (cold[1] if cold else ())]
    for w, f in zip(edit.words, flags, strict=True):
        a, b = tl.to_out(w.start), tl.to_out(w.end)
        if a is None:
            a = b
        if a is None:
            continue
        b = min(b if b is not None and b > a else a + (w.end - w.start), tl.duration)
        cap_words.append(CaptionWord(text=readable(w.text), out_start=round(a, 4), out_end=round(max(b, a + 0.02), 4), emphasis=f, speaker=w.speaker))

    if tw.caption_shift_ms:
        by = tw.caption_shift_ms / 1000
        cap_words = [w.model_copy(update={"out_start": round(min(max(w.out_start + by, 0.0), tl.duration - 0.04), 4), "out_end": round(min(max(w.out_end + by, 0.04), tl.duration), 4)}) for w in cap_words]
    all_shots = shots(tl, analysis)
    accents = _accents(cap_words, st.framing.punch.on_shout)
    zooms = zoom_steps(all_shots, tl, st.framing, accents)
    joins = zoom_steps(all_shots, tl, st.framing, ())
    cam = Camera(tl, analysis, source, prof, st.framing, tw.crop_side)
    cam.look(all_shots)
    heard = [(x, y) for a, b in reactions([*words, *under], analysis, start, end) if (x := tl.to_out(a)) is not None and (y := tl.to_out(b)) is not None]
    headline = _headline(candidate, st)
    beats = cam.beats(all_shots, _turns(cap_words), heard, _lines(cap_words), bool(headline))
    if _echoes(headline, [w for w in cap_words if w.out_start < _title_s(headline, st) + 1.0]) and not (beats[0].layout == "stack_screen" and st.hook.stay):
        notes.append("title left out: the opening line already says it, and the captions show that")
        headline = ""
    title_f = _title_end(headline, st, tl, cap_words, sorted({s.f0 for s in all_shots} | {b.f0 for b in beats})) if headline else 0
    beats = cam.under_title(beats, title_f)
    layouts = cam.spans(all_shots, beats, zooms, joins)
    joint = [(tl.t(p.f1), True) for p in tl.pieces if p.cold]
    # A page must not run on where the picture is somewhere else and the block with it.
    lowered = beats[0].title and title_f < tl.frames
    calm = [(0.0, tl.t(title_f))] if title_f and layouts[0].layout in ("single", "full") else []
    calm += [(x.out_start, x.out_end) for x in layouts if x.layout in st.captions.one_line_in]

    def paged() -> list[CaptionPage]:
        moves = joint + ([(tl.t(title_f), True)] if lowered else []) + [(b.out_start, abs(anchor(st, a.layout) - anchor(st, b.layout)) > 0.012) for a, b in zip(layouts, layouts[1:], strict=False)]
        return paginate(cap_words, st, prof, float(tl.fps), tl.duration, moves, calm)

    pages: list[CaptionPage] = []
    label = (use.disclosure or (DISCLOSURE if use.campaign_id else None)) if use else None
    lo, hi = prof.safe.top / prof.height, 1 - prof.safe.bottom / prof.height
    steps: list[list[float]] = []
    slot: Box | None = None
    seated: list[LayoutSpan] = []                        # shots in which the label sits in ``slot``
    if label:                                            # a line of its own under the captions, when nobody's head is there
        w, h = (v / d for v, d in zip(label_size(label, st, prof), (prof.width, prof.height), strict=True))
        slot = Box(x=round(0.5 - w / 2, 5), y=round(hi - h, 5), w=round(w, 5), h=round(h, 5))
        for name in dict.fromkeys(s.layout for s in layouts):
            same = [s for s in layouts if s.layout == name]
            if name not in ("stack_screen", "split2", "stack_content") and _on_heads(slot, faces_on_screen(same, analysis, tl, 0.0, tl.duration)) <= 0.02:
                seated += same
        if seated:
            hi = slot.y - 0.006

    def clear(h: float, x1: float, want: float, a: float, b: float) -> float:
        """Height for a title or card shown from ``a`` to ``b``: off the faces and off the captions placed so far."""
        bands = []
        for pg in pages if steps else ():
            if pg.out_start < b and pg.out_end > a:
                box = place(pg, st, prof, _step(steps, (pg.out_start + pg.out_end) / 2))
                bands.append((box.y0 / prof.height - 0.012, box.y1 / prof.height + 0.012))
        return free_y(h, prof.safe.left / prof.width, x1, want, lo, hi, faces_on_screen(layouts, analysis, tl, a, b), bands)

    def title() -> Overlay | None:
        return _hook(headline, st, prof, tl, clear, head, lo, st.hook.at.get(layouts[0].layout, st.hook.y) + _seam_moved(layouts[0], st), title_f) if headline else None

    if label and layouts[0].layout == "stack_screen" and st.hook.stay:       # in the header, over the lesson title
        slot = Box(x=prof.safe.left / prof.width, y=lo, w=round(label_size(label, st, prof)[0] / prof.width, 5), h=round(label_size(label, st, prof)[1] / prof.height, 5))
        lo, seated = slot.y + slot.h + 0.004, layouts
    stack = layouts[0].layout == "stack_screen" and st.hook.stay
    head = st.framing.screen.y if stack else 0.0         # the title has a band of its own above the screen
    # On a seam the captions have one right place and the title works round them; elsewhere the title picks first.
    if layouts[0].layout in ("split2", "stack_content", "stack_screen", "letterbox_blur"):
        pages = paged()
        steps += _caption_steps(layouts, analysis, tl, st, prof, lo, hi, None)
        hook = title()
    else:
        hook = title()
        pages = paged()
        steps += _caption_steps(layouts, analysis, tl, st, prof, lo, hi, hook)
    if tw.caption_y:
        half = block_height(st, prof) / 2
        steps = [[t, round(min(max(y + tw.caption_y, lo + half), hi - half), 5), g] for t, y, g in steps]
    for pg in pages:
        pg.y, grip = _step(steps, (pg.out_start + pg.out_end) / 2)
        pg.align = GRIP[grip]
    overlays: list[Overlay] = [hook] if hook else []
    overlays += _cards(cap_words, st, prof, tl, min(hook.out_end, 2.5) if hook else 0.0, clear, head, lo)
    if label:
        rest = [s for s in layouts if s not in seated]
        busy = [(pg, place(pg, st, prof, _step(steps, (pg.out_start + pg.out_end) / 2))) for pg in pages]
        up = lambda a, b: any(s.out_start < b and s.out_end > a for s in rest)  # noqa: E731
        blocks = [Box(x=b.x0 / prof.width, y=b.y0 / prof.height, w=(b.x1 - b.x0) / prof.width, h=(b.y1 - b.y0) / prof.height) for pg, b in busy if up(pg.out_start, pg.out_end)]
        other = _label_spot(label, st, prof, lo, hi, blocks, [_inked(o, st, prof) for o in overlays if up(o.out_start, o.out_end)], rest, analysis, tl) if rest else slot
        for s in layouts:                                # it moves with a picture cut to another layout, and never otherwise
            box = slot if s in seated else other
            if overlays and overlays[-1].kind == "disclosure" and overlays[-1].box == box:
                overlays[-1].out_end = s.out_end
            else:
                overlays.append(Overlay(kind="disclosure", out_start=s.out_start, out_end=s.out_end, text=label, box=box))
    if st.progress:
        overlays.append(Overlay(kind="progress", out_start=0, out_end=tl.duration, box=Box(x=0, y=0, w=1, h=round(6 * prof.unit / prof.height, 6))))

    notes += [f"cut {why} {a:.2f}-{b:.2f}s" for a, b, why in edit.removed]
    if tl.duration > prof.max_duration_s:
        notes.append(f"longer than {prof.id} allows: {tl.duration:.1f}s > {prof.max_duration_s:.0f}s")
    plan = EditPlan(
        id="", candidate_id=candidate.id, source_id=source.id, style=st.id, profile=prof.id, out_width=prof.width, out_height=prof.height,
        fps=float(tl.fps), cuts=edit.cuts, layouts=layouts, captions=pages, overlays=overlays, seed=seed, notes=notes, tweaks=tw.plain(),
        audio=AudioPlan(lufs=prof.lufs, true_peak=prof.true_peak, crossfade_ms=st.audio.crossfade_ms, cleanup=st.audio.cleanup))
    plan.id = "plan_" + meaning_hash([plan, plain])[:16]
    return plan


def _headline(c: Candidate, st: Style) -> str:
    """The opening line, or the shorter title when that line is too long to take in. Never longer than three lines."""
    if st.hook.design == "none":
        return ""
    room = 3 * st.hook.max_chars_line
    texts = [" ".join(w for w in (t or "").split() if not is_filler(w)).rstrip(".") for t in (c.hook, c.title)]
    texts = [t for t in texts if t]
    fits = next((t for t in texts if len(t) <= room), None)
    if fits or not texts:
        return fits or ""
    ws = min(texts, key=len).split()
    while len(" ".join(ws)) > room - 1 or (len(ws) > 1 and leans_on([Word(text=w, start=0, end=0) for w in [*ws, "x"]], len(ws) - 1)):
        ws.pop()
        if len(ws) == 1:
            break
    return " ".join(ws).rstrip(",;:") + "\u2026"


def _title_s(text: str, st: Style) -> float:
    return min(max(len(text.split()) * HOOK_READ_S + HOOK_SETTLE_S, st.hook.min_s), st.hook.max_s)


def _title_end(text: str, st: Style, tl: Timeline, words: Sequence[CaptionWord], cuts: Sequence[int]) -> int:
    """The title goes with a cut that is there anyway, else where a phrase begins, so that nothing changes mid-word."""
    fps = float(tl.fps)
    want = _title_s(text, st)
    near = [f for f in cuts if -0.4 <= f / fps - want <= 0.9]
    if not near:
        plain = [Word(text=w.text, start=w.out_start, end=w.out_end) for w in words]
        good = [(seam(plain, k) * 0.3 + abs(w.out_start - want), w) for k, w in enumerate(words[1:]) if -0.4 <= w.out_start - want <= 0.9]
        near = [tl.frame(min(good, key=lambda x: x[0])[1].out_start) - 3] if good else []
    return min(min(near, key=lambda f: abs(f / fps - want)) if near else tl.frame(want), tl.frames)


def _on_heads(b: Box, faces: Sequence[Box]) -> float:
    """Share of ``b`` that lies on a head, hair included, averaged over the looks."""
    def hit(f: Box) -> float:
        dx = min(f.x + 1.15 * f.w, b.x + b.w) - max(f.x - 0.15 * f.w, b.x)
        dy = min(f.y + 1.05 * f.h, b.y + b.h) - max(f.y - 0.5 * f.h, b.y)
        return max(0.0, dx) * max(0.0, dy) / (b.w * b.h)
    hits = [hit(f) for f in faces]
    return sum(hits) / max(1, len(faces)) + 0.25 * max(hits, default=0.0)      # over somebody in one shot is over somebody


def _turns(words: Sequence[CaptionWord]) -> list[tuple[float, float, str | None]]:
    out: list[tuple[float, float, str | None]] = []
    for w in words:
        if out and out[-1][2] == w.speaker and w.out_start >= out[-1][0]:
            out[-1] = (out[-1][0], w.out_end, w.speaker)
        else:
            out.append((w.out_start, w.out_end, w.speaker))
    return out


def _lines(words: Sequence[CaptionWord]) -> list[tuple[float, float]]:
    """(start, end) of every sentence on the output clock."""
    out, a = [], None
    for w in words:
        a = w.out_start if a is None else a
        if ends_sentence(w.text):
            out.append((a, w.out_end))
            a = None
    return out


def _inked(o: Overlay, st: Style, p: Profile) -> Box:
    """The part of the frame a title or card really covers, rules and plates included."""
    over, under = (v * p.unit / p.height for v in _PAD.get(str(o.style.get("design")), (30, 30)))
    em = float(o.style.get("em", 0))
    w = max((fonts.width(st.fonts.title, x, em) for x in (o.text or "").split("\n")), default=0) / p.width + 0.09 if em else o.box.w
    return Box(x=o.box.x, y=o.box.y - over, w=min(w, o.box.w), h=o.box.h + over + under)


def label_size(text: str, st: Style, p: Profile) -> tuple[float, float]:
    """Width and height in px of the ad label's plate, as ass.py draws it."""
    em = LABEL_EM * p.unit
    return fonts.width(st.fonts.label, text, em) + 2 * 16 * p.unit, fonts.cap_height(st.fonts.label, em) + 2 * 13 * p.unit


def _label_spot(text: str, st: Style, p: Profile, lo: float, hi: float, captions: Sequence[Box], titles: Sequence[Box], layouts: Sequence[LayoutSpan],
                analysis: Analysis, tl: Timeline) -> Box:
    """One place for these shots, off every head, caption and title. FTC: hard to miss, so it stays near what is
    being read. Hair counts as head here: a label on a forehead looks like a mistake."""
    w, h = (v / d for v, d in zip(label_size(text, st, p), (p.width, p.height), strict=True))
    faces = faces_on_screen(layouts, analysis, tl, 0.0, tl.duration)
    slides = [q.dest for s in layouts for q in s.panels if q.role == "content"]
    scores = [Box(x=b.x, y=b.y, w=b.w, h=0.16 * b.h) for b in slides]      # games keep the score there, programs their title bar
    left, right = p.safe.left / p.width, 1 - p.safe.right / p.width - w
    gap = 0.008

    def hit(a: Box, x: float, y: float, pad: float = 0.0) -> float:
        dx = min(a.x + a.w + pad, x + w) - max(a.x - pad, x)
        dy = min(a.y + a.h + pad, y + h) - max(a.y - pad, y)
        return max(0.0, dx) * max(0.0, dy) / (w * h)

    reading = max((b.y + b.h for b in captions), default=lo)
    best = (1e9, left, lo)
    y = lo
    while y <= hi - h + 1e-9:
        for x in (left, 0.5 - w / 2, right):
            cost = 6.0 * max((hit(b, x, y, gap) for b in captions), default=0) + 6.0 * max((hit(b, x, y, gap) for b in titles), default=0)
            cost += 8.0 * _on_heads(Box(x=x, y=y, w=w, h=h), faces)
            cost += 2.0 * max((hit(b, x, y) for b in slides), default=0) + 1.5 * max((hit(b, x, y) for b in scores), default=0) + 0.25 * abs(y - reading - gap) + (0.02 if x != left else 0.0)
            if cost < best[0] - 1e-9:
                best = (cost, x, y)
        y += 0.004
    return Box(x=round(best[1], 5), y=round(best[2], 5), w=round(w, 5), h=round(h, 5))


def _echoes(text: str, spoken: Sequence[CaptionWord]) -> bool:
    said = {low(w.text) for w in spoken}
    ws = [low(t) for t in text.split()]
    return bool(ws) and sum(w in said for w in ws) / len(ws) >= 0.75


def _seam_moved(s: LayoutSpan, st: Style) -> float:
    """How far the line between webcam and game lies from where the style's heights expect it: wide games need less room."""
    near = abs(anchor(st, s.layout) - st.framing.facecam_share) < 0.12
    return s.panels[0].dest.h - st.framing.facecam_share if s.layout == "stack_content" and near else 0.0


def _caption_steps(layouts: Sequence[LayoutSpan], analysis: Analysis, tl: Timeline, st: Style, p: Profile, lo: float, hi: float,
                   title: Overlay | None) -> list[list[float]]:
    """[out start, block centre, grip] steps. One height per layout for the whole clip when that covers no face;
    a span only gets its own height when the shared one would sit on somebody."""
    h, u = block_height(st, p), max(p.safe.left, p.safe.right) / p.width
    faces = [faces_on_screen(layouts, analysis, tl, s.out_start, s.out_end) for s in layouts]

    one = False

    def pick(fs: Sequence[Box], want: float, bands: Sequence[tuple[float, float]] = ()) -> float:
        return free_y(h, u, 1 - u, want - h / 2, lo, hi, fs, bands, pull=5.0) + h / 2

    def covered(fs: Sequence[Box], y: float) -> float:
        return max((face_cover(y - h / 2, y + h / 2, u, 1 - u, f) for f in fs), default=0.0)

    full, single = h, block_height(st, p, True)

    def bottom(y: float) -> float:
        """Centre of a full block whose last line sits where a one-line block at ``y`` would."""
        return y + single / 2 - full / 2

    shared = {name: pick([f for s, fs in zip(layouts, faces, strict=True) if s.layout == name for f in fs], anchor(st, name) + next(_seam_moved(s, st) for s in layouts if s.layout == name)) for name in {s.layout for s in layouts}}
    out: list[list[float]] = []

    def put(at: float, y: float) -> None:
        seam = s.layout == "stack_screen" or (s.layout == "split2" and s.panels[0].dest.w > 0.9)
        grip = 0 if seam else -1 if s.layout in ("letterbox_blur", "screen", "single") else 1
        if one:
            y, grip = bottom(y), 1
        if not out or abs(out[-1][1] - y) > 1e-4 or out[-1][2] != grip:
            out.append([round(at, 5) if out else 0.0, round(y, 5), grip])

    for s, fs in zip(layouts, faces, strict=True):
        one = s.layout in st.captions.one_line_in
        if title and s.layout == "single" and s.out_end <= title.out_end + 0.6 and s.out_start < title.out_end - 1e-6:
            one = True                                   # under a title: one line, as low as it may go, clear of the chin
            put(s.out_start, hi - single / 2)
            continue
        h = single if one else full
        y = pick(fs, anchor(st, s.layout) + _seam_moved(s, st)) if one else shared[s.layout]
        if covered(fs, y) > 0.12:
            y = pick(fs, y)
        if title and s.out_start < title.out_end - 1e-6:   # step aside while the title is up, then come back
            band = (title.box.y - 0.02, title.box.y + title.box.h + 0.02)
            if y - h / 2 < band[1] and y + h / 2 > band[0]:
                put(s.out_start, pick(fs, y, [band]))
                if s.out_end > title.out_end:
                    put(title.out_end, y)
                continue
        put(s.out_start, y)
    return out


def _step(steps: Sequence[Sequence[float]], t: float) -> tuple[float, int]:
    _, y, grip = [s for s in steps if s[0] <= t + 1e-6][-1]
    return y, int(grip)


def _band(p: Profile, y: float, h: float) -> Box:
    x = p.safe.left / p.width
    return Box(x=x, y=min(y, 1 - h), w=1 - x - p.safe.right / p.width, h=h)


def _accents(words: Sequence[CaptionWord], shouts: bool = False) -> list[tuple[float, float]]:
    """(start of the word that matters, end of its sentence). With ``shouts``, a line that is shouted counts too."""
    out = []
    first = 0
    for i, w in enumerate(words):
        if i and ends_sentence(words[i - 1].text):
            first = i
        k = next((k for k in range(i, len(words)) if ends_sentence(words[k].text)), len(words) - 1)
        if (w.emphasis and not (i and words[i - 1].emphasis)) or (shouts and i == first and words[k].text.endswith("!") and k - i >= 2):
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


Clear = Callable[[float, float, float, float, float], float]


def _hook(text: str, st: Style, p: Profile, tl: Timeline, clear: Clear, head: float, top: float, want: float, end: int) -> Overlay:
    secs = tl.t(end)
    em, limit = st.hook.size * p.unit, p.width - p.safe.left - p.safe.right - 2 * 36 * p.unit
    if st.hook.design == "slam":
        text = text.upper()
    while True:
        lines = wrap(text, st.fonts.title, em, limit, st.hook.max_chars_line)
        if head and st.hook.stay and len(lines) * em * _LEAD["none"] / p.height > head - top - 0.012 and em > st.hook.size * p.unit * 0.5:
            em *= 0.94
            continue
        if (len(lines) <= 3 and max(fonts.width(st.fonts.title, x, em) for x in lines) <= limit) or em < st.hook.size * p.unit * 0.55:
            break
        em *= 0.94
    stays = bool(head and st.hook.stay)
    if stays:
        secs = tl.duration
    over, under = (v * p.unit / p.height for v in _PAD[st.hook.design])
    h = len(lines) * em * _LEAD[st.hook.design] / p.height
    wide = p.safe.left / p.width + max(fonts.width(st.fonts.title, x, em) for x in lines) / p.width
    if stays:
        y = top + max(0.0, head - top - h) * 0.5
    else:
        y = clear(h + over + under, wide, want - over, 0.0, secs) + over
    return Overlay(kind="text", out_start=0.0, out_end=secs, text="\n".join(lines), box=_band(p, y, h),
                   style={"role": "hook", "design": "header" if stays else st.hook.design, "em": round(em, 2)})


def _cards(words: Sequence[CaptionWord], st: Style, p: Profile, tl: Timeline, after: float, clear: Clear, head: float, lo: float) -> list[Overlay]:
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
        if not deserves_a_card([w.text for w in words[i:k + 1]]):   # the marker in the caption is enough
            i = k + 1
            continue
        end = next((w.out_end for w in words[k:] if ends_sentence(w.text)), words[-1].out_end) + 0.35
        a = tl.t(max(0, tl.frame(words[i].out_start) - 2))
        b = min(max(end, a + 1.4), a + 3.6, tl.duration)
        if a >= after + 0.2 and (not out or a - out[-1].out_start >= st.cards.min_gap_s) and len(out) < st.cards.max_count and b - a >= 1.0:
            if out and out[-1].out_end > a:
                out[-1].out_end = a
            em = st.cards.size * p.unit
            if head:                                     # it takes the title's place, on the title's edge
                em = min(em, (head - lo - 0.008) * p.height / 1.62)
            h = em * 1.62 / p.height
            y = lo + max(0.0, head - lo - h) * 0.4 if head else clear(h, 1.0, st.cards.y, a, b)
            for w in words[i:k + 1]:                     # on the card or under the marker, not both
                w.emphasis = False
            out.append(Overlay(kind="text", out_start=a, out_end=tl.t(tl.frame(b)), text=text[:1].upper() + text[1:], box=_band(p, y, h),
                               style={"role": "card", "n": len(out) + 1, "em": round(em, 2), "align": "left" if head else "center"}))
        i = k + 1
    return out
