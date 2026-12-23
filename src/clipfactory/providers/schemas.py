"""Input and output shapes for the tasks in ``config/tasks.yaml``.

Outputs point at things we already have (segment ids) instead of inventing times, and carry reasons a person can
check. Extra keys from a model are ignored; missing or wrong ones are sent back for repair.
"""
from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Out(BaseModel):
    model_config = ConfigDict(extra="ignore")


Score = Annotated[int, Field(ge=0, le=10)]
Risk = Literal["none", "profanity", "violence", "sexual", "hate", "self_harm", "medical_claim", "financial_claim", "political", "private_person",
               "minor", "copyright_music", "brand_unsafe", "needs_context"]


# ---------------------------------------------------------------- select
class ProposeIn(In):
    source_title: str
    niche: str | None = None
    window: str = Field(description="lines of '[segment id] speaker: text'")
    segment_ids: list[int]
    min_s: float
    max_s: float
    max_items: int = 5


class Moment(Out):
    start_segment: int
    end_segment: int
    title: str = Field(max_length=100)
    hook: str = Field(max_length=160, description="what the first two seconds promise, using words from the moment")
    summary: str = Field(max_length=400)
    category: str = Field(max_length=40)
    self_contained: Score = Field(description="makes sense to someone who saw nothing before it")
    payoff: Score = Field(description="the promise is kept inside the moment")
    risks: list[Risk] = Field(default_factory=list)


class Moments(Out):
    moments: list[Moment] = Field(description="best first; empty when nothing is worth watching")


class JudgeIn(In):
    transcript: str
    context_before: str = ""
    context_after: str = ""


class Judgement(Out):
    complete: bool = Field(description="starts and ends on whole thoughts")
    clarity: Score
    tension: Score
    payoff: Score
    novelty: Score
    misleading_without_context: bool
    reason: str = Field(max_length=300)


# ---------------------------------------------------------------- write
class HookIn(In):
    transcript: str
    title: str | None = None
    max_chars: int = 48


class HookOption(Out):
    text: str = Field(min_length=3, max_length=120)
    quote: str = Field(description="the exact words in the transcript this rests on")


class Hooks(Out):
    options: list[HookOption] = Field(min_length=1, max_length=5)


class CopyIn(In):
    platform: str
    transcript: str
    creator_name: str
    required_hashtags: list[str] = Field(default_factory=list)
    required_mentions: list[str] = Field(default_factory=list)
    disclosure: str | None = None
    title_limit: int = 100


class PostCopy(Out):
    title: str = Field(min_length=3, max_length=150)
    description: str = Field(max_length=2000)
    hashtags: list[str] = Field(default_factory=list, max_length=12)


# ---------------------------------------------------------------- sort and check
class CategoriseIn(In):
    transcript: str
    categories: list[str]


class Category(Out):
    category: str
    risks: list[Risk] = Field(default_factory=list)
    reason: str = Field(max_length=200)


class QcIn(In):
    question: str = Field(description="the one thing the deterministic checks could not settle")
    facts: dict[str, Any] = Field(default_factory=dict)


class QcAnswer(Out):
    answer: Literal["ok", "problem", "cannot_tell"]
    evidence: str = Field(max_length=400, description="what is visible or audible, not an opinion")
    frame: int | None = Field(None, description="1-based number of the image that shows it")
