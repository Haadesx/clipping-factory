"""Caption pages: which words share a screen, where lines break, where each word sits.

Sources for the limits: two lines at most, breaks before conjunctions and prepositions, names kept whole,
20 characters per second (Netflix English timed text guide I.10, I.14). Speech in shorts runs faster than
broadcast, so 20 is what paging aims under and 30 is where the validator refuses (house rules). A page the
validator would refuse is never a candidate here: one word alone always is allowed, so there is always a way out.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from typing import Literal

from clipfactory.core.models import CaptionPage, CaptionWord, EditPlan, Word

from . import fonts
from .styles import Font, Profile, Style
from .textrules import bonds, core, ends_clause, ends_sentence, leans_on, seam

AIM_CPS = 20.0
MAX_CPS = 30.0               # house rule: above this nobody reads the page
GLANCE = 14                  # house rule: this many characters are taken in at a glance, whatever the rate ...
GLANCE_S = 0.26              # ... if they stay up this long
INF = 1e9
LABEL_EM = 34                # the ad label: house rule, px on a 1080 px short side, a little over half of the captions


@dataclass(frozen=True)
class Placed:
    word: CaptionWord
    text: str
    font: Font
    em: float
    cx: float
    baseline: float
    width: float
    line: int


@dataclass(frozen=True)
class PlacedPage:
    words: list[Placed]
    x0: float
    y0: float
    x1: float
    y1: float


def too_fast(chars: float, seconds: float, margin: float = 0.0) -> bool:
    return chars / seconds > MAX_CPS - margin and not (chars <= GLANCE + 0.01 and seconds >= GLANCE_S)


def display(text: str, style: Style) -> str:
    c = style.captions
    if c.punctuation == "light":
        tail = "".join(ch for ch in text[len(text.rstrip("?!.,;:\u2026\"')\u201d")):] if ch in "?!")
        text = core(text) + tail[:1]
    return text.upper() if c.case == "upper" else text


def max_width(style: Style, profile: Profile) -> float:
    s = profile.safe
    edge = 2 * style.captions.outline * profile.unit * (1.25 if style.captions.stack_emphasis else 1.0)   # the outline is lettering too, and a key word's is thicker
    if style.captions.align == "left":
        return profile.width - s.left - s.right - edge
    return profile.width - 2 * max(s.left, s.right) - edge   # centred on the frame, clear of the wider margin


def _font(style: Style, emphasis: bool) -> Font:
    return style.fonts.emphasis if emphasis else style.fonts.caption


def _word_width(w: CaptionWord, style: Style, em: float) -> float:
    return fonts.width(_font(style, w.emphasis), display(w.text, style), em, style.captions.tracking)


def _rigid(line: Sequence[CaptionWord]) -> bool:
    """One word, one name or one quantity: set smaller rather than broken."""
    return len(line) == 1 or all(bonds([_as_word(w) for w in line])[:-1])


def _line_ems(line: Sequence[CaptionWord], style: Style, profile: Profile) -> tuple[float, float]:
    """(em, natural width) of a line. Stacked emphasis lines are set larger, then shrunk to fit."""
    c = style.captions
    em = c.size * profile.unit
    stacked = c.stack_emphasis and all(w.emphasis for w in line)
    if stacked:
        em *= c.emphasis_scale
    total = sum(_word_width(w, style, em) for w in line) + c.word_gap * em * (len(line) - 1)
    limit = max_width(style, profile)
    if total > limit and (stacked or _rigid(line)):
        em, total = em * limit / total, limit
    return em, total


def break_lines(words: Sequence[CaptionWord], bond: Sequence[bool], style: Style, profile: Profile, flat: bool = False, seams: Sequence[float] | None = None) -> tuple[float, list[list[CaptionWord]]] | None:
    """Best split into at most ``max_lines`` lines, or None when the words do not fit."""
    c, limit, n = style.captions, max_width(style, profile), len(words)
    forced: int | None = None
    if c.stack_emphasis and not flat and any(w.emphasis for w in words) and not all(w.emphasis for w in words):
        flags = [w.emphasis for w in words]
        first, last = flags.index(True), n - flags[::-1].index(True)
        if all(flags[first:last]) and (first == 0 or last == n):
            forced = last if first == 0 else first
    best: tuple[float, list[list[CaptionWord]]] | None = None
    for cut in ([forced] if forced else [n, *range(1, n)] if c.max_lines > 1 else [n]):
        lines = [list(words)] if cut == n else [list(words[:cut]), list(words[cut:])]
        cost = 0.0
        widths = []
        for ln in lines:
            em, w = _line_ems(ln, style, profile)
            if em < c.size * profile.unit * 0.8:         # a long quantity: breaking before the unit beats tiny type
                cost += 40.0
            chars = sum(len(display(x.text, style)) for x in ln) + len(ln) - 1
            if w > limit + 0.5 or (chars > c.max_chars_line and not _rigid(ln)):
                cost = INF
            widths.append(w)
        if cost >= INF:
            continue
        if cut < n and flat:
            cost += 9.0
        if cut < n and not forced:
            at = seams[cut - 1] if seams else seam([_as_word(w) for w in words], cut - 1)
            cost += 0.4 + (30 if bond[cut - 1] else 0) + at * 0.7
            cost += abs(widths[0] - widths[1]) / limit * 1.2 + (0.35 if widths[0] > widths[1] else 0)
            cost += 4.0 * sum(len(ln) == 1 and widths[k] < limit * 0.35 for k, ln in enumerate(lines))   # no orphans
        if best is None or cost < best[0] - 1e-9:
            best = (cost, lines)
    return best


def paginate(words: Sequence[CaptionWord], style: Style, profile: Profile, fps: float, out_duration: float,
             breaks: Sequence[tuple[float, bool]] = (), one_line: Sequence[tuple[float, float]] = ()) -> list[CaptionPage]:
    """Optimal page breaks by dynamic programming over a phrase cost.

    ``breaks`` are (output time, block moves) of layout changes. A page prefers to end there, and must
    when the caption block sits elsewhere in the next layout. Inside the ``one_line`` spans pages stay on one line,
    because a title shares the screen or the block has little room."""
    n, c = len(words), style.captions
    if not n:
        return []
    bond = bonds([_as_word(w) for w in words])
    starts = [w.out_start for w in words]

    as_words = [_as_word(w) for w in words]
    seams = [seam(as_words, k) for k in range(n)]
    walls = [t for t, moves in breaks if moves]          # the block jumps here: a page on both sides would sit in the wrong place

    def must(k: int) -> bool:                            # a page cannot run from word k to word k + 1
        a, b = words[k], words[k + 1]
        return a.speaker != b.speaker or b.out_start - a.out_end > 0.9 or any((a.out_start + a.out_end) / 2 < t <= (b.out_start + b.out_end) / 2 for t in walls)

    def end_cost(k: int) -> float:
        if k == n - 1 or must(k):
            return 0.0
        gap = words[k + 1].out_start - words[k].out_end
        cost = 60.0 if bond[k] else 0.0
        cost += -3.0 if ends_sentence(words[k].text) else seams[k] * 1.5
        cost += 14.0 if leans_on(as_words, k) and gap < 0.35 else 0.0
        cost += -1.2 if gap > 0.25 else 0.0
        return cost

    def shown(i: int, j: int) -> float:
        """How long a page of words i..j can stay up."""
        def on(k: int) -> int:                           # as _timed puts it
            return max(0, round(starts[k] * fps) - c.lead_frames)
        last = round(words[j].out_end * fps)
        off = round((words[j].out_end + c.tail_s) * fps)
        if j + 1 < n:
            off = on(j + 1) if on(j + 1) - last < 0.5 * fps else min(off, on(j + 1))
        return max(1, off - on(i)) / fps

    @cache
    def page(i: int, j: int) -> tuple[float, tuple[int, ...]] | None:
        span = words[i:j + 1]
        flat = any(a <= span[0].out_start < b for a, b in one_line)
        dur = shown(i, j)
        cps = (sum(len(display(w.text, style)) for w in span) + len(span) - 1) / dur
        if len(span) > 1 and too_fast(cps * dur, dur + 1e-6, 0.5):
            return None
        got = break_lines(span, bond[i:j + 1], style, profile, flat, seams[i:j + 1])
        if got is None:
            return None
        cost, lines = got
        cost += ((len(span) - c.target_words) / max(1, c.target_words)) ** 2 * 1.6
        if len(span) == 1 and i and not ends_sentence(words[i - 1].text) and span[0].out_start - words[i - 1].out_end < 0.4:
            cost += 3.0                                  # one word left over from a phrase
        cost += c.sentence_mix * sum(ends_sentence(w.text) for w in span[:-1])
        cost += 0.7 * sum(ends_clause(w.text) for w in span[:-1])
        cost += sum(0.6 for t, moves in breaks if not moves and span[0].out_end < t < span[-1].out_start + 0.02)
        if dur < c.min_page_s:
            cost += (c.min_page_s - dur) * 9
        cost += max(0.0, cps - AIM_CPS) * 0.45
        if c.stack_emphasis and not flat and any(w.emphasis for w in span):
            flags = [w.emphasis for w in span]
            tidy = flags[0] or flags[-1]
            cost += -1.4 if tidy else 1.6
        return cost, tuple(len(x) for x in lines)

    best = [INF] * (n + 1)
    back: list[tuple[int, tuple[int, ...]]] = [(0, ())] * (n + 1)
    best[0] = 0.0
    for j in range(n):
        for i in range(j, max(-1, j - c.max_words), -1):
            if i < j and must(i):                        # word i and i + 1 may not share a page
                break
            got = page(i, j)
            if got is None or best[i] >= INF:
                continue
            total = best[i] + got[0] + end_cost(j)
            if total < best[j + 1] - 1e-9:
                best[j + 1], back[j + 1] = total, (i, got[1])
    groups, j = [], n
    while j > 0:
        i, sizes = back[j]
        if best[j] >= INF:
            i, sizes = j - 1, (1,)
        groups.append((i, sizes))
        j = i
    groups.reverse()
    return _timed(words, groups, style, fps, out_duration, walls)


def _as_word(w: CaptionWord) -> Word:
    return Word(text=w.text, start=w.out_start, end=w.out_end, speaker=w.speaker)


def _timed(words: Sequence[CaptionWord], groups: list[tuple[int, tuple[int, ...]]], style: Style, fps: float, duration: float,
           walls: Sequence[float] = ()) -> list[CaptionPage]:
    c, pages = style.captions, []
    firsts = [g[0] for g in groups] + [len(words)]
    on = [max(0, round(words[i].out_start * fps) - c.lead_frames) for i in firsts[:-1]]
    for t in walls:                                      # the page that starts there starts with the new picture
        f = round(t * fps)
        k = next((k for k in range(len(on)) if (words[firsts[k]].out_start + words[firsts[k]].out_end) / 2 >= t), None)
        if k is not None and f - 0.11 * fps <= round(words[firsts[k]].out_start * fps) <= f + 0.5 * fps:
            on[k] = f
    for k in range(1, len(on)):
        on[k] = max(on[k], on[k - 1] + 1)
    total = round(duration * fps)
    for k, (i, sizes) in enumerate(groups):
        last = words[firsts[k + 1] - 1]
        off = min(total, round((last.out_end + c.tail_s) * fps))
        if k + 1 < len(on) and on[k + 1] - round(last.out_end * fps) < 0.5 * fps:
            off = on[k + 1]                              # no blink between pages of continuous speech
        elif k + 1 < len(on):
            off = min(off, on[k + 1])
        lines, p = [], i
        for s in sizes:
            lines.append(list(words[p:p + s]))
            p += s
        pages.append(CaptionPage(out_start=on[k] / fps, out_end=max(off, on[k] + 1) / fps, lines=lines))
    return pages


def anchor(style: Style, layout: str) -> float:
    a = style.captions.anchor_y
    return a.get(layout, a["single"])


GRIP: dict[int, Literal["top", "middle", "bottom"]] = {-1: "top", 0: "middle", 1: "bottom"}


def anchor_at(plan: EditPlan, style: Style, page: CaptionPage) -> tuple[float, int]:
    """(block centre, grip) for a page: its own place, else the style's. Grip says where a page with fewer lines
    sits inside the full block: 1 on its bottom line, -1 on its top line, 0 in the middle (on a seam between panels)."""
    if page.y is not None:
        return page.y, next(k for k, v in GRIP.items() if v == page.align)
    t = (page.out_start + page.out_end) / 2
    span = next((s for s in plan.layouts if s.out_start <= t < s.out_end), plan.layouts[-1])
    return anchor(style, span.layout), 0


def block_height(style: Style, profile: Profile, one_line: bool = False) -> float:
    """Height of a full block (all lines), or of a block of one line, as a share of the frame."""
    if one_line:
        return (fonts.cap_height(style.fonts.caption, style.captions.size * profile.unit) + 0.3 * style.captions.size * profile.unit) / profile.height
    c, em = style.captions, style.captions.size * profile.unit
    cap = fonts.cap_height(style.fonts.caption, em)
    big = c.emphasis_scale if c.stack_emphasis else 1.0
    return (cap * (c.max_lines - 1 + big) + (c.line_height * em - cap) * (c.max_lines - 1) + 0.3 * em) / profile.height


def place(page: CaptionPage, style: Style, profile: Profile, at: tuple[float, int]) -> PlacedPage:
    """Exact word positions in output pixels for a block at ``at`` (centre, grip), kept inside the safe area."""
    c, s = style.captions, profile.safe
    rows = []
    for line in page.lines:
        em, w = _line_ems(line, style, profile)
        rows.append((line, em, w))
    if not c.stack_emphasis:                             # one page, one size: a line that had to shrink takes the other with it
        small = min(em for _, em, _ in rows)
        rows = [(ln, small, w * small / em) for ln, em, w in rows]
    caps = [fonts.cap_height(_font(style, any(w.emphasis for w in ln)), em) for ln, em, _ in rows]
    # The white gap between lines is the same whatever the line sizes are.
    em0 = c.size * profile.unit
    lead = c.line_height * em0 - fonts.cap_height(style.fonts.caption, em0)
    height = sum(caps) + lead * (len(rows) - 1)
    desc = 0.22 * rows[-1][1]
    spare = max(0.0, block_height(style, profile) * profile.height - height - desc) / 2
    top = at[0] * profile.height - (height + desc) / 2 + at[1] * spare
    top = max(min(top, profile.height - s.bottom - height - desc), float(s.top))
    out: list[Placed] = []
    base = top + caps[0]
    left = profile.width
    right = 0.0
    for k, (line, em, w) in enumerate(rows):
        if k:
            base += lead + caps[k]
        x = s.left if c.align == "left" else (profile.width - w) / 2
        left, right = min(left, x), max(right, x + w)
        for word in line:
            ww = _word_width(word, style, em)
            out.append(Placed(word, display(word.text, style), _font(style, word.emphasis), em, x + ww / 2, base, ww, k))
            x += ww + c.word_gap * em
    return PlacedPage(out, left, top, right, top + height + desc)
