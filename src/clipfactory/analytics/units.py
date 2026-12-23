"""What a clip costs, from what was measured: model calls, renders and the minutes people spent."""
from __future__ import annotations

from collections.abc import Iterable
from fractions import Fraction

from pydantic import Field

from ..core.db import Store
from ..core.models import Clip, M, RenderResult
from ..distribution.publications import everything
from ..distribution.review import decisions
from ..finance import CostBreakdown, CostRates, WorkDone, cost_of
from ..finance.money import exact, round_half_up
from .submissions import ledger


class UnitCosts(M):
    """``None`` means nothing to divide by. Income counts only when it was received."""
    clips_made: int
    clips_approved: int
    clips_posted: int
    gpu_hours: float
    cpu_render_hours: float
    human_minutes: float
    answers_without_time: int                            # reviews nobody timed; the human minutes are too low by these
    cost: CostBreakdown
    cost_per_clip_made_micros: int | None
    cost_per_clip_posted_micros: int | None
    cost_per_human_minute_micros: int | None             # everything but the person's own time
    cost_per_gpu_hour_micros: int | None
    human_minutes_per_approved_clip: float | None
    estimated_micros: int
    pending_micros: int
    approved_micros: int
    received_micros: int
    received_per_human_hour_micros: int | None
    notes: list[str] = Field(default_factory=list)


def busy_seconds(spans: Iterable[tuple[float, float]]) -> float:
    """Length of the union. Eight calls answered side by side in a minute are one minute of the card, not eight."""
    total, end = 0.0, float("-inf")
    for a, b in sorted(spans):
        if b > end:
            total += b - max(a, end)
            end = b
    return total


def unit_costs(store: Store, rates: CostRates, *, since: float = 0.0, until: float = float("inf"), other_minutes: float = 0.0, months: float = 0.0,
               storage_gb_months: float = 0.0) -> UnitCosts:
    """``other_minutes``: people's time outside the review queue (rights, posting, submitting), from a time sheet."""
    c = store.conn
    window = (since, min(until, 1e18))
    calls = c.execute("SELECT billing, cost_micros, wall_s, created_at FROM llm_usage WHERE created_at>=? AND created_at<?", window).fetchall()
    gpu = [(r["created_at"] - r["wall_s"], r["created_at"]) for r in calls if r["billing"] == "electricity"]
    cpu = 0.0
    for r in c.execute("SELECT json, created_at FROM renders WHERE created_at>=? AND created_at<?", window):
        render = RenderResult.model_validate_json(r["json"])
        if "nvenc" in render.encoder:
            gpu.append((r["created_at"] - render.wall_s, r["created_at"]))
        else:
            cpu += render.wall_s
    answers = [d for d in decisions(store, texts=True) if since <= d["at"] < until]
    timed = [d["seconds"] for d in answers if d.get("seconds") is not None]
    minutes = sum(timed) / 60 + other_minutes
    hours = busy_seconds(gpu) / 3600
    made = c.execute("SELECT count(*) FROM clips WHERE render_sha256 IS NOT NULL AND created_at>=? AND created_at<?", window).fetchone()[0]
    approved = len({d["clip_id"] for d in answers if d.get("outcome") == "approve"})
    posted = len({p.clip_id for p in everything(store) if p.state == "posted" and p.posted_at and since <= p.posted_at.timestamp() < until and store.get(Clip, p.clip_id)})
    cost = cost_of(WorkDone(gpu_hours=hours, human_minutes=minutes, api_micros=sum(r["cost_micros"] for r in calls if r["billing"] == "api"),
                            months=months, storage_gb_months=storage_gb_months), rates)
    notes = []
    if cpu:
        notes.append(f"{cpu / 3600:.2f} hours of rendering on the processor are not priced, because their power draw is not measured.")
    if len(answers) > len(timed):
        notes.append(f"{len(answers) - len(timed)} answers were not timed, so the human minutes are too low.")
    if not other_minutes:
        notes.append("Minutes for rights, posting and submitting were not given, so the human minutes cover reviewing only.")
    now = ledger(store).totals()

    def per(amount: int, units: float | int) -> int | None:
        return round_half_up(Fraction(amount) / exact(units)) if units else None

    return UnitCosts(
        clips_made=made, clips_approved=approved, clips_posted=posted, gpu_hours=hours, cpu_render_hours=cpu / 3600, human_minutes=minutes,
        answers_without_time=len(answers) - len(timed), cost=cost, cost_per_clip_made_micros=per(cost.total_micros, made),
        cost_per_clip_posted_micros=per(cost.total_micros, posted), cost_per_human_minute_micros=per(cost.total_micros - cost.human_micros, minutes),
        cost_per_gpu_hour_micros=per(cost.total_micros, hours), human_minutes_per_approved_clip=minutes / approved if approved else None,
        estimated_micros=now.estimated_micros, pending_micros=now.pending_micros, approved_micros=now.approved_micros, received_micros=now.received_micros,
        received_per_human_hour_micros=per(now.received_micros, minutes / 60), notes=notes)
