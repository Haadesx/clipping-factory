"""A small, safe expression language for rule files.

Python's parser builds the tree; nothing is ever compiled or executed. Only the node types below are
understood, names resolve through model fields, and logic is three-valued: a fact we do not have gives
``UNKNOWN``, which the rule engine treats as "not allowed", never as "fine".
"""
from __future__ import annotations

import ast
import re
from collections.abc import Callable, Mapping
from datetime import date, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel

MAX_CHARS = 2000
MAX_DEPTH = 40


class ExprError(ValueError):
    """The expression is malformed or was used on values it cannot handle."""


class _Unknown:
    _instance: _Unknown | None = None

    def __new__(cls) -> _Unknown:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "UNKNOWN"

    def __bool__(self) -> bool:
        raise TypeError("UNKNOWN has no truth value; handle it explicitly")


UNKNOWN = _Unknown()

_CONSTANT_NAMES = {"true": True, "false": False}
_COMPARE = (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn)


# ---------------------------------------------------------------- functions
def _blank(x: Any) -> bool:
    return x is UNKNOWN or (isinstance(x, str) and not x.strip()) or (isinstance(x, (list, tuple)) and not x)


def _len(x: Any) -> Any:
    if x is UNKNOWN:
        return UNKNOWN
    if not isinstance(x, (str, list, tuple)):
        raise ExprError("len() needs text or a list")
    return len(x)


def _lower(x: Any) -> Any:
    if x is UNKNOWN:
        return UNKNOWN
    if not isinstance(x, str):
        raise ExprError("lower() needs text")
    return x.strip().lower()


def _phrase_in(phrase: str, text: str) -> bool:
    phrase = phrase.strip()
    return bool(phrase) and re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text, re.IGNORECASE) is not None


def _mentions_any(text: Any, phrases: Any) -> Any:
    """True when any phrase appears in the text as whole words, ignoring case."""
    if phrases is UNKNOWN:
        return UNKNOWN
    if not isinstance(phrases, (list, tuple)):
        raise ExprError("mentions_any() needs a list of phrases")
    if not phrases:
        return False
    if text is UNKNOWN:
        return UNKNOWN
    if isinstance(text, (list, tuple)):
        text = "\n".join(str(t) for t in text if t is not UNKNOWN)
    if not isinstance(text, str):
        raise ExprError("mentions_any() needs text")
    return any(_phrase_in(str(p), text) for p in phrases)


def _norm_tag(x: Any) -> str:
    return str(x).strip().lstrip("#@").casefold()


def _has_all(have: Any, need: Any) -> Any:
    """True when every needed tag is present; ignores case and a leading # or @."""
    if need is UNKNOWN:
        return UNKNOWN
    if not isinstance(need, (list, tuple)):
        raise ExprError("has_all() needs a list of required tags")
    if not need:
        return True
    if have is UNKNOWN:
        return UNKNOWN
    if isinstance(have, str):
        return all(_phrase_in(_norm_tag(n), have.replace("#", " ").replace("@", " ")) for n in need)
    got = {_norm_tag(h) for h in have}
    return all(_norm_tag(n) in got for n in need)


FUNCTIONS: dict[str, tuple[int, Callable[..., Any]]] = {
    "missing": (1, lambda x: x is UNKNOWN),
    "known": (1, lambda x: x is not UNKNOWN),
    "blank": (1, _blank),
    "len": (1, _len),
    "lower": (1, _lower),
    "mentions_any": (2, _mentions_any),
    "has_all": (2, _has_all),
}


# ---------------------------------------------------------------- parsing
def dotted(node: ast.AST) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _check(node: ast.AST, depth: int = 0) -> None:
    if depth > MAX_DEPTH:
        raise ExprError("expression is nested too deeply")
    d = depth + 1
    if isinstance(node, ast.BoolOp):
        for v in node.values:
            _check(v, d)
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.Not, ast.USub)):
        _check(node.operand, d)
    elif isinstance(node, ast.Compare):
        for op in node.ops:
            if not isinstance(op, _COMPARE):
                raise ExprError(f"operator {type(op).__name__} is not supported")
        for v in (node.left, *node.comparators):
            _check(v, d)
    elif isinstance(node, (ast.Name, ast.Attribute)):
        path = dotted(node)
        if path is None:
            raise ExprError("only plain dotted names are supported")
        if any(p.startswith("_") for p in path.split(".")):
            raise ExprError(f"name '{path}' may not use a leading underscore")
        if path in ("none", "null"):
            raise ExprError("use missing(x) to test for a fact we do not have")
    elif isinstance(node, ast.Constant):
        if not isinstance(node.value, (str, int, float)):
            raise ExprError(f"literal {node.value!r} is not supported (use missing(x) for unknown facts)")
    elif isinstance(node, (ast.List, ast.Tuple)):
        for v in node.elts:
            _check(v, d)
    elif isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
            raise ExprError(f"unknown function '{dotted(node.func) or type(node.func).__name__}'")
        if node.keywords or len(node.args) != FUNCTIONS[node.func.id][0]:
            raise ExprError(f"{node.func.id}() takes exactly {FUNCTIONS[node.func.id][0]} argument(s)")
        for v in node.args:
            _check(v, d)
    else:
        raise ExprError(f"{type(node).__name__} is not supported in rules")


def parse(text: str) -> ast.expr:
    if not isinstance(text, str) or not text.strip():
        raise ExprError("expression is empty")
    if len(text) > MAX_CHARS:
        raise ExprError(f"expression is longer than {MAX_CHARS} characters")
    try:
        tree = ast.parse(" ".join(text.split()), mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError) as e:
        raise ExprError(f"cannot read expression: {e}") from None
    _check(tree.body)
    return tree.body


# ---------------------------------------------------------------- evaluation
def resolve(path: str, roots: Mapping[str, Any]) -> Any:
    """Follow a dotted path. Missing facts give UNKNOWN; names that cannot exist raise."""
    head, *rest = path.split(".")
    if head not in roots:
        raise ExprError(f"unknown name '{head}'")
    value = roots[head]
    for part in rest:
        if value is None or value is UNKNOWN:
            return UNKNOWN
        if isinstance(value, BaseModel):
            if part not in type(value).model_fields:
                raise ExprError(f"'{path}': {type(value).__name__} has no field '{part}'")
            value = getattr(value, part)
        elif isinstance(value, Mapping):
            value = value.get(part)
        else:
            raise ExprError(f"'{path}': cannot look inside a {type(value).__name__}")
    if value is None:
        return UNKNOWN
    return value.value if isinstance(value, Enum) else value


def _family(x: Any) -> str:
    if isinstance(x, bool):
        return "yes/no"
    if isinstance(x, (int, float)):
        return "number"
    if isinstance(x, str):
        return "text"
    if isinstance(x, datetime):
        return "datetime"
    if isinstance(x, date):
        return "date"
    if isinstance(x, (list, tuple)):
        return "list"
    return type(x).__name__


def _compare(op: ast.cmpop, a: Any, b: Any) -> Any:
    if isinstance(op, (ast.In, ast.NotIn)):
        if a is UNKNOWN or b is UNKNOWN:
            return UNKNOWN
        if not isinstance(b, (list, tuple)):
            raise ExprError("'in' needs a list on the right")
        if any(x is not UNKNOWN and _family(x) == _family(a) and x == a for x in b):
            found: Any = True
        else:
            found = UNKNOWN if any(x is UNKNOWN for x in b) else False
        return found if isinstance(op, ast.In) or found is UNKNOWN else not found
    if a is UNKNOWN or b is UNKNOWN:
        return UNKNOWN
    fa, fb = _family(a), _family(b)
    if fa != fb:
        raise ExprError(f"cannot compare {fa} with {fb}")
    if isinstance(op, ast.Eq):
        return a == b
    if isinstance(op, ast.NotEq):
        return a != b
    if fa not in ("number", "date", "datetime"):
        raise ExprError(f"cannot order {fa} values")
    if isinstance(op, ast.Lt):
        return a < b
    if isinstance(op, ast.LtE):
        return a <= b
    if isinstance(op, ast.Gt):
        return a > b
    return a >= b


class Evaluator:
    """Evaluates parsed expressions against named roots and remembers which facts were missing."""

    def __init__(self, roots: Mapping[str, Any], defines: Mapping[str, ast.expr] | None = None):
        self.roots = roots
        self.defines = defines or {}
        self.missing: list[str] = []
        self._open: list[str] = []

    def __call__(self, node: ast.expr) -> Any:
        """True, False or UNKNOWN."""
        value = self._eval(node)
        if value is not UNKNOWN and not isinstance(value, bool):
            raise ExprError(f"a condition must be yes or no, this one gives a {_family(value)}")
        return value

    def _bool(self, node: ast.expr) -> Any:
        return self(node)

    def _eval(self, node: ast.expr) -> Any:
        if isinstance(node, ast.BoolOp):
            stop = isinstance(node.op, ast.Or)
            result: Any = not stop
            for v in node.values:
                got = self._bool(v)
                if got is UNKNOWN:
                    result = UNKNOWN
                elif got is stop:
                    return stop
            return result
        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.Not):
                got = self._bool(node.operand)
                return UNKNOWN if got is UNKNOWN else not got
            got = self._eval(node.operand)
            if got is UNKNOWN:
                return UNKNOWN
            if _family(got) != "number":
                raise ExprError("only a number can be negative")
            return -got
        if isinstance(node, ast.Compare):
            left, result = self._eval(node.left), True
            for op, right_node in zip(node.ops, node.comparators, strict=True):
                right = self._eval(right_node)
                got = _compare(op, left, right)
                if got is False:
                    return False
                if got is UNKNOWN:
                    result = UNKNOWN
                left = right
            return result
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, (ast.List, ast.Tuple)):
            return [self._eval(e) for e in node.elts]
        if isinstance(node, ast.Call):
            assert isinstance(node.func, ast.Name)
            before = len(self.missing)
            args = [self._eval(a) for a in node.args]
            if node.func.id in ("missing", "known", "blank"):
                del self.missing[before:]        # asking whether a fact exists is not "missing" it
            return FUNCTIONS[node.func.id][1](*args)
        path = dotted(node)
        if path is None:
            raise ExprError(f"{type(node).__name__} is not supported in rules")
        if path in _CONSTANT_NAMES:
            return _CONSTANT_NAMES[path]
        if path in self.defines:
            if path in self._open:
                raise ExprError(f"definition '{path}' refers to itself")
            self._open.append(path)
            try:
                return self._eval(self.defines[path])
            finally:
                self._open.pop()
        value = resolve(path, self.roots)
        if value is UNKNOWN and path not in self.missing:
            self.missing.append(path)
        return value


def names(node: ast.expr) -> list[str]:
    """Every dotted name an expression reads, in order, without repeats."""
    out: list[str] = []

    def walk(n: ast.AST) -> None:
        if isinstance(n, (ast.Name, ast.Attribute)):
            p = dotted(n)
            if p and p not in out and p not in _CONSTANT_NAMES:
                out.append(p)
        elif isinstance(n, ast.Call):
            for a in n.args:
                walk(a)
        else:
            for c in ast.iter_child_nodes(n):
                walk(c)

    walk(node)
    return out
