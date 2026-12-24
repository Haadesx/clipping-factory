"""Small corrections to one clip, on top of its style. A quality check or a person asks for them; the plan carries them,
so that the planner, the renderer and the next quality check all read the same look."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import Field, model_validator

from clipfactory.core.models import EditPlan

from .styles import S, Style, _merge, load_profile, load_style


class Tweaks(S):
    caption_shift_ms: int = Field(0, ge=-1500, le=1500)      # plus is later
    caption_bed: int = Field(0, ge=0, le=3)                  # steps of a darker bed and a stronger edge behind the letters
    caption_y: float = Field(0.0, ge=-0.25, le=0.25)         # share of the frame height; plus is lower
    calm: bool = False                                       # fewer words on a page, so that each stays longer
    loose: bool = False                                      # no punch-ins; a shared screen is always shown whole
    crop_side: Literal["left", "right"] | None = None        # which side of a wide picture, or which of two people, to show
    quality: int = Field(0, ge=0, le=6)                      # steps of the encoder's quality setting
    keep: tuple[tuple[float, float], ...] = ()               # source seconds that may not be cut out

    @model_validator(mode="after")
    def _order(self) -> Tweaks:
        if any(b <= a for a, b in self.keep):
            raise ValueError("keep holds pairs of start and end")
        return self

    def plain(self) -> dict[str, Any]:
        """Only what differs from the style; an empty dict when nothing does."""
        return self.model_dump(mode="json", exclude_defaults=True)


def tweaked(style: Style, tweaks: Tweaks | Mapping[str, Any] | None) -> Style:
    t = tweaks if isinstance(tweaks, Tweaks) else Tweaks.model_validate(dict(tweaks or {}))
    c, new = style.captions, {}
    if t.caption_bed:
        new["captions"] = {"scrim": min(1.0, c.scrim + 0.22 * t.caption_bed), "halo": min(1.0, c.halo + 0.2 * t.caption_bed)}
        if c.outline:
            new["captions"]["outline"] = c.outline + 1.5 * t.caption_bed
    if t.calm:
        new.setdefault("captions", {}).update(max_words=max(2, c.max_words - 2), target_words=max(2, c.target_words - 1), min_page_s=c.min_page_s + 0.2)
    if t.loose:
        new["framing"] = {"punch": {"mode": "none", "hide_joins": False}, "screen": {"zoom": 1.0}}
    return Style.model_validate(_merge(style.model_dump(), new)) if new else style


def style_of(plan: EditPlan, style: Style | None = None) -> Style:
    """The look a plan was made with."""
    return tweaked(style or load_style(plan.style, load_profile(plan.profile).aspect), plan.tweaks)
