import random
from fractions import Fraction

import pytest

from clipfactory.core.models import MICRO, Campaign
from clipfactory.finance.costs import Activity, CostRates, WorkDone, cost_of, metrics
from clipfactory.finance.ledger import Totals
from clipfactory.finance.money import fee_ceil, parse_usd, round_half_up, usd
from clipfactory.finance.payout import PayoutError, WithdrawalFee, payout, settle

D = MICRO


def camp(**kw):
    return Campaign(**(dict(id="k", name="K", marketplace="m", rate_per_1k_micros=1 * D) | kw))


@pytest.mark.parametrize("terms,views,gross,limits", [
    ({}, 10_000, 10 * D, []),
    ({}, 999, 999_000, []),
    ({"rate_per_1k_micros": 1}, 999, 0, []),
    ({"min_views": 1000}, 999, 0, ["minimum views"]),
    ({"min_views": 1000}, 1000, D, []),
    ({"max_payout_per_clip_micros": 5 * D}, 10_000, 5 * D, ["per-clip cap"]),
    ({"budget_remaining_micros": 2 * D}, 10_000, 2 * D, ["budget left"]),
    ({"budget_remaining_micros": -5}, 10_000, 0, ["budget left"]),
    ({"flat_fee_micros": 3 * D}, 1000, 4 * D, []),
    ({"rate_per_1k_micros": None, "flat_fee_micros": 3 * D}, 0, 3 * D, []),
    ({"max_payout_per_clip_micros": 5 * D, "budget_remaining_micros": 2 * D}, 10_000, 2 * D, ["per-clip cap", "budget left"]),
])
def test_payout(terms, views, gross, limits):
    p = payout(camp(**terms), views)
    assert (p.gross_micros, p.limited_by) == (gross, limits)


def test_person_cap_counts_earlier_pay():
    c = camp(max_payout_per_participant_micros=8 * D)
    assert payout(c, 10_000, participant_paid_micros=5 * D).gross_micros == 3 * D
    assert payout(c, 10_000, participant_paid_micros=9 * D).gross_micros == 0


def test_fees_round_against_us():
    p = payout(camp(rate_per_1k_micros=1000, platform_fee_bps=1), 1)
    assert (p.gross_micros, p.platform_fee_micros, p.net_micros) == (1, 1, 0)
    assert fee_ceil(10_000, 1) == 1 and fee_ceil(0, 500) == 0


def test_unknown_terms_are_named_and_unknown_pay_is_refused():
    assert payout(camp(), 1).unknown_terms == ["minimum views", "budget left", "per-clip cap", "per-person cap"]
    with pytest.raises(PayoutError, match="no known pay"):
        payout(camp(rate_per_1k_micros=None), 1000)
    with pytest.raises(PayoutError):
        payout(camp(), -1)
    with pytest.raises(PayoutError):
        payout(camp(platform_fee_bps=10_001), 1)


def test_withdrawal_fee_is_paid_once_and_minimum_holds_money_back():
    w = WithdrawalFee(flat_micros=D, bps=100, minimum_micros=10 * D)
    s = settle(camp(), [5000, 5000], withdrawal=w)
    assert (s.gross_micros, s.withdrawal_fee_micros, s.net_micros, s.held_micros) == (10 * D, 1_100_000, 8_900_000, 0)
    s = settle(camp(), [5000], withdrawal=w)
    assert (s.net_micros, s.held_micros, s.withdrawal_fee_micros) == (0, 5 * D, 0)
    assert settle(camp(), [1], withdrawal=WithdrawalFee(flat_micros=D)).net_micros == 0


def random_campaign(rng):
    def maybe(hi):
        return rng.choice([None, rng.randrange(hi)])
    return camp(rate_per_1k_micros=rng.randrange(10 * D), flat_fee_micros=maybe(5 * D), min_views=maybe(20_000),
                max_payout_per_clip_micros=maybe(50 * D), max_payout_per_participant_micros=maybe(100 * D),
                budget_remaining_micros=maybe(200 * D), platform_fee_bps=rng.randrange(3000))


@pytest.mark.parametrize("seed", range(300))
def test_payout_properties(seed):
    rng = random.Random(seed)
    c, views, paid = random_campaign(rng), rng.randrange(200_000), rng.randrange(120 * D)
    p = payout(c, views, participant_paid_micros=paid)
    assert p.gross_micros == p.net_micros + p.platform_fee_micros and p.net_micros >= 0 and p.platform_fee_micros >= 0
    assert p.gross_micros <= p.before_limits_micros
    assert bool(p.limited_by) == (p.gross_micros < p.before_limits_micros) or p.before_limits_micros == 0
    for cap in (c.max_payout_per_clip_micros, c.budget_remaining_micros):
        assert cap is None or p.gross_micros <= cap
    if c.max_payout_per_participant_micros is not None:
        assert p.gross_micros <= max(0, c.max_payout_per_participant_micros - paid)
    more = payout(c, views + rng.randrange(50_000), participant_paid_micros=paid)
    assert more.gross_micros >= p.gross_micros and more.net_micros >= p.net_micros, "more views never pay less"
    assert payout(c, views, participant_paid_micros=paid + rng.randrange(D)).gross_micros <= p.gross_micros


@pytest.mark.parametrize("seed", range(150))
def test_settlement_properties(seed):
    rng = random.Random(1000 + seed)
    c = random_campaign(rng)
    views = [rng.randrange(100_000) for _ in range(rng.randrange(12))]
    before = c.model_copy(deep=True)
    s = settle(c, views, withdrawal=WithdrawalFee(flat_micros=rng.randrange(2 * D), bps=rng.randrange(500), minimum_micros=rng.randrange(20 * D)))
    assert c == before, "the campaign record is not changed"
    assert s.gross_micros == s.platform_fee_micros + s.withdrawal_fee_micros + s.net_micros + s.held_micros
    assert min(s.net_micros, s.held_micros, s.withdrawal_fee_micros) >= 0
    for cap in (c.budget_remaining_micros, c.max_payout_per_participant_micros):
        assert cap is None or s.gross_micros <= cap


# -------------------------------------------------------------------- money
@pytest.mark.parametrize("text,want", [
    ("$1,234.56", 1_234_560_000), ("0.000001", 1), ("(3.00)", -3 * D), ("-3", -3 * D), ("\u22123", -3 * D), ("USD 5", 5 * D), ("5 USD", 5 * D),
    ("-$2.50", -2_500_000), (".5", 500_000), ("0", 0),
])
def test_parse_usd(text, want):
    assert parse_usd(text) == want


@pytest.mark.parametrize("text", ["", "abc", "1.234,56", "12,34", "1e5", "€5", "--3", "(-3)", "0.0000001", "1 2", "nan", "$"])
def test_parse_usd_refuses_guesses(text):
    with pytest.raises(ValueError):
        parse_usd(text)


def test_usd_and_rounding():
    assert [usd(x) for x in (None, 0, 1_234_567_890, -1_500_000, -1)] == ["n/a", "$0.00", "$1,234.57", "-$1.50", "$0.00"]
    assert [round_half_up(Fraction(x, 2)) for x in (1, 3, -1, -3)] == [1, 2, 0, -1]


# -------------------------------------------------------------------- costs and metrics
RATES = CostRates(watts=500, electricity_micros_per_kwh=200_000, storage_micros_per_gb_month=20_000, human_micros_per_hour=30 * D,
                  subscriptions_micros_per_month={"a": 10 * D, "b": 5 * D}, hardware_micros_per_gpu_hour=100_000)


def test_cost_of():
    c = cost_of(WorkDone(gpu_hours=10, human_minutes=90, storage_gb_months=100, api_micros=7, months=0.1), RATES)
    assert (c.electricity_micros, c.hardware_micros, c.storage_micros, c.subscriptions_micros, c.human_micros) == (D, D, 2 * D, 1_500_000, 45 * D)
    assert c.cash_micros == D + 7 + 2 * D + 1_500_000
    assert c.total_micros == c.cash_micros + D + 45 * D


def test_costs_add_up_in_pieces():
    whole = cost_of(WorkDone(gpu_hours=0.3), RATES)
    assert 3 * cost_of(WorkDone(gpu_hours=0.1), RATES).electricity_micros == whole.electricity_micros


def test_metrics_use_money_in_hand_only():
    t = Totals(estimated_micros=99 * D, approved_micros=50 * D, pending_micros=D, received_micros=10 * D, cost_micros=4 * D)
    m = metrics(t, Activity(clips=5, qualified_views=20_000, gpu_hours=2, human_hours=0.5))
    assert m.revenue_per_clip_micros == 2 * D and m.revenue_per_1k_qualified_views_micros == 500_000
    assert m.revenue_per_gpu_hour_micros == 5 * D and m.revenue_per_human_hour_micros == 20 * D
    assert m.cost_per_clip_micros == 800_000 and m.net_micros == 6 * D and m.net_per_clip_micros == 1_200_000
    assert m.still_expected_micros == 51 * D


def test_metrics_with_nothing_done():
    m = metrics(Totals(), Activity())
    assert m.revenue_per_clip_micros is None and m.revenue_per_1k_qualified_views_micros is None and m.net_micros == 0
