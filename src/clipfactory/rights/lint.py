"""Checks rule files before they are used. Run: python -m clipfactory.rights.lint config/rules"""
from __future__ import annotations

import ast
import sys
import types
import typing
from datetime import date
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from clipfactory.core.models import M

from .context import ACTIONS, Derived, PlatformLimits, RuleContext, today
from .expr import _CONSTANT_NAMES, ExprError, dotted, names
from .rules import _PLACEHOLDER, Rule, RuleFileError, RuleSet

STALE_AFTER_DAYS = 90


class Issue(M):
    level: Literal["error", "warning"]
    where: str
    message: str


_ROOTS: dict[str, Any] = {k: f.annotation for k, f in RuleContext.model_fields.items() if k != "clearances"}
_ROOTS |= {"action": Literal[ACTIONS], "limits": PlatformLimits, "derived": Derived}


def _unwrap(tp: Any) -> Any:
    """Drop Optional."""
    if typing.get_origin(tp) in (typing.Union, types.UnionType):
        rest = [a for a in typing.get_args(tp) if a is not type(None)]
        return rest[0] if len(rest) == 1 else Any
    return tp


def field_type(path: str) -> Any:
    head, *rest = path.split(".")
    if head not in _ROOTS:
        raise ExprError(f"unknown name '{head}'")
    tp = _unwrap(_ROOTS[head])
    for part in rest:
        if not (isinstance(tp, type) and issubclass(tp, BaseModel)):
            if typing.get_origin(tp) is dict:
                return Any
            raise ExprError(f"'{path}': nothing called '{part}' there")
        if part not in tp.model_fields:
            raise ExprError(f"'{path}': {tp.__name__} has no field '{part}'")
        tp = _unwrap(tp.model_fields[part].annotation)
    return tp


def _choices(tp: Any) -> set[str] | None:
    if typing.get_origin(tp) is Literal:
        return set(typing.get_args(tp))
    if isinstance(tp, type) and issubclass(tp, Enum):
        return {m.value for m in tp}
    return None


def _check_expr(node: ast.expr, defines: dict[str, ast.expr]) -> list[str]:
    problems: list[str] = []
    for path in names(node):
        if path in defines:
            continue
        try:
            field_type(path)
        except ExprError as e:
            problems.append(str(e))
    for cmp_node in (n for n in ast.walk(node) if isinstance(n, ast.Compare)):
        sides = [cmp_node.left, *cmp_node.comparators]
        for a, b in zip(sides, sides[1:], strict=False):
            for ref, lit in ((a, b), (b, a)):
                path = dotted(ref)
                if not path or path in defines or path in _CONSTANT_NAMES:
                    continue
                try:
                    allowed = _choices(field_type(path))
                except ExprError:
                    continue
                items = lit.elts if isinstance(lit, (ast.List, ast.Tuple)) else [lit]
                values = [i.value for i in items if isinstance(i, ast.Constant)]
                if allowed:
                    problems += [f"'{path}' is never '{v}' (choices: {', '.join(sorted(allowed))})" for v in values if v not in allowed]
    return problems


def _cycles(defines: dict[str, ast.expr]) -> list[str]:
    bad = []
    for start in defines:
        seen, stack = set(), [n for n in names(defines[start]) if n in defines]
        while stack:
            n = stack.pop()
            if n == start:
                bad.append(start)
                break
            if n not in seen:
                seen.add(n)
                stack += [m for m in names(defines[n]) if m in defines]
    return bad


def lint(rules: RuleSet, on: date | None = None) -> list[Issue]:
    day = on or today()
    out: list[Issue] = []

    def add(level: Literal["error", "warning"], where: str, message: str) -> None:
        out.append(Issue(level=level, where=where, message=message))

    for name in _cycles(rules.defines):
        add("error", f"define {name}", "refers to itself")
    for name, node in rules.defines.items():
        if name in _ROOTS:
            add("error", f"define {name}", "hides a built-in name")
        for p in _check_expr(node, rules.defines):
            add("error", f"define {name}", p)
    for path in rules.labels:
        try:
            field_type(path)
        except ExprError as e:
            add("error", f"label {path}", str(e))

    by_id: dict[str, list[Rule]] = {}
    for r in rules.rules:
        by_id.setdefault(r.id, []).append(r)
        for p in _check_expr(rules.parsed[r.ref], rules.defines):
            add("error", r.ref, p)
        for text in filter(None, (r.reason, r.fix)):
            left = _PLACEHOLDER.sub("", text)
            if "{" in left or "}" in left:
                add("error", r.ref, "has a broken {placeholder}")
            for path in _PLACEHOLDER.findall(text):
                try:
                    field_type(path)
                except ExprError as e:
                    add("error", r.ref, f"placeholder: {e}")
        if r.source_fact and r.source_fact not in PlatformLimits.model_fields:
            add("error", r.ref, f"source_fact '{r.source_fact}' is not a platform fact")
        used = set(names(rules.parsed[r.ref]))
        for d in list(used & set(rules.defines)):
            used |= set(names(rules.defines[d]))
        if r.effect == "allow" and not any(n.startswith("grant") for n in used):
            add("error", r.ref, "allows something without looking at the permission")
        if r.verified_on and (day - r.verified_on).days > STALE_AFTER_DAYS:
            add("warning", r.ref, f"source was last checked on {r.verified_on}")
    for rid, versions in by_id.items():
        versions.sort(key=lambda r: r.version)
        for a, b in zip(versions, versions[1:], strict=False):
            if b.effective_from < a.effective_from:
                add("error", b.ref, f"starts before {a.ref}")
        if len({(v.effect == "allow") for v in versions}) > 1:
            add("warning", rid, "changes between allowing and stopping across versions")
    for action in ACTIONS:
        if not any(r.effect == "allow" for r in rules.live(action, day)):
            add("error", action, "no rule can ever allow this action")
    for platform, facts in rules.facts.items():
        for key in PlatformLimits.model_fields.keys() - {"platform"} - facts.keys():
            add("warning", f"{platform}.{key}", "not recorded")
        for key, fact in facts.items():
            if fact.value is None:
                add("warning", f"{platform}.{key}", "not verified")
            elif fact.verified_on and (day - fact.verified_on).days > STALE_AFTER_DAYS:
                add("warning", f"{platform}.{key}", f"last checked on {fact.verified_on}")
    return sorted(out, key=lambda i: (i.level, i.where))


def lint_path(path: str | Path, on: date | None = None) -> list[Issue]:
    try:
        return lint(RuleSet.load(path), on)
    except (RuleFileError, OSError) as e:
        return [Issue(level="error", where=str(path), message=str(e))]


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    issues = lint_path(args[0] if args else "config/rules")
    for i in issues:
        print(f"{i.level}: {i.where}: {i.message}")
    errors = sum(i.level == "error" for i in issues)
    print(f"{errors} errors, {len(issues) - errors} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
