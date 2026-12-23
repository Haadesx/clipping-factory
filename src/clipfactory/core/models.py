"""Stage contracts. Every pipeline stage reads and writes these and nothing else.

Rules:
- Times are seconds (float) on the *source* clock unless a field name says ``out_``.
- Pixel geometry is normalised 0..1 of the source frame, so plans survive a proxy swap.
- Money is an integer count of micro-USD (1 USD = 1_000_000) to keep per-view maths exact.
- Anything uncertain carries its uncertainty; ``None`` means unknown and never "fine".
"""
from __future__ import annotations

from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MICRO = 1_000_000


def now() -> datetime:
    return datetime.now(UTC)


class M(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


# ---------------------------------------------------------------- rights
class PermissionClass(StrEnum):
    COMMERCIAL_AUTHORIZED = "commercial_authorized"        # 1
    CAMPAIGN_CONDITIONAL = "campaign_conditional"          # 2
    NONCOMMERCIAL_ONLY = "noncommercial_only"              # 3
    DIRECT_PERMISSION_REQUIRED = "direct_permission_required"  # 4
    UNCLEAR = "unclear"                                    # 5
    PROHIBITED = "prohibited"                              # 6
    OWNED = "owned"                                        # our own media
    PUBLIC_DOMAIN = "public_domain"


class Evidence(M):
    url: str | None = None          # None only for private evidence (a signed licence on disk)
    quote: str | None = None
    note: str | None = None
    kind: Literal["official", "contract", "reporting", "community", "inference"] = "reporting"
    verified_on: date
    confidence: Literal["high", "medium", "low"]


class RightsGrant(M):
    """One permission, from one rights holder, for a stated scope."""
    id: str
    creator_id: str
    permission: PermissionClass
    platforms: list[str] = Field(default_factory=list)   # empty = none stated; "*" = any
    allows_monetization: bool | None = None
    allows_automation: bool | None = None
    allows_editing: bool | None = None
    campaign_id: str | None = None
    territory: list[str] = Field(default_factory=lambda: ["*"])
    third_party_content: str | None = None               # music, gameplay, guests, reacts
    restrictions: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    valid_from: date | None = None
    expires_on: date | None = None
    revalidate_after_days: int = 30
    human_confirmed: bool = False                        # an operator read the evidence


class Creator(M):
    id: str
    name: str
    niche: str | None = None
    links: list[str] = Field(default_factory=list)
    notes: str | None = None


# ---------------------------------------------------------------- campaigns
class Campaign(M):
    id: str
    name: str
    marketplace: str
    sponsor: str | None = None
    creator_id: str | None = None
    url: str | None = None
    status: Literal["active", "paused", "ended", "unknown"] = "unknown"
    rate_per_1k_micros: int | None = None                # payout per 1,000 qualified views
    flat_fee_micros: int | None = None
    budget_total_micros: int | None = None
    budget_remaining_micros: int | None = None
    min_views: int | None = None
    max_payout_per_clip_micros: int | None = None
    max_payout_per_participant_micros: int | None = None
    platform_fee_bps: int = 0
    platforms: list[str] = Field(default_factory=list)
    geo: list[str] = Field(default_factory=list)
    min_followers: int | None = None
    deadline: date | None = None
    source_footage: str | None = None
    allows_ai_editing: bool | None = None
    allows_automation: bool | None = None
    allows_multi_platform: bool | None = None
    disclosure_required: bool | None = None
    required_hashtags: list[str] = Field(default_factory=list)
    required_mentions: list[str] = Field(default_factory=list)
    forbidden_topics: list[str] = Field(default_factory=list)
    min_duration_s: float | None = None
    max_duration_s: float | None = None
    acceptance_rate: float | None = None                 # observed, never assumed
    payout_delay_days: int | None = None
    rules_text: str | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    operator_accepted_terms: bool = False                # only a human can set this


# ---------------------------------------------------------------- source + analysis
class Source(M):
    id: str                                              # sha256 prefix of the file
    path: str
    title: str
    creator_id: str
    grant_id: str | None = None
    campaign_id: str | None = None
    url: str | None = None
    acquired_at: datetime = Field(default_factory=now)
    acquisition_method: Literal["local_file", "watch_folder", "creator_delivery", "official_api", "self_made"]
    sha256: str
    audio_fingerprint: str | None = None
    duration_s: float
    width: int
    height: int
    fps: float
    has_audio: bool = True
    niche: str | None = None
    language: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


class Word(M):
    text: str
    start: float
    end: float
    prob: float | None = None
    speaker: str | None = None


class Segment(M):
    id: int
    start: float
    end: float
    text: str
    speaker: str | None = None
    words: list[Word] = Field(default_factory=list)


class Transcript(M):
    source_id: str
    engine: str
    language: str | None = None
    segments: list[Segment]
    speakers: list[str] = Field(default_factory=list)

    @property
    def words(self) -> list[Word]:
        return [w for s in self.segments for w in s.words]


class Box(M):
    x: float
    y: float
    w: float
    h: float


class TrackPoint(M):
    t: float
    box: Box
    conf: float = 1.0
    speaking: float | None = None                        # 0..1 active-speaker score


class Track(M):
    id: int
    kind: Literal["face", "person", "object"] = "face"
    speaker: str | None = None
    points: list[TrackPoint]


class SignalSeries(M):
    """A regularly sampled signal, e.g. loudness, laughter, motion."""
    name: str
    hop_s: float
    values: list[float]


class Analysis(M):
    source_id: str
    scene_cuts: list[float] = Field(default_factory=list)
    signals: list[SignalSeries] = Field(default_factory=list)
    tracks: list[Track] = Field(default_factory=list)
    silences: list[tuple[float, float]] = Field(default_factory=list)

    def signal(self, name: str) -> SignalSeries | None:
        return next((s for s in self.signals if s.name == name), None)


# ---------------------------------------------------------------- candidates
class ScorePart(M):
    name: str
    value: float                                         # 0..1
    weight: float
    source: Literal["deterministic", "model", "learned"]
    reason: str | None = None


class Candidate(M):
    id: str
    source_id: str
    start: float
    end: float
    title: str | None = None
    hook: str | None = None
    summary: str | None = None
    category: str | None = None
    transcript_text: str = ""
    parts: list[ScorePart] = Field(default_factory=list)
    score: float = 0.0                                   # an editorial rank, not a virality forecast
    risk_flags: list[str] = Field(default_factory=list)
    method: str = "unknown"                              # which selector produced it
    model: str | None = None

    @model_validator(mode="after")
    def _order(self) -> Candidate:
        if self.end <= self.start:
            raise ValueError("candidate end must be after start")
        return self

    @property
    def duration(self) -> float:
        return self.end - self.start


# ---------------------------------------------------------------- editing
class Cut(M):
    """A kept piece of source. Output time is the running sum of kept pieces / speed."""
    start: float
    end: float
    speed: float = 1.0


class CropKey(M):
    out_t: float
    box: Box                                             # normalised crop window on the source frame
    ease: Literal["hold", "linear", "smooth"] = "smooth"


class Panel(M):
    """One region of the output frame showing one moving crop of the source."""
    dest: Box
    keys: list[CropKey]
    fit: Literal["cover", "contain_blur"] = "cover"


class LayoutSpan(M):
    out_start: float
    out_end: float
    layout: str                                          # single | split2 | stack_content | full | letterbox_blur
    panels: list[Panel]


class CaptionWord(M):
    text: str
    out_start: float
    out_end: float
    emphasis: bool = False
    speaker: str | None = None


class CaptionPage(M):
    out_start: float
    out_end: float
    lines: list[list[CaptionWord]]


class Overlay(M):
    kind: Literal["text", "image", "progress", "disclosure"]
    out_start: float
    out_end: float
    box: Box
    text: str | None = None
    path: str | None = None
    style: dict[str, Any] = Field(default_factory=dict)


class EditPlan(M):
    id: str
    candidate_id: str
    source_id: str
    style: str
    profile: str                                         # render profile name
    out_width: int
    out_height: int
    fps: float
    cuts: list[Cut]
    layouts: list[LayoutSpan]
    captions: list[CaptionPage] = Field(default_factory=list)
    overlays: list[Overlay] = Field(default_factory=list)
    audio: dict[str, Any] = Field(default_factory=dict)
    seed: int = 0
    notes: list[str] = Field(default_factory=list)

    @property
    def out_duration(self) -> float:
        return sum((c.end - c.start) / c.speed for c in self.cuts)


class RenderResult(M):
    plan_id: str
    path: str
    sha256: str
    encoder: str
    duration_s: float
    width: int
    height: int
    fps: float
    size_bytes: int
    wall_s: float
    thumbnail_path: str | None = None
    captions_path: str | None = None


# ---------------------------------------------------------------- QA
class Check(M):
    name: str
    status: Literal["pass", "warn", "fail", "skip"]
    hard: bool = True                                    # a hard fail blocks; a soft fail lowers the score
    value: float | str | None = None
    limit: float | str | None = None
    detail: str | None = None


class QAReport(M):
    clip_id: str
    checks: list[Check]
    score: float
    verdict: Literal["pass", "revise", "reject", "human_review"]
    reasons: list[str] = Field(default_factory=list)
    revision: int = 0


# ---------------------------------------------------------------- distribution
class ClipState(StrEnum):
    PLANNED = "planned"
    RENDERED = "rendered"
    QA_FAILED = "qa_failed"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    PUBLISHED = "published"
    SUBMITTED = "submitted"
    RETIRED = "retired"


class PublishPackage(M):
    clip_id: str
    platform: str
    title: str
    description: str
    hashtags: list[str] = Field(default_factory=list)
    disclosure: str | None = None
    ai_label: bool | None = None
    thumbnail_t: float | None = None
    scheduled_for: datetime | None = None
    campaign_submission: dict[str, Any] = Field(default_factory=dict)


class Decision(M):
    """A compliance answer. ``allow`` is only ever produced by an explicit rule."""
    outcome: Literal["allow", "block", "escalate"]
    action: str
    reasons: list[str]
    rule_ids: list[str] = Field(default_factory=list)
    decided_at: datetime = Field(default_factory=now)


# ---------------------------------------------------------------- money
class LedgerKind(StrEnum):
    ESTIMATED = "estimated"
    PENDING = "pending"
    APPROVED = "approved"
    RECEIVED = "received"
    REJECTED = "rejected"
    COST = "cost"


class LedgerEntry(M):
    id: str
    kind: LedgerKind
    amount_micros: int
    clip_id: str | None = None
    campaign_id: str | None = None
    source: str                                          # ads | campaign | retainer | revshare | electricity | api | ...
    occurred_at: datetime = Field(default_factory=now)
    evidence: str | None = None                          # required for RECEIVED
    memo: str | None = None


# ---------------------------------------------------------------- LLM usage
class Usage(M):
    provider: str
    model: str
    task: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_micros: int = 0
    wall_s: float = 0.0
    ok: bool = True
