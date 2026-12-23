"""The rights question, asked at every stage boundary and answered in plain words.

One deliberate difference from the rule files: an old check of a permission stops packaging but not the work that
stays on this machine (ADR 0002, "Rights staleness"). The answer is still recorded as the rules gave it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from clipfactory.core.config import Config
from clipfactory.core.db import Store
from clipfactory.core.models import (
    Campaign,
    Candidate,
    Decision,
    PublishPackage,
    RightsGrant,
    Source,
    SourceUse,
)
from clipfactory.rights import ClipFacts, OperatorFacts, Registry, RuleContext, RuleEngine, Ruling

from .records import SqliteRightsRepo

LOCAL = ("ingest", "process", "render")
MAY_WAIT = ("rights.evidence.recheck_due",)              # escalations that do not stop local work


def blocker(what: str, why: str, fix: str, who: str = "operator") -> dict[str, str]:
    return {"what": what, "why": why, "fix": fix, "who": who}


class Blocked(Exception):
    """Work that may not go on now. Not a failure: it continues by itself once the reasons are gone."""

    def __init__(self, blocked_by: list[dict[str, str]], state: str = "blocked") -> None:
        self.blocked_by, self.state = blocked_by, state
        super().__init__("; ".join(b["why"] for b in blocked_by))


@dataclass(frozen=True)
class Answer:
    ok: bool
    decision: Decision
    blocked_by: list[dict[str, str]] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)       # what a person should look at soon, though work goes on


class Gate:
    def __init__(self, cfg: Config, store: Store, engine: RuleEngine | None = None) -> None:
        self.cfg, self.store = cfg, store
        self.registry = Registry(SqliteRightsRepo(store))
        self._engine = engine

    @property
    def engine(self) -> RuleEngine:
        if self._engine is None:
            from clipfactory.editing.styles import root
            self._engine = RuleEngine.load(root() / "config" / "rules")
        return self._engine

    def context(self, *, source: Source | None, use: SourceUse | None, grant: RightsGrant | None = None, platform: str | None = None,
                candidate: Candidate | None = None, clip: ClipFacts | None = None, package: PublishPackage | None = None) -> RuleContext:
        campaign = self.store.get(Campaign, use.campaign_id) if use and use.campaign_id else None
        return self.registry.context(
            mode=self.cfg.pipeline.mode, today=datetime.fromtimestamp(self.store.clock(), UTC).date(), platform=platform, automated=True,
            source=source, use=use, grant=grant, campaign=campaign, candidate=candidate, clip=clip, package=package,
            operator=OperatorFacts(commercial_activation=self.cfg.operator.commercial_activation, publishing_enabled=self.cfg.publishing.enabled))

    def ask(self, action: str, ctx: RuleContext) -> Answer:
        ruling = self.engine.evaluate(action, ctx)
        what = f"permission {ctx.grant.id}" if ctx.grant else f"permission {ctx.use.grant_id}" if ctx.use and ctx.use.grant_id else "permission"
        open_items = [f for f in ruling.findings if f.effect != "allow" and not f.cleared_by]
        stale = [f for f in open_items if action in LOCAL and f.effect == "escalate" and f.rule.split("@")[0] in MAY_WAIT]
        ok = ruling.decision.outcome == "allow" or (ruling.decision.outcome == "escalate" and len(stale) == len(open_items))
        return Answer(ok, ruling.decision, [] if ok else self._blockers(ruling, what, ctx), [f"{what}: {f.reason}" for f in stale])

    def _blockers(self, ruling: Ruling, what: str, ctx: RuleContext) -> list[dict[str, str]]:
        subject = {"rights": what, "campaign": f"campaign {ctx.campaign.id}" if ctx.campaign else "campaign", "platform": f"platform {ctx.platform}",
                   "clip": f"clip {ctx.clip.id}" if ctx.clip else "clip", "operator": "a switch only you can turn on"}
        steps = {s.rule: s for s in self.engine.steps(ruling)}
        scopes = {f.rule: (f.scope, f.reason) for f in ruling.findings}
        return [blocker(subject.get(scopes[r][0], what), scopes[r][1], s.do, s.who) | {"rule": r.split("@")[0]} for r, s in steps.items()]

    def require(self, action: str, subject: str, **facts: Any) -> Answer:
        """Ask, put the answer on record when it changed, and raise ``Blocked`` when it is no."""
        ctx = self.context(**facts)
        answer = self.ask(action, ctx)
        last = self.store.conn.execute("SELECT json FROM decisions WHERE subject=? AND action=? ORDER BY id DESC LIMIT 1", (subject, action)).fetchone()
        old = Decision.model_validate_json(last[0]) if last else None
        if old is None or (old.outcome, old.reasons) != (answer.decision.outcome, answer.decision.reasons):
            self.store.add_decision(subject, answer.decision)
        if not answer.ok:
            raise Blocked(answer.blocked_by)
        return answer

