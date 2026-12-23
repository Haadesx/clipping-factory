import math
import random

import pytest
from rights_factory import campaign, good, grant

from clipfactory.core.models import MICRO
from clipfactory.core.models import PermissionClass as P
from clipfactory.finance.payout import payout
from clipfactory.opportunities.rank import (
    Opportunity,
    Priors,
    TrackRecord,
    ViewRecord,
    assess,
    expected_gross,
    markdown,
    rank,
    rate_estimate,
    view_estimate,
)

D = MICRO
PRIORS = Priors(median_views=2000, sigma_log=1.5, median_uncertainty_log=1.0, acceptance_mean=0.5, acceptance_weight=2, reliability_mean=0.7, reliability_weight=2)
PROVEN = dict(views=ViewRecord(median=2000, sigma_log=1.5, clips=200), acceptance=TrackRecord(good=90, total=100), reliability=TrackRecord(good=49, total=50))


def opp(id="o", camp=None, **kw):
    ctx = kw.pop("context", None) or good(campaign=camp or campaign(min_views=0), clip=None, package=None, candidate=None)
    return Opportunity(**(dict(id=id, context=ctx, clips_planned=10, cost_per_clip_micros=D // 2) | kw))


def test_proven_beats_unknown_with_a_slightly_better_rate(engine):
    unknown = opp("unknown", campaign(rate_per_1k_micros=1_200_000, budget_remaining_micros=None))
    proven = opp("proven", **PROVEN)
    r = {x.id: x for x in rank([unknown, proven], engine, PRIORS)}
    assert r["proven"].rank == 1


def test_wide_uncertainty_does_not_win_even_when_the_average_is_higher(engine):
    risky = opp("risky", campaign(rate_per_1k_micros=2_600_000, min_views=0))
    proven = opp("proven", **PROVEN)
    a, b = rank([risky, proven], engine, PRIORS)
    assert a.id == "proven" and a.net_expected_micros < b.net_expected_micros and a.net_cautious_micros > b.net_cautious_micros


@pytest.mark.parametrize("seed", range(40))
def test_cautious_expected_hopeful_are_ordered(engine, seed):
    rng = random.Random(seed)
    o = opp(camp=campaign(rate_per_1k_micros=rng.randrange(1, 5 * D), min_views=rng.choice([None, 0, 5000]),
                          max_payout_per_clip_micros=rng.choice([None, 20 * D]), max_payout_per_participant_micros=rng.choice([None, 30 * D]),
                          budget_remaining_micros=rng.choice([None, 10 * D, 10**10]), platform_fee_bps=rng.randrange(2000)),
            acceptance=TrackRecord(good=rng.randrange(5), total=5 + rng.randrange(10)))
    r = assess(o, engine, PRIORS)
    assert r.net_cautious_micros <= r.net_expected_micros <= r.net_hopeful_micros
    assert r.net_cautious_micros >= -5 * D, "the worst case is losing the costs"


def test_more_evidence_narrows_the_gap(engine):
    def gap(n):
        r = assess(opp(views=ViewRecord(median=2000, sigma_log=1.5, clips=n), acceptance=TrackRecord(good=n // 2, total=n)), engine, PRIORS)
        return r.net_expected_micros - r.net_cautious_micros
    assert gap(0) > gap(10) > gap(1000)


def test_rate_estimate():
    none = rate_estimate(TrackRecord(), 0.5, 2, 1)
    many = rate_estimate(TrackRecord(good=500, total=1000), 0.5, 2, 1)
    assert none.expected == many.expected == 0.5 and none.cautious < many.cautious
    assert rate_estimate(TrackRecord(good=1, total=1), 1.0, 2, 3).hopeful == 1
    with pytest.raises(ValueError):
        rate_estimate(TrackRecord(good=2, total=1), 0.5, 2, 1)


def test_view_estimate_moves_from_guess_to_evidence():
    few, _ = view_estimate(ViewRecord(median=20_000, clips=1), PRIORS)
    many, _ = view_estimate(ViewRecord(median=20_000, clips=5000), PRIORS)
    assert 2000 < few.expected < many.expected and many.expected == pytest.approx(20_000, rel=0.02)
    assert view_estimate(ViewRecord(median=9e9, clips=0), PRIORS)[0].expected == pytest.approx(2000)


def test_expected_gross_accounts_for_the_spread():
    c = campaign(min_views=0)
    flat = expected_gross(c, 2000, 0)
    assert flat == payout(c, 2000).gross_micros or abs(flat - 2 * D) < 2000
    spread = expected_gross(c, 2000, 1.5)
    assert 2 * D * math.exp(1.5**2 / 2) * 0.7 < spread < 2 * D * math.exp(1.5**2 / 2)
    assert expected_gross(campaign(min_views=100_000), 2000, 1.5) < 0.5 * spread
    assert expected_gross(campaign(max_payout_per_clip_micros=D), 2000, 1.5) < D


def test_budget_and_personal_cap_limit_the_whole_plan(engine):
    r = assess(opp(camp=campaign(budget_remaining_micros=3 * D), **PROVEN, cost_per_clip_micros=0), engine, PRIORS)
    assert 0 < r.net_hopeful_micros <= 3 * D
    r = assess(opp(camp=campaign(max_payout_per_participant_micros=10 * D), **PROVEN, cost_per_clip_micros=0, already_earned_micros=9 * D), engine, PRIORS)
    assert 0 < r.net_hopeful_micros <= D


# -------------------------------------------------------------------- filters
def test_groups(engine):
    items = [
        opp("ready", **PROVEN),
        opp("terms", campaign(operator_accepted_terms=False, rate_per_1k_micros=50 * D), **PROVEN),
        opp("ended", campaign(status="ended", rate_per_1k_micros=90 * D), **PROVEN),
        opp("banned", context=good(grant=grant(permission=P.PROHIBITED))),
        opp("nopay", campaign(rate_per_1k_micros=None)),
        opp("loss", cost_per_clip_micros=500 * D),
    ]
    got = rank(items, engine, PRIORS)
    assert [(r.id, r.status) for r in got] == [("ready", "ready"), ("terms", "needs_action"), ("loss", "not_worth_it"), ("nopay", "pay_unknown"),
                                               ("ended", "blocked"), ("banned", "blocked")]
    assert [r.rank for r in got] == [1, 2, 3, 4, 5, 6]
    terms = got[1]
    assert any("accept" in s.do.lower() for s in terms.next_steps) and any("only you can" in x for x in terms.explanation)


def test_a_high_payer_never_skips_the_rules(engine):
    rich = opp("rich", campaign(rate_per_1k_micros=10_000 * D), context=good(grant=grant(allows_monetization=None), campaign=campaign(rate_per_1k_micros=10_000 * D)))
    assert [r.id for r in rank([rich, opp("ok", **PROVEN)], engine, PRIORS)] == ["ok", "rich"]


def test_operator_switches_and_missing_clips_do_not_hide_an_opportunity(engine):
    from clipfactory.rights import OperatorFacts
    ctx = good(operator=OperatorFacts(), clip=None, package=None)
    assert assess(opp(context=ctx, **PROVEN), engine, PRIORS).status == "ready"


def test_when_nothing_is_ready_the_report_says_what_to_do(engine):
    text = markdown(rank([opp("a", campaign(operator_accepted_terms=False), **PROVEN)], engine, PRIORS))
    assert "Nothing is ready yet" in text and "Next steps:" in text


def test_explanations_admit_what_is_unknown(engine):
    text = " ".join(assess(opp(camp=campaign(budget_remaining_micros=None)), engine, PRIORS).explanation)
    assert "no clips of our own" in text and "no submissions yet" in text and "budget left" in text


def test_a_stated_acceptance_rate_only_counts_as_much_as_configured(engine):
    o = opp(camp=campaign(acceptance_rate=1.0))
    trusting = PRIORS.model_copy(update={"published_rate_weight": 5})
    assert assess(o, engine, trusting).net_expected_micros > assess(o, engine, PRIORS).net_expected_micros
    few = assess(opp(camp=campaign(acceptance_rate=1.0, acceptance_samples=1)), engine, trusting).net_expected_micros
    assert assess(o, engine, PRIORS).net_expected_micros < few < assess(o, engine, trusting).net_expected_micros


def test_repeated_ids_are_refused(engine):
    with pytest.raises(ValueError):
        rank([opp("x"), opp("x")], engine, PRIORS)
