"""Stage contracts, version 2.1. Every pipeline stage reads and writes these and nothing else.

Rules:
- Times are seconds (float) on the *source* clock unless a field name says ``out_``.
- Pixel geometry is normalised 0..1 of the source frame, so plans survive a proxy swap.
- Money is an integer count of micro-USD (1 USD = 1_000_000) to keep per-view maths exact.
- Anything uncertain carries its uncertainty; ``None`` means unknown and never "fine".
- NaN and infinity are refused everywhere, free-form dictionaries included.

Versions: stored types carry ``schema_version``. A minor version only adds optional fields; a new value in a
``Literal`` or a changed meaning is a major version. Read stored rows with ``load``: it ignores fields a newer minor
version added. Everything else, writing included, refuses unknown fields.
"""
from __future__ import annotations

import json
import math
import re
from datetime import UTC, date, datetime
from enum import StrEnum
from fractions import Fraction
from typing import Annotated, Any, ClassVar, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

MICRO = 1_000_000
SCHEMA_VERSION = "2.1"


def now() -> datetime:
    return datetime.now(UTC)


def _finite(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("NaN and infinity are not allowed")
    for v in value.values() if isinstance(value, dict) else value if isinstance(value, (list, tuple, set)) else ():
        _finite(v)
    return value


Extra = Annotated[dict[str, Any], AfterValidator(_finite)]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class M(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, allow_inf_nan=False)

    # The fields that decide whether work must be repeated; see ids.Stage. None: all of them.
    identity: ClassVar[tuple[str, ...] | None] = None

    def __setattr__(self, name: str, value: Any) -> None:
        old = self.__dict__.get(name)
        try:
            super().__setattr__(name, value)
        except ValidationError:                          # pydantic keeps a value that a model validator refused
            if name in self.__dict__:
                self.__dict__[name] = old
            raise


class Stored(M):
    """A type that is written to disk and read back by later versions of this program."""
    schema_version: str = Field(default=SCHEMA_VERSION, pattern=r"^\d+\.\d+$")


class Span(M):
    start: float
    end: float

    @model_validator(mode="after")
    def _order(self) -> Span:
        if self.end <= self.start:
            raise ValueError("end must be after start")
        return self


class SchemaError(ValueError):
    """The row was written by a program this one does not understand."""


def newer_than_this(version: str) -> bool:
    return tuple(map(int, version.split("."))) > tuple(map(int, SCHEMA_VERSION.split(".")))


def load[T: BaseModel](model: type[T], text: str | bytes) -> T:
    """Read a stored row. A newer minor version keeps its number, so that ``Store`` refuses to write it back
    without the fields dropped here; an older one becomes the current version."""
    data = json.loads(text)
    version = data.get("schema_version") if isinstance(data, dict) else None
    if version is not None and not (isinstance(version, str) and re.fullmatch(r"\d+\.\d+", version)):
        raise SchemaError(f"{model.__name__} has the unreadable schema version {version!r}")
    if version is None or not newer_than_this(version):
        if version is not None:
            data["schema_version"] = SCHEMA_VERSION
        return model.model_validate_json(json.dumps(data))
    if version.split(".")[0] != SCHEMA_VERSION.split(".")[0]:
        raise SchemaError(f"this {model.__name__} has schema version {version}; this program knows {SCHEMA_VERSION}. Update the program.")
    return model.model_validate_json(text, extra="ignore")


class Actor(M):
    """Who did something. The caller authenticates people; ``name`` is the identity it established."""
    name: str = Field(min_length=1)
    kind: Literal["human", "agent", "system"]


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


class Attribution(M):
    """The credit a licence asks for: https://creativecommons.org/licenses/by/4.0/legalcode.en section 3(a)."""
    creator: str = Field(min_length=1)
    title: str | None = None
    url: str = Field(pattern=r"^https?://\S+$")
    license: str = Field(min_length=2)                   # "CC BY 4.0"
    license_url: str = Field(pattern=r"^https?://\S+$")
    changes: str = Field(default="Changed: cut, cropped and captioned", min_length=3)
    notice: str | None = None                            # a copyright or warranty notice the licensor supplied

    def text(self) -> str:
        work = f'"{self.title}" by {self.creator}' if self.title else self.creator
        return " ".join(x for x in (f"Footage: {work}, {self.url}. Licence: {self.license}, {self.license_url}. {self.changes}.", self.notice) if x)


class RightsGrant(Stored):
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
    files: list[str] = Field(default_factory=list)       # sha256 of the only files it covers; empty = whatever is added under it
    restrictions: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    valid_from: date | None = None
    expires_on: date | None = None
    revalidate_after_days: int = 30
    human_confirmed: bool = False                        # an operator read the evidence
    attribution: Attribution | None = None               # the credit every post must carry; None: read it from the evidence


class Creator(Stored):
    id: str
    name: str
    niche: str | None = None
    links: list[str] = Field(default_factory=list)
    notes: str | None = None


# ---------------------------------------------------------------- campaigns
class Campaign(Stored):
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
    acceptance_samples: int | None = Field(default=None, ge=0)   # submissions behind that rate
    payout_delay_days: int | None = None
    rules_text: str | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    operator_accepted_terms: bool = False                # only a human can set this


# ---------------------------------------------------------------- source + analysis
class Source(Stored):
    """A file and the facts about it. What we may do with it is a ``SourceUse``."""
    identity: ClassVar[tuple[str, ...] | None] = ("sha256",)

    id: str                                              # sha256 prefix of the file
    path: str
    title: str
    creator_id: str
    url: str | None = None
    acquired_at: datetime = Field(default_factory=now)
    acquisition_method: Literal["local_file", "watch_folder", "creator_delivery", "official_api", "self_made"]
    sha256: Sha256
    audio_fingerprint: str | None = None
    video_hash: str | None = None                        # perceptual; see media.fingerprint
    duration_s: float
    width: int                                           # as displayed, after rotation
    height: int
    fps: float
    fps_num: int | None = Field(default=None, gt=0)      # the exact rate, 30000/1001
    fps_den: int | None = Field(default=None, gt=0)
    is_vfr: bool | None = None
    rotation: Literal[0, 90, 180, 270] = 0               # degrees clockwise the file asks for; decoding applies it
    video_start_s: float | None = None                   # on the source clock; they differ when one stream starts late
    audio_start_s: float | None = None
    has_audio: bool = True
    niche: str | None = None
    language: str | None = None
    meta: Extra = Field(default_factory=dict)            # notes for people; no stage reads it

    @property
    def rate(self) -> Fraction | None:
        return Fraction(self.fps_num, self.fps_den) if self.fps_num and self.fps_den else None


class SourceUse(Stored):
    """One file used under one permission, for one campaign or none. The same file may have several uses."""
    identity: ClassVar[tuple[str, ...] | None] = ("campaign_id", "disclosure")

    id: str
    source_id: str
    grant_id: str | None = None
    campaign_id: str | None = None
    disclosure: str | None = None                        # on-screen label; a campaign gets the default one without it
    created_at: datetime = Field(default_factory=now)


class Word(M):
    text: str
    start: float
    end: float
    prob: float | None = None
    speaker: str | None = None
    timing: Literal["aligned", "interpolated"] | None = None   # interpolated: spread over a phrase, not heard


class Segment(M):
    """A sentence, or a piece of one that was broken at a pause, a speaker change or its length."""
    id: int
    start: float
    end: float
    text: str
    speaker: str | None = None
    words: list[Word] = Field(default_factory=list)
    sentence_id: int | None = None                       # shared by the pieces of one sentence
    ends_sentence: bool | None = None


class DroppedText(M):
    """Words the engine produced and we refused, so that a person can check them."""
    start: float
    end: float
    text: str
    reason: str


class Transcript(Stored):
    source_id: str
    engine: str
    language: str | None = None
    segments: list[Segment]
    speakers: list[str] = Field(default_factory=list)
    dropped: list[DroppedText] = Field(default_factory=list)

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
    kind: Literal["face", "person"] = "face"
    speaker: str | None = None
    speaker_conf: float | None = None                    # 0..1, given even when too low to name a speaker
    points: list[TrackPoint]


# Signal names with a fixed meaning. A stage may add others; it may not reuse one of these for something else.
SIGNALS: dict[str, str] = {
    "loudness": "dB: momentary LUFS of the mono mix",
    "energy": "0..1: loudness ranked inside this file",
    "laughter": "0..1: laughter, applause or crowd",
    "excitement": "0..1: delivery rising above the last minute's level",
    "speech": "0..1: share of the hop with speech",
    "speech_rate": "syllables a second",
    "motion": "0..1: picture change, cuts left out",
    "faces": "count of tracked faces",
}


class SignalSeries(M):
    """A regularly sampled signal from time zero. ``SIGNALS`` lists the fixed names and their units."""
    name: str
    hop_s: float = Field(gt=0)
    values: list[float]
    method: str | None = None                            # what computed it; "heuristic: ..." is a guess by rule


class SceneCut(M):
    """The first moment of a new picture. ``None`` means a cut of unknown kind; treat it as a camera cut."""
    t: float
    kind: Literal["camera", "slide", "content"] | None = None   # slide, content: only what is shown beside a still camera


class Shot(Span):
    """One camera set-up. Slide and content changes do not end a shot."""
    kind: Literal["talking_head", "two_shot", "gameplay_facecam", "screen_share", "wide", "other"]
    track_ids: list[int] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)


class SpeakerTurn(Span):
    speaker: str


class Region(Span):
    """A fixed part of the frame that shows one thing for a while."""
    kind: Literal["facecam", "content", "screen"]        # content: a game or video; screen: slides, a desktop
    box: Box
    conf: float = Field(default=1.0, ge=0, le=1)
    busy: float | None = Field(default=None, ge=0, le=1)   # share of the looks at which something moved in it; None: not measured
    is_game: bool | None = None                          # a picture that moves by itself, not a screen somebody writes on


class Analysis(Stored):
    source_id: str
    cuts: list[SceneCut] = Field(default_factory=list)   # in time order; a bare number is a cut of unknown kind
    shots: list[Shot] = Field(default_factory=list)      # empty: not classified
    turns: list[SpeakerTurn] = Field(default_factory=list)
    regions: list[Region] = Field(default_factory=list)
    signals: list[SignalSeries] = Field(default_factory=list)
    tracks: list[Track] = Field(default_factory=list)
    silences: list[tuple[float, float]] = Field(default_factory=list)

    @field_validator("cuts", mode="before")
    @classmethod
    def _bare(cls, value: Any) -> Any:
        return [{"t": v} if isinstance(v, (int, float)) else v for v in value] if isinstance(value, (list, tuple)) else value

    @field_validator("cuts")
    @classmethod
    def _sorted(cls, value: list[SceneCut]) -> list[SceneCut]:
        return sorted(value, key=lambda c: c.t)

    @property
    def scene_cuts(self) -> list[float]:
        """Every moment the picture jumps, whatever the kind."""
        return [c.t for c in self.cuts]

    @property
    def camera_cuts(self) -> list[float]:
        return [c.t for c in self.cuts if c.kind in (None, "camera")]

    def signal(self, name: str) -> SignalSeries | None:
        return next((s for s in self.signals if s.name == name), None)

    def region(self, kind: str, start: float, end: float) -> Region | None:
        """The region of this kind that covers most of a stretch of time, if it covers half of it."""
        def shared(r: Region) -> float:
            return min(r.end, end) - max(r.start, start)
        best = max((r for r in self.regions if r.kind == kind), key=shared, default=None)
        return best if best and shared(best) >= 0.5 * (end - start) else None


# ---------------------------------------------------------------- candidates
class ScorePart(M):
    name: str
    value: float | None                                  # 0..1; None: could not be measured, which is not 0
    weight: float
    source: Literal["deterministic", "model", "learned"]
    reason: str | None = None


class Candidate(Stored, Span):
    id: str
    source_id: str
    title: str | None = None
    hook: str | None = None
    summary: str | None = None
    category: str | None = None
    transcript_text: str = ""
    sentence_ids: list[int] = Field(default_factory=list)
    hook_start: float | None = None                      # where the opening line and the pay-off are, inside start..end
    hook_end: float | None = None
    payoff_start: float | None = None
    payoff_end: float | None = None
    needs_context: bool | None = None                    # a viewer who saw nothing before it would be lost
    parts: list[ScorePart] = Field(default_factory=list)
    score: float = 0.0                                   # an editorial rank, not a virality forecast
    ranks: dict[str, int] = Field(default_factory=dict)  # place in each selector's own list, 1 is best
    risk_flags: list[str] = Field(default_factory=list)
    vetoes: list[str] = Field(default_factory=list)      # reasons not to use it, whatever the score
    degraded: list[str] = Field(default_factory=list)    # what was missing when it was judged; empty: nothing
    method: str = "unknown"                              # which selector produced it
    model: str | None = None

    @model_validator(mode="after")
    def _inside(self) -> Candidate:
        for name in ("hook", "payoff"):
            a, b = getattr(self, f"{name}_start"), getattr(self, f"{name}_end")
            if (a is None) != (b is None):
                raise ValueError(f"{name} needs both a start and an end")
            if a is not None and not self.start - 1e-6 <= a < b <= self.end + 1e-6:
                raise ValueError(f"the {name} must lie inside the candidate")
        return self

    @property
    def duration(self) -> float:
        return self.end - self.start

    def with_bounds(self, start: float, end: float, transcript: Transcript) -> Candidate:
        """The same candidate with other edges, and with the words and sentences that lie between them.
        Refuses edges that cut into the hook or the pay-off."""
        inside = [(s, w) for s in transcript.segments for w in s.words if start <= (w.start + w.end) / 2 < end]
        ids = dict.fromkeys(s.sentence_id for s, _ in inside if s.sentence_id is not None)
        return type(self).model_validate(self.model_dump() | {
            "start": start, "end": end, "transcript_text": " ".join(w.text for _, w in inside), "sentence_ids": list(ids)})


# ---------------------------------------------------------------- editing
COLD_OPEN = "cold_open"
CUT_REASONS: dict[str, str] = {                          # Cut.reason: why the source just before the piece was taken out
    COLD_OPEN: "a later line played first; the one piece that may be out of source order, and only as the first",
    "pause": "dead air was shortened",
    "filler": "an 'um' was taken out",
    "stutter": "a word said twice was taken out",
}


class Cut(Span):
    """A kept piece of source. Output time is the running sum of kept pieces / speed.

    ``start`` and ``end`` are where the *sound* is cut. ``picture_lead_s`` moves only the picture's side of the join into
    this piece: 0.1 shows it 0.1 s before it is heard (an L cut), -0.1 lets the piece before run on under the first 0.1 s
    of this one's sound (a J cut). Both sides stay in step with their own source, and the length does not change."""
    speed: float = Field(default=1.0, gt=0)
    reason: str | None = None                            # see CUT_REASONS; None: nothing was taken out
    audio_fade_ms: float | None = Field(default=None, ge=0)   # crossfade into this piece; None: AudioPlan.crossfade_ms
    picture_lead_s: float = Field(default=0.0, ge=-1.0, le=1.0)

    @property
    def cold(self) -> bool:
        return self.reason == COLD_OPEN


class CropKey(M):
    """Where the crop window is at ``out_t``. ``ease`` says how it travels from this key to the *next* one:
    ``hold`` stays and jumps when the next key comes, so a picture cut is a ``hold`` followed by a new key."""
    out_t: float
    box: Box                                             # normalised crop window on the source frame
    ease: Literal["hold", "linear", "smooth"] = "smooth"
    cause: Literal["start", "scene", "join", "speaker", "layout", "follow", "push", "punch"] | None = None   # why the key is here


class Panel(M):
    """One region of the output frame showing one moving crop of the source."""
    dest: Box
    keys: list[CropKey]
    fit: Literal["cover", "contain_blur"] = "cover"
    role: Literal["speaker", "group", "facecam", "content", "full"] | None = None
    track_id: int | None = None                          # the face it follows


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
    y: float | None = None                               # centre of a full caption block, 0..1; None: the style's place
    align: Literal["top", "middle", "bottom"] = "middle"   # where a page with fewer lines sits in that block


class Overlay(M):
    kind: Literal["text", "image", "progress", "disclosure"]
    out_start: float
    out_end: float
    box: Box
    text: str | None = None
    path: str | None = None
    style: Extra = Field(default_factory=dict)


class AudioPlan(M):
    lufs: float = -14.0
    true_peak: float = -1.0                              # dBTP
    crossfade_ms: float = Field(default=12.0, ge=0)
    cleanup: Literal["none", "voice"] = "none"


class EditPlan(Stored):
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
    audio: AudioPlan = Field(default_factory=AudioPlan)
    tweaks: Extra = Field(default_factory=dict)          # corrections to this one clip; see editing.tweaks
    seed: int = 0
    notes: list[str] = Field(default_factory=list)

    @property
    def out_duration(self) -> float:
        return sum((c.end - c.start) / c.speed for c in self.cuts)


class RenderResult(Stored):
    identity: ClassVar[tuple[str, ...] | None] = ("sha256",)

    plan_id: str
    path: str
    sha256: Sha256
    encoder: str
    encoder_fallback: str | None = None                  # why another encoder than the one asked for was used
    duration_s: float
    width: int
    height: int
    fps: float
    size_bytes: int
    wall_s: float
    thumbnail_path: str | None = None
    captions_path: str | None = None
    av_offset_ms: float | None = None                    # audio start minus video start in the finished file
    tools: dict[str, str] = Field(default_factory=dict)  # name -> version of what made it


# ---------------------------------------------------------------- QA
class Check(M):
    name: str
    status: Literal["pass", "warn", "fail", "skip"]
    hard: bool = True                                    # a hard fail blocks; a soft fail lowers the score
    value: float | str | None = None
    limit: float | str | None = None
    detail: str | None = None
    out_start: float | None = None                       # where in the clip, when it is not the whole clip
    out_end: float | None = None
    fix: str | None = None                               # what a revision should change, in words
    source: str | None = None                            # where the limit comes from: a page, a file or "house rule"
    action: Extra | None = None                          # the same as ``fix`` for a program: {"do": "shift_captions", "by_ms": -345}


class QAReport(Stored):
    """A judgement of exact bytes. It cannot say "pass" while a hard check failed, was skipped, or none ran."""
    clip_id: str
    render_sha256: Sha256
    scorer: str = Field(min_length=1)                    # which scorer, with its version
    checks: list[Check]
    score: float
    verdict: Literal["pass", "revise", "reject", "human_review"]
    reasons: list[str] = Field(default_factory=list)
    revision: int = 0

    @model_validator(mode="after")
    def _earned(self) -> QAReport:
        if self.verdict == "pass":
            if not self.checks:
                raise ValueError("a report without checks cannot pass")
            if bad := [f"{c.name} ({c.status})" for c in self.checks if c.hard and c.status in ("fail", "skip")]:
                raise ValueError(f"cannot pass: {', '.join(bad)}")
        return self


class Preference(Stored):
    """One person or model preferred one clip over another."""
    id: str
    winner: str                                          # clip ids
    loser: str
    rater: Actor
    reasons: list[str] = Field(default_factory=list)
    blind: bool                                          # the rater could not tell which method made which clip
    created_at: datetime = Field(default_factory=now)

    @model_validator(mode="after")
    def _two(self) -> Preference:
        if self.winner == self.loser:
            raise ValueError("a preference needs two different clips")
        return self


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


class Clip(Stored):
    """The thing a human approves: one candidate under one use, its current plan and its current render."""
    id: str
    candidate_id: str
    source_id: str
    use_id: str | None = None                            # None: no permission is attached yet
    plan_id: str | None = None
    campaign_id: str | None = None
    render_sha256: Sha256 | None = None
    state: ClipState = ClipState.PLANNED
    created_at: datetime = Field(default_factory=now)


class Approval(M):
    """A person's answer about exact bytes. A new render needs a new one."""
    id: int
    clip_id: str
    render_sha256: Sha256
    outcome: Literal["approved", "rejected", "revoked"]
    actor: Actor
    method: Literal["web_session", "api_token", "cli", "unrecorded"]   # how the actor was authenticated
    note: str | None = None
    reasons: list[str] = Field(default_factory=list)     # distribution.review.Reason codes
    seconds: float | None = Field(default=None, ge=0)    # how long the person looked at the clip
    text_hashes: dict[str, str] = Field(default_factory=dict)   # platform -> hash of the words that were shown with the clip
    created_at: float

    @model_validator(mode="after")
    def _human(self) -> Approval:
        if self.outcome == "approved" and self.actor.kind != "human":
            raise ValueError("only a person can approve a clip")
        return self


class PublishPackage(Stored):
    clip_id: str
    platform: str
    render_sha256: Sha256 | None = None                  # the file these words were written for
    title: str
    description: str
    hashtags: list[str] = Field(default_factory=list)
    disclosure: str | None = None
    ai_label: bool | None = None
    paid_label: bool | None = None                       # the platform's own paid-promotion switch
    privacy: Literal["private", "unlisted", "public"] = "private"   # public only when someone wrote "public"
    thumbnail_t: float | None = None
    scheduled_for: datetime | None = None
    campaign_submission: Extra = Field(default_factory=dict)
    copy_source: Literal["model", "plain"] | None = None   # who wrote title and body
    schedule_basis: str | None = None                    # what the suggested time rests on
    notes: list[str] = Field(default_factory=list)       # what a person should look at


class Publication(Stored):
    """What left this machine, once per clip, platform and account. Written before anything is sent, never removed."""
    id: str
    clip_id: str
    platform: str
    account: str = ""
    adapter: str                                         # youtube, or "by_hand" when a person told us
    render_sha256: Sha256
    package_hash: str
    privacy: Literal["private", "unlisted", "public"] | None = None   # as the platform reported it, else as sent
    state: Literal["claimed", "uploading", "posted", "failed", "uncertain"] = "claimed"
    session_url: str | None = None                       # lets a retry ask about the first attempt; treat it as a secret
    session_for: str | None = None                       # the text and file that session was opened for
    unsure: bool = False                                 # bytes were sent and we have not heard what became of them
    starts: list[float] = Field(default_factory=list)    # times an upload was opened; each one costs quota
    remote_id: str | None = None
    url: str | None = None
    error: str | None = None
    posted_at: datetime | None = None
    recorded_by: str | None = None
    updated_at: float = 0.0

    def public(self) -> dict[str, Any]:
        """Without the session address."""
        return self.model_dump(mode="json", exclude={"session_url", "session_for", "starts", "schema_version"})


class Submission(Stored):
    id: str
    clip_id: str
    platform: str
    campaign_id: str | None = None
    status: Literal["draft", "submitted", "accepted", "rejected", "paid", "withdrawn"] = "draft"
    post_url: str | None = None
    submitted_at: datetime | None = None
    details: Extra = Field(default_factory=dict)


class MetricsSnapshot(Stored):
    clip_id: str
    platform: str
    captured_at: datetime = Field(default_factory=now)
    views: int | None = None
    qualified_views: int | None = None
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    avg_watch_s: float | None = None
    source: Literal["official_api", "manual", "campaign_dashboard"] = "manual"
    extra: Extra = Field(default_factory=dict)


class Decision(Stored):
    """A compliance answer. ``allow`` is only ever produced by an explicit rule."""
    outcome: Literal["allow", "block", "escalate"]
    action: str
    reasons: list[str]
    rule_ids: list[str] = Field(default_factory=list)
    decided_at: datetime = Field(default_factory=now)

    @model_validator(mode="after")
    def _by_rule(self) -> Decision:
        if self.outcome == "allow" and not self.rule_ids:
            raise ValueError("an allow must name the rule that gives it")
        return self


# ---------------------------------------------------------------- money
class LedgerKind(StrEnum):
    ESTIMATED = "estimated"
    PENDING = "pending"
    APPROVED = "approved"
    RECEIVED = "received"
    REJECTED = "rejected"
    COST = "cost"


class LedgerEntry(Stored):
    id: str
    kind: LedgerKind
    earning_id: str | None = None                        # joins the steps of one expected payment; a cost has none
    amount_micros: int
    clip_id: str | None = None
    campaign_id: str | None = None
    source: str                                          # ads | campaign | retainer | revshare | electricity | api | ...
    occurred_at: datetime = Field(default_factory=now)
    evidence: str | None = None                          # required for RECEIVED
    external_ref: str | None = None                      # the payer's own id for this payment
    memo: str | None = None

    @model_validator(mode="after")
    def _proven(self) -> LedgerEntry:
        if self.kind is LedgerKind.RECEIVED and not (self.evidence or "").strip():
            raise ValueError("money counts as received only with evidence (a statement, a payout id)")
        return self


# ---------------------------------------------------------------- LLM usage
class Usage(M):
    """What one request cost, or one call with its repairs and retries added up."""
    task: str
    provider: str
    requested_model: str
    reported_model: str | None = None                    # None: the provider does not say who answered
    model_mismatch: bool = False                         # it answered with a model we do not accept as the one asked for
    call_id: str = ""
    route: str = ""                                      # model alias in our config
    fallback_index: int = 0                              # place in the task's route; 0 is the first choice
    billing: Literal["api", "electricity", "subscription"] = "api"
    prompt_tokens: int = 0
    completion_tokens: int = 0
    tokens_estimated: bool = False                       # the provider sent no counts
    cost_micros: int = 0
    wall_s: float = 0.0
    ok: bool = True
    error: str | None = None
    repaired: bool = False
    unmeasured: bool = False                             # the task sets min_eval and this model has no score for it

    @property
    def model(self) -> str:
        return self.reported_model or self.requested_model


# ---------------------------------------------------------------- machinery
class Job(M):
    id: str
    kind: str
    payload: Extra
    priority: int = 0
    state: Literal["queued", "running", "done", "dead", "cancelled"]
    paused: bool = False
    attempts: int = 0
    max_attempts: int
    run_after: float
    lease_owner: str | None = None
    lease_token: str | None = None
    lease_until: float | None = None
    dedupe_key: str | None = None
    result: Any = None
    error: str | None = None
    dead_reason: str | None = None
    created_at: float
    updated_at: float


class StageRun(M):
    stage: str
    key: str
    subject: str | None = None
    status: Literal["running", "done", "failed"]
    token: str
    attempt: int
    lease_until: float
    output: Any = None
    degraded: str | None = None                          # done without something it wanted; may be done again
    error: str | None = None
    started_at: float
    finished_at: float | None = None
    mine: bool = False                                   # True: the caller must do the work


class Permit(M):
    name: str
    slot: int
    group: str | None = None
    holder: str
    token: str
    acquired_at: float
    expires_at: float


class Event(M):
    id: int
    at: float
    level: Literal["debug", "info", "warning", "error"] = "info"
    kind: str
    subject: str | None = None
    data: Extra = Field(default_factory=dict)
