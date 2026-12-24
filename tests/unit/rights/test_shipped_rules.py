"""Every shipped rule is shown to fire, and known-good work is shown to pass."""
from datetime import timedelta

import pytest
from rights_factory import DAY, campaign, candidate, clip, evidence, good, grant, package, source, use

from clipfactory.core.models import PermissionClass as P
from clipfactory.rights import ACTIONS, AccountFacts, OperatorFacts, RuleContext

ACC = dict(platform="youtube", posts_last_24h=0, followers=5000, region="US")
CC = dict(permission=P.CAMPAIGN_CONDITIONAL, campaign_id="k1")

# rule id, action, outcome, what differs from the known-good context
CASES = [
    ("rights.grant.missing", "ingest", "block", dict(grant=None)),
    ("rights.grant.wrong_source", "ingest", "block", dict(source=source(creator_id="other"))),
    ("rights.grant.wrong_source", "render", "block", dict(use=use(grant_id="g2"))),
    ("rights.grant.other_file", "ingest", "block", dict(grant=grant(files=["b" * 64]))),
    ("rights.grant.other_file", "publish", "block", dict(grant=grant(files=["b" * 64]))),
    ("rights.use.wrong_campaign", "render", "block", dict(use=use(campaign_id="k2"))),
    ("rights.use.wrong_campaign", "publish", "block", dict(use=use(campaign_id=None))),
    ("rights.use.wrong_campaign", "publish", "block", dict(use=use(), campaign=None)),
    ("rights.grant.prohibited", "ingest", "block", dict(grant=grant(permission=P.PROHIBITED))),
    ("rights.grant.unclear", "ingest", "block", dict(grant=grant(permission=P.UNCLEAR))),
    ("rights.grant.unclear", "ingest", "block", dict(grant=grant(permission=P.DIRECT_PERMISSION_REQUIRED))),
    ("rights.grant.noncommercial", "render", "block", dict(grant=grant(permission=P.NONCOMMERCIAL_ONLY))),
    ("rights.grant.expired", "publish", "block", dict(grant=grant(expires_on=DAY - timedelta(days=1)))),
    ("rights.grant.not_started", "ingest", "block", dict(grant=grant(valid_from=DAY + timedelta(days=1)))),
    ("rights.evidence.weak", "ingest", "block", dict(grant=grant(evidence=[]))),
    ("rights.evidence.weak", "ingest", "block", dict(grant=grant(evidence=[evidence(kind="community")]))),
    ("rights.evidence.weak", "ingest", "block", dict(grant=grant(evidence=[evidence(confidence="low")]))),
    ("rights.evidence.weak", "ingest", "block", dict(grant=grant(evidence=[evidence(url=" ", note=None)]))),
    ("rights.evidence.weak", "ingest", "block", dict(grant=grant(evidence=[evidence(verified_on=DAY + timedelta(days=1))]))),
    ("rights.evidence.recheck_due", "publish", "escalate", dict(grant=grant(evidence=[evidence(verified_on=DAY - timedelta(days=31))]))),
    ("rights.grant.unconfirmed_inside", "ingest", "escalate", dict(grant=grant(human_confirmed=False))),
    ("rights.grant.unconfirmed_outside", "package", "block", dict(grant=grant(human_confirmed=False))),
    ("rights.campaign_link", "ingest", "block", dict(grant=grant(**CC | {"campaign_id": "k9"}))),
    ("rights.campaign_link", "ingest", "block", dict(grant=grant(**CC), campaign=None)),
    ("rights.campaign_link", "ingest", "block", dict(grant=grant(permission=P.CAMPAIGN_CONDITIONAL))),
    ("rights.platform_not_covered", "package", "block", dict(platform="tiktok", campaign=None)),
    ("rights.platform_not_covered", "package", "block", dict(grant=grant(platforms=[]))),
    ("rights.editing_not_granted", "render", "block", dict(grant=grant(allows_editing=False))),
    ("rights.editing_not_granted", "render", "block", dict(grant=grant(allows_editing=None))),
    ("rights.monetization_not_granted", "publish", "block", dict(grant=grant(allows_monetization=False))),
    ("rights.monetization_not_granted", "activate_monetization", "block", dict(grant=grant(allows_monetization=None))),
    ("rights.automation_refused", "process", "block", dict(grant=grant(allows_automation=False))),
    ("rights.automation_unstated", "publish", "block", dict(grant=grant(allows_automation=None))),
    ("rights.territory_limited", "publish", "escalate", dict(grant=grant(territory=["US"]))),
    ("rights.restrictions_listed", "render", "escalate", dict(grant=grant(restrictions=["no politics"]))),
    ("rights.third_party_content", "package", "escalate", dict(grant=grant(third_party_content="licensed music"))),
    ("rights.third_party_content", "package", "escalate", dict(grant=grant(third_party_content=None))),
    ("clip.risk_flags", "package", "escalate", dict(candidate=candidate(risk_flags=["third_party_music"]))),
    ("campaign.needed_to_submit", "submit", "block", dict(campaign=None)),
    ("campaign.ended", "render", "block", dict(campaign=campaign(status="ended"))),
    ("campaign.paused", "submit", "block", dict(campaign=campaign(status="paused"))),
    ("campaign.status_unknown", "submit", "escalate", dict(campaign=campaign(status="unknown"))),
    ("campaign.deadline_passed", "submit", "block", dict(campaign=campaign(deadline=DAY - timedelta(days=1)))),
    ("campaign.budget_exhausted", "render", "block", dict(campaign=campaign(budget_remaining_micros=0))),
    ("campaign.terms_not_accepted", "package", "block", dict(campaign=campaign(operator_accepted_terms=False))),
    ("campaign.terms_not_accepted", "ingest", "block", dict(grant=grant(**CC), campaign=campaign(operator_accepted_terms=False))),
    ("campaign.terms_incomplete", "submit", "escalate", dict(campaign=campaign(deadline=None))),
    ("campaign.terms_incomplete", "submit", "escalate", dict(campaign=campaign(budget_remaining_micros=None))),
    ("campaign.terms_incomplete", "submit", "escalate", dict(campaign=campaign(rate_per_1k_micros=None))),
    ("campaign.creator_mismatch", "submit", "block", dict(campaign=campaign(creator_id="c9"))),
    ("campaign.platform_not_listed", "submit", "block", dict(campaign=campaign(platforms=[]))),
    ("campaign.ai_editing", "render", "block", dict(campaign=campaign(allows_ai_editing=False))),
    ("campaign.ai_editing", "render", "escalate", dict(campaign=campaign(allows_ai_editing=None))),
    ("campaign.automation", "submit", "block", dict(campaign=campaign(allows_automation=False))),
    ("campaign.automation", "submit", "escalate", dict(campaign=campaign(allows_automation=None))),
    ("campaign.multi_platform", "submit", "block", dict(campaign=campaign(allows_multi_platform=False), clip=clip(published_platforms=["tiktok"]))),
    ("campaign.too_few_followers", "submit", "block", dict(campaign=campaign(min_followers=10_000))),
    ("campaign.too_few_followers", "submit", "escalate", dict(campaign=campaign(min_followers=1), account=None)),
    ("campaign.region", "submit", "escalate", dict(campaign=campaign(geo=["DE"]))),
    ("campaign.clip_length", "package", "block", dict(campaign=campaign(min_duration_s=60))),
    ("campaign.clip_length", "package", "block", dict(campaign=campaign(max_duration_s=30))),
    ("campaign.required_tags", "submit", "block", dict(campaign=campaign(required_hashtags=["#demo"]))),
    ("campaign.required_tags", "submit", "block", dict(campaign=campaign(required_mentions=["@demo"]))),
    ("campaign.forbidden_topic", "render", "escalate", dict(campaign=campaign(forbidden_topics=["politics"]), candidate=candidate(transcript_text="now, Politics"))),
    ("disclosure.paid_missing", "publish", "block", dict(package=package(disclosure=None))),
    ("disclosure.paid_missing", "submit", "block", dict(package=package(disclosure="  "))),
    ("disclosure.paid_missing", "package", "block", dict(campaign=None, clip=clip(paid=None), package=package(disclosure=None))),
    ("disclosure.platform_switch", "publish", "block", dict(package=package(paid_label=False))),
    ("disclosure.ai_label", "publish", "block", dict(clip=clip(synthetic_realistic=True))),
    ("disclosure.ai_label", "publish", "block", dict(clip=clip(synthetic_realistic=None))),
    ("platform.not_chosen", "package", "block", dict(platform=None)),
    ("platform.no_facts", "package", "escalate", dict(platform="newapp", grant=grant(platforms=["*"]), campaign=campaign(platforms=["newapp"]))),
    ("platform.clip_length", "package", "block", dict(clip=clip(duration_s=181))),
    ("platform.clip_length", "package", "escalate", dict(clip=clip(duration_s=None))),
    ("platform.daily_volume", "publish", "block", dict(account=AccountFacts(**ACC | {"posts_last_24h": 100}))),
    ("platform.daily_volume", "publish", "escalate", dict(account=None)),
    ("platform.reused_content", "activate_monetization", "escalate", {}),
    ("operator.commercial_activation", "publish", "block", dict(operator=OperatorFacts(publishing_enabled=True))),
    ("operator.commercial_activation", "submit", "block", dict(operator=OperatorFacts())),
    ("operator.commercial_activation", "activate_monetization", "block", dict(operator=OperatorFacts())),
    ("operator.publishing_off", "publish", "block", dict(operator=OperatorFacts(commercial_activation=True))),
    ("clip.nothing_to_post", "publish", "block", dict(clip=None)),
    ("clip.nothing_to_post", "submit", "block", dict(package=None)),
    ("clip.qa_not_passed", "publish", "block", dict(clip=clip(qa_verdict="revise"))),
    ("clip.qa_not_passed", "publish", "block", dict(clip=clip(qa_verdict=None))),
    ("clip.not_approved", "publish", "block", dict(clip=clip(human_approved=False))),
    ("research.stays_here", "package", "block", dict(mode="research")),
    ("research.wrong_kind", "process", "block", dict(mode="research", grant=grant(**CC))),
]


def ids(decision):
    return [r.split("@")[0] for r in decision.rule_ids]


@pytest.mark.parametrize("rule,action,outcome,change", CASES, ids=[f"{c[0]}-{c[1]}-{i}" for i, c in enumerate(CASES)])
def test_each_rule_fires(engine, rule, action, outcome, change):
    d = engine.decide(action, good(**change))
    assert rule in ids(d), d
    assert d.outcome == outcome, d


def test_a_permission_for_one_file_covers_that_file(engine):
    assert engine.decide("render", good(grant=grant(files=["a" * 64]))).outcome == "allow"


def test_every_shipped_rule_has_a_case(engine):
    stops = {r.id for r in engine.rules.rules if r.effect != "allow"}
    assert stops == {c[0] for c in CASES}


@pytest.mark.parametrize("action", [a for a in ACTIONS if a != "activate_monetization"])
def test_known_good_commercial_work_passes(engine, action):
    d = engine.decide(action, good())
    assert d.outcome == "allow", d
    assert [r.split("@")[0] for r in d.rule_ids] == ["allow.production.commercial_permission"]


@pytest.mark.parametrize("action", [a for a in ACTIONS if a != "activate_monetization"])
def test_known_good_campaign_work_passes(engine, action):
    assert engine.decide(action, good(grant=grant(**CC))).outcome == "allow"


@pytest.mark.parametrize("action", [a for a in ACTIONS if a != "submit"])
def test_our_own_footage_passes_without_paperwork(engine, action):
    mine = grant(permission=P.OWNED, platforms=[], allows_monetization=None, allows_automation=None, allows_editing=None, evidence=[])
    ctx = good(grant=mine, campaign=None, clip=clip(paid=False), package=package(disclosure=None))
    assert engine.decide(action, ctx).outcome == "allow", engine.explain(action, ctx)


def test_campaign_permission_does_not_cover_platform_ads(engine):
    d = engine.decide("activate_monetization", good(grant=grant(**CC)))
    assert d.outcome == "block" and d.rule_ids[0] == "default.deny"


def test_last_valid_day_still_counts(engine):
    assert engine.decide("ingest", good(grant=grant(expires_on=DAY), campaign=campaign(deadline=DAY))).outcome == "allow"


@pytest.mark.parametrize("permission", list(P))
def test_research_mode_covers_exactly_three_kinds(engine, permission):
    ctx = good(mode="research", grant=grant(permission=permission, campaign_id="k1", human_confirmed=False), campaign=None)
    want = "allow" if permission in (P.OWNED, P.PUBLIC_DOMAIN, P.COMMERCIAL_AUTHORIZED) else "block"
    assert {engine.decide(a, ctx).outcome for a in ("ingest", "process", "render")} == {want}
    assert {engine.decide(a, ctx).outcome for a in ACTIONS[3:]} == {"block"}


@pytest.mark.parametrize("action", ACTIONS)
def test_knowing_nothing_is_a_no(engine, action):
    assert engine.decide(action, RuleContext(today=DAY)).outcome == "block"


def test_before_the_rules_take_effect_the_answer_is_no(engine):
    d = engine.decide("ingest", good(today=DAY - timedelta(days=1)))
    assert d.outcome == "block" and d.rule_ids == ["default.deny"]


def test_removing_any_fact_never_opens_a_gate(engine):
    """Fail closed: forgetting something can only make the answer stricter."""
    rank = {"allow": 0, "escalate": 1, "block": 2}
    base = good(grant=grant(**CC, territory=["US"]), campaign=campaign(allows_automation=False))
    for action in ACTIONS:
        before = rank[engine.decide(action, base).outcome]
        for part in ("grant", "source", "clip", "package", "account", "platform"):
            assert rank[engine.decide(action, base.model_copy(update={part: None})).outcome] >= before, (action, part)
        for field in ("allows_monetization", "allows_automation", "allows_editing", "third_party_content", "campaign_id"):
            ctx = base.model_copy(update={"grant": base.grant.model_copy(update={field: None})})
            assert rank[engine.decide(action, ctx).outcome] >= before, (action, field)


def test_tags_may_sit_in_the_description(engine):
    c = campaign(required_hashtags=["#demo"], required_mentions=["@sponsor"])
    assert engine.decide("submit", good(campaign=c, package=package(description="With @sponsor #Demo"))).outcome == "allow"


def test_all_reasons_are_reported_at_once(engine):
    d = engine.decide("publish", good(grant=grant(allows_monetization=False), operator=OperatorFacts(), clip=clip(human_approved=False)))
    assert {"rights.monetization_not_granted", "operator.commercial_activation", "operator.publishing_off", "clip.not_approved"} <= set(ids(d))
