"""Rule files and the engine that applies them.

An action is allowed only when an explicit allow rule matches, no block rule applies and nothing is left
for a person to decide. A fact we do not have counts against the action. Every answer lists all the
reasons, not just the first, so the operator can fix everything in one pass.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import date
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import Field, ValidationError, model_validator

from clipfactory.core.models import Decision, M

from .context import ACTIONS, Action, Clearance, PlatformLimits, RuleContext, context_roots
from .expr import UNKNOWN, Evaluator, ExprError, parse, resolve

DEFAULT_DENY = "default.deny"
Scope = Literal["rights", "campaign", "platform", "clip", "operator"]
FixBy = Literal["operator", "rights_holder", "campaign", "factory", "nobody"]
WHO: dict[str, str] = {
    "operator": "you",
    "rights_holder": "the rights holder",
    "campaign": "the campaign",
    "factory": "the factory",
    "nobody": "nobody; choose something else",
}
_PAST = {"ingest": "brought in", "process": "processed", "render": "rendered", "package": "packaged",
         "publish": "published", "submit": "submitted to the campaign", "activate_monetization": "set to earn money"}
_HEADLINES = {"allow": "Yes, this can be {}.", "block": "No, this cannot be {} yet.",
              "escalate": "A person needs to decide before this can be {}."}
_PLACEHOLDER = re.compile(r"\{([a-z_][a-z0-9_.]*)\}")


class RuleFileError(ValueError):
    """A rule file is wrong. The engine refuses to start rather than run with a gap."""


class Rule(M):
    id: str = Field(pattern=r"^[a-z0-9_]+(\.[a-z0-9_]+)+$")
    version: int = Field(default=1, ge=1)
    title: str = Field(min_length=1)
    scope: Scope
    effect: Literal["allow", "block", "escalate"]
    actions: list[Action] = Field(min_length=1)
    when: str
    on_unknown: Literal["block", "escalate", "ignore"] | None = None   # default: same as effect; allow never fires
    reason: str = Field(min_length=1)
    fix: str | None = None
    fix_by: FixBy | None = None
    basis: Literal["official", "law_guidance", "house_rule"]
    source_url: str | None = None
    source_fact: str | None = None                       # or: the platform fact whose own source applies
    verified_on: date | None = None
    effective_from: date
    effective_to: date | None = None

    @model_validator(mode="after")
    def _shape(self) -> Rule:
        if self.effect == "allow":
            if self.on_unknown is not None:
                raise ValueError("an allow rule cannot set on_unknown; missing facts never allow anything")
        elif not self.fix or not self.fix_by:
            raise ValueError("a block or escalate rule needs 'fix' and 'fix_by' so nobody is left guessing")
        if self.basis != "house_rule" and not self.source_fact and not (self.source_url and self.verified_on):
            raise ValueError("a rule resting on an outside source needs source_url and verified_on, or source_fact")
        if self.source_url and not self.source_url.startswith("https://"):
            raise ValueError("source_url must be an https address")
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("effective_to is before effective_from")
        return self

    @property
    def ref(self) -> str:
        return f"{self.id}@{self.version}"

    def live_on(self, day: date) -> bool:
        return self.effective_from <= day and (self.effective_to is None or day <= self.effective_to)


class Fact(M):
    """One platform fact with its source. ``value: null`` is an honest "we have not verified this"."""
    value: bool | int | float | None
    source_url: str | None = None
    verified_on: date | None = None
    quote: str | None = None
    note: str | None = None

    @model_validator(mode="after")
    def _sourced(self) -> Fact:
        if self.value is not None and not (self.source_url and self.verified_on) and not (self.note or "").startswith("house rule"):
            raise ValueError("a platform fact needs source_url and verified_on, or a note starting 'house rule'")
        return self


class RuleFile(M):
    schema_version: Literal[1]
    name: str
    version: str
    defines: dict[str, str] = Field(default_factory=dict)
    labels: dict[str, str] = Field(default_factory=dict)     # plain words for a fact, used when it is missing
    rules: list[Rule] = Field(default_factory=list)
    platforms: dict[str, dict[str, Fact]] = Field(default_factory=dict)


class _UniqueKeyLoader(yaml.SafeLoader):
    """Safe YAML that refuses repeated keys, which would otherwise silently drop a rule's condition."""


def _unique_mapping(loader: _UniqueKeyLoader, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
    seen: set[Any] = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            raise yaml.constructor.ConstructorError(None, None, f"key '{key}' is repeated", key_node.start_mark)
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)


def read_rule_file(text: str, name: str = "<text>") -> RuleFile:
    try:
        data = yaml.load(text, Loader=_UniqueKeyLoader)  # noqa: S506 - subclass of SafeLoader
        return RuleFile.model_validate(data)
    except yaml.YAMLError as e:
        raise RuleFileError(f"{name}: not valid YAML: {e}") from None
    except ValidationError as e:
        lines = [f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in e.errors()]
        raise RuleFileError(f"{name}: " + "; ".join(lines)) from None


class RuleSet:
    def __init__(self, files: Mapping[str, RuleFile]):
        if not files:
            raise RuleFileError("no rule files found; nothing can be allowed without rules")
        self.files = dict(files)
        self.rules: list[Rule] = []
        self.facts: dict[str, dict[str, Fact]] = {}
        self.defines: dict[str, ast.expr] = {}
        self.labels: dict[str, str] = {}
        self.parsed: dict[str, ast.expr] = {}
        for fname, f in files.items():
            for key, text in f.defines.items():
                if key in self.defines:
                    raise RuleFileError(f"{fname}: definition '{key}' already exists")
                self.defines[key] = self._parse(fname, key, text)
            self.labels |= f.labels
            for rule in f.rules:
                if rule.ref in self.parsed:
                    raise RuleFileError(f"{fname}: rule {rule.ref} is defined twice")
                self.parsed[rule.ref] = self._parse(fname, rule.ref, rule.when)
                self.rules.append(rule)
            for platform, facts in f.platforms.items():
                if platform in self.facts:
                    raise RuleFileError(f"{fname}: platform '{platform}' is described twice")
                self.facts[platform] = dict(facts)
        self.limits = {}
        for platform, facts in self.facts.items():
            try:
                self.limits[platform] = PlatformLimits(platform=platform, **{k: v.value for k, v in facts.items()})
            except ValidationError as e:
                raise RuleFileError(f"platform '{platform}': {e.errors()[0]['loc']} {e.errors()[0]['msg']}") from None
        self.fingerprint = hashlib.sha256(json.dumps(
            {n: f.model_dump(mode="json") for n, f in sorted(self.files.items())}, sort_keys=True).encode()).hexdigest()

    @staticmethod
    def _parse(fname: str, what: str, text: str) -> ast.expr:
        try:
            return parse(text)
        except ExprError as e:
            raise RuleFileError(f"{fname}: {what}: {e}") from None

    @classmethod
    def load(cls, path: str | Path) -> RuleSet:
        root = Path(path)
        paths = [root] if root.is_file() else sorted([*root.glob("*.yaml"), *root.glob("*.yml")])
        return cls({p.name: read_rule_file(p.read_text(encoding="utf-8"), p.name) for p in paths})

    def live(self, action: str, day: date) -> list[Rule]:
        """The newest effective version of every rule that covers this action."""
        newest: dict[str, Rule] = {}
        for r in self.rules:
            if r.live_on(day) and (r.id not in newest or newest[r.id].version < r.version):
                newest[r.id] = r
        return [r for r in newest.values() if action in r.actions]


# ---------------------------------------------------------------- answers
class Finding(M):
    rule: str
    title: str
    scope: Scope
    effect: Literal["allow", "block", "escalate"]
    reason: str
    fix: str | None = None
    fix_by: FixBy | None = None
    source_url: str | None = None
    missing_facts: list[str] = Field(default_factory=list)
    cleared_by: str | None = None


class Step(M):
    """One thing that has to change, and who can change it."""
    rule: str
    who: FixBy
    do: str
    human_can_clear: bool                                # a person may accept it as it stands
    dead_end: bool                                       # nothing can fix it for this item


class Ruling(M):
    decision: Decision
    findings: list[Finding]
    ruleset: str                                         # fingerprint of the rule files used


class GateReport(M):
    action: str
    total: int
    allowed: int
    escalated: int
    blocked: int
    by_rule: dict[str, int]

    @property
    def pass_rate(self) -> float | None:
        return self.allowed / self.total if self.total else None


def _plain(path: str) -> str:
    return "the " + path.replace("limits.", "platform limit ").replace("derived.", "").replace(".", " ").replace("_", " ")


def _text(value: Any) -> str:
    if value is UNKNOWN:
        return "(not known)"
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(v) for v in value) or "(none)"
    elif isinstance(value, float):
        value = f"{value:g}"
    out = " ".join(str(value).split())
    return out if len(out) <= 80 else out[:77] + "..."


def fill(template: str, roots: Mapping[str, Any]) -> str:
    return _PLACEHOLDER.sub(lambda m: _text(resolve(m.group(1), roots)), template)


class RuleEngine:
    def __init__(self, rules: RuleSet):
        self.rules = rules

    @classmethod
    def load(cls, path: str | Path) -> RuleEngine:
        return cls(RuleSet.load(path))

    def decide(self, action: str, context: RuleContext) -> Decision:
        return self.evaluate(action, context).decision

    def evaluate(self, action: str, ctx: RuleContext, scopes: Iterable[str] | None = None) -> Ruling:
        """Apply every live rule. ``scopes`` limits the question, e.g. before a clip exists."""
        if action not in ACTIONS:
            raise ValueError(f"unknown action '{action}'; expected one of {', '.join(ACTIONS)}")
        wanted = set(scopes) if scopes is not None else None
        roots = context_roots(ctx, action, self.rules.limits.get(ctx.platform or ""))
        found: list[Finding] = []
        for rule in self.rules.live(action, ctx.today):
            if wanted is None or rule.scope in wanted:
                hit = self._apply(rule, roots, ctx)
                if hit:
                    found.append(hit)
        order = {"block": 0, "escalate": 1, "allow": 2}
        found.sort(key=lambda f: order[f.effect])
        blocks = [f for f in found if f.effect == "block"]
        waits = [f for f in found if f.effect == "escalate" and not f.cleared_by]
        allows = [f for f in found if f.effect == "allow"]
        if not allows:
            deny = Finding(
                rule=DEFAULT_DENY, title="Nothing permits this", scope="rights", effect="block",
                reason=f"No rule says this may be {_PAST[action]}, and anything not permitted is refused.",
                fix="Record a permission that covers this use, or fix the points listed with it.", fix_by="operator")
            blocks.append(deny)
            found.insert(len(blocks) - 1, deny)
        outcome: Literal["allow", "block", "escalate"] = "block" if blocks else "escalate" if waits else "allow"
        shown = found if outcome == "allow" else [f for f in found if f.effect != "allow"]
        reasons = [f.reason + (f" (accepted by {f.cleared_by})" if f.cleared_by else "") for f in shown]
        decision = Decision(outcome=outcome, action=action, reasons=reasons, rule_ids=[f.rule for f in shown])
        return Ruling(decision=decision, findings=found, ruleset=self.rules.fingerprint)

    def _apply(self, rule: Rule, roots: Mapping[str, Any], ctx: RuleContext) -> Finding | None:
        ev = Evaluator(roots, self.rules.defines)
        effect: str = rule.effect
        missing: list[str] = []
        try:
            value = ev(self.rules.parsed[rule.ref])
            if value is False:
                return None
            if value is UNKNOWN:
                if rule.effect == "allow" or rule.on_unknown == "ignore":
                    return None
                effect = rule.on_unknown or rule.effect
                missing = [self.rules.labels.get(m) or _plain(m) for m in ev.missing]
            reason, fix = fill(rule.reason, roots), fill(rule.fix, roots) if rule.fix else None
        except ExprError as e:                           # a broken rule must never open a gate
            return Finding(rule=rule.ref, title=rule.title, scope=rule.scope, effect="block",
                           reason=f"The rule '{rule.title}' could not be checked ({e}), so the answer is no.",
                           fix="Repair the rule file and run the rule linter.", fix_by="operator")
        if missing:
            what = " or ".join(missing)
            reason = f"We do not know {what}, so this cannot be ruled out: {rule.title[0].lower() + rule.title[1:]}."
            fix = f"Find out and record {what}. If needed: {fix}"
        cleared = self._clearance(rule, ctx) if effect == "escalate" else None
        fact = self.rules.facts.get(ctx.platform or "", {}).get(rule.source_fact or "")
        return Finding(rule=rule.ref, title=rule.title, scope=rule.scope, effect=effect, reason=reason, fix=fix,
                       fix_by=rule.fix_by, source_url=fact.source_url if fact else rule.source_url, missing_facts=missing,
                       cleared_by=cleared.by.name if cleared else None)

    @staticmethod
    def _clearance(rule: Rule, ctx: RuleContext) -> Clearance | None:
        subjects = {x.id for x in (ctx.clip, ctx.candidate) if x}
        if rule.scope == "rights":
            subjects |= {x.id for x in (ctx.grant, ctx.source) if x}
        elif rule.scope == "campaign":
            subjects |= {ctx.campaign.id} if ctx.campaign else set()
        for c in ctx.clearances:
            if (c.rule_id == rule.id and c.rule_version == rule.version and c.subject_id in subjects and not c.void
                    and c.by.kind == "human" and c.cleared_on <= ctx.today
                    and (c.expires_on is None or ctx.today <= c.expires_on)):
                return c
        return None

    # ------------------------------------------------------------ helpers for people
    def what_would_allow(self, action: str, ctx: RuleContext, scopes: Iterable[str] | None = None) -> list[Step]:
        """Everything that has to change before the action is allowed. Empty means it already is."""
        return self.steps(self.evaluate(action, ctx, scopes))

    @staticmethod
    def steps(ruling: Ruling) -> list[Step]:
        open_items = [f for f in ruling.findings if f.effect != "allow" and not f.cleared_by]
        if len(open_items) > 1:                          # "nothing permits this" adds nothing beside real causes
            open_items = [f for f in open_items if f.rule != DEFAULT_DENY] or open_items
        steps = [Step(rule=f.rule, who=f.fix_by or "operator", do=f.fix or f.reason,
                      human_can_clear=f.effect == "escalate", dead_end=f.fix_by == "nobody") for f in open_items]
        return sorted(steps, key=lambda s: (not s.dead_end, s.human_can_clear))

    def explain(self, action: str, ctx: RuleContext) -> str:
        ruling = self.evaluate(action, ctx)
        head = _HEADLINES[ruling.decision.outcome].format(_PAST[action])
        lines = [head]
        shown = ruling.findings if ruling.decision.outcome == "allow" else [f for f in ruling.findings if f.effect != "allow"]
        for f in shown:
            tail = f" Accepted by {f.cleared_by}." if f.cleared_by else ""
            lines.append(f"- {f.reason}{tail} [{f.rule}]")
            if f.source_url:
                lines.append(f"  Source: {f.source_url}")
        steps = self.steps(ruling)
        if any(s.dead_end for s in steps):
            lines.append("This one cannot be fixed. Choose a different source, campaign or platform.")
        elif steps:
            lines.append("What would make it allowed:")
            for i, s in enumerate(steps, 1):
                extra = " You can also accept it as it is, on the record." if s.human_can_clear else ""
                lines.append(f"{i}. {s.do} (Who: {WHO[s.who]}.){extra}")
        return "\n".join(lines)

    def readiness(self, ctx: RuleContext) -> dict[str, Decision]:
        """The answer for every action, so a dead end at publishing shows up before any GPU time is spent."""
        return {a: self.decide(a, ctx) for a in ACTIONS}

    def gate_report(self, action: str, contexts: Iterable[RuleContext]) -> GateReport:
        """How often this gate passes and which rules stop things. A gate that passes nothing is a bug to look at."""
        outcomes: Counter[str] = Counter()
        by_rule: Counter[str] = Counter()
        for ctx in contexts:
            d = self.decide(action, ctx)
            outcomes[d.outcome] += 1
            if d.outcome != "allow":
                by_rule.update(d.rule_ids)
        return GateReport(action=action, total=outcomes.total(), allowed=outcomes["allow"], escalated=outcomes["escalate"],
                          blocked=outcomes["block"], by_rule=dict(by_rule.most_common()))
