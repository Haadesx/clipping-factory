"""Styles and platform profiles are data. This module only loads and checks them.

A style JSON holds one look; ``aspects`` holds partial overrides per output shape, so a
square version is a re-composition and not a crop of the vertical one.
"""
from __future__ import annotations

import copy
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class S(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


_HERE = Path(__file__).resolve().parents[3]


def root() -> Path:
    env = os.environ.get("CLIPFACTORY_ROOT")
    return Path(env) if env else _HERE


class Font(S):
    file: str                       # relative to assets/fonts
    family: str                     # the name libass looks up (name table id 1)
    bold: bool = False
    italic: bool = False

    @property
    def path(self) -> Path:
        return root() / "assets" / "fonts" / self.file


class Fonts(S):
    caption: Font
    emphasis: Font
    title: Font
    label: Font
    card: Font | None = None          # keyword cards; falls back to ``emphasis``


class Captions(S):
    mode: Literal["highlight", "reveal", "quiet", "box", "marker"]
    case: Literal["upper", "sentence"] = "sentence"
    punctuation: Literal["keep", "light"] = "keep"       # light = keep only ? ! % and in-word marks
    size: float                                          # em size in px on a 1080 px short side
    max_words: int
    target_words: int
    max_lines: int = 2
    max_chars_line: int = 24
    emphasis_scale: float = 1.0
    stack_emphasis: bool = False                         # the emphasised word gets its own, larger line
    line_height: float = 1.12
    word_gap: float = 0.26                               # em
    tracking: float = 0.0                                # em
    align: Literal["center", "left"] = "center"
    one_line_in: list[str] = Field(default_factory=list)   # layouts whose caption band has room for one line only
    anchor_y: dict[str, float]                           # block centre as a share of frame height, by layout
    outline: float = 0.0                                 # px on a 1080 px short side
    shadow: float = 0.0
    shadow_blur: float = 0.0
    shadow_alpha: float = 0.5
    min_page_s: float = 0.7
    sentence_mix: float = 3.0                            # cost of two short sentences on one page; low lets rapid shouts share one
    tail_s: float = 0.35
    lead_frames: int = 2
    scrim: float = 0.0                                   # soft dark bed behind the block, so bright footage cannot swallow it
    halo: float = 0.0                                    # opacity of a tight dark edge round the letters
    dim: float = 1.0                                     # opacity of words not yet spoken


class Emphasis(S):
    min_score: float = 2.0
    min_gap_s: float = 1.6


class Tighten(S):
    enabled: bool = True
    max_gap_s: float = 0.5
    keep_gap_s: float = 0.22
    dramatic_keep_s: float = 0.7
    remove_fillers: bool = True
    min_piece_s: float = 1.0
    lead_s: float = 0.12
    tail_s: float = 0.35
    cold_open_s: float = 0.0                             # longest pay-off line that may be replayed first; 0 = never


class Punch(S):
    mode: Literal["cut", "push", "none"] = "cut"
    scale: float = 1.15
    min_gap_s: float = 4.5
    max_hold_s: float = 3.5
    hide_joins: bool = True
    on_shout: bool = False                               # a shouted line is a reason to go in, not only the key word


class Grade(S):
    """A light grade on people, never on slides or games. 1, 1, 0 leaves the picture alone."""
    contrast: float = 1.0
    saturation: float = 1.0
    warmth: float = 0.0                                  # -1..1


class Screen(S):
    """A shared screen with a webcam beside it, in a tall frame. Shares of the frame height unless it says px."""
    mode: Literal["stack", "turns", "cutaway"] = "stack"   # turns: both, then the speaker alone, and so on; cutaway: never both
    y: float = 0.135                                     # top of the screen
    margin: float = 0.0                                  # px left and right of it
    face_y: float = 0.585                                # top of the speaker's panel
    zoom: float = 0.44                                   # smallest window on the active part, share of the source width; 1 = never
    turn_s: float = 4.5                                  # turns, cutaway: the shortest


class Framing(S):
    two_speakers: Literal["switch", "split", "auto"] = "auto"
    facecam: Literal["stack", "ignore"] = "stack"
    facecam_share: float = 0.45                          # most of the height a webcam over a game may take
    no_face: Literal["letterbox_blur", "center"] = "letterbox_blur"
    letterbox_y: float = 0.5                             # centre of the picture in letterbox_blur
    wide_keep: float = 1.0                               # share of source width shown in letterbox_blur
    screen: Screen = Field(default_factory=Screen)
    surround: Literal["extend", "canvas"] = "extend"     # what fills the frame where no panel is: the picture's own edge, or the canvas
    corner: float = 0.0                                  # px radius of panels that do not reach the frame edge
    eye_y: float = 0.34
    face_h: float = 0.30                                 # wanted face height (forehead to chin) as a share of the frame
    title_eye_y: float = 0.425                           # while the title is up the picture sits lower and looser, so the title
    title_face_h: float = 0.262                          # covers nobody and the caption still clears the chin
    face_max: float = 0.37                               # a punch-in stops here
    max_upscale: float = 2.0
    dead_zone: float = 0.14                              # share of the crop width the face may drift
    move_s: float = 0.6
    min_hold_s: float = 1.2
    punch: Punch = Field(default_factory=Punch)
    grade: Grade = Field(default_factory=Grade)


class Hook(S):
    design: Literal["none", "scrim_left", "slam", "chapter", "tag", "paper"] = "none"
    size: float = 76
    max_s: float = 3.2
    min_s: float = 1.6
    stay: bool = False                                   # over a shared screen, the title stays for the whole clip
    y: float = 0.2
    at: dict[str, float] = Field(default_factory=dict)   # another height for a layout
    max_chars_line: int = 22


class Cards(S):
    enabled: bool = False
    max_count: int = 4
    min_gap_s: float = 5.0
    size: float = 120
    y: float = 0.22                                      # used when no title band is up


class Audio(S):
    cleanup: Literal["voice", "none"] = "voice"
    crossfade_ms: float = 12.0


class Style(S):
    id: str
    name: str
    description: str
    rules: dict[str, str] = Field(default_factory=dict)  # why a number is what it is: a source or "house rule"
    fonts: Fonts
    palette: dict[str, str]
    captions: Captions
    emphasis: Emphasis = Field(default_factory=Emphasis)
    tighten: Tighten = Field(default_factory=Tighten)
    framing: Framing = Field(default_factory=Framing)
    hook: Hook = Field(default_factory=Hook)
    cards: Cards = Field(default_factory=Cards)
    audio: Audio = Field(default_factory=Audio)
    progress: bool = False


class Safe(S):
    """Pixels to keep free on this profile's own frame."""
    top: int
    bottom: int
    left: int
    right: int


class Profile(S):
    id: str
    platform: str
    aspect: Literal["9:16", "1:1", "16:9"]
    width: int
    height: int
    max_fps: float = 60
    max_duration_s: float
    safe: Safe
    lufs: float = -14.0
    true_peak: float = -1.0
    max_video_kbps: int
    sources: dict[str, str]                              # field -> source, or "house rule"

    @property
    def unit(self) -> float:
        """Styles are written for a 1080 px short side."""
        return min(self.width, self.height) / 1080


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out


@lru_cache(maxsize=64)
def _raw(kind: str, name: str) -> str:
    if not name.replace("_", "").replace("-", "").isalnum():
        raise ValueError(f"bad {kind} name: {name!r}")
    path = root() / "config" / kind / f"{name}.json"
    if not path.is_file():
        raise ValueError(f"unknown {kind[:-1]} {name!r}; have {names(kind)}")
    return path.read_text()


def names(kind: Literal["styles", "profiles"]) -> list[str]:
    return sorted(p.stem for p in (root() / "config" / kind).glob("*.json"))


def load_profile(profile: str | Profile) -> Profile:
    return profile if isinstance(profile, Profile) else Profile.model_validate_json(_raw("profiles", profile))


def load_style(style: str | Style, aspect: str = "9:16") -> Style:
    if isinstance(style, Style):
        return style
    data = json.loads(_raw("styles", style))
    aspects = data.pop("aspects", {})
    if aspect not in aspects:
        raise ValueError(f"style {style!r} has no {aspect} variant")
    return Style.model_validate(_merge(data, aspects[aspect]))
