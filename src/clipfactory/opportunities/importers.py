"""Read campaign and creator files. A bad row is reported and skipped; the rest still loads.

A file can never accept a campaign's terms or confirm a permission. Those flags are cleared on the way in,
and an earlier acceptance only survives if the terms are the same as the ones the operator accepted.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from pydantic import Field, ValidationError

from clipfactory.core.models import Campaign, Creator, M, RightsGrant
from clipfactory.rights import Actor, Registry, RightsError

_NOT_TERMS = {"status", "budget_remaining_micros", "acceptance_rate", "acceptance_samples", "schema_version", "evidence", "operator_accepted_terms"}


class ImportIssue(M):
    where: str
    message: str


class CampaignImport(M):
    campaigns: list[Campaign] = Field(default_factory=list)
    errors: list[ImportIssue] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class CreatorImport(M):
    creators: list[Creator] = Field(default_factory=list)
    grants: list[RightsGrant] = Field(default_factory=list)
    errors: list[ImportIssue] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


def _document(data: str | Path) -> Any:
    text = data.read_text(encoding="utf-8") if isinstance(data, Path) else data
    try:
        return json.loads(text)
    except ValueError as e:
        raise ValueError(f"not valid JSON: {e}") from None


def _rows(doc: Any, key: str, required: bool = True) -> list[Any]:
    rows = doc if isinstance(doc, list) else doc.get(key) if isinstance(doc, dict) else None
    if rows is None and not required:
        return []
    if not isinstance(rows, list):
        raise ValueError(f"expected a list, or an object with a '{key}' list")
    return rows


def _parse[T: M](rows: list[Any], kind: str, make: Callable[[Any], T], errors: list[ImportIssue]) -> list[T]:
    out: dict[str, T] = {}
    for i, row in enumerate(rows):
        where = f"{kind} {i + 1}" + (f" ({row['id']})" if isinstance(row, dict) and isinstance(row.get("id"), str) else "")
        try:
            item = make(row)
        except ValidationError as e:
            errors += [ImportIssue(where=where, message=f"{'.'.join(str(p) for p in x['loc']) or 'row'}: {x['msg']}") for x in e.errors()]
            continue
        key = getattr(item, "id")  # noqa: B009 - every imported type has an id
        if key in out:
            errors.append(ImportIssue(where=where, message="this id appears earlier in the file"))
        else:
            out[key] = item
    return list(out.values())


def merge_campaign(old: Campaign, new: Campaign) -> Campaign:
    """Keep the operator's acceptance only while the terms they accepted are unchanged."""
    same = old.model_dump(exclude=_NOT_TERMS) == new.model_dump(exclude=_NOT_TERMS)
    return new.model_copy(update={"operator_accepted_terms": old.operator_accepted_terms and same})


def import_campaigns(data: str | Path, existing: Mapping[str, Campaign] | None = None) -> CampaignImport:
    result = CampaignImport()
    for c in _parse(_rows(_document(data), "campaigns"), "campaign", Campaign.model_validate, result.errors):
        old = (existing or {}).get(c.id)
        if c.operator_accepted_terms and not (old and old.operator_accepted_terms):
            result.notes.append(f"{c.id}: the file says the terms are accepted; only the operator can do that, so it was ignored.")
        c = c.model_copy(update={"operator_accepted_terms": False})
        if old:
            c = merge_campaign(old, c)
            if old.operator_accepted_terms and not c.operator_accepted_terms:
                result.notes.append(f"{c.id}: the terms changed, so the operator needs to accept them again.")
        result.campaigns.append(c)
    return result


def import_creators(data: str | Path) -> CreatorImport:
    doc, result = _document(data), CreatorImport()
    result.creators = _parse(_rows(doc, "creators"), "creator", Creator.model_validate, result.errors)
    for g in _parse(_rows(doc, "grants", required=False) if isinstance(doc, dict) else [], "permission", RightsGrant.model_validate, result.errors):
        if g.human_confirmed:
            result.notes.append(f"{g.id}: the file says a person confirmed it; that has to happen here, so it was ignored.")
        result.grants.append(g.model_copy(update={"human_confirmed": False}))
    return result


def register(result: CreatorImport, registry: Registry, by: Actor) -> list[ImportIssue]:
    """Add new creators and permissions; apply changes, which cancels any earlier confirmation."""
    issues: list[ImportIssue] = []
    for c in result.creators:
        if not registry.repo.get_creator(c.id):
            registry.add_creator(c, by)
    for g in result.grants:
        try:
            old = registry.repo.get_grant(g.id)
            if old is None:
                registry.add_grant(g, by)
                continue
            if old.creator_id != g.creator_id:
                raise RightsError("this id already belongs to another creator's permission")
            for e in g.evidence:
                if e not in old.evidence:
                    registry.add_evidence(g.id, e, by)
            registry.change_grant(g.id, by, **{k: getattr(g, k) for k in RightsGrant.model_fields
                                               if k not in ("id", "creator_id", "evidence", "human_confirmed")})
        except RightsError as e:
            issues.append(ImportIssue(where=g.id, message=str(e)))
    return issues
