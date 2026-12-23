"""Stored records that have no type in ``models.py`` yet. Candidates for promotion to the contract."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from .models import ClipState, M, now


class Clip(M):
    """The thing a human approves: one candidate, its current plan and its current render."""
    id: str
    candidate_id: str
    source_id: str
    plan_id: str | None = None
    campaign_id: str | None = None
    render_sha256: str | None = None
    state: ClipState = ClipState.PLANNED
    created_at: datetime = Field(default_factory=now)


class Submission(M):
    id: str
    clip_id: str
    platform: str
    campaign_id: str | None = None
    status: Literal["draft", "submitted", "accepted", "rejected", "paid", "withdrawn"] = "draft"
    post_url: str | None = None
    submitted_at: datetime | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class MetricsSnapshot(M):
    clip_id: str
    platform: str
    captured_at: datetime = Field(default_factory=now)
    views: int | None = None
    qualified_views: int | None = None
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    avg_watch_s: float | None = None
    source: Literal["official_api", "manual", "campaign_dashboard"] = "manual"
    extra: dict[str, Any] = Field(default_factory=dict)


class Approval(M):
    id: int
    clip_id: str
    render_sha256: str
    outcome: Literal["approved", "rejected", "revoked"]
    approver: str
    note: str | None = None
    created_at: float


class Job(M):
    id: str
    kind: str
    payload: dict[str, Any]
    priority: int = 0
    state: Literal["queued", "running", "done", "dead", "cancelled"]
    paused: bool = False
    attempts: int = 0
    max_attempts: int
    run_after: float
    lease_owner: str | None = None
    lease_token: str | None = None
    lease_until: float | None = None
    dedupe_key: str | None = None
    result: Any = None
    error: str | None = None
    dead_reason: str | None = None
    created_at: float
    updated_at: float


class StageRun(M):
    stage: str
    key: str
    subject: str | None = None
    status: Literal["running", "done", "failed"]
    token: str
    attempt: int
    lease_until: float
    output: Any = None
    error: str | None = None
    started_at: float
    finished_at: float | None = None
    mine: bool = False                                   # True: the caller must do the work


class Permit(M):
    name: str
    slot: int
    group: str | None = None
    holder: str
    token: str
    acquired_at: float
    expires_at: float


class Event(M):
    id: int
    at: float
    level: Literal["debug", "info", "warning", "error"] = "info"
    kind: str
    subject: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
