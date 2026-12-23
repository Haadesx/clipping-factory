"""The facts a compliance question is asked against. ``None`` means unknown, which never passes a gate."""
from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import Field

from clipfactory.core.models import Campaign, Candidate, Creator, M, PublishPackage, RightsGrant, Source

Action = Literal["ingest", "process", "render", "package", "publish", "submit", "activate_monetization"]
ACTIONS: tuple[str, ...] = ("ingest", "process", "render", "package", "publish", "submit", "activate_monetization")


def today() -> date:
    return datetime.now(UTC).date()


class Actor(M):
    """Who did something. The caller authenticates people; this only records and checks the kind."""
    name: str = Field(min_length=1)
    kind: Literal["human", "agent", "system"]


class ClipFacts(M):
    id: str
    duration_s: float | None = None
    paid: bool | None = None                             # did or will money or goods change hands for this clip
    synthetic_realistic: bool | None = None              # AI made something realistic that did not happen
    paid_label_set: bool | None = None                   # the platform's own paid-promotion switch
    qa_verdict: Literal["pass", "revise", "reject", "human_review"] | None = None
    human_approved: bool = False
    published_platforms: list[str] = Field(default_factory=list)


class AccountFacts(M):
    platform: str
    posts_last_24h: int | None = None
    followers: int | None = None
    region: str | None = None


class OperatorFacts(M):
    commercial_activation: bool = False                  # the operator confirmed they may earn from this
    publishing_enabled: bool = False


class PlatformLimits(M):
    """Per-platform facts, loaded from config/rules. Never typed into Python."""
    platform: str
    min_duration_s: float | None = None
    max_duration_s: float | None = None
    max_posts_per_day: int | None = None
    paid_label_required: bool | None = None
    ai_label_required: bool | None = None
    reused_content_limits: bool | None = None            # platform limits earnings on lightly edited reuse


class Clearance(M):
    """A person looked at one escalated rule for one subject and accepted it. Never lifts a block."""
    rule_id: str
    rule_version: int
    subject_id: str
    by: Actor
    reason: str = Field(min_length=1)
    cleared_on: date
    expires_on: date | None = None
    void: bool = False


class RuleContext(M):
    mode: Literal["production", "research"] = "production"
    today: date = Field(default_factory=today)
    platform: str | None = None
    automated: bool = True
    creator: Creator | None = None
    grant: RightsGrant | None = None
    campaign: Campaign | None = None
    source: Source | None = None
    candidate: Candidate | None = None
    clip: ClipFacts | None = None
    package: PublishPackage | None = None
    account: AccountFacts | None = None
    operator: OperatorFacts = Field(default_factory=OperatorFacts)
    clearances: list[Clearance] = Field(default_factory=list)


class Derived(M):
    """Facts computed from the context so that rule files stay short."""
    evidence_count: int
    strong_evidence_count: int                           # official page or contract, not low confidence
    days_since_verified: int | None
    commercial: bool | None                              # money is attached to this clip
    risk_flags: list[str]
    text: str                                            # everything a viewer or sponsor would read or hear


def derive(ctx: RuleContext) -> Derived:
    evidence = ctx.grant.evidence if ctx.grant else []
    usable = [e for e in evidence if e.verified_on <= ctx.today]
    strong = [e for e in usable if e.kind in ("official", "contract") and e.confidence != "low"
              and ((e.url or "").strip() or (e.note or "").strip())]
    commercial = True if ctx.campaign else (ctx.clip.paid if ctx.clip else None)
    if ctx.clip and ctx.clip.paid:
        commercial = True
    parts: list[Any] = []
    if ctx.candidate:
        parts += [ctx.candidate.title, ctx.candidate.hook, ctx.candidate.summary, ctx.candidate.transcript_text]
    if ctx.package:
        parts += [ctx.package.title, ctx.package.description, " ".join(ctx.package.hashtags)]
    return Derived(
        evidence_count=len(usable),
        strong_evidence_count=len(strong),
        days_since_verified=(ctx.today - max(e.verified_on for e in strong)).days if strong else None,
        commercial=commercial,
        risk_flags=list(ctx.candidate.risk_flags) if ctx.candidate else [],
        text="\n".join(p for p in parts if p),
    )


def context_roots(ctx: RuleContext, action: str, limits: PlatformLimits | None) -> dict[str, Any]:
    roots: dict[str, Any] = {k: getattr(ctx, k) for k in RuleContext.model_fields if k != "clearances"}
    return roots | {"action": action, "limits": limits, "derived": derive(ctx)}
