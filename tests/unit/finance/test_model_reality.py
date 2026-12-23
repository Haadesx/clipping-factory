"""Rules real income streams have, each worked out by hand on a world without luck (see ``simple``)."""
import json
import math
from pathlib import Path

import numpy as np
import pytest
from test_model import D, cell, certain, simple

from clipfactory.finance import model as m
from clipfactory.finance.assumptions import Range, load

ROOT = Path(__file__).parents[3]
FIXTURE = ROOT / "tests" / "fixtures" / "financial_assumptions.placeholder.json"
RESEARCH = ROOT / "data" / "financial_assumptions.json"


@pytest.fixture(scope="module")
def raw():
    return json.loads(FIXTURE.read_text())


def rng(low, mode, high, shape="triangular"):
    return dict(low=low, mode=mode, high=high, unit="u", shape=shape, basis="placeholder")


def test_a_lognormal_range_keeps_its_middle(raw):
    """A triangle over 80 / 650 / 16,000 has a median near 5,000; the evidence says half of accounts get under 650."""
    r = Range.model_validate(rng(80, 650, 16_000, "lognormal"))
    x = m.draw(r, np.random.default_rng(1).random(200_000))
    assert np.quantile(x, [0.1, 0.5, 0.9]) == pytest.approx([80, 650, 16_000], rel=0.03)
    assert x.max() < 1_000_000, "tails are cut at the 1st and 99th percentile"
    with pytest.raises(ValueError, match="above 0"):
        Range.model_validate(rng(0, 1, 2, "lognormal"))


@pytest.mark.parametrize("stream,day30", [
    (dict(within_budget_share=certain(0.6)), 90), (dict(cap_per_clip_micros=certain(D // 2)), 75), (dict(min_views_per_clip=certain(1001)), 0),
    (dict(cap_per_month_micros=certain(60 * D)), 60), (dict(all_or_nothing=certain(0)), 0), (dict(all_or_nothing=certain(1)), 150),
])
def test_uncertain_terms_by_hand(raw, stream, day30):
    assert cell(simple(raw, stream)).checkpoints[0].earned_micros.p50 == pytest.approx(day30 * D, rel=1e-6)


def test_all_or_nothing_is_one_draw_for_the_whole_stream(raw):
    a = simple(raw, dict(all_or_nothing=certain(0.3)), trials=2000)
    earned = m.simulate(a, a.scenarios[0], 5).earned.sum(axis=1)
    assert set(np.unique(earned.round())) == {0, 1800 * D} and (earned > 0).mean() == pytest.approx(0.3, abs=0.03)


def test_the_budget_runs_out_before_the_fee_and_after_the_lost_share(raw):
    a = simple(raw, dict(within_budget_share=certain(0.5), cap_per_month_micros=certain(60 * D), fee_bps=1000))
    assert cell(a).checkpoints[0].earned_micros.p50 == 54 * D, "150 posted, 75 in the window, 60 left in the budget, less 10%"


def test_each_platform_has_its_own_minimum_and_cap(raw):
    a = simple(raw, dict(min_views_per_clip=1001))
    a.views.posts_per_clip = 3
    r = cell(a).checkpoints[0]
    assert r.views.p50 == 450_000 and r.earned_micros.p50 == 0, "three posts of 1,000 views never add up to one of 3,000"
    a = simple(raw, dict(cap_per_clip_micros=D // 2))
    a.scenarios[0].posts_per_clip = 3
    assert cell(a).checkpoints[0].earned_micros.p50 == 225 * D


def test_nothing_is_paid_before_the_view_bar_and_old_views_never_pay(raw):
    gate = dict(unlock_views=100_000, window_days=30, review_days=20)
    r = m.simulate(simple(raw, dict(gate=gate)), simple(raw, dict(gate=gate)).scenarios[0], 5)
    # 50,000 views a period: bar reached after two periods, two more in review
    assert (r.earned[:, :4] == 0).all() and (r.earned[:, 4] == 50 * D).all()
    a = simple(raw, dict(gate=dict(unlock_views=150_001, window_days=30)))
    assert cell(a).checkpoints[-1].earned_micros.p90 == 0, "150,000 views in any 30 days never reaches the bar"


def test_a_view_floor_stops_pay_again(raw):
    a = simple(raw, dict(gate=dict(unlock_views=50_000, keep_views=150_001, window_days=30)))
    assert cell(a).checkpoints[-1].earned_micros.p90 == 0
    a.streams["A"].gate.keep_views = 150_000
    r = m.simulate(a, a.scenarios[0], 5)
    assert (r.earned[:, :3] == 0).all() and (r.earned[:, 3:] > 0).all()


def test_the_view_bar_uses_only_that_platforms_views(raw):
    a = simple(raw, dict(gate=dict(unlock_views=100_000, window_days=60)))
    a.scenarios[0].platform_share = {"A": 0.5}
    r = m.simulate(a, a.scenarios[0], 5)
    assert (r.earned[:, :4] == 0).all() and (r.earned[:, 4] == 25 * D).all()


def test_view_bar_in_the_monthly_table(raw):
    a = simple(raw, dict(gate=dict(unlock_views=20_000_000, keep_views=10_000_000, window_days=90)))
    s = a.scenarios[0]
    assert m.by_monthly_views(a, s, 5_000_000).earned_micros.p90 == 0, "15M in 90 days never opens a 20M gate"
    assert m.by_monthly_views(a, s, 10_000_000).earned_micros.p50 == 10_000 * D


def test_withdrawal_fee_is_taken_from_each_withdrawal(raw):
    r = cell(simple(raw, dict(min_withdrawal_micros=120 * D, withdrawal_fee_micros=5 * D // 2)))
    assert r.checkpoints[0].received_micros.p50 == 147_500_000


def test_tax_is_shown_apart_and_only_on_profit(raw):
    a = simple(raw, {}, tax_set_aside_share=certain(0.25))
    c = cell(a).checkpoints[0]
    assert c.tax_set_aside_micros.p50 == 37_500_000 and c.net_cash_micros.p50 == 150 * D
    assert cell(simple(raw, dict(amount_micros=certain(0)), tax_set_aside_share=certain(0.25))).checkpoints[0].tax_set_aside_micros.p90 == 0


def test_unit_figures_by_hand(raw):
    a = simple(raw, dict(qualified_view_share=certain(0.5)))
    a.costs.gpu_minutes_per_clip = Range.model_validate(certain(6))
    a.costs.human_minutes_per_clip = Range.model_validate(certain(12))
    a.costs.human_micros_per_hour = Range.model_validate(certain(10 * D))
    u = cell(a).unit
    assert (u.revenue_per_clip_micros.p50, u.revenue_per_1k_posted_views_micros.p50, u.revenue_per_1k_paid_views_micros.p50) == (D // 2, D // 2, D)
    assert (u.revenue_per_gpu_hour_micros.p50, u.revenue_per_human_hour_micros.p50, u.cost_per_clip_micros.p50) == (5 * D, 5 * D // 2, 2 * D)


def test_scenario_can_fix_a_value(raw):
    a = simple(raw, {})
    a.scenarios[0].fixed = {"views.median_per_clip": 500.0}
    assert cell(a).checkpoints[0].views.p50 == 75_000


# -------------------------------------------------------------------- retainers
def service(**kw):
    base = dict(new_clients_per_month=certain(1), monthly_churn=certain(0), clips_per_client_month=certain(20), minutes_per_clip=certain(15),
                admin_hours_per_client_month=certain(5), sales_hours_per_month=certain(20))
    return dict(kind="retainer", qualified_view_share=None, amount_micros=certain(400 * D), service=base | kw)


def agency(raw, trials=400, hours=2, **kw):
    a = simple(raw, service(**kw), trials=trials, operator_hours_per_day=hours)
    a.scenarios[0].reference_clips_per_day = 0
    a.costs.human_micros_per_hour = Range.model_validate(certain(10 * D))
    return a


def test_clients_arrive_over_time(raw):
    a = agency(raw, trials=2000, hours=24)
    clients = m.simulate(a, a.scenarios[0], 0).clients
    assert clients[:, 2].mean() == pytest.approx(25 / 30, rel=0.1), "one a month, seen on day 25"


def test_reviewer_hours_limit_clients(raw):
    a = agency(raw, new_clients_per_month=certain(50))
    r = m.simulate(a, a.scenarios[0], 0)                 # 60 h a month, 10 h per client
    assert (r.clients[:, -1] == 6).all() and (r.earned[:, -1] == 6 * 400 * D / 3).all()
    assert (r.time[:, -1] == 200 * D).all(), "20 h in ten days, and no selling when full"
    busy = m.simulate(a, a.scenarios[0], 5, fixed={"costs.human_minutes_per_clip": 12}).clients[:, -1]
    assert (busy == 3).all(), "our own clips use 30 of those hours"


def test_no_client_fits_when_one_needs_more_than_there_is(raw):
    a = agency(raw, minutes_per_clip=certain(300), new_clients_per_month=certain(50))
    assert (m.simulate(a, a.scenarios[0], 0).earned == 0).all()


def test_churn_empties_the_book(raw):
    a = agency(raw, monthly_churn=certain(1), new_clients_per_month=certain(1), trials=1000)
    assert m.simulate(a, a.scenarios[0], 0).clients[:, -1].mean() < 1
    with_none, half = (m.simulate(agency(raw, monthly_churn=certain(x)), a.scenarios[0], 0).earned.sum() for x in (0, 0.5))
    assert half < with_none


def test_selling_costs_time_before_the_first_client(raw):
    a = agency(raw, new_clients_per_month=certain(0))
    r = m.simulate(a, a.scenarios[0], 0)
    assert r.earned.sum() == 0 and r.time[0, 0] == pytest.approx(20 / 3 * 10 * D)


def test_client_table_by_hand(raw):
    a = agency(raw)
    t = {x.clients: x for x in m.client_table(a, a.scenarios[0], [1, 3, 10])}
    assert t[3].gross_micros.p50 == 1200 * D and t[3].hours.p50 == 50 and t[3].gross_per_hour_micros.p50 == 24 * D
    assert t[1].probability_over_operator_hours == 0 and t[10].probability_over_operator_hours == 1


# -------------------------------------------------------------------- the research file
def test_tornado_compares_like_with_like(raw):
    """Both ends are the 10th and 90th percentile, whatever the shape."""
    a = simple(raw, dict(amount_micros=rng(D, 2 * D, 3 * D)))
    t = m.tornado(a, a.scenarios[0], day=30, trials=20)[0]
    assert t.assumption == "streams.A.amount_micros" and t.low_value == pytest.approx(D * (1 + math.sqrt(0.2)), rel=1e-4)


def test_house_assumptions_explain_themselves(raw):
    with pytest.raises(ValueError, match="needs a note"):
        Range.model_validate(certain(1) | {"basis": "house assumption"})
    Range.model_validate(certain(1) | {"basis": "docs/commercial/PAYOUT_MECHANICS.md [S1][S4]"})


def test_research_file_loads_and_every_source_exists():
    a = load(RESEARCH)
    assert a.status == "research" and len(a.scenarios) == 5
    from clipfactory.finance.assumptions import ranges
    for path, r in ranges(a):
        assert r.note, path
        if r.basis != "house assumption":
            doc, refs = r.basis.split(" ", 1)
            text = (ROOT / doc).read_text()
            for ref in refs.strip("[]").split("]["):
                assert f"| {ref} |" in text or f"\n{ref} |" in text, f"{path}: {doc} has no source {ref}"


def test_documents_match_the_research_file():
    """The tables in the two documents carry the fingerprint of the inputs that made them."""
    mark = load(RESEARCH).fingerprint[:12]
    for name in ("docs/commercial/PROFITABILITY.md", "docs/ECONOMICS.md"):
        assert mark in (ROOT / name).read_text(), f"{name} is stale: run python -m clipfactory.finance.profitability"


def test_new_youtube_rules_are_in_force():
    gate = load(RESEARCH).streams["A_shorts"].gate
    assert (gate.unlock_views, gate.keep_views, gate.window_days) == (20_000_000, 10_000_000, 90)


