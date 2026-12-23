"""Scenario engine: what might this earn, how sure are we, and what matters most.

Seeded Monte Carlo. Each trial draws every assumption once (we do not know the true value) and then draws
each clip's views from a log-normal (most clips get little, a few get a lot). Every figure comes out as a
p10 / p50 / p90 range; there is no code path that reports one number on its own.

Run: python -m clipfactory.finance.model --assumptions data/financial_assumptions.json --out build/finance

Simplifications, on purpose: a clip's views all land in the period it is posted; monthly caps are spread
evenly over the month; tax is a generic set-aside shown on its own line and never taken off another figure.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import Field

from clipfactory.core.models import M

from .assumptions import PLACEHOLDER, AssumptionError, Assumptions, Range, Scenario, Stream, load, ranges
from .money import usd

MONTH = 30
MAX_CLIENTS = 40
Z10 = 1.2815515655446004                                 # the 90th percentile of a standard normal
Array = np.ndarray


# ---------------------------------------------------------------- results
class Spread(M):
    """80% of trials fall between p10 and p90. The mean is pulled up by rare hits."""
    p10: int
    p50: int
    p90: int
    mean: int


class RatioSpread(M):
    p10: float
    p50: float
    p90: float


class DaySpread(M):
    """``None`` means it did not happen inside the horizon in that share of trials."""
    p10: int | None
    p50: int | None
    p90: int | None
    probability: float                                   # share of trials where it happened at all


class Checkpoint(M):
    day: int
    views: Spread
    earned_micros: Spread
    received_micros: Spread
    cash_cost_micros: Spread
    net_cash_micros: Spread
    net_after_time_micros: Spread
    tax_set_aside_micros: Spread                         # generic, on received minus cash costs; not in any net above


class UnitFigures(M):
    """Per unit of work up to ``day``. Trials with nothing to divide by are left out."""
    day: int
    revenue_per_clip_micros: Spread                      # money received per clip made
    revenue_per_1k_posted_views_micros: Spread
    revenue_per_1k_paid_views_micros: Spread             # only views that counted for pay
    revenue_per_gpu_hour_micros: Spread
    revenue_per_human_hour_micros: Spread
    cost_per_clip_micros: Spread                         # cash and time
    cash_cost_per_clip_micros: Spread


class VolumeResult(M):
    scenario: str
    clips_per_day: int
    checkpoints: list[Checkpoint]
    late_monthly_views: Spread                           # average month over the last 90 days
    late_views_per_posted_clip: Spread
    late_monthly_received_micros: Spread
    late_monthly_net_after_time_micros: Spread
    first_payout_day: DaySpread
    break_even_day_cash: DaySpread
    break_even_day_with_time: DaySpread
    probability_positive_net_after_time: float           # over the whole horizon
    operator_hours_per_day: RatioSpread
    probability_over_operator_hours: float
    unit: UnitFigures


class ClientsResult(M):
    """A steady month with this many retainer clients."""
    clients: int
    gross_micros: Spread
    hours: RatioSpread
    gross_per_hour_micros: Spread
    net_cash_micros: Spread
    net_after_time_micros: Spread
    probability_over_operator_hours: float


class ViewsResult(M):
    """A grown account with a given number of monthly views, whatever it took to get there."""
    scenario: str
    monthly_views: int
    clips_per_day: int
    earned_micros: Spread
    earned_per_1k_views_micros: Spread
    cost_micros: Spread
    net_cash_micros: Spread
    net_after_time_micros: Spread
    by_stream_micros: dict[str, Spread]


class Sensitivity(M):
    rank: int
    assumption: str
    low_value: float
    high_value: float
    unit: str
    net_at_low_micros: Spread
    net_at_high_micros: Spread


class Report(M):
    schema_version: int = 1
    status: str
    warning: str | None
    notes: str
    assumptions_sha256: str
    seed: int
    trials: int
    horizon_days: int
    scenarios: dict[str, str]
    by_volume: list[VolumeResult]
    by_monthly_views: list[ViewsResult]
    tornado_scenario: str
    tornado_day: int
    tornado: list[Sensitivity]
    limits: list[str] = Field(default_factory=lambda: [
        "Tax is a generic set-aside, not a calculation for anyone.", "A clip's views are counted in the period it is posted.",
        "Ranges only reflect the assumptions file; anything missing from it is missing here."])


# ---------------------------------------------------------------- drawing assumptions
class Draws:
    """One value per trial for every assumption, after the scenario's multipliers."""

    def __init__(self, a: Assumptions, scenario: Scenario, trials: int, rng: np.random.Generator,
                 fixed: Mapping[str, float] | None = None):
        self._v: dict[str, Array] = {}
        pinned = scenario.fixed | dict(fixed or {})
        for path, r in ranges(a):
            u = rng.random(trials)                       # drawn even when fixed, so other draws stay the same
            x = np.full(trials, pinned[path]) if path in pinned else draw(r, u)
            x = x * scenario.multipliers.get(path, 1.0)
            self._v[path] = np.minimum(x, 1.0) if _is_share(path) else x

    def __getitem__(self, path: str) -> Array:
        return self._v[path]

    def product(self, prefix: str, trials: int) -> Array:
        out = np.ones(trials)
        for path, v in self._v.items():
            if path.startswith(prefix + "."):
                out = out * v
        return out


def draw(r: Range, u: Array) -> Array:
    """The value of an assumption at each quantile ``u``."""
    if r.high == r.low:
        return np.full(u.shape, r.mode)
    if r.shape == "triangular":
        return _triangular(u, r.low, r.mode, r.high)
    z = np.clip(_normal_quantile(u), -2.326, 2.326) / Z10
    return r.mode * np.where(z < 0, (r.mode / r.low) ** z, (r.high / r.mode) ** z)


_GRID = np.linspace(-4, 4, 4001)
_CDF = np.array([0.5 * (1 + math.erf(x / math.sqrt(2))) for x in _GRID])


def _normal_quantile(u: Array) -> Array:
    return np.interp(u, _CDF, _GRID)


def _triangular(u: Array, low: float, mode: float, high: float) -> Array:
    cut = (mode - low) / (high - low)
    return np.where(u < cut, low + np.sqrt(u * (high - low) * (mode - low)), high - np.sqrt((1 - u) * (high - low) * (high - mode)))


def _is_share(path: str) -> bool:
    return (path.startswith(("clip_leakage.", "revenue_leakage.")) or path in ("views.starting_share", "tax_set_aside_share")
            or path.endswith((".clip_share", ".qualified_view_share", ".acceptance", ".reliability", ".actions_per_view", ".all_or_nothing",
                              ".within_budget_share", ".monthly_churn")))


# ---------------------------------------------------------------- clip money
class _Money:
    """Turns clip views into money for each stream of a scenario, per trial."""

    def __init__(self, a: Assumptions, scenario: Scenario, d: Draws, trials: int):
        self.a, self.d, self.trials = a, d, trials
        self.ids = sorted(scenario.streams)
        self.kept = d.product("revenue_leakage", trials)
        self.platform = scenario.platform_share
        self.open: dict[str, Array] = {                  # one draw per stream: did the channel pass, is there a deal
            sid: (np.random.default_rng([a.seed, 6, i]).random(trials) < d[f"streams.{sid}.all_or_nothing"]).astype(float)
            for i, sid in enumerate(sorted(a.streams)) if sid in self.ids and a.streams[sid].all_or_nothing}
        # where each stream's clips sit on a 0..1 line; streams of one group share a line and never overlap
        self.line: dict[str, tuple[str, Array, Array]] = {}
        used: dict[str, Array] = {}
        for sid in self.ids:
            st = a.streams[sid]
            if not st.uses_clips:
                continue
            share = d[f"streams.{sid}.clip_share"] if st.clip_share else np.ones(trials)
            name = f"group:{st.exclusive_group}" if st.exclusive_group else sid
            start = used.get(name, np.zeros(trials))
            end = np.minimum(1.0, start + share)
            used[name] = end
            self.line[sid] = (name, start, start + (end - start) * d[f"streams.{sid}.acceptance"])
        self.lines = sorted(used)

    def uniforms(self, clips: int, rng: np.random.Generator) -> dict[str, Array]:
        return {name: rng.random((self.trials, clips), dtype=np.float32) for name in self.lines}

    def limit(self, sid: str, name: str) -> Array | None:
        """A term that is a plain number, a range, or absent."""
        v = getattr(self.a.streams[sid], name)
        if v is None or isinstance(v, int):
            return None if v is None else np.full(self.trials, float(v))
        return self.d[f"streams.{sid}.{name}"]

    def of_clips(self, sid: str, views: Array, uniforms: Mapping[str, Array], days: float) -> tuple[Array, Array]:
        """(money, views that counted for pay) of these posts, after minimums, caps, budget, fees and leakage."""
        st, d = self.a.streams[sid], self.d
        amount = d[f"streams.{sid}.amount_micros"][:, None]
        name, start, end = self.line[sid]
        u = uniforms[name]
        share = d[f"streams.{sid}.qualified_view_share"] if st.qualified_view_share else np.ones(self.trials)
        counted = views * (share * self.platform.get(sid, 1.0))[:, None]
        taken = (u >= start[:, None]) & (u < end[:, None]) & (views > 0) & (counted >= self.limit(sid, "min_views_per_clip")[:, None])
        if st.kind == "per_clip":
            each = np.broadcast_to(amount, views.shape)
        elif st.kind == "per_view":
            each = counted / 1000 * amount
        else:
            each = counted * d[f"streams.{sid}.actions_per_view"][:, None] * amount
        if (cap := self.limit(sid, "cap_per_clip_micros")) is not None:
            each = np.minimum(each, cap[:, None])
        money = np.where(taken, each, 0).sum(axis=1, dtype=np.float64)
        return self._after(sid, st, money, days), np.where(taken, counted, 0).sum(axis=1, dtype=np.float64)

    def of_month(self, sid: str, full_share: Array, days: float, won: Array) -> Array:
        money = self.d[f"streams.{sid}.amount_micros"] * days / MONTH * full_share * won
        return self._after(sid, self.a.streams[sid], money, days)

    def _after(self, sid: str, st: Stream, money: Array, days: float) -> Array:
        if st.within_budget_share:
            money = money * self.d[f"streams.{sid}.within_budget_share"]
        if (cap := self.limit(sid, "cap_per_month_micros")) is not None:
            money = np.minimum(money, cap * days / MONTH)
        return money * (1 - st.fee_bps / 10_000) * self.d[f"streams.{sid}.reliability"] * self.kept * self.open.get(sid, 1.0)


class _Clients:
    """Retainer clients: they sign at random, leave at random, and only fit while the operator has hours left."""

    def __init__(self, a: Assumptions, sid: str, d: Draws, trials: int, seed: int, clip_hours: Array):
        get = {f: d[f"streams.{sid}.service.{f}"] for f in type(a.streams[sid].service).model_fields}
        self.hours_each = get["clips_per_client_month"] * get["minutes_per_clip"] / 60 + get["admin_hours_per_client_month"]
        self.clips_each, self.sales, self.churn, self.rate = (get[k] for k in (
            "clips_per_client_month", "sales_hours_per_month", "monthly_churn", "new_clients_per_month"))
        room = np.maximum(a.operator_hours_per_day * MONTH - clip_hours * MONTH, 0)
        self.most = np.minimum(np.floor(room / np.maximum(self.hours_each, 1e-9) + 1e-9), MAX_CLIENTS)
        self.starts = d[f"streams.{sid}.monetisation_delay_days"]
        rng = np.random.default_rng([seed, 7])
        self.arrivals = rng.exponential(size=(trials, 400)).cumsum(axis=1)   # the same people turn up whatever the rate
        self.leave = np.random.default_rng([seed, 8])
        self.n, self.seen = np.zeros(trials), np.zeros(trials)

    def step(self, middle: float, days: int) -> tuple[Array, Array]:
        """(clients served, hours spent) in this stretch of days."""
        stay = (1 - self.churn) ** (days / MONTH)
        u = self.leave.random((len(self.n), MAX_CLIENTS))
        left = ((np.arange(MAX_CLIENTS) < self.n[:, None]) & (u >= stay[:, None])).sum(axis=1)
        due = (self.arrivals <= (np.maximum(middle - self.starts, 0) / MONTH * self.rate)[:, None]).sum(axis=1)
        self.n = np.minimum(self.n - left + (due - self.seen), self.most)
        self.seen = due
        selling = self.n < self.most
        return self.n, (self.n * self.hours_each + self.sales * selling) * days / MONTH


def _costs(d: Draws, clips: float | Array, days: float, stored_clips: float) -> tuple[Array, Array]:
    """(cash, operator time) for a stretch of days."""
    kwh = d["costs.gpu_minutes_per_clip"] / 60 * d["costs.watts"] / 1000
    storage = d["costs.storage_gb_per_clip"] * d["costs.storage_micros_per_gb_month"] * stored_clips * days / MONTH
    cash = (clips * (kwh * d["costs.electricity_micros_per_kwh"] + d["costs.api_micros_per_clip"]) + storage
            + (d["costs.subscriptions_micros_per_month"] + d["costs.compliance_micros_per_month"]) * days / MONTH)
    time = clips * d["costs.human_minutes_per_clip"] / 60 * d["costs.human_micros_per_hour"]
    return cash, time


# ---------------------------------------------------------------- simulation over time
class _Path(M):
    model_config = {"arbitrary_types_allowed": True}
    days: Any
    views: Any
    posted: Any
    paid_views: Any
    clients: Any
    clips: Any                                           # made, clients' clips included
    gpu_hours: Any
    human_hours: Any
    tax: Any
    earned: Any
    received: Any
    cash: Any
    time: Any



def simulate(a: Assumptions, scenario: Scenario, clips_per_day: int, *, trials: int | None = None, horizon: int | None = None,
             fixed: Mapping[str, float] | None = None, seed: int | None = None) -> _Path:
    """Trials x periods arrays. The same seed gives the same luck, so two runs differ only in what was changed."""
    n, step = trials or a.trials, a.period_days
    periods = (horizon or a.horizon_days) // step
    s = a.seed if seed is None else seed
    d = Draws(a, scenario, n, np.random.default_rng([s, 1]), fixed)
    money = _Money(a, scenario, d, n)
    luck = np.random.default_rng([s, 2, clips_per_day])
    made = clips_per_day * step
    k = scenario.posts_per_clip or a.views.posts_per_clip
    clip_hours = clips_per_day * d["costs.human_minutes_per_clip"] / 60
    survive = d.product("clip_leakage", n)
    full = d["views.median_per_clip"] * (1 + clips_per_day / a.views.saturation_reference_clips_per_day) ** -d["views.saturation_exponent"]
    sigma = d["views.sigma_log"][:, None].astype(np.float32)
    start, tau = d["views.starting_share"], np.maximum(d["views.ramp_days"], 1e-9)
    won = {sid: (np.random.default_rng([s, 3, i]).random(n) < d[f"streams.{sid}.acceptance"]).astype(float)
           for i, sid in enumerate(sorted(a.streams)) if sid in money.ids and a.streams[sid].kind == "per_month"}
    service = {sid: _Clients(a, sid, d, n, s, clip_hours) for sid in money.ids if a.streams[sid].kind == "retainer"}
    gates = {sid: a.streams[sid].gate for sid in money.ids if a.streams[sid].gate}
    unlocked = {sid: np.full(n, np.inf) for sid in gates}   # the period from which pay can start

    shape = (n, periods)
    views, posted, paid_views, clients, clips, human, earned, received, cash, time = (np.zeros(shape) for _ in range(10))
    balance = {sid: np.zeros((n, periods)) for sid in money.ids}   # when each period's money becomes payable
    rows = np.arange(n)
    for p in range(periods):
        middle = (p + 0.5) * step
        level = full * (start + (1 - start) * (1 - np.exp(-middle / tau)))
        up = luck.random((n, made), dtype=np.float32) < survive[:, None]
        each = np.exp(luck.standard_normal((n, made * k), dtype=np.float32) * sigma) * level[:, None] * np.repeat(up, k, axis=1)
        if a.views.max_per_clip:
            each = np.minimum(each, a.views.max_per_clip)
        views[:, p], posted[:, p] = each.sum(axis=1, dtype=np.float64), up.sum(axis=1)
        uniforms = money.uniforms(made * k, luck)
        human[:, p], clips[:, p] = clip_hours * step, made
        for sid in money.ids:
            open_day = d[f"streams.{sid}.monetisation_delay_days"]
            on = middle >= open_day
            if sid in won:
                ramp = np.maximum(d[f"streams.{sid}.ramp_days"], 1e-9) if a.streams[sid].ramp_days else np.full(n, 1e-9)
                got = money.of_month(sid, np.clip((middle - open_day) / ramp, 0, 1), step, won[sid]) * on
            elif sid in service:
                have, spent = service[sid].step(middle, step)
                got = money.of_month(sid, have, step, np.ones(n))
                clients[:, p] += have
                human[:, p] += spent
                clips[:, p] += have * service[sid].clips_each * step / MONTH
            else:
                if gate := gates.get(sid):
                    window = views[:, max(0, p - math.ceil(gate.window_days / step)):p].sum(axis=1) * scenario.platform_share.get(sid, 1.0)
                    ready = p + math.ceil(gate.review_days / step)
                    unlocked[sid] = np.where(np.isinf(unlocked[sid]) & (window >= gate.unlock_views), ready, unlocked[sid])
                    on = on & (p >= unlocked[sid]) & (window >= gate.keep_views)
                got, counted = money.of_clips(sid, each, uniforms, step)
                got = got * on
                paid_views[:, p] += counted * on
            earned[:, p] += got
            due = p + np.ceil(d[f"streams.{sid}.payout_delay_days"] / step).astype(int)
            ok = due < periods
            np.add.at(balance[sid], (rows[ok], due[ok]), got[ok])
        cash[:, p], _ = _costs(d, clips[:, p], step, clips[:, :p + 1].sum(axis=1) - clips[:, p] / 2)
        time[:, p] = human[:, p] * d["costs.human_micros_per_hour"]
    cash[:, 0] += d["costs.setup_micros"]
    for sid in money.ids:
        waiting, least = np.zeros(n), a.streams[sid].min_withdrawal_micros
        for p in range(periods):
            waiting += balance[sid][:, p]
            out = np.where((waiting >= least) & (waiting > 0), waiting, 0)
            received[:, p] += np.where(out > 0, np.maximum(out - a.streams[sid].withdrawal_fee_micros, 0), 0)
            waiting -= out
    tax = d["tax_set_aside_share"] if a.tax_set_aside_share else np.zeros(n)
    return _Path(days=(np.arange(periods) + 1) * step, views=views, posted=posted, paid_views=paid_views, clients=clients, clips=clips,
                 gpu_hours=clips * d["costs.gpu_minutes_per_clip"][:, None] / 60, human_hours=human, tax=tax,
                 earned=earned, received=received, cash=cash, time=time)


# ---------------------------------------------------------------- summaries
def spread(x: Array) -> Spread:
    lo, mid, hi = np.quantile(x, [0.1, 0.5, 0.9])
    return Spread(p10=round(float(lo)), p50=round(float(mid)), p90=round(float(hi)), mean=round(float(x.mean())))


def _per(money: Array, units: Array) -> Spread:
    ok = units > 0
    return spread(money[ok] / units[ok]) if ok.any() else Spread(p10=0, p50=0, p90=0, mean=0)


def unit_figures(r: _Path, step: int, day: int) -> UnitFigures:
    t = {k: getattr(r, k)[:, :day // step].sum(axis=1) for k in ("received", "cash", "time", "clips", "views", "paid_views", "gpu_hours", "human_hours")}
    got = t["received"]
    return UnitFigures(
        day=day, revenue_per_clip_micros=_per(got, t["clips"]), revenue_per_1k_posted_views_micros=_per(got, t["views"] / 1000),
        revenue_per_1k_paid_views_micros=_per(got, t["paid_views"] / 1000), revenue_per_gpu_hour_micros=_per(got, t["gpu_hours"]),
        revenue_per_human_hour_micros=_per(got, t["human_hours"]), cost_per_clip_micros=_per(t["cash"] + t["time"], t["clips"]),
        cash_cost_per_clip_micros=_per(t["cash"], t["clips"]))


def _ratio(x: Array) -> RatioSpread:
    return RatioSpread(**dict(zip(("p10", "p50", "p90"), np.round(np.quantile(x, [0.1, 0.5, 0.9]), 2).tolist(), strict=True)))


def _day(happened: Array, days: Array) -> DaySpread:
    """First day a condition holds, per trial."""
    ever = happened.any(axis=1)
    first = np.where(ever, days[happened.argmax(axis=1)], np.inf)
    q = np.quantile(first, [0.1, 0.5, 0.9], method="higher")
    p10, p50, p90 = (None if np.isinf(v) else int(v) for v in q)
    return DaySpread(p10=p10, p50=p50, p90=p90, probability=round(float(ever.mean()), 4))


def by_volume(a: Assumptions, scenario: Scenario, clips_per_day: int) -> VolumeResult:
    r = simulate(a, scenario, clips_per_day)
    cum = {k: getattr(r, k).cumsum(axis=1) for k in ("views", "earned", "received", "cash", "time")}
    net_cash, net_all = cum["received"] - cum["cash"], cum["received"] - cum["cash"] - cum["time"]
    points = [Checkpoint(day=c, views=spread(cum["views"][:, i]), earned_micros=spread(cum["earned"][:, i]),
                         received_micros=spread(cum["received"][:, i]), cash_cost_micros=spread(cum["cash"][:, i]),
                         net_cash_micros=spread(net_cash[:, i]), net_after_time_micros=spread(net_all[:, i]),
                         tax_set_aside_micros=spread(np.maximum(net_cash[:, i], 0) * r.tax))
              for c in [*a.checkpoints_days, *([a.horizon_days] if a.horizon_days not in a.checkpoints_days else [])]
              for i in [c // a.period_days - 1]]
    late = slice(-max(1, 3 * MONTH // a.period_days), None)
    months = r.views[:, late].shape[1] * a.period_days / MONTH
    late_net = (r.received - r.cash - r.time)[:, late].sum(axis=1) / months
    paid = cum["received"] > 0
    hours = r.human_hours[:, late].sum(axis=1) / (months * MONTH)
    return VolumeResult(
        scenario=scenario.id, clips_per_day=clips_per_day, checkpoints=points,
        late_monthly_views=spread(r.views[:, late].sum(axis=1) / months),
        late_views_per_posted_clip=spread(r.views[:, late].sum(axis=1) / np.maximum(r.posted[:, late].sum(axis=1), 1)),
        late_monthly_received_micros=spread(r.received[:, late].sum(axis=1) / months), late_monthly_net_after_time_micros=spread(late_net),
        first_payout_day=_day(paid, r.days), break_even_day_cash=_day(paid & (net_cash >= 0), r.days),
        break_even_day_with_time=_day(paid & (net_all >= 0), r.days),
        probability_positive_net_after_time=round(float((net_all[:, -1] > 0).mean()), 4),
        operator_hours_per_day=_ratio(hours), probability_over_operator_hours=round(float((hours > a.operator_hours_per_day).mean()), 4),
        unit=unit_figures(r, a.period_days, 180))


def client_table(a: Assumptions, scenario: Scenario, counts: Sequence[int]) -> list[ClientsResult]:
    """A steady month with a given number of clients, selling hours included, whether or not it fits the operator's day."""
    sid = next((x for x in sorted(scenario.streams) if a.streams[x].kind == "retainer"), None)
    if sid is None:
        raise AssumptionError(f"scenario '{scenario.id}' has no retainer stream")
    d = Draws(a, scenario, a.trials, np.random.default_rng([a.seed, 1]))
    money, crew = _Money(a, scenario, d, a.trials), _Clients(a, sid, d, a.trials, a.seed, np.zeros(a.trials))
    out = []
    for c in counts:
        gross = money.of_month(sid, np.full(a.trials, float(c)), MONTH, np.ones(a.trials))
        hours = c * crew.hours_each + crew.sales
        cash, _ = _costs(d, c * crew.clips_each, MONTH, 0)
        out.append(ClientsResult(clients=c, gross_micros=spread(gross), hours=_ratio(hours), gross_per_hour_micros=_per(gross, hours), net_cash_micros=spread(gross - cash),
                                 net_after_time_micros=spread(gross - cash - hours * d["costs.human_micros_per_hour"]),
                                 probability_over_operator_hours=round(float((hours > a.operator_hours_per_day * MONTH).mean()), 4)))
    return out


def by_monthly_views(a: Assumptions, scenario: Scenario, monthly_views: int) -> ViewsResult:
    """One month of a grown account whose clips together get exactly this many views, unevenly.

    A view bar counts as passed only if months like this one would pass it.
    """
    n, cpd = a.trials, scenario.reference_clips_per_day
    d = Draws(a, scenario, n, np.random.default_rng([a.seed, 1]))
    money, luck = _Money(a, scenario, d, n), np.random.default_rng([a.seed, 4])
    made, k = cpd * MONTH, scenario.posts_per_clip or a.views.posts_per_clip
    up = luck.random((n, made)) < d.product("clip_leakage", n)[:, None]
    up[:, 0] = True                                      # somebody has to hold the views
    weight = np.exp(luck.standard_normal((n, made * k)) * d["views.sigma_log"][:, None]) * np.repeat(up, k, axis=1)
    views = weight / weight.sum(axis=1, keepdims=True) * monthly_views
    uniforms = money.uniforms(made * k, luck)
    parts: dict[str, Array] = {}
    for i, sid in enumerate(money.ids):
        gate = a.streams[sid].gate
        if a.streams[sid].kind == "retainer":
            continue                                     # not a matter of views; see client_table
        if gate and monthly_views * scenario.platform_share.get(sid, 1.0) * gate.window_days / MONTH < max(gate.unlock_views, gate.keep_views):
            parts[sid] = np.zeros(n)
        elif a.streams[sid].kind == "per_month":
            won = (np.random.default_rng([a.seed, 5, i]).random(n) < d[f"streams.{sid}.acceptance"]).astype(float)
            parts[sid] = money.of_month(sid, np.ones(n), MONTH, won)
        else:
            parts[sid] = money.of_clips(sid, views, uniforms, MONTH)[0]
    total = sum(parts.values(), np.zeros(n))
    cash, time = _costs(d, made, MONTH, made * 6)        # half a year of stored clips
    return ViewsResult(scenario=scenario.id, monthly_views=monthly_views, clips_per_day=cpd, earned_micros=spread(total),
                       earned_per_1k_views_micros=spread(total / monthly_views * 1000), cost_micros=spread(cash + time),
                       net_cash_micros=spread(total - cash), net_after_time_micros=spread(total - cash - time), by_stream_micros={k: spread(v) for k, v in parts.items()})


def tornado(a: Assumptions, scenario: Scenario, day: int = 180, trials: int = 150, top: int = 15, with_time: bool = True) -> list[Sensitivity]:
    """Set one assumption to its 10th, then its 90th percentile, with the same luck otherwise; rank by how far the median moves."""
    def net(path: str, value: float) -> Spread:
        r = simulate(a, scenario, scenario.reference_clips_per_day, trials=trials, horizon=day, fixed={path: value})
        return spread((r.received - r.cash - (r.time if with_time else 0)).sum(axis=1))

    rows = []
    for path, r in ranges(a):
        if r.high == r.low or path in scenario.fixed or (path.startswith("streams.") and path.split(".")[1] not in scenario.streams):
            continue
        low, high = (float(f"{x:.5g}") for x in draw(r, np.array([0.1, 0.9])))
        lo, hi = net(path, low), net(path, high)
        swing = max(abs(hi.p50 - lo.p50), abs(hi.mean - lo.mean))
        if swing:
            rows.append((swing, path, r.unit, low, high, lo, hi))
    rows.sort(key=lambda x: (-x[0], x[1]))
    return [Sensitivity(rank=i, assumption=p, low_value=low, high_value=high, unit=unit, net_at_low_micros=lo, net_at_high_micros=hi)
            for i, (_, p, unit, low, high, lo, hi) in enumerate(rows[:top], 1)]


def run(a: Assumptions, tornado_scenario: str | None = None) -> Report:
    main = next((s for s in a.scenarios if s.id == tornado_scenario), None) if tornado_scenario else a.scenarios[len(a.scenarios) // 2]
    if main is None:
        raise AssumptionError(f"no scenario called '{tornado_scenario}'")
    placeholders = sum(r.basis == PLACEHOLDER for _, r in ranges(a))
    warning = None
    if placeholders or a.status == "placeholder":
        warning = f"PLACEHOLDER INPUTS: {placeholders} assumptions are made-up test values. These results say nothing about real earnings."
    return Report(status=a.status, warning=warning, notes=a.notes, assumptions_sha256=a.fingerprint, seed=a.seed, trials=a.trials,
                  horizon_days=a.horizon_days, scenarios={s.id: s.label for s in a.scenarios},
                  by_volume=[by_volume(a, s, c) for s in a.scenarios for c in a.clips_per_day_grid],
                  by_monthly_views=[by_monthly_views(a, s, v) for s in a.scenarios for v in a.monthly_views_grid],
                  tornado_scenario=main.id, tornado_day=180, tornado=tornado(a, main, 180))


# ---------------------------------------------------------------- output
def _money(s: Spread) -> str:
    return f"{usd(s.p50)} ({usd(s.p10)} to {usd(s.p90)})"


def _count(s: Spread) -> str:
    return f"{s.p50:,} ({s.p10:,} to {s.p90:,})"


def _bounds(t: Sensitivity) -> str:
    if "_micros" in t.assumption:
        fine = max(abs(t.low_value), abs(t.high_value)) < 1_000_000
        low, high = (f"${v / 1_000_000:.4f}" if fine else usd(round(v)) for v in (t.low_value, t.high_value))
        return f"{low} to {high} {t.unit.replace('micro-USD', '').strip()}".strip()
    low, high = (f"{v:,.0f}" if v >= 100 else f"{v:.2g}" for v in (t.low_value, t.high_value))
    return f"{low} to {high} {t.unit}"


def _days(s: DaySpread) -> str:
    def one(x: int | None) -> str:
        return "never" if x is None else f"day {x}"
    return f"{one(s.p50)} ({one(s.p10)} to {one(s.p90)}); happens in {s.probability:.0%}"


def _table(head: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(r) + " |" for r in rows), ""]


def markdown(r: Report) -> str:
    out = ["# Financial scenarios", ""]
    if r.warning:
        out += [f"> **{r.warning}**", ""]
    out += [f"Each cell is the middle result, with the range that holds 80% of {r.trials} simulated trials in brackets. "
            f"\"Net\" is money received minus cash costs and the operator's time. Horizon {r.horizon_days} days, seed {r.seed}, "
            f"assumptions {r.assumptions_sha256[:12]}.", "", r.notes, ""]
    for sid, label in r.scenarios.items():
        vol = [v for v in r.by_volume if v.scenario == sid]
        out += [f"## {label}", "", "### Net so far, by clips per day", ""]
        out += _table(["Clips/day", *(f"Day {c.day}" for c in vol[0].checkpoints)],
                      [[str(v.clips_per_day), *(_money(c.net_after_time_micros) for c in v.checkpoints)] for v in vol])
        out += ["### A typical later month and the way there", ""]
        out += _table(["Clips/day", "Views/month", "Views per posted clip", "Received/month", "Net/month", "First payout", "Break-even, cash only",
                       "Break-even with time", "Chance of ending ahead", "Operator hours/day"],
                      [[str(v.clips_per_day), _count(v.late_monthly_views), _count(v.late_views_per_posted_clip), _money(v.late_monthly_received_micros),
                        _money(v.late_monthly_net_after_time_micros), _days(v.first_payout_day), _days(v.break_even_day_cash), _days(v.break_even_day_with_time),
                        f"{v.probability_positive_net_after_time:.0%}",
                        f"{v.operator_hours_per_day.p50:g} ({v.operator_hours_per_day.p10:g} to {v.operator_hours_per_day.p90:g})"
                        + (" **over capacity**" if v.probability_over_operator_hours > 0.5 else "")] for v in vol])
        views = [v for v in r.by_monthly_views if v.scenario == sid]
        out += [f"### If a grown account reached these views ({views[0].clips_per_day} clips/day)", ""]
        out += _table(["Views/month", "Earned", "Earned per 1,000 views", "Cost with time", "Net"],
                      [[f"{v.monthly_views:,}", _money(v.earned_micros), _money(v.earned_per_1k_views_micros), _money(v.cost_micros),
                        _money(v.net_after_time_micros)] for v in views])
    out += [f"## What matters most ({r.scenarios[r.tornado_scenario]}, net at day {r.tornado_day})", ""]
    out += _table(["Rank", "Assumption", "Low to high", "Net at low", "Net at high"],
                  [[str(t.rank), t.assumption, _bounds(t), _money(t.net_at_low_micros), _money(t.net_at_high_micros)]
                   for t in r.tornado])
    return "\n".join([*out, "## Not covered", "", *(f"- {x}" for x in r.limits), ""])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="clipfactory.finance.model", description=(__doc__ or "").splitlines()[0])
    p.add_argument("--assumptions", default="data/financial_assumptions.json")
    p.add_argument("--out", default="build/finance")
    p.add_argument("--tornado-scenario")
    p.add_argument("--trials", type=int, default=400, help="at most this many; the file's own number is used by clipfactory.finance.profitability")
    p.add_argument("--schema", action="store_true", help="print the JSON schema of the assumptions file and stop")
    args = p.parse_args(argv)
    if args.schema:
        print(json.dumps(Assumptions.model_json_schema(), indent=2))
        return 0
    try:
        a = load(args.assumptions)
        a.trials = min(a.trials, max(args.trials, 20))
        report = run(a, args.tornado_scenario)
    except AssumptionError as e:
        print(e, file=sys.stderr)
        return 2
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "scenarios.json").write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    (out / "scenarios.md").write_text(markdown(report), encoding="utf-8")
    print(report.warning or f"Wrote {out / 'scenarios.json'} and {out / 'scenarios.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
