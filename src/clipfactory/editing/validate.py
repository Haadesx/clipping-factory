"""Refuse a plan that cannot be rendered well, before any frame is made."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from clipfactory.core.models import EditPlan, Source

from .captions import anchor_at, display, place, too_fast
from .styles import Style, load_profile
from .timeline import Timeline, rational_fps
from .tweaks import style_of

EPS = 1e-4
WARN_CPS = 22.0              # Netflix allows 20 for adults; 22 matches measured speech in shorts
MAX_WPS_GAP = 0.12           # a spoken word may be uncovered by captions for at most this long
MAX_UPSCALE = 3.0            # house rule: softer than this looks like a mistake


class Problem(BaseModel):
    level: Literal["error", "warn"]
    code: str
    at: float | None = None
    detail: str


class PlanError(ValueError):
    def __init__(self, problems: list[Problem]):
        self.problems = problems
        super().__init__("; ".join(f"{p.code}{f' @{p.at:.2f}s' if p.at is not None else ''}: {p.detail}" for p in problems))


def check(plan: EditPlan, source: Source | None = None, style: Style | None = None) -> list[Problem]:
    out: list[Problem] = []

    def err(code: str, detail: str, at: float | None = None) -> None:
        out.append(Problem(level="error", code=code, detail=detail, at=at))

    def warn(code: str, detail: str, at: float | None = None) -> None:
        out.append(Problem(level="warn", code=code, detail=detail, at=at))

    prof = load_profile(plan.profile)
    st = style_of(plan, style)
    if plan.out_width % 2 or plan.out_height % 2:
        err("odd_size", f"{plan.out_width}x{plan.out_height} must be even for 4:2:0")
    if (plan.out_width, plan.out_height) != (prof.width, prof.height):
        err("size_mismatch", f"plan is {plan.out_width}x{plan.out_height}, profile {prof.id} is {prof.width}x{prof.height}")
    if not 10 <= plan.fps <= prof.max_fps + 0.01:
        err("fps", f"{plan.fps:.3f} is outside 10-{prof.max_fps}")

    # ------------------------------------------------ cuts
    if not plan.cuts:
        err("no_cuts", "nothing is kept")
        return out
    fps = float(rational_fps(plan.fps))
    prev = None
    for c in plan.cuts:
        if c.end - c.start < EPS:
            err("empty_cut", f"{c.start:.3f}-{c.end:.3f}", c.start)
        if not 0.5 <= c.speed <= 2.0:
            err("speed", f"{c.speed} is outside 0.5-2.0", c.start)
        if c.start < -EPS or (source and c.end > source.duration_s + 1.5 / fps):
            err("cut_outside_source", f"{c.start:.3f}-{c.end:.3f}", c.start)
        if c.picture_lead_s and (c is plan.cuts[0] or c.speed != 1.0 or c.start - c.picture_lead_s < -EPS):
            err("picture_lead", "only a join between two pieces at normal speed can be split", c.start)
        if prev is not None and c.start < prev - EPS:
            err("cut_overlap", f"starts at {c.start:.3f} before {prev:.3f}", c.start)
        if c.cold and c is plan.cuts[0]:       # a line from later on, replayed first
            if c.end - c.start > 3.05:
                err("cold_open", f"{c.end - c.start:.1f}s; three seconds is the most", c.start)
            continue
        prev = c.end
        if c.speed > 0:
            n = (c.end - c.start) / c.speed * fps
            if c.speed == 1.0 and abs(n - round(n)) > 0.02:
                err("off_grid", f"piece is {n:.3f} frames long; sound and picture would drift", c.start)
    if any(p.level == "error" for p in out):
        return out
    tl = Timeline(plan.cuts, plan.fps)
    for p in tl.shown:
        if p.f1 - p.f0 < 2 or p.src0 < -EPS or (source and p.src1 > source.duration_s + 1.5 / fps):
            err("picture_lead", f"leaves {p.f1 - p.f0} frames of a piece, or reaches outside the source", p.src0)
    dur = tl.duration
    if dur > prof.max_duration_s + EPS:
        err("too_long", f"{dur:.1f}s, {prof.id} allows {prof.max_duration_s:.0f}s")

    # ------------------------------------------------ layouts
    if not plan.layouts:
        err("no_layout", "no picture")
        return out
    at = 0.0
    for s in plan.layouts:
        if abs(s.out_start - at) > 0.5 / fps:
            err("layout_overlap" if s.out_start < at else "layout_gap", f"expected {at:.3f}, got {s.out_start:.3f}", s.out_start)
        if s.out_end - s.out_start < EPS:
            err("empty_layout", s.layout, s.out_start)
        at = s.out_end
        if not s.panels:
            err("no_panel", s.layout, s.out_start)
        for i, p in enumerate(s.panels):
            d = p.dest
            if d.x < -EPS or d.y < -EPS or d.x + d.w > 1 + EPS or d.y + d.h > 1 + EPS or d.w <= 0 or d.h <= 0:
                err("panel_outside_frame", f"panel {i} {d}", s.out_start)
            for q in s.panels[i + 1:]:
                ox = min(d.x + d.w, q.dest.x + q.dest.w) - max(d.x, q.dest.x)
                oy = min(d.y + d.h, q.dest.y + q.dest.h) - max(d.y, q.dest.y)
                if ox > 2 / plan.out_width and oy > 2 / plan.out_height:
                    err("panel_overlap", f"{s.layout}", s.out_start)
            if not p.keys:
                err("no_crop", s.layout, s.out_start)
            last = None
            for k in p.keys:
                b = k.box
                if b.w <= 0 or b.h <= 0 or b.x < -EPS or b.y < -EPS or b.x + b.w > 1 + EPS or b.y + b.h > 1 + EPS:
                    err("crop_outside_source", f"x={b.x:.3f} y={b.y:.3f} w={b.w:.3f} h={b.h:.3f}", k.out_t)
                if last is not None and k.out_t <= last - EPS:
                    err("key_order", "crop keys must move forward in time", k.out_t)
                last = k.out_t
                if source and p.fit == "cover" and b.w > 0 and b.h > 0:
                    have = b.w * source.width / (b.h * source.height)
                    want = d.w * plan.out_width / (d.h * plan.out_height)
                    if abs(have / want - 1) > 0.02:
                        err("stretched", f"crop aspect {have:.3f}, panel {want:.3f}", k.out_t)
                    up = d.h * plan.out_height / (b.h * source.height)
                    if up > MAX_UPSCALE:
                        warn("soft_picture", f"enlarged {up:.1f}x", k.out_t)
    if abs(at - dur) > 0.5 / fps:
        err("layout_gap", f"layouts end at {at:.3f}, clip at {dur:.3f}", at)

    # ------------------------------------------------ captions
    end = -1.0
    safe = prof.safe
    for pg in plan.captions:
        t = pg.out_start
        n_words = sum(len(ln) for ln in pg.lines)
        if not n_words:
            err("empty_page", "caption page with no words", t)
            continue
        if t < end - EPS:
            err("caption_overlap", f"previous page ends at {end:.3f}", t)
        end = pg.out_end
        if pg.out_end <= t or t < -EPS or pg.out_end > dur + 1 / fps:
            err("caption_time", f"{t:.3f}-{pg.out_end:.3f}", t)
            continue
        if len(pg.lines) > 2:
            err("caption_lines", f"{len(pg.lines)} lines", t)
        chars = sum(len(display(w.text, st)) for ln in pg.lines for w in ln) + n_words - 1
        cps = chars / (pg.out_end - t)
        if n_words > 1 and too_fast(chars, pg.out_end - t):
            err("unreadable", f"{cps:.0f} characters per second", t)
        elif cps > WARN_CPS and n_words > 1:
            warn("fast_caption", f"{cps:.0f} characters per second", t)
        for ln in pg.lines:
            for w in ln:
                if w.out_start < t - MAX_WPS_GAP or w.out_end > pg.out_end + MAX_WPS_GAP:
                    err("caption_gap", f"{w.text!r} is spoken at {w.out_start:.2f}-{w.out_end:.2f} outside its page", t)
        box = place(pg, st, prof, anchor_at(plan, st, pg))
        if box.x0 < safe.left - 1 or box.x1 > prof.width - safe.right + 1 or box.y0 < safe.top - 1 or box.y1 > prof.height - safe.bottom + 1:
            err("caption_unsafe", f"box {box.x0:.0f},{box.y0:.0f}-{box.x1:.0f},{box.y1:.0f} leaves the safe area", t)

    # ------------------------------------------------ overlays
    labels = [o for o in plan.overlays if o.kind == "disclosure"]
    if labels and sum(o.out_end - o.out_start for o in labels) < min(dur, 3.0) - EPS:
        err("disclosure_short", "viewers need time to notice and read it (FTC, Disclosures 101)", labels[0].out_start)
    for o in plan.overlays:
        b = o.box
        if b.x < -EPS or b.y < -EPS or b.x + b.w > 1 + EPS or b.y + b.h > 1 + EPS:
            err("overlay_outside_frame", o.kind, o.out_start)
        if o.out_end <= o.out_start or o.out_end > dur + 1 / fps:
            err("overlay_time", f"{o.kind} {o.out_start:.2f}-{o.out_end:.2f}", o.out_start)
        if o.kind in ("text", "disclosure") and not (o.text or "").strip():
            err("overlay_text", o.kind, o.out_start)
        if o.kind in ("text", "disclosure") and (b.y * prof.height < safe.top - 1 or (b.y + b.h) * prof.height > prof.height - safe.bottom + 1):
            err("overlay_unsafe", f"{o.kind} leaves the safe area", o.out_start)
        if o.style.get("role") == "hook" and o.text and (o.out_end - o.out_start) < len(o.text.split()) * 0.2:
            warn("fast_hook", f"{len(o.text.split())} words in {o.out_end - o.out_start:.1f}s", o.out_start)
    return out


def validate(plan: EditPlan, source: Source | None = None, style: Style | None = None) -> list[Problem]:
    """Raise PlanError on any error; return the warnings."""
    found = check(plan, source, style)
    bad = [p for p in found if p.level == "error"]
    if bad:
        raise PlanError(bad)
    return found
