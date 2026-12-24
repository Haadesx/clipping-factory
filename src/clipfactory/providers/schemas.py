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


class SelectIn(In):
    source_title: str
    niche: str | None = None
    lines: str = Field(description="'[number] m:ss speaker: text {what a sound detector guessed}', one sentence a line")
    sentence_ids: list[int]
    min_s: float
    max_s: float
    max_items: int = 4


class Pick(Out):
    """Only pointers, closed choices and short text: the code owns every time."""
    hook_sid: int = Field(description="number of the line the clip opens on")
    payoff_sid: int = Field(description="number of the line that delivers what the opening promised")
    end_sid: int = Field(description="number of the last line of the clip: the payoff, or a short reaction right after it")
    needs_context: Literal["no", "earlier", "later"] = Field(
        description="no: a stranger follows it. earlier: it rests on something said before hook_sid. later: a line after end_sid corrects it or changes its meaning")
    kind: Literal["surprise", "humor", "emotion", "useful", "disagreement", "win_or_fail", "other"]
    strength: int = Field(ge=1, le=5, description="5: people would send it to a friend. 3: fine. 1: filler")
    flags: list[Literal["advert", "accuses_private_person", "medical_claim", "financial_claim", "private_details", "minor", "sexual", "hate",
                        "self_harm"]] = Field(default_factory=list)
    title: str = Field(max_length=90)
    why: str = Field(max_length=240)


class Picks(Out):
    picks: list[Pick] = Field(description="best first; [] when no line in the text earns a clip")


class CompareIn(In):
    niche: str | None = None
    before_a: str = ""
    clip_a: str
    after_a: str = ""
    before_b: str = ""
    clip_b: str
    after_b: str = ""


ClipProblem = Literal["none", "needs_earlier", "misleading_alone", "no_payoff", "advert", "accuses_private_person"]


class Comparison(Out):
    problem_a: ClipProblem
    problem_b: ClipProblem
    winner: Literal["A", "B", "tie"]
    why: str = Field(max_length=200)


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
