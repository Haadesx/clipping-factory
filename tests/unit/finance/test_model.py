import copy
import json
import re
from pathlib import Path

import numpy as np
import pytest

from clipfactory.finance import model as m
from clipfactory.finance.assumptions import AssumptionError, Assumptions, load, ranges

ROOT = Path(__file__).parents[3]
FIXTURE = ROOT / "tests" / "fixtures" / "financial_assumptions.placeholder.json"
D = 1_000_000


@pytest.fixture(scope="module")
def raw():
    return json.loads(FIXTURE.read_text())


def small(raw, **kw):
    doc = copy.deepcopy(raw) | dict(trials=40, clips_per_day_grid=[5, 25], monthly_views_grid=[10_000, 50_000_000]) | kw
    return Assumptions.model_validate(doc)


@pytest.fixture(scope="module")
def report(raw):
    return m.run(small(raw))


def certain(value):
    return dict(low=value, mode=value, high=value, unit="u", basis="placeholder")


def simple(raw, stream, clips=5, **kw):
    """Everything certain, so the answer can be worked out by hand."""
    doc = copy.deepcopy(raw)
    doc |= dict(trials=20, clip_leakage={}, revenue_leakage={}, clips_per_day_grid=[clips])
    doc["views"] = dict(median_per_clip=certain(1000), sigma_log=certain(0), saturation_exponent=certain(0), saturation_reference_clips_per_day=10,
                        ramp_days=certain(0), starting_share=certain(1))
    doc["costs"] = {k: certain(0) for k in doc["costs"]}
    base = dict(label="s", kind="per_view", amount_micros=certain(1 * D), qualified_view_share=certain(1), acceptance=certain(1),
                reliability=certain(1), monetisation_delay_days=certain(0), payout_delay_days=certain(0))
    doc["streams"] = {"A": {k: v for k, v in (base | stream).items() if v is not None}}
    doc["scenarios"] = [dict(id="one", label="One", streams=["A"], reference_clips_per_day=clips)]
    return Assumptions.model_validate(doc | kw)


def cell(a):
    return m.by_volume(a, a.scenarios[0], a.clips_per_day_grid[0])


# -------------------------------------------------------------------- arithmetic by hand
def test_per_view_by_hand():
    a = simple(json.loads(FIXTURE.read_text()), {})
    r = cell(a)
    day30 = r.checkpoints[0]
    assert day30.views.p50 == 150_000 and day30.earned_micros.p50 == 150 * D == day30.received_micros.p50
    assert r.late_monthly_views.p50 == 150_000 and r.first_payout_day.p50 == 10 and r.first_payout_day.probability == 1


@pytest.mark.parametrize("stream,day30", [
    (dict(qualified_view_share=certain(0.5)), 75), (dict(reliability=certain(0.5)), 75), (dict(fee_bps=1000), 135),
    (dict(cap_per_clip_micros=D // 2), 75), (dict(cap_per_month_micros=60 * D), 60), (dict(min_views_per_clip=1001), 0),
    (dict(monetisation_delay_days=certain(20)), 50), (dict(kind="per_clip", qualified_view_share=None, amount_micros=certain(2 * D)), 300),
    (dict(kind="per_action", actions_per_view=certain(0.001), amount_micros=certain(3 * D)), 450),
    (dict(kind="per_month", qualified_view_share=None, amount_micros=certain(90 * D)), 90),
    (dict(kind="per_month", qualified_view_share=None, amount_micros=certain(90 * D), ramp_days=certain(30)), 45),
])
def test_other_terms_by_hand(raw, stream, day30):
    assert cell(simple(raw, stream)).checkpoints[0].earned_micros.p50 == pytest.approx(day30 * D, rel=1e-6)


def test_payout_delay_and_minimum_withdrawal(raw):
    assert cell(simple(raw, dict(payout_delay_days=certain(30)))).first_payout_day.p50 == 40
    r = cell(simple(raw, dict(min_withdrawal_micros=120 * D)))
    assert r.first_payout_day.p50 == 30 and r.checkpoints[0].received_micros.p50 == 150 * D
    never = cell(simple(raw, dict(min_withdrawal_micros=10**12)))
    assert never.first_payout_day.p10 is None and never.first_payout_day.probability == 0 and never.checkpoints[-1].received_micros.p90 == 0


def test_costs_and_break_even(raw):
    a = simple(raw, {})
    costs = a.costs.model_copy(update={"setup_micros": a.costs.setup_micros.model_copy(update=dict(low=100 * D, mode=100 * D, high=100 * D)),
                                       "human_minutes_per_clip": a.costs.human_minutes_per_clip.model_copy(update=dict(low=6, mode=6, high=6)),
                                       "human_micros_per_hour": a.costs.human_micros_per_hour.model_copy(update=dict(low=5 * D, mode=5 * D, high=5 * D))})
    r = cell(a.model_copy(update={"costs": costs}))
    assert r.break_even_day_cash.p50 == 20, "50 in per period against 100 up front"
    assert r.break_even_day_with_time.p50 == 40, "25 a period left after paying for time"
    assert r.operator_hours_per_day.p50 == 0.5 and r.probability_over_operator_hours == 0


def test_no_income_is_never_break_even(raw):
    r = cell(simple(raw, dict(amount_micros=certain(0))))
    assert r.break_even_day_cash.p50 is None


def test_electricity_matches_the_cost_module(raw):
    from clipfactory.finance.costs import CostRates, WorkDone, cost_of
    a = simple(raw, {})
    up = {"gpu_minutes_per_clip": 6, "watts": 500, "electricity_micros_per_kwh": 200_000}
    costs = a.costs.model_copy(update={k: getattr(a.costs, k).model_copy(update=dict(low=v, mode=v, high=v)) for k, v in up.items()})
    got = cell(a.model_copy(update={"costs": costs})).checkpoints[0].cash_cost_micros.p50
    rates = CostRates(watts=500, electricity_micros_per_kwh=200_000, storage_micros_per_gb_month=0, human_micros_per_hour=0)
    assert got == cost_of(WorkDone(gpu_hours=15), rates).electricity_micros


# -------------------------------------------------------------------- shape of the world
def test_views_are_heavy_tailed(raw):
    a = small(raw)
    r = m.simulate(a, a.scenarios[2], 25)
    per_trial = r.views.sum(axis=1)
    assert per_trial.mean() > np.median(per_trial) * 1.1
    a = simple(raw, {}, clips=100)
    a.views.sigma_log = a.views.sigma_log.model_copy(update=dict(low=2, mode=2, high=2))
    v = cell(a).late_views_per_posted_clip
    assert v.p50 > 4 * 1000, "the average clip is far above the median clip (1,000)"


def test_views_per_clip_fall_with_volume(raw):
    a = small(raw, clips_per_day_grid=[5, 10, 25, 50, 100])
    got = [m.by_volume(a, a.scenarios[2], c).late_views_per_posted_clip.p50 for c in a.clips_per_day_grid]
    assert got == sorted(got, reverse=True) and got[-1] < 0.7 * got[0]


def test_accounts_grow_and_each_leak_costs_money(raw):
    a = small(raw)
    base = m.simulate(a, a.scenarios[2], 25)
    assert base.views[:, -1].mean() > 2 * base.views[:, 0].mean()
    for path in ("clip_leakage.human_approval", "revenue_leakage.claims_and_strikes", "streams.B.acceptance", "streams.B.reliability"):
        r = dict(ranges(a))[path]
        lo, hi = (m.simulate(a, a.scenarios[2], 25, fixed={path: v}).earned.sum() for v in (r.low, r.high))
        assert lo < hi, path


def test_exclusive_streams_never_share_a_clip(raw):
    a = small(raw)
    s, n = a.scenarios[4], a.trials
    d = m.Draws(a, s, n, np.random.default_rng(1))
    money = m._Money(a, s, d, n)
    spans = [money.line[x][1:] for x in ("B", "D", "F")]
    for i, (s1, e1) in enumerate(spans):
        for s2, e2 in spans[i + 1:]:
            assert np.all((e1 <= s2) | (e2 <= s1))
        assert np.all(e1 <= 1)


def test_same_seed_same_answer_other_seed_other_answer(raw):
    a = small(raw)
    s = a.scenarios[2]
    assert m.by_volume(a, s, 25) == m.by_volume(a, s, 25)
    b = small(raw, seed=8)
    assert m.by_volume(b, s, 25) != m.by_volume(a, s, 25)


def test_fixing_one_assumption_leaves_the_others_alone(raw):
    a = small(raw)
    s = a.scenarios[2]
    base = m.Draws(a, s, 40, np.random.default_rng(1))
    fixed = m.Draws(a, s, 40, np.random.default_rng(1), {"views.median_per_clip": 5.0})
    changed = [p for p, _ in ranges(a) if not np.array_equal(base[p], fixed[p])]
    assert changed == ["views.median_per_clip"]


def test_draws_stay_in_range_and_shares_stay_below_one(raw):
    doc = copy.deepcopy(raw)
    doc["scenarios"][0]["multipliers"] = {"streams.B.acceptance": 50}
    a = Assumptions.model_validate(doc)
    d = m.Draws(a, a.scenarios[0], 5000, np.random.default_rng(1))
    assert d["streams.B.acceptance"].max() == 1
    r = a.views.ramp_days
    x = d["views.ramp_days"]
    assert r.low <= x.min() and x.max() <= r.high and x.mean() == pytest.approx((r.low + r.mode + r.high) / 3, rel=0.03)


# -------------------------------------------------------------------- report
EXACT_BY_NATURE = {"schema_version", "seed", "trials", "horizon_days", "tornado_day", "clips_per_day", "monthly_views", "day", "rank",
                   "low_value", "high_value", "probability", "probability_positive_net_after_time", "probability_over_operator_hours"}


def test_no_figure_leaves_without_its_range(report):
    """Every number is an input, a probability, or sits inside an ordered p10-p50-p90 range."""
    def walk(node, path=""):
        if isinstance(node, dict):
            if "p50" in node:
                q = [node[k] for k in ("p10", "p50", "p90")]
                q = [float("inf") if v is None else v for v in q]
                assert q == sorted(q), path
                return
            for k, v in node.items():
                assert k in EXACT_BY_NATURE or not isinstance(v, (int, float)), f"{path}.{k} is a bare number"
                walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            for v in node:
                assert not isinstance(v, (int, float)), path
                walk(v, path)
    walk(json.loads(report.model_dump_json()))


def test_report_covers_the_grid(report):
    assert len(report.scenarios) == 5
    assert len(report.by_volume) == 10 and len(report.by_monthly_views) == 10
    assert [c.day for c in report.by_volume[0].checkpoints] == [30, 60, 90, 180, 360]
    assert [t.rank for t in report.tornado] == list(range(1, len(report.tornado) + 1))
    assert {"A", "B", "C", "D", "E", "F", "G"} == set(report.by_monthly_views[-1].by_stream_micros)


def test_placeholder_results_say_so_everywhere(report):
    text = m.markdown(report)
    assert report.warning.startswith("PLACEHOLDER") and "PLACEHOLDER INPUTS" in text and "say nothing about real earnings" in text
    assert not re.search(r"\b(nan|inf)\b", text)


def test_full_fixture_uses_the_requested_grids(raw):
    a = Assumptions.model_validate(raw)
    assert a.clips_per_day_grid == [5, 10, 25, 50, 100]
    assert (a.monthly_views_grid[0], a.monthly_views_grid[-1]) == (10_000, 50_000_000)
    assert a.status == "placeholder" and all(r.basis == "placeholder" for _, r in ranges(a))


# -------------------------------------------------------------------- files
def set_path(doc, path, value):
    *head, last = path.split(".")
    for h in head:
        doc = doc[int(h)] if h.isdigit() else doc[h]
    doc[last] = value


@pytest.mark.parametrize("path,value,message", [
    ("status", "research", "placeholder values"), ("views.sigma_log.low", 9, "low <= mode"),
    ("clip_leakage.quality_check.high", 1.5, "between 0 and 1"), ("scenarios.0.streams", ["Z"], "unknown one"),
    ("scenarios.0.multipliers", {"views.nope": 2}, "unknown assumptions"), ("scenarios.0.multipliers", {"views.sigma_log": -1}, "negative"),
    ("scenarios.1.id", "very_low", "repeat"), ("checkpoints_days", [35], "whole periods"), ("streams.B.clip_share", None, "needs clip_share"),
    ("streams.E.actions_per_view", None, "actions_per_view"), ("streams.A.qualified_view_share", None, "qualified_view_share"),
    ("streams.B.clip_share.mode", 0.8, "more than 1"), ("views.median_per_clip.basis", "official", "name a source"), ("extra", 1, "extra"),
    ("streams.C.min_views_per_clip", 5, "does not depend"), ("streams.A.ramp_days", {"low": 1, "mode": 1, "high": 1, "unit": "d", "basis": "placeholder"}, "per_month"),
])
def test_bad_assumptions_are_refused(raw, tmp_path, path, value, message):
    doc = copy.deepcopy(raw)
    set_path(doc, path, value)
    f = tmp_path / "a.json"
    f.write_text(json.dumps(doc))
    with pytest.raises(AssumptionError, match=message):
        load(f)


def test_command_line(raw, tmp_path, capsys):
    f = tmp_path / "a.json"
    f.write_text(small(raw, trials=20, clips_per_day_grid=[5], monthly_views_grid=[10_000]).model_dump_json())
    assert m.main(["--assumptions", str(f), "--out", str(tmp_path / "o"), "--tornado-scenario", "low"]) == 0
    assert "PLACEHOLDER" in capsys.readouterr().out
    assert json.loads((tmp_path / "o" / "scenarios.json").read_text())["tornado_scenario"] == "low"
    assert "PLACEHOLDER" in (tmp_path / "o" / "scenarios.md").read_text()
    assert m.main(["--assumptions", str(f), "--tornado-scenario", "nope"]) == 2
    assert m.main(["--assumptions", str(tmp_path / "missing.json")]) == 2
    assert "never invents" in capsys.readouterr().err


def test_schema_file_is_current(capsys):
    m.main(["--schema"])
    want = json.loads((ROOT / "src/clipfactory/finance/financial_assumptions.schema.json").read_text())
    assert json.loads(capsys.readouterr().out) == want, "run python -m clipfactory.finance.model --schema again"
