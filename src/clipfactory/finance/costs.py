"""What the work costs, and what it earned per clip, view and hour."""
from __future__ import annotations

from fractions import Fraction

from pydantic import Field

from clipfactory.core.models import M

from .ledger import Totals
from .money import exact, round_half_up


class CostRates(M):
    """All prices come from configuration; there are no defaults that could pass for facts."""
    watts: float = Field(ge=0)                           # whole machine under load
    electricity_micros_per_kwh: int = Field(ge=0)
    storage_micros_per_gb_month: int = Field(ge=0)
    human_micros_per_hour: int = Field(ge=0)             # what an hour of the operator's time is worth
    subscriptions_micros_per_month: dict[str, int] = Field(default_factory=dict)
    hardware_micros_per_gpu_hour: int = Field(default=0, ge=0)   # wear; 0 leaves it out


class WorkDone(M):
    gpu_hours: float = Field(default=0, ge=0)
    human_minutes: float = Field(default=0, ge=0)
    storage_gb_months: float = Field(default=0, ge=0)
    api_micros: int = Field(default=0, ge=0)
    months: float = Field(default=0, ge=0)               # share of the subscriptions to charge


class CostBreakdown(M):
    electricity_micros: int
    hardware_micros: int
    api_micros: int
    storage_micros: int
    subscriptions_micros: int
    human_micros: int

    @property
    def cash_micros(self) -> int:
        """Money that leaves the bank."""
        return self.electricity_micros + self.api_micros + self.storage_micros + self.subscriptions_micros

    @property
    def total_micros(self) -> int:
        """Cash plus wear and the operator's time."""
        return self.cash_micros + self.hardware_micros + self.human_micros


def cost_of(work: WorkDone, rates: CostRates) -> CostBreakdown:
    hours = exact(work.gpu_hours)
    return CostBreakdown(
        electricity_micros=round_half_up(hours * exact(rates.watts) / 1000 * rates.electricity_micros_per_kwh),
        hardware_micros=round_half_up(hours * rates.hardware_micros_per_gpu_hour),
        api_micros=work.api_micros,
        storage_micros=round_half_up(exact(work.storage_gb_months) * rates.storage_micros_per_gb_month),
        subscriptions_micros=round_half_up(exact(work.months) * sum(rates.subscriptions_micros_per_month.values())),
        human_micros=round_half_up(exact(work.human_minutes) / 60 * rates.human_micros_per_hour),
    )


class Activity(M):
    clips: int = Field(default=0, ge=0)
    qualified_views: int = Field(default=0, ge=0)
    gpu_hours: float = Field(default=0, ge=0)
    human_hours: float = Field(default=0, ge=0)


class Metrics(M):
    """Uses money received only. ``None`` means there is nothing to divide by."""
    received_micros: int
    cost_micros: int
    net_micros: int
    still_expected_micros: int                           # pending + approved; not in any figure above
    revenue_per_clip_micros: int | None
    revenue_per_1k_qualified_views_micros: int | None
    revenue_per_gpu_hour_micros: int | None
    revenue_per_human_hour_micros: int | None
    cost_per_clip_micros: int | None
    net_per_clip_micros: int | None


def metrics(totals: Totals, activity: Activity) -> Metrics:
    def per(amount: int, units: Fraction) -> int | None:
        return round_half_up(Fraction(amount) / units) if units else None

    clips, got = Fraction(activity.clips), totals.received_micros
    return Metrics(
        received_micros=got, cost_micros=totals.cost_micros, net_micros=totals.net_micros,
        still_expected_micros=totals.pending_micros + totals.approved_micros,
        revenue_per_clip_micros=per(got, clips),
        revenue_per_1k_qualified_views_micros=per(got, Fraction(activity.qualified_views, 1000)),
        revenue_per_gpu_hour_micros=per(got, exact(activity.gpu_hours)),
        revenue_per_human_hour_micros=per(got, exact(activity.human_hours)),
        cost_per_clip_micros=per(totals.cost_micros, clips),
        net_per_clip_micros=per(totals.net_micros, clips),
    )
