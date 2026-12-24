"""Settings of the selection stage: ``stages.select`` in the config file. Every number is a house rule."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..core.ids import Stage
from .signals import NAMES

STAGE = Stage("select", 1, ("stages.select",))           # inputs: Transcript, Analysis, Source; model: fingerprints() in selection.py
Selector = Literal["deterministic", "single_llm", "hybrid"]

# Set on the three dev fixtures by averaging the best 60 of 1,500 random settings and rounding towards the first guess.
# Fifteen moments cannot tell neighbouring weights apart; learning.py replaces them once people have chosen between clips.
WEIGHTS: dict[str, float] = {
    "hook_words": 2.0, "stands_alone": 1.0, "ends_complete": 1.25, "payoff_words": 0.5, "topic_edges": 0.75, "energy_change": 0.25,
    "laughter_after": 0.5, "rate_contrast": 0.25, "loudness_contrast": 0.25, "little_dead_air": 0.25, "rare_words": 0.5, "picture_change": 0.0,
    "game_reaction": 0.5, "teaching_shape": 0.75, "length_fit": 0.5,
}


class SelectConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    selector: Selector = "single_llm"                    # hybrid did not clearly beat it on dev at seven times the calls; docs/SELECTION.md
    min_s: float = Field(12.0, gt=0)
    max_s: float = Field(75.0, gt=0)
    preferred_s: float = Field(35.0, gt=0, description="for the deterministic selector only")
    # what a model reads at once
    window_sentences: int = Field(60, ge=5, le=200)
    window_s: float = Field(570.0, gt=0)
    overlap_s: float = Field(60.0, ge=0)
    picks_per_window: int = Field(4, ge=1, le=10)
    # hybrid
    extra_candidates: int = Field(3, ge=0, description="found by code alone, added to the model's own before the comparison")
    most_compared: int = Field(12, ge=2)
    pairs_each: int = Field(4, ge=0, description="other candidates each one is compared with, each pair in both orders")
    rrf_k: float = Field(10.0, gt=0)
    list_weights: dict[Literal["judge", "model", "signals"], float] = {"judge": 1.0, "model": 1.0, "signals": 0.0}   # signals above 0 made it worse on dev
    # edges
    lead_s: float = Field(0.15, ge=0, le=1)
    tail_s: float = Field(0.5, ge=0.3, le=0.8, description="air after the payoff or the laugh")
    # spread
    duplicate_overlap: float = Field(0.4, gt=0, le=1, description="share of the shorter clip")
    same_words: float = Field(0.75, gt=0, le=1, description="cosine above which two clips say the same")
    diversity: float = Field(0.15, ge=0, le=1)
    weights: dict[str, float] = Field(default_factory=dict, description="changes to the defaults in config.WEIGHTS")

    @field_validator("weights")
    @classmethod
    def _known(cls, value: dict[str, float]) -> dict[str, float]:
        if unknown := set(value) - set(NAMES):
            raise ValueError(f"no signal called {', '.join(sorted(unknown))}")
        if any(w < 0 for w in value.values()):
            raise ValueError("a weight cannot be negative")
        return value

    @model_validator(mode="after")
    def _order(self) -> SelectConfig:
        if self.max_s <= self.min_s:
            raise ValueError("max_s must be more than min_s")
        if self.overlap_s >= self.window_s:
            raise ValueError("overlap_s must be less than window_s")
        return self

    def weight(self, name: str) -> float:
        return self.weights.get(name, WEIGHTS[name])

    @classmethod
    def of(cls, cfg: Any = None) -> SelectConfig:
        """From None, a SelectConfig, a mapping, or the application config."""
        if isinstance(cfg, cls):
            return cfg
        if cfg is None:
            return cls()
        section = cfg if isinstance(cfg, Mapping) else getattr(cfg, "stages", {}).get("select", {})
        return cls.model_validate(dict(section))
