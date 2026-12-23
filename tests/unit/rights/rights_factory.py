"""Known-good records that tests change one fact at a time."""
from datetime import date, timedelta
from pathlib import Path

from clipfactory.core.models import (
    Campaign,
    Candidate,
    Creator,
    Evidence,
    PermissionClass,
    PublishPackage,
    RightsGrant,
    Source,
    SourceUse,
)
from clipfactory.rights import AccountFacts, ClipFacts, OperatorFacts, RuleContext

DAY = date(2026, 12, 23)
RULES = Path(__file__).parents[3] / "config" / "rules"


def evidence(**kw):
    return Evidence(**({"url": "https://example.com/terms", "kind": "official", "confidence": "high", "verified_on": DAY} | kw))


def grant(**kw):
    base = dict(id="g1", creator_id="c1", permission=PermissionClass.COMMERCIAL_AUTHORIZED, platforms=["youtube"],
                allows_monetization=True, allows_automation=True, allows_editing=True, third_party_content="none",
                evidence=[evidence()], human_confirmed=True)
    return RightsGrant(**(base | kw))


def campaign(**kw):
    base = dict(id="k1", name="Demo Campaign", marketplace="demo", status="active", rate_per_1k_micros=1_000_000,
                budget_total_micros=10**9, budget_remaining_micros=10**9, platforms=["youtube"],
                deadline=DAY + timedelta(days=30), allows_ai_editing=True, allows_automation=True, allows_multi_platform=True,
                operator_accepted_terms=True)
    return Campaign(**(base | kw))


def source(**kw):
    base = dict(id="s1", path="/x.mp4", title="t", creator_id="c1", acquisition_method="local_file", sha256="a" * 64,
                duration_s=600, width=1920, height=1080, fps=30)
    return Source(**(base | kw))


def use(**kw):
    return SourceUse(**(dict(id="u1", source_id="s1", grant_id="g1", campaign_id="k1") | kw))


def clip(**kw):
    base = dict(id="clip1", duration_s=45, paid=True, synthetic_realistic=False, qa_verdict="pass",
                human_approved=True)
    return ClipFacts(**(base | kw))


def package(**kw):
    base = dict(clip_id="clip1", platform="youtube", title="A title", description="Words", disclosure="Paid partnership", ai_label=False,
                paid_label=True)
    return PublishPackage(**(base | kw))


def candidate(**kw):
    return Candidate(**(dict(id="cand1", source_id="s1", start=0, end=45) | kw))


def good(**kw):
    """A context in which every action is allowed."""
    base = dict(today=DAY, platform="youtube", creator=Creator(id="c1", name="Creator One"), grant=grant(), campaign=campaign(),
                source=source(), candidate=candidate(), clip=clip(), package=package(),
                account=AccountFacts(platform="youtube", posts_last_24h=0, followers=5000, region="US"),
                operator=OperatorFacts(commercial_activation=True, publishing_enabled=True))
    facts = base | kw
    facts.setdefault("use", use(campaign_id=facts["campaign"].id if facts["campaign"] else None))
    return RuleContext(**facts)
