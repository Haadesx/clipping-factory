"""What only the person in charge does: record permissions, confirm them, accept exceptions and campaign terms.

Importing is open to anyone, because an imported permission counts for nothing until a person confirms it.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from clipfactory.core.db import Store
from clipfactory.core.models import Actor, Campaign, PermissionClass, RightsGrant
from clipfactory.opportunities.importers import import_campaigns, import_creators, register
from clipfactory.rights import Clearance, RightsError

from .approval import Authority
from .gate import Gate


class Operator:
    def __init__(self, store: Store, gate: Gate, authority: Authority) -> None:
        self.store, self.gate, self.authority = store, gate, authority

    def _today(self) -> date:
        return datetime.fromtimestamp(self.store.clock(), UTC).date()

    def import_file(self, path: str | Path, by: Actor | None = None) -> dict[str, Any]:
        """Creators with their permissions, or campaigns, from a JSON file. Nothing in the file can confirm itself."""
        by = by or Actor(name="import", kind="system")
        text = Path(path).read_text(encoding="utf-8")
        creators, campaigns = import_creators(text) if '"creators"' in text else None, import_campaigns(
            text, {c.id: c for c in self.store.list(Campaign, limit=100_000)}) if '"campaigns"' in text else None
        problems, notes, out = [], [], {}
        if creators:
            problems += [*creators.errors, *register(creators, self.gate.registry, by)]
            notes += creators.notes
            out |= {"creators": len(creators.creators), "permissions": len(creators.grants)}
        if campaigns:
            for c in campaigns.campaigns:
                self.store.put(c)
            problems += campaigns.errors
            notes += campaigns.notes
            out["campaigns"] = len(campaigns.campaigns)
        if creators is None and campaigns is None:
            raise ValueError("the file needs a 'creators' or a 'campaigns' list")
        return out | {"problems": [f"{p.where}: {p.message}" for p in problems], "notes": notes, "to_confirm": [g.id for g in self.gate.registry.needs_confirmation()]}

    def confirm(self, grant_ids: Sequence[str], *, credential: str | None, note: str) -> list[str]:
        """One step for several permissions: the person read the proof again today."""
        person, _ = self.authority.person(credential)
        registry, today = self.gate.registry, self._today()
        with self.store.tx():
            for gid in grant_ids:
                grant = registry.repo.get_grant(gid)
                if grant is None:
                    raise RightsError(f"there is no permission called {gid}")
                if fresh := self._checked_today(grant, today, person, note):
                    grant.evidence = fresh
                    registry.repo.put_grant(grant)
                registry.confirm_grant(gid, person, note)
        self.wake()
        return list(grant_ids)

    @staticmethod
    def _checked_today(grant: RightsGrant, today: date, person: Actor, note: str) -> list[Any] | None:
        """The strongest proof once more, dated today. The older dates stay on record."""
        if grant.permission in (PermissionClass.OWNED, PermissionClass.PUBLIC_DOMAIN):
            return None
        strong = [e for e in grant.evidence if e.kind in ("official", "contract") and e.confidence != "low"]
        if not strong or max(e.verified_on for e in strong) >= today:
            return None
        latest = max(strong, key=lambda e: e.verified_on)
        return [*grant.evidence, latest.model_copy(update={"verified_on": today, "note": f"{latest.note + '; ' if latest.note else ''}read again by {person.name}: {note}"})]

    def accept(self, rule_id: str, subject_id: str, *, credential: str | None, reason: str) -> Clearance:
        """Accept one escalated rule for one permission, campaign, source, moment or clip. Never lifts a block."""
        person, _ = self.authority.person(credential)
        live = [r for r in self.gate.engine.rules.rules if r.id == rule_id]
        if not live:
            raise RightsError(f"there is no rule called {rule_id}")
        rule = max(live, key=lambda r: r.version)
        if rule.effect != "escalate":
            raise RightsError(f"the rule '{rule.title}' is a block; nobody can accept it away")
        done = self.gate.registry.clear(Clearance(rule_id=rule_id, rule_version=rule.version, subject_id=subject_id, by=person, reason=reason, cleared_on=self._today()))
        self.wake()
        return done

    def accept_terms(self, campaign_id: str, *, credential: str | None) -> Campaign:
        self.authority.person(credential)
        campaign = self.store.get(Campaign, campaign_id)
        if campaign is None:
            raise RightsError(f"there is no campaign called {campaign_id}")
        campaign.operator_accepted_terms = True
        self.store.put(campaign)
        self.wake()
        return campaign

    def wake(self) -> int:
        """Look at all blocked work again now instead of at its next turn."""
        with self.store.tx() as c:
            return c.execute("UPDATE jobs SET run_after=? WHERE state='queued' AND error LIKE 'blocked:%'", (self.store.clock(),)).rowcount
