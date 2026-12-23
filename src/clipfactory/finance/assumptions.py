"""The shape of ``data/financial_assumptions.json``.

Every uncertain input is a low / most likely / high range with a source. The five scenarios and the income
streams are data too; nothing here knows what a stream is called or pays. Money is in micro-USD.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, model_validator

from clipfactory.core.models import M


class AssumptionError(ValueError):
    pass


PLACEHOLDER, HOUSE = "placeholder", "house assumption"
_CITED = re.compile(r"[\w/.-]+\.md \[S\d+")


class Range(M):
    """triangular: low and high are the ends. lognormal: low, mode and high are read as p10, p50 and p90, for
    quantities that differ by whole multiples (views, budgets), where a triangle would put the middle far too high."""
    low: float
    mode: float
    high: float
    unit: str
    shape: Literal["triangular", "lognormal"] = "triangular"
    basis: str                                           # "<document>.md [S#]", "house assumption" or "placeholder"
    verified_on: date | None = None
    note: str | None = None

    @model_validator(mode="after")
    def _ok(self) -> Range:
        if not self.low <= self.mode <= self.high:
            raise ValueError("needs low <= mode <= high")
        if self.shape == "lognormal" and self.low <= 0:
            raise ValueError("a lognormal range must be above 0")
        if self.basis == HOUSE and not (self.note or "").strip():
            raise ValueError("a house assumption needs a note that says why")
        if self.basis not in (PLACEHOLDER, HOUSE) and not _CITED.match(self.basis):
            raise ValueError("basis must be 'house assumption' or name a source, like 'docs/x.md [S1]'")
        return self


def _within(r: Range, low: float, high: float | None, name: str) -> None:
    if r.low < low or (high is not None and r.high > high):
        raise ValueError(f"{name} must stay between {low} and {'any' if high is None else high}")


class Views(M):
    posts_per_clip: int = Field(default=1, ge=1, le=6)   # platforms each clip is posted to; every post has its own luck
    median_per_clip: Range                               # one post of a small-volume clip on a grown account
    sigma_log: Range                                     # spread of a log-normal; 2 means a few clips take most views
    saturation_exponent: Range                           # 0 = none; views per clip ~ (1 + clips a day / reference)^-exponent
    saturation_reference_clips_per_day: float = Field(gt=0)
    ramp_days: Range                                     # time constant for an account to grow
    starting_share: Range                                # views per clip on day one as a share of the grown level
    max_per_clip: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _ok(self) -> Views:
        _within(self.median_per_clip, 0, None, "median_per_clip")
        _within(self.sigma_log, 0, 5, "sigma_log")
        _within(self.saturation_exponent, 0, 2, "saturation_exponent")
        _within(self.ramp_days, 0, None, "ramp_days")
        _within(self.starting_share, 0, 1, "starting_share")
        return self


class Costs(M):
    gpu_minutes_per_clip: Range
    watts: Range
    electricity_micros_per_kwh: Range
    api_micros_per_clip: Range
    storage_gb_per_clip: Range
    storage_micros_per_gb_month: Range
    human_minutes_per_clip: Range
    human_micros_per_hour: Range
    subscriptions_micros_per_month: Range
    compliance_micros_per_month: Range                   # extra tax preparation and record keeping
    setup_micros: Range

    @model_validator(mode="after")
    def _ok(self) -> Costs:
        for name in type(self).model_fields:
            _within(getattr(self, name), 0, None, name)
        return self


class Gate(M):
    """A platform pays nothing until a channel has enough views in a rolling window, and may stop paying below a floor."""
    unlock_views: int = Field(gt=0)
    keep_views: int = Field(default=0, ge=0)
    window_days: int = Field(gt=0)
    review_days: int = Field(default=0, ge=0)            # from reaching the bar until pay can start


class Service(M):
    """What clients on a monthly retainer need. The operator's hours, not views, are the limit."""
    new_clients_per_month: Range                         # signed while selling
    monthly_churn: Range
    clips_per_client_month: Range
    minutes_per_clip: Range                              # review and fixes on each delivered clip
    admin_hours_per_client_month: Range                  # calls, revisions, invoices
    sales_hours_per_month: Range                         # only spent while there is room for another client

    @model_validator(mode="after")
    def _ok(self) -> Service:
        for name in type(self).model_fields:
            _within(getattr(self, name), 0, 1 if name == "monthly_churn" else None, name)
        return self


class Stream(M):
    """One way to earn.

    per_view: ``amount`` per 1,000 qualified views. per_action: ``amount`` per action, with ``actions_per_view``.
    per_clip: ``amount`` per accepted clip. per_month: ``amount`` a month if the deal is won (``acceptance``).
    retainer: ``amount`` a month from every client, with ``service`` saying how clients arrive, leave and cost time.
    """
    label: str
    kind: Literal["per_view", "per_clip", "per_month", "per_action", "retainer"]
    amount_micros: Range
    clip_share: Range | None = None                      # share of clips offered to this stream; None = all
    exclusive_group: str | None = None                   # a clip goes to at most one stream of a group
    qualified_view_share: Range | None = None
    all_or_nothing: Range | None = None                  # one chance for the whole stream, such as a channel review
    gate: Gate | None = None
    acceptance: Range                                    # chance a clip (or a monthly deal) is accepted
    within_budget_share: Range | None = None             # share of accepted value earned before the budget or window closed
    reliability: Range                                   # share of accepted money that is really paid
    actions_per_view: Range | None = None
    min_views_per_clip: int | Range = 0                  # on qualified views of one post
    cap_per_clip_micros: int | Range | None = None
    cap_per_month_micros: int | Range | None = None      # also the budget we can reach in a month
    fee_bps: int = Field(default=0, ge=0, le=10_000)
    monetisation_delay_days: Range                       # from start until this stream can earn at all
    payout_delay_days: Range                             # from earning until it can be withdrawn
    min_withdrawal_micros: int = Field(default=0, ge=0)
    withdrawal_fee_micros: int = Field(default=0, ge=0)
    ramp_days: Range | None = None                       # per_month only: time to reach the full amount
    service: Service | None = None

    @model_validator(mode="after")
    def _ok(self) -> Stream:
        for name in ("clip_share", "qualified_view_share", "acceptance", "reliability", "actions_per_view", "all_or_nothing", "within_budget_share"):
            if (r := getattr(self, name)) is not None:
                _within(r, 0, 1, name)
        for name in ("amount_micros", "monetisation_delay_days", "payout_delay_days", "ramp_days", "min_views_per_clip", "cap_per_clip_micros",
                     "cap_per_month_micros"):
            r = getattr(self, name)
            if isinstance(r, Range):
                _within(r, 0, None, name)
            elif r is not None and r < 0:
                raise ValueError(f"{name} cannot be negative")
        views_based = self.kind in ("per_view", "per_action")
        if views_based and self.qualified_view_share is None:
            raise ValueError(f"a {self.kind} stream needs qualified_view_share")
        if (self.kind == "per_action") != (self.actions_per_view is not None):
            raise ValueError("actions_per_view belongs to per_action streams, and they need it")
        if not self.uses_clips and (self.clip_share or self.exclusive_group or self.cap_per_clip_micros is not None or self.min_views_per_clip or self.gate):
            raise ValueError(f"a {self.kind} stream does not depend on clips")
        if self.kind != "per_month" and self.ramp_days:
            raise ValueError("ramp_days is for per_month streams; clips use views.ramp_days")
        if (self.kind == "retainer") != (self.service is not None):
            raise ValueError("service belongs to retainer streams, and they need it")
        if self.exclusive_group and not self.clip_share:
            raise ValueError("a stream in an exclusive group needs clip_share")
        return self

    @property
    def uses_clips(self) -> bool:
        return self.kind not in ("per_month", "retainer")


class Scenario(M):
    id: str
    label: str
    streams: list[str]
    reference_clips_per_day: int = Field(ge=0)           # used where the volume is not the question; 0 = nothing of our own posted
    posts_per_clip: int | None = Field(default=None, ge=1, le=6)
    platform_share: dict[str, float] = Field(default_factory=dict)   # stream -> share of all views on its platform
    fixed: dict[str, float] = Field(default_factory=dict)            # assumption path -> value, in place of its range
    multipliers: dict[str, float] = Field(default_factory=dict)      # assumption path -> factor
    likelihood: str | None = None                        # what the evidence says about how often this happens
    over_time: bool = True                               # False: only meaningful for a given number of views


class Assumptions(M):
    schema_version: Literal[1]
    status: Literal["placeholder", "research"]
    notes: str
    seed: int = 7
    trials: int = Field(default=500, ge=20, le=20_000)
    horizon_days: int = Field(default=360, ge=180, le=1080)
    period_days: int = Field(default=10, ge=1, le=30)
    checkpoints_days: list[int] = Field(default_factory=lambda: [30, 60, 90, 180])
    monthly_views_grid: list[int]
    clips_per_day_grid: list[int]
    operator_hours_per_day: float = Field(gt=0, le=24)
    views: Views
    clip_leakage: dict[str, Range]                       # share of clips that survive each step before posting
    revenue_leakage: dict[str, Range]                    # share of money that survives each later step
    costs: Costs
    streams: dict[str, Stream]
    scenarios: list[Scenario] = Field(min_length=1)
    strategies: list[Scenario] = Field(default_factory=list)         # one way to earn at a time, for comparing them
    client_grid: list[int] = Field(default_factory=list)
    tax_set_aside_share: Range | None = None             # of profit; generic, shown apart from every other figure

    @model_validator(mode="after")
    def _ok(self) -> Assumptions:
        for name, group in (("clip_leakage", self.clip_leakage), ("revenue_leakage", self.revenue_leakage)):
            for key, r in group.items():
                _within(r, 0, 1, f"{name}.{key}")
        if self.horizon_days % self.period_days or any(c % self.period_days or not 0 < c <= self.horizon_days for c in self.checkpoints_days):
            raise ValueError("horizon and checkpoints must be whole periods inside the horizon")
        if min(self.monthly_views_grid, default=0) <= 0 or min(self.clips_per_day_grid, default=0) <= 0:
            raise ValueError("the grids need positive values")
        paths = {p for p, _ in ranges(self)}
        cases = [*self.scenarios, *self.strategies]
        if len({s.id for s in cases}) != len(cases):
            raise ValueError("scenario ids repeat")
        if self.tax_set_aside_share:
            _within(self.tax_set_aside_share, 0, 1, "tax_set_aside_share")
        for s in cases:
            if not s.streams or set(s.streams) - self.streams.keys():
                raise ValueError(f"scenario '{s.id}' names no stream or an unknown one")
            if bad := set(s.multipliers) - paths:
                raise ValueError(f"scenario '{s.id}' multiplies unknown assumptions: {', '.join(sorted(bad))}")
            if bad := set(s.fixed) - paths:
                raise ValueError(f"scenario '{s.id}' fixes unknown assumptions: {', '.join(sorted(bad))}")
            if min([*s.multipliers.values(), *s.fixed.values()], default=0) < 0:
                raise ValueError(f"scenario '{s.id}' has a negative multiplier or value")
            if set(s.platform_share) - set(s.streams) or any(not 0 <= x <= 1 for x in s.platform_share.values()):
                raise ValueError(f"scenario '{s.id}' has a bad platform_share")
        groups: dict[str, float] = {}
        for st in self.streams.values():
            if st.exclusive_group and st.clip_share:
                groups[st.exclusive_group] = groups.get(st.exclusive_group, 0) + st.clip_share.mode
        if any(total > 1 + 1e-9 for total in groups.values()):
            raise ValueError("clip shares inside an exclusive group add up to more than 1")
        if self.status == "research" and any(r.basis == PLACEHOLDER for _, r in ranges(self)):
            raise ValueError("a research file cannot contain placeholder values")
        return self

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(json.dumps(self.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()


def ranges(node: Any, prefix: str = "") -> Iterator[tuple[str, Range]]:
    """Every uncertain assumption with its dotted path."""
    if isinstance(node, Range):
        yield prefix, node
    elif isinstance(node, M):
        for name in type(node).model_fields:
            yield from ranges(getattr(node, name), f"{prefix}.{name}" if prefix else name)
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from ranges(value, f"{prefix}.{key}" if prefix else str(key))


def load(path: str | Path) -> Assumptions:
    p = Path(path)
    if not p.exists():
        raise AssumptionError(f"{p} does not exist. The model never invents inputs; add researched assumptions first.")
    try:
        return Assumptions.model_validate_json(p.read_text(encoding="utf-8"))
    except ValueError as e:
        raise AssumptionError(f"{p}: {e}") from None
