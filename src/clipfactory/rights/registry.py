"""Creators, permissions and the record of who confirmed what.

Storage sits behind ``RightsRepo`` so SQLite can take over from the in-memory version. History is kept as
append-only events; a permission is never edited silently, and any change to what it allows cancels the
earlier human confirmation.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Literal, Protocol

from pydantic import Field

from clipfactory.core.models import Creator, Evidence, M, PermissionClass, RightsGrant, now

from .context import Actor, Clearance, RuleContext, today


class RightsError(ValueError):
    pass


class RightsEvent(M):
    kind: Literal["creator_added", "grant_added", "grant_changed", "grant_confirmed", "grant_revoked", "evidence_added", "cleared"]
    subject_id: str
    by: Actor
    at: datetime = Field(default_factory=now)
    detail: dict[str, Any] = Field(default_factory=dict)


class RightsRepo(Protocol):
    def get_creator(self, creator_id: str) -> Creator | None: ...
    def put_creator(self, creator: Creator) -> None: ...
    def list_creators(self) -> list[Creator]: ...
    def get_grant(self, grant_id: str) -> RightsGrant | None: ...
    def put_grant(self, grant: RightsGrant) -> None: ...
    def list_grants(self) -> list[RightsGrant]: ...
    def put_clearance(self, clearance: Clearance) -> None: ...
    def list_clearances(self) -> list[Clearance]: ...
    def void_clearances(self, subject_id: str) -> None: ...
    def append_event(self, event: RightsEvent) -> None: ...
    def events(self, subject_id: str | None = None) -> list[RightsEvent]: ...


class MemoryRightsRepo:
    """Hands out copies so nobody can change a stored record by accident."""

    def __init__(self) -> None:
        self._creators: dict[str, Creator] = {}
        self._grants: dict[str, RightsGrant] = {}
        self._clearances: list[Clearance] = []
        self._events: list[RightsEvent] = []

    def get_creator(self, creator_id: str) -> Creator | None:
        c = self._creators.get(creator_id)
        return c.model_copy(deep=True) if c else None

    def put_creator(self, creator: Creator) -> None:
        self._creators[creator.id] = creator.model_copy(deep=True)

    def list_creators(self) -> list[Creator]:
        return [c.model_copy(deep=True) for c in self._creators.values()]

    def get_grant(self, grant_id: str) -> RightsGrant | None:
        g = self._grants.get(grant_id)
        return g.model_copy(deep=True) if g else None

    def put_grant(self, grant: RightsGrant) -> None:
        self._grants[grant.id] = grant.model_copy(deep=True)

    def list_grants(self) -> list[RightsGrant]:
        return [g.model_copy(deep=True) for g in self._grants.values()]

    def put_clearance(self, clearance: Clearance) -> None:
        self._clearances.append(clearance.model_copy(deep=True))

    def list_clearances(self) -> list[Clearance]:
        return [c.model_copy(deep=True) for c in self._clearances]

    def void_clearances(self, subject_id: str) -> None:
        self._clearances = [c.model_copy(update={"void": True}) if c.subject_id == subject_id else c for c in self._clearances]

    def append_event(self, event: RightsEvent) -> None:
        self._events.append(event.model_copy(deep=True))

    def events(self, subject_id: str | None = None) -> list[RightsEvent]:
        return [e.model_copy(deep=True) for e in self._events if subject_id in (None, e.subject_id)]


_PROTECTED = {"id", "creator_id", "evidence", "human_confirmed"}


class Registry:
    def __init__(self, repo: RightsRepo | None = None):
        self.repo: RightsRepo = repo if repo is not None else MemoryRightsRepo()

    # -------------------------------------------------------- writing
    def add_creator(self, creator: Creator, by: Actor) -> Creator:
        if self.repo.get_creator(creator.id):
            raise RightsError(f"creator '{creator.id}' is already registered")
        self.repo.put_creator(creator)
        self._log("creator_added", creator.id, by)
        return creator

    def add_grant(self, grant: RightsGrant, by: Actor) -> RightsGrant:
        """Stored unconfirmed whatever the record says; confirming is a separate human step."""
        if not self.repo.get_creator(grant.creator_id):
            raise RightsError(f"register creator '{grant.creator_id}' first")
        if self.repo.get_grant(grant.id):
            raise RightsError(f"permission '{grant.id}' already exists; use change_grant")
        grant = grant.model_copy(update={"human_confirmed": False}, deep=True)
        self.repo.put_grant(grant)
        self._log("grant_added", grant.id, by, permission=grant.permission.value)
        return grant

    def change_grant(self, grant_id: str, by: Actor, **changes: Any) -> RightsGrant:
        old = self._grant(grant_id)
        bad = changes.keys() & _PROTECTED or changes.keys() - RightsGrant.model_fields.keys()
        if bad:
            raise RightsError(f"cannot change {', '.join(sorted(bad))} here")
        if old.permission == PermissionClass.PROHIBITED and changes.get("permission", old.permission) != old.permission:
            self._human(by, "restore a refused permission")
        new = RightsGrant.model_validate(old.model_dump() | changes)
        if new == old:
            return old
        new.human_confirmed = False
        self.repo.put_grant(new)
        self.repo.void_clearances(grant_id)
        before, after = old.model_dump(mode="json"), new.model_dump(mode="json")
        self._log("grant_changed", grant_id, by, changed={k: [before[k], after[k]] for k in changes if before[k] != after[k]})
        return new

    def add_evidence(self, grant_id: str, evidence: Evidence, by: Actor) -> RightsGrant:
        """Adds proof or records a re-check. It never widens what the permission allows."""
        if evidence.verified_on > today():
            raise RightsError("the check date is in the future")
        grant = self._grant(grant_id)
        grant.evidence = [*grant.evidence, evidence]
        self.repo.put_grant(grant)
        self._log("evidence_added", grant_id, by, evidence=evidence.model_dump(mode="json"))
        return grant

    def confirm_grant(self, grant_id: str, by: Actor, note: str) -> RightsGrant:
        self._human(by, "confirm a permission")
        grant = self._grant(grant_id)
        if not note.strip():
            raise RightsError("say what you read before confirming")
        if grant.permission != PermissionClass.OWNED and not grant.evidence:
            raise RightsError("there is no proof on this permission to confirm")
        grant.human_confirmed = True
        self.repo.put_grant(grant)
        self._log("grant_confirmed", grant_id, by, note=note)
        return grant

    def revoke_grant(self, grant_id: str, by: Actor, reason: str) -> RightsGrant:
        """Anyone, including an agent, may stop use. Only a person can restore it."""
        grant = self._grant(grant_id)
        grant.permission = PermissionClass.PROHIBITED
        self.repo.put_grant(grant)
        self.repo.void_clearances(grant_id)
        self._log("grant_revoked", grant_id, by, reason=reason)
        return grant

    def clear(self, clearance: Clearance) -> Clearance:
        self._human(clearance.by, "accept an exception")
        self.repo.put_clearance(clearance)
        self._log("cleared", clearance.subject_id, clearance.by, rule=f"{clearance.rule_id}@{clearance.rule_version}",
                  reason=clearance.reason)
        return clearance

    # -------------------------------------------------------- reading
    def grants(self, creator_id: str) -> list[RightsGrant]:
        return [g for g in self.repo.list_grants() if g.creator_id == creator_id]

    def find_grant(self, creator_id: str, *, campaign_id: str | None = None, platform: str | None = None,
                   on: date | None = None) -> RightsGrant | None:
        """The permission that should decide this use. A refusal that covers the platform always wins."""
        day = on or today()

        def current(g: RightsGrant) -> bool:
            return (g.valid_from is None or g.valid_from <= day) and (g.expires_on is None or day <= g.expires_on)

        def covers(g: RightsGrant) -> bool:
            return platform is None or "*" in g.platforms or platform in g.platforms

        mine = self.grants(creator_id)
        refusals = [g for g in mine if g.permission == PermissionClass.PROHIBITED and current(g) and (covers(g) or not g.platforms)]
        if refusals:
            return refusals[0]
        strength = {PermissionClass.OWNED: 0, PermissionClass.PUBLIC_DOMAIN: 1, PermissionClass.COMMERCIAL_AUTHORIZED: 2,
                    PermissionClass.CAMPAIGN_CONDITIONAL: 3}

        def key(g: RightsGrant) -> tuple[Any, ...]:
            for_campaign = campaign_id is not None and g.campaign_id == campaign_id
            other_campaign = g.campaign_id is not None and not for_campaign
            return (not current(g), other_campaign, not covers(g), not for_campaign, strength.get(g.permission, 9),
                    not g.human_confirmed, g.id)

        return min((g for g in mine if g.permission != PermissionClass.PROHIBITED), key=key, default=None)

    def expiring(self, within_days: int, on: date | None = None) -> list[RightsGrant]:
        day = on or today()
        hits = [g for g in self.repo.list_grants() if g.expires_on and day <= g.expires_on <= day + timedelta(days=within_days)]
        return sorted(hits, key=lambda g: g.expires_on or day)

    @staticmethod
    def revalidation_due_on(grant: RightsGrant) -> date | None:
        """None when no re-check is needed (ours or public domain) or nothing was ever checked."""
        if grant.permission in (PermissionClass.OWNED, PermissionClass.PUBLIC_DOMAIN):
            return None
        solid = [e.verified_on for e in grant.evidence if e.kind in ("official", "contract") and e.confidence != "low"]
        return max(solid) + timedelta(days=grant.revalidate_after_days) if solid else None

    def revalidation_due(self, on: date | None = None) -> list[RightsGrant]:
        day = on or today()
        due = [(d, g) for g in self.repo.list_grants() if (d := self.revalidation_due_on(g)) and d < day]
        return [g for _, g in sorted(due, key=lambda x: x[0])]

    def needs_confirmation(self) -> list[RightsGrant]:
        return [g for g in self.repo.list_grants() if not g.human_confirmed and g.permission != PermissionClass.PROHIBITED]

    def context(self, **facts: Any) -> RuleContext:
        """A rule context with the creator, the right permission and any recorded exceptions filled in."""
        ctx = RuleContext(**facts)
        source, use = ctx.source, ctx.use
        if ctx.grant is None and source:
            ctx.grant = self.repo.get_grant(use.grant_id) if use and use.grant_id else self.find_grant(
                source.creator_id, campaign_id=(use.campaign_id if use else None) or (ctx.campaign.id if ctx.campaign else None),
                platform=ctx.platform, on=ctx.today)
        creator_id = source.creator_id if source else ctx.grant.creator_id if ctx.grant else None
        if ctx.creator is None and creator_id:
            ctx.creator = self.repo.get_creator(creator_id)
        ctx.clearances = [*ctx.clearances, *(c for c in self.repo.list_clearances() if not c.void)]
        return ctx

    # -------------------------------------------------------- internals
    def _grant(self, grant_id: str) -> RightsGrant:
        grant = self.repo.get_grant(grant_id)
        if not grant:
            raise RightsError(f"no permission called '{grant_id}'")
        return grant

    @staticmethod
    def _human(by: Actor, what: str) -> None:
        if by.kind != "human":
            raise RightsError(f"only a person can {what}")

    def _log(self, kind: Any, subject_id: str, by: Actor, **detail: Any) -> None:
        self.repo.append_event(RightsEvent(kind=kind, subject_id=subject_id, by=by, detail=detail))
