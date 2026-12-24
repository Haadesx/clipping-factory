"""Plan -> ASS script. Every word is its own event at a measured position, so one word can move alone.

Two libass/ffmpeg facts this file works around, both measured (tests/unit/editing/test_ass.py and
tests/integration/test_render.py):
- ffmpeg's ass filter always blends with the BT.601 matrix. Our output is BT.709, so colours are
  pre-distorted and come out exact.
- event times are centiseconds. Events change half a frame before the frame they belong to, so rounding
  can never move them to the wrong frame.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import floor

import numpy as np

from clipfactory.core.models import CaptionPage, EditPlan, Overlay

from . import fonts
from .captions import LABEL_EM, Placed, PlacedPage, anchor_at, place
from .styles import Font, Profile, Style

_M709 = np.array([[0.2126, 0.7152, 0.0722], [-0.114572, -0.385428, 0.5], [0.5, -0.454153, -0.045847]])
_M601 = np.array([[0.299, 0.587, 0.114], [-0.168736, -0.331264, 0.5], [0.5, -0.418688, -0.081312]])
_FIX = np.linalg.inv(_M601) @ _M709


def colour(hexa: str, alpha: float = 1.0) -> str:
    """#RRGGBB -> &HAABBGGRR, corrected for the filter's matrix. ``alpha`` is opacity."""
    return f"&H{round((1 - alpha) * 255):02X}{_bgr(hexa)}"


def _bgr(hexa: str) -> str:
    h = hexa.lstrip("#")
    rgb = np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], dtype=float)
    r, g, b = (int(v) for v in np.clip(np.rint(_FIX @ rgb), 0, 255))
    return f"{b:02X}{g:02X}{r:02X}"


def _c(n: int, hexa: str) -> str:
    return rf"\{n}c&H{_bgr(hexa)}&"


def _a(opacity: float, n: int | None = None) -> str:
    v = f"&H{round((1 - opacity) * 255):02X}&"
    return rf"\{n}a{v}" if n else rf"\alpha{v}"


def _esc(text: str) -> str:
    return text.replace("\\", "\u29f5").replace("{", "(").replace("}", ")").replace("\n", " ")


def _rrect(w: float, h: float, r: float, skew: float = 0.0) -> str:
    """A rounded (or skewed) rectangle in \\p4 units (1/8 px) for smooth edges."""
    def p(x: float, y: float) -> str:
        return f"{round((x + skew * (1 - y / h)) * 8)} {round(y * 8)}"
    r = min(r, w / 2, h / 2)
    if r <= 0:
        return f"m {p(0, 0)} l {p(w, 0)} {p(w, h)} {p(0, h)}"
    k = r * 0.4477
    return (f"m {p(r, 0)} l {p(w - r, 0)} b {p(w - k, 0)} {p(w, k)} {p(w, r)} l {p(w, h - r)} b {p(w, h - k)} {p(w - k, h)} {p(w - r, h)} "
            f"l {p(r, h)} b {p(k, h)} {p(0, h - k)} {p(0, h - r)} l {p(0, r)} b {p(0, k)} {p(k, 0)} {p(r, 0)}")


@dataclass
class Script:
    w: int
    h: int
    fps: float
    events: list[str] = field(default_factory=list)
    used: dict[str, Font] = field(default_factory=dict)

    def cs(self, frame: float) -> int:
        return max(0, floor((frame - 0.5) / self.fps * 100))

    def ms(self, f0: int, frame: float) -> int:
        """Milliseconds from an event that starts at f0 to ``frame``, for \\t."""
        return max(0, round(frame / self.fps * 1000) - self.cs(f0) * 10)

    def add(self, layer: int, f0: int, f1: int, tags: str, text: str) -> None:
        if f1 > f0:
            self.events.append(f"Dialogue: {layer},{_ts(self.cs(f0))},{_ts(self.cs(f1))},D,,0,0,0,,{{{tags}}}{text}")

    def text(self, layer: int, f0: int, f1: int, font: Font, em: float, tags: str, text: str) -> None:
        self.used[font.file] = font
        self.add(layer, f0, f1, rf"\fn{font.family}\b{int(font.bold)}\i{int(font.italic)}\fs{fonts.ass_size(font, em):.2f}{tags}", _esc(text))

    def shape(self, layer: int, f0: int, f1: int, x: float, y: float, path: str, tags: str, an: int = 7) -> None:
        pos = "" if r"\move" in tags else rf"\pos({x:.2f},{y:.2f})"
        self.add(layer, f0, f1, rf"\an{an}{pos}{tags}\p4", path)

    def render(self) -> str:
        # Shapes carry no font of their own; naming one of ours keeps libass from opening a system font.
        base = next(iter(self.used.values())).family if self.used else "Arial"
        head = ("[Script Info]\nScriptType: v4.00+\n"
                f"PlayResX: {self.w}\nPlayResY: {self.h}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n[V4+ Styles]\n"
                "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
                "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
                f"Style: D,{base},40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1\n\n[Events]\n"
                "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
        return head + "\n".join(self.events) + "\n"


def _ts(cs: int) -> str:
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def build(plan: EditPlan, style: Style, profile: Profile) -> Script:
    s = Script(plan.out_width, plan.out_height, plan.fps)
    speakers: list[str | None] = []
    for pg in plan.captions:
        for w in (w for ln in pg.lines for w in ln):
            if w.speaker not in speakers:
                speakers.append(w.speaker)
    for pg in plan.captions:
        placed = place(pg, style, profile, anchor_at(plan, style, pg))
        # On a paper canvas the captions are written straight on it; over a picture they bring their own strip.
        kw = {"strip": layout_at(plan, pg) != "stack_screen"} if style.captions.mode == "marker" else {}
        _MODES[style.captions.mode](s, pg, placed, style, profile, speakers, **kw)
    if style.captions.scrim > 0:
        _bed(s, plan, style, profile)
    cards = [(round(o.out_start * s.fps), round(o.out_end * s.fps)) for o in plan.overlays if o.style.get("role") == "card"]
    for o in plan.overlays:
        if o.style.get("design") == "header":
            at = round(o.out_start * s.fps)              # the band shows one thing at a time: the title or a card
            for a, b in [*cards, (round(o.out_end * s.fps),) * 2]:
                if a > at:
                    _hook(s, o.model_copy(update={"out_start": at / s.fps, "out_end": a / s.fps}), style, profile)
                at = max(at, b)
        elif o.kind == "progress":
            _progress(s, o, style, plan)
        elif o.kind == "disclosure":
            _disclosure(s, o, style, profile)
        elif o.kind == "text":
            (_card if o.style.get("role") == "card" else _hook)(s, o, style, profile)
    return s


def layout_at(plan: EditPlan, pg: CaptionPage) -> str:
    mid = (pg.out_start + pg.out_end) / 2
    return next((x.layout for x in plan.layouts if x.out_start <= mid < x.out_end), plan.layouts[-1].layout)


# -------------------------------------------------------------------- captions
def _bed(s: Script, plan: EditPlan, style: Style, p: Profile) -> None:
    """A soft dark shape hugging each page. On dark footage it cannot be seen; on snow it carries the text."""
    b = 40 * p.unit
    for pg in plan.captions:
        if layout_at(plan, pg) in ("letterbox_blur", "stack_screen", "screen"):
            continue                                     # that surround is already dark
        f0, f1 = _frames(s, pg)
        box = place(pg, style, p, anchor_at(plan, style, pg))
        s.shape(2, f0, f1, box.x0 - 0.7 * b, box.y0 - 0.5 * b, _rrect(box.x1 - box.x0 + 1.4 * b, box.y1 - box.y0 + 0.9 * b, 0.6 * b),
                rf"\bord0\blur{0.62 * b:.0f}{_c(1, style.palette['ink'])}{_a(style.captions.scrim)}\fad(60,0)")


def _frames(s: Script, pg: CaptionPage) -> tuple[int, int]:
    return round(pg.out_start * s.fps), round(pg.out_end * s.fps)


def _on(s: Script, p: Placed, pg0: int, lead: int) -> int:
    """First frame a word is lit: up to ``lead`` frames before the sound, never after it."""
    return max(pg0, floor(p.word.out_start * s.fps) - max(0, lead - 1))


def _xy(p: Placed) -> tuple[float, float]:
    return p.cx, fonts.box_centre_from_baseline(p.font, p.em, p.baseline)


def _accent(p: Placed, style: Style, speakers: list[str | None]) -> str:
    pal = style.palette
    return pal["accent2"] if p.word.speaker in speakers[1:2] and "accent2" in pal else pal["accent"]


def _shadow(s: Script, p: Placed, f0: int, f1: int, style: Style, u: float, extra: str = "", layer: int = 10) -> None:
    c = style.captions
    if c.halo > 0:
        x, y = _xy(p)
        ink = style.palette["ink"]
        s.text(layer + 1, f0, f1, p.font, p.em, rf"\an5\pos({x:.2f},{y + u:.2f}){_sp(p, style)}{_c(1, ink)}{_c(3, ink)}\bord{2.4 * u:.2f}\blur{2.6 * u:.2f}{_a(c.halo)}{extra}", p.text)
    if c.shadow_alpha <= 0 or (c.shadow <= 0 and c.shadow_blur <= 0):
        return
    x, y = _xy(p)
    s.text(layer, f0, f1, p.font, p.em, rf"\an5\pos({x:.2f},{y + c.shadow * u:.2f}){_sp(p, style)}{_c(1, style.palette['ink'])}{_c(3, style.palette['ink'])}"
           rf"\bord{c.shadow_blur * u * 0.35:.2f}\blur{c.shadow_blur * u:.2f}{_a(c.shadow_alpha)}{extra}", p.text)


def _sp(p: Placed, style: Style) -> str:
    t = style.captions.tracking
    return rf"\fsp{t * p.em:.2f}" if t else ""


def _highlight(s, pg, placed: PlacedPage, style, profile, speakers) -> None:
    """Whole phrase there from the start, a little held back; each word comes up to full white as it is said. Only the
    key word takes the speaker's colour, and keeps it."""
    f0, f1 = _frames(s, pg)
    u, pal, c = profile.unit, style.palette, style.captions
    fade = r"\fad(60,0)"
    for p in placed.words:
        x, y = _xy(p)
        a = s.ms(f0, _on(s, p, f0, c.lead_frames))
        lit = _accent(p, style, speakers) if p.word.emphasis else pal["text"]
        _shadow(s, p, f0, f1, style, u, fade)
        s.text(20, f0, f1, p.font, p.em, rf"\an5\pos({x:.2f},{y:.2f}){_sp(p, style)}{_c(1, pal['text'])}{_a(c.dim, 1)}\bord0{fade}"
               rf"\t({a},{a + 70},{_c(1, lit)}{_a(1.0, 1)})", p.text)


def _reveal(s, pg, placed: PlacedPage, style, profile, speakers) -> None:
    """Words land one at a time with a small overshoot; the key word is bigger and coloured."""
    f0, f1 = _frames(s, pg)
    u, pal, c = profile.unit, style.palette, style.captions
    for p in placed.words:
        x, y = _xy(p)
        on = _on(s, p, f0, c.lead_frames)
        f = 1000 / s.fps
        big = p.word.emphasis
        s0, s1 = (62, 109) if big else (80, 104)
        pop = rf"\fscx{s0}\fscy{s0}\t(0,{2 * f:.0f},\fscx{s1}\fscy{s1})\t({2 * f:.0f},{5 * f:.0f},\fscx100\fscy100)"
        o = c.outline * u * (1.25 if big else 1.0)
        _shadow(s, p, on, f1, style, u, pop)
        s.text(11, on, f1, p.font, p.em, rf"\an5\pos({x:.2f},{y:.2f}){_sp(p, style)}\bord{o:.2f}{_c(1, pal['ink'])}{_c(3, pal['ink'])}{pop}", p.text)
        s.text(20, on, f1, p.font, p.em, rf"\an5\pos({x:.2f},{y:.2f}){_sp(p, style)}\bord0{_c(1, _accent(p, style, speakers) if big else pal['text'])}{pop}", p.text)


def _quiet(s, pg, placed: PlacedPage, style, profile, speakers) -> None:
    """A film subtitle: the line fades up as one, the key term in italics. Nothing follows the voice."""
    f0, f1 = _frames(s, pg)
    u, pal = profile.unit, style.palette
    for p in placed.words:
        x, y = _xy(p)
        _shadow(s, p, f0, f1, style, u, r"\fad(110,70)")
        s.text(20, f0, f1, p.font, p.em, rf"\an5\pos({x:.2f},{y:.2f}){_sp(p, style)}\bord0{_c(1, pal['accent'] if p.word.emphasis else pal['text'])}\fad(110,70)", p.text)


def _box(s, pg, placed: PlacedPage, style, profile, speakers) -> None:
    """A thin bar runs along under the word being said. The key word gets a hard-edged plate when it lands, and keeps it."""
    f0, f1 = _frames(s, pg)
    u, pal, c = profile.unit, style.palette, style.captions
    for k, p in enumerate(placed.words):
        x, y = _xy(p)
        on = _on(s, p, f0, c.lead_frames)
        nxt = placed.words[k + 1] if k + 1 < len(placed.words) else None
        off = min(f1, _on(s, nxt, f0, c.lead_frames)) if nxt else f1
        cap, o = fonts.cap_height(p.font, p.em), c.outline * u
        base = rf"\an5\pos({x:.2f},{y:.2f}){_sp(p, style)}"
        lit = _accent(p, style, speakers)
        _shadow(s, p, f0, f1, style, u)
        s.text(11, f0, f1, p.font, p.em, rf"{base}\bord{o:.2f}{_c(1, pal['ink'])}{_c(3, pal['ink'])}", p.text)
        if p.word.emphasis:
            joined = nxt is not None and nxt.word.emphasis and nxt.line == p.line
            before = k > 0 and placed.words[k - 1].word.emphasis and placed.words[k - 1].line == p.line
            py, skew, f = 0.19 * p.em, 0.10 * p.em, 1000 / s.fps
            # One plate under a number and its unit: each word brings its part, and the gap between them is filled.
            x0 = p.cx - p.width / 2 - (0 if before else 0.13 * p.em)
            x1 = p.cx + p.width / 2 + (nxt.cx - nxt.width / 2 - p.cx - p.width / 2 + 1 if joined and nxt else 0.13 * p.em)
            pop = "" if before or joined else rf"\fscx90\fscy84\t(0,{2 * f:.0f},\fscx102\fscy104)\t({2 * f:.0f},{4 * f:.0f},\fscx100\fscy100)"
            s.shape(12, on, f1, (x0 + x1) / 2 + skew / 2, p.baseline - cap / 2, _rrect(x1 - x0, cap + 2 * py, 0, skew), rf"\bord0{_c(1, lit)}{pop}", an=5)
            if on > f0:
                s.text(20, f0, on, p.font, p.em, rf"{base}\bord0{_c(1, pal['text'])}", p.text)
            s.text(20, on, f1, p.font, p.em, rf"{base}\bord0{_c(1, pal['ink'])}", p.text)
            continue
        s.text(20, f0, f1, p.font, p.em, rf"{base}\bord0{_c(1, pal['text'])}", p.text)
        bar = 0.085 * p.em
        s.shape(13, on, off, p.cx - p.width / 2, p.baseline + 0.13 * p.em, _rrect(p.width, bar, 0, 0.6 * bar), rf"\bord{2 * u:.1f}{_c(1, lit)}{_c(3, pal['ink'])}")


def _marker(s, pg, placed: PlacedPage, style, profile, speakers, strip: bool = True) -> None:
    """Ink on paper: grey until it is said, then black. A marker is drawn over the key word."""
    f0, f1 = _frames(s, pg)
    u, pal = profile.unit, style.palette
    lines: dict[int, list[Placed]] = {}
    for p in placed.words:
        lines.setdefault(p.line, []).append(p)
    for ln in lines.values() if strip else ():
        em, cap = ln[0].em, fonts.cap_height(ln[0].font, ln[0].em)
        x0, x1 = ln[0].cx - ln[0].width / 2 - 0.34 * em, ln[-1].cx + ln[-1].width / 2 + 0.34 * em
        y0, y1 = ln[0].baseline - cap - 0.31 * em, ln[0].baseline + 0.31 * em
        s.shape(8, f0, f1, x0, y0 + 5 * u, _rrect(x1 - x0, y1 - y0, 0.16 * em), rf"\bord0\blur{9 * u:.1f}{_c(1, '#000000')}{_a(0.35)}")
        s.shape(9, f0, f1, x0, y0, _rrect(x1 - x0, y1 - y0, 0.16 * em), rf"\bord0{_c(1, pal['paper'])}")
    f = 1000 / s.fps
    for ln in lines.values():
        key = [p for p in ln if p.word.emphasis]
        if key:
            em, cap = key[0].em, fonts.cap_height(key[0].font, key[0].em)
            x0, x1 = key[0].cx - key[0].width / 2 - 0.10 * em, key[-1].cx + key[-1].width / 2 + 0.10 * em
            on = _on(s, key[0], f0, style.captions.lead_frames)
            s.shape(10, on, f1, x0, key[0].baseline - cap - 0.10 * em, _rrect(x1 - x0, cap + 0.24 * em, 0.05 * em, 0.05 * em),
                    rf"\bord0{_c(1, pal['marker'])}\fscx0\t(0,{7 * f:.0f},0.7,\fscx100)")
    for p in placed.words:
        x, y = _xy(p)
        a = s.ms(f0, _on(s, p, f0, style.captions.lead_frames))
        s.text(20, f0, f1, p.font, p.em, rf"\an5\pos({x:.2f},{y:.2f}){_sp(p, style)}\bord0{_c(1, pal['ink'])}{_a(style.captions.dim, 1)}\t({a},{a + 60},{_a(1.0, 1)})", p.text)


_MODES = {"highlight": _highlight, "reveal": _reveal, "quiet": _quiet, "box": _box, "marker": _marker}


# -------------------------------------------------------------------- overlays
def _span(s: Script, o: Overlay) -> tuple[int, int]:
    return round(o.out_start * s.fps), round(o.out_end * s.fps)


def _scrim(s: Script, f0: int, f1: int, y: float, h: float, style: Style, p: Profile, strength: float) -> None:
    b = 60 * p.unit
    s.shape(1, f0, f1, -2 * b, y, _rrect(p.width + 4 * b, h, 0), rf"\bord0\blur{b:.0f}{_c(1, style.palette['ink'])}{_a(strength)}\fad(0,200)")


def _hook(s: Script, o: Overlay, style: Style, p: Profile) -> None:
    f0, f1 = _span(s, o)
    u, pal, font = p.unit, style.palette, style.fonts.title
    em, design = float(o.style["em"]), o.style["design"]
    lines = (o.text or "").split("\n")
    x, y = o.box.x * p.width, o.box.y * p.height
    cap = fonts.cap_height(font, em)
    f = 1000 / s.fps
    dur = s.ms(f0, f1)

    def base(k: int, lead: float) -> float:
        return y + cap + k * em * lead

    def centre(k: int, lead: float) -> float:
        return fonts.box_centre_from_baseline(font, em, base(k, lead))

    if design == "header":                               # the lesson title on its own band, up for the whole clip
        for k, t in enumerate(lines):
            s.text(5, f0, f1, font, em, rf"\an4\pos({x:.2f},{centre(k, 1.16):.2f})\bord0{_c(1, pal['text'])}", t)
        s.shape(5, f0, f1, x - 34 * u, y - 4 * u, _rrect(10 * u, cap + (len(lines) - 1) * em * 1.16 + 8 * u, 0), rf"\bord0{_c(1, pal['accent'])}")
    elif design in ("scrim_left", "chapter"):
        lead = 1.18
        tall = cap + (len(lines) - 1) * em * lead
        _scrim(s, f0, f1, y - 60 * u, tall + 130 * u, style, p, 0.76 if design == "scrim_left" else 0.7)
        if design == "scrim_left":
            s.shape(31, f0, f1, x, y - 34 * u, _rrect(72 * u, 8 * u, 0), rf"\bord0{_c(1, pal['accent'])}\fscx30\t(0,{8 * f:.0f},0.5,\fscx100)\fad(0,160)")
        for k, t in enumerate(lines):
            s.text(30, f0, f1, font, em, rf"\an4\pos({x:.2f},{centre(k, lead):.2f})\bord0{_c(1, pal['text'])}\fad(0,160)", t)
        if design == "chapter":
            wide = max(fonts.width(font, t, em) for t in lines)
            s.shape(31, f0, f1, x, y + tall + 34 * u, _rrect(wide, 3 * u, 0), rf"\bord0{_c(1, pal['accent'])}\fscx0\t({3 * f:.0f},{24 * f:.0f},0.6,\fscx100)\fad(0,160)")
    elif design == "slam":
        lead = 1.13
        out = rf"\t({dur - 3 * f:.0f},{dur},\fscx70\fscy70\alpha&HFF&)"
        for k, t in enumerate(lines):
            last = k == len(lines) - 1 and len(lines) > 1
            pre = rf"\an5\pos({p.width / 2:.2f},{centre(k, lead):.2f})\fscx122\fscy122\t(0,{4 * f:.0f},0.5,\fscx100\fscy100){out}"
            s.text(30, f0, f1, font, em, rf"{pre}\bord{9 * u:.1f}{_c(1, pal['ink'])}{_c(3, pal['ink'])}", t)
            s.text(31, f0, f1, font, em, rf"{pre}\bord0{_c(1, pal['accent'] if last else pal['text'])}", t)
    elif design == "tag":
        lead = 1.42
        for k, t in enumerate(lines):
            w, px, py = fonts.width(font, t, em), 0.30 * em, 0.27 * em
            bw, bh, skew = w + 2 * px, cap + 2 * py, 0.16 * em
            top = base(k, lead) - cap - py
            face, ink = (pal["accent"], pal["ink"]) if k == 0 else (pal["ink"], pal["text"])
            slide = rf"\move({x - 60 * u:.2f},{{Y}},{x + k * 0.22 * em:.2f},{{Y}},0,{(4 + k) * f:.0f})\fad(0,100)"
            s.shape(30 + 2 * k, f0, f1, 0, 0, _rrect(bw, bh, 0, skew), slide.replace("{Y}", f"{top:.2f}") + rf"\bord0{_c(1, face)}")
            cy = centre(k, lead)
            off = px + skew / 2
            s.text(31 + 2 * k, f0, f1, font, em, rf"\an4\move({x - 60 * u + off:.2f},{cy:.2f},{x + k * 0.22 * em + off:.2f},{cy:.2f},0,{(4 + k) * f:.0f})\fad(0,100)\bord0{_c(1, ink)}", t)
    elif design == "paper":
        lead = 1.16
        wide = max(fonts.width(font, t, em) for t in lines)
        px, py = 0.42 * em, 0.40 * em
        bw, bh = wide + 2 * px + 14 * u, cap + (len(lines) - 1) * em * lead + 2 * py
        out = r"\fad(0,120)"
        s.shape(29, f0, f1, x, y - py + 10 * u, _rrect(bw, bh, 10 * u), rf"\bord0\blur{16 * u:.0f}{_c(1, '#000000')}{_a(0.4)}{out}")
        s.shape(30, f0, f1, x, y - py, _rrect(bw, bh, 10 * u), rf"\bord0{_c(1, pal['paper'])}{out}")
        s.shape(31, f0, f1, x, y - py, _rrect(14 * u, bh, 0), rf"\bord0{_c(1, pal['accent'])}{out}")
        for k, t in enumerate(lines):
            s.text(32, f0, f1, font, em, rf"\an4\pos({x + 14 * u + px:.2f},{centre(k, lead):.2f})\bord0{_c(1, pal['ink'])}{out}", t)


def _card(s: Script, o: Overlay, style: Style, p: Profile) -> None:
    """The term or number itself, set large on paper, underlined by hand while it is explained."""
    f0, f1 = _span(s, o)
    u, pal, font = p.unit, style.palette, style.fonts.card or style.fonts.emphasis
    limit = o.box.w * p.width
    em = float(o.style.get("em", style.cards.size * u))
    w = fonts.width(font, o.text or "", em)
    pad = 0.42 * em
    if w + 2 * pad > limit:
        em *= limit / (w + 2 * pad)
        w, pad = fonts.width(font, o.text or "", em), 0.42 * em
    cap, f = fonts.cap_height(font, em), 1000 / s.fps
    bw, bh = w + 2 * pad, cap + 2 * 0.44 * em
    cx, top = (o.box.x * p.width + bw / 2 if o.style.get("align") == "left" else p.width / 2), o.box.y * p.height
    rise = 46 * u

    def move(y: float) -> str:
        return rf"\move({cx:.2f},{y + rise:.2f},{cx:.2f},{y:.2f},0,{6 * f:.0f})\fad(70,110)"

    s.shape(24, f0, f1, 0, 0, _rrect(bw, bh, 14 * u), move(top + bh / 2 + 12 * u) + rf"\bord0\blur{18 * u:.0f}{_c(1, '#000000')}{_a(0.42)}", an=5)
    s.shape(25, f0, f1, 0, 0, _rrect(bw, bh, 14 * u), move(top + bh / 2) + rf"\bord0{_c(1, pal.get('card', pal['paper']))}", an=5)
    base = top + 0.40 * em + cap
    cy = fonts.box_centre_from_baseline(font, em, base)
    s.text(27, f0, f1, font, em, rf"\an5{move(cy)}\bord0{_c(1, pal['ink'])}", o.text or "")
    s.shape(26, f0 + 5, f1, cx - w / 2, base + 0.07 * em, _rrect(w, 0.115 * em, 0.05 * em),
            rf"\bord0{_c(1, pal['accent'])}\fscx0\t(0,{9 * f:.0f},0.6,\fscx100)\fad(0,110)")


def _disclosure(s: Script, o: Overlay, style: Style, p: Profile) -> None:
    f0, f1 = _span(s, o)
    u, font = p.unit, style.fonts.label
    em = LABEL_EM * u
    cap, w = fonts.cap_height(font, em), fonts.width(font, o.text or "", em)
    x, y, px, py = o.box.x * p.width, o.box.y * p.height, 16 * u, 13 * u
    s.shape(40, f0, f1, x, y, _rrect(w + 2 * px, cap + 2 * py, 8 * u), rf"\bord0{_c(1, '#101214')}{_a(0.78)}")
    s.text(41, f0, f1, font, em, rf"\an4\pos({x + px:.2f},{fonts.box_centre_from_baseline(font, em, y + py + cap):.2f})\bord0{_c(1, '#FFFFFF')}", o.text or "")


def _progress(s: Script, o: Overlay, style: Style, plan: EditPlan) -> None:
    f0, f1 = _span(s, o)
    h = o.box.h * plan.out_height
    s.shape(40, f0, f1, 0, o.box.y * plan.out_height, _rrect(plan.out_width, h, 0), rf"\bord0{_c(1, style.palette['accent'])}\fscx0\t(0,{s.ms(f0, f1)},\fscx100)")
