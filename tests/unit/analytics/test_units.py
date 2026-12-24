import pytest

from clipfactory.analytics.units import busy_seconds, unit_costs
from clipfactory.core import models as m
from clipfactory.finance import CostRates

from .conftest import NOW, post

RATES = CostRates(watts=500, electricity_micros_per_kwh=200_000, storage_micros_per_gb_month=0, human_micros_per_hour=20_000_000)


def usage(**kw):
    return m.Usage(**(dict(task="t", provider="p", requested_model="q", billing="electricity", wall_s=60, cost_micros=7) | kw))


def test_calls_side_by_side_are_not_counted_twice():
    assert busy_seconds([(0, 10), (5, 12), (5, 6), (20, 30)]) == 22 and busy_seconds([]) == 0


def test_costs_per_clip_minute_and_gpu_hour(world):
    w = world
    for _ in range(8):
        w.store.add_usage(usage())                       # eight at once: one minute
    w.store.add_usage(usage(billing="api", cost_micros=500_000, wall_s=5))
    w.package()
    w.approve(seconds=90)
    post(w)
    w.add_clip("clip2", w.sha)
    u = unit_costs(w.store, RATES, other_minutes=4.5)
    assert u.gpu_hours == pytest.approx(1 / 60) and u.cpu_render_hours == pytest.approx(6 / 3600)
    assert (u.clips_made, u.clips_approved, u.clips_posted, u.human_minutes) == (2, 1, 1, 6)
    assert u.cost.electricity_micros == round(0.5 / 60 * 200_000) and u.cost.api_micros == 500_000 and u.cost.human_micros == 2_000_000
    total = u.cost.total_micros
    assert u.cost_per_clip_made_micros == round(total / 2) and u.cost_per_clip_posted_micros == total
    assert u.cost_per_human_minute_micros == round((total - 2_000_000) / 6) and u.cost_per_gpu_hour_micros == pytest.approx(total * 60, abs=60)
    assert u.human_minutes_per_approved_clip == 6 and any("not priced" in n for n in u.notes)


def test_nothing_to_divide_by_is_none_and_the_window_is_kept(world):
    world.store.add_usage(usage())
    u = unit_costs(world.store, RATES, since=NOW.timestamp() + 1)
    assert u.gpu_hours == 0 and u.cost_per_clip_made_micros is None and u.received_per_human_hour_micros is None and u.received_micros == 0


def test_answers_without_a_time_are_admitted(world):
    world.approve()
    assert unit_costs(world.store, RATES).answers_without_time == 1
