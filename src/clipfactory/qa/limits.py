"""Limits are data (``config/qa.yaml``). This module turns a measured value into a ``Check``.

Where a limit comes from is ``Check.source``; what a revision does about a failure is ``Check.action`` for the program and
``Check.fix`` in words. Reports from before contracts v2.1 carried both inside the text; ``fix_action``, ``fix_words`` and
``limit_source`` read either kind.
"""
from __future__ import annotations

import copy
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..core.config import load_yaml
from ..core.models import Check, QAReport
from ..editing.styles import root

Status = Literal["pass", "warn", "fail", "skip"]


class Limit(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    hard: bool
    source: str = Field(min_length=1)
    note: str = ""
    unit: str = ""
    high: tuple[float, float] | None = None
    low: tuple[float, float] | None = None
    reject: bool = False
    more: dict[str, Any] = Field(default_factory=dict, alias="with")

    @model_validator(mode="after")
    def _order(self) -> Limit:
        if self.high and self.high[0] > self.high[1]:
            raise ValueError("high is [warn, fail]; fail must not be below warn")
        if self.low and self.low[0] < self.low[1]:
            raise ValueError("low is [warn, fail]; fail must not be above warn")
        return self

    def judge(self, v: float) -> Status:
        if (self.high and v > self.high[1]) or (self.low and v < self.low[1]):
            return "fail"
        if (self.high and v > self.high[0]) or (self.low and v < self.low[0]):
            return "warn"
        return "pass"

    def text(self) -> str | None:
        parts = [f"at least {self.low[1]:g}"] if self.low else []
        parts += [f"at most {self.high[1]:g}"] if self.high else []
        unit = f" {self.unit}" if self.unit and not self.unit.startswith((":", "%")) else self.unit
        return " and ".join(parts) + unit if parts else (self.note or None)


class Points(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    warn: float
    soft_fail: float
    hard_fail: float
    pass_at: float


class Sampling(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    face_every_s: float = Field(gt=0)
    source_frames: int = Field(ge=2)
    pages: int = Field(ge=1)
    asr: dict[str, Any] = Field(default_factory=dict)


class Limits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: int
    score: Points
    sampling: Sampling
    checks: dict[str, Limit]


def load_limits(path: str | Path | None = None, override: Mapping[str, Any] | None = None) -> Limits:
    data = load_yaml(Path(path) if path else root() / "config" / "qa.yaml")

    def merge(into: dict[str, Any], new: Mapping[str, Any], at: str) -> None:
        for k, v in new.items():
            if k not in into and at.startswith("checks"):
                raise ValueError(f"stages.qa.{at}.{k} does not exist in config/qa.yaml")
            if isinstance(v, Mapping) and isinstance(into.get(k), dict):
                merge(into[k], v, f"{at}.{k}")
            else:
                into[k] = copy.deepcopy(v)

    for part in ("score", "sampling", "checks"):
        merge(data[part], (override or {}).get(part) or {}, part)
    return Limits.model_validate(data)


class Fix(NamedTuple):
    action: dict[str, Any]
    words: str


def fix(do: str, words: str, **args: Any) -> Fix:
    """``fix("shift_captions", "Show the captions later.", by_ms=120)``"""
    return Fix({"do": do, **{k: round(v, 3) if isinstance(v, float) else v for k, v in args.items() if v is not None}}, words)


def fix_action(check: Check) -> dict[str, Any] | None:
    if check.action is not None or not check.fix or not check.fix.startswith("{"):
        return check.action
    return json.JSONDecoder().raw_decode(check.fix)[0]


def fix_words(check: Check) -> str | None:
    if check.action is not None or not check.fix or not check.fix.startswith("{"):
        return check.fix
    return check.fix[json.JSONDecoder().raw_decode(check.fix)[1]:].strip()


def limit_source(check: Check) -> str | None:
    m = re.search(r"\[limit: ([^\]]+)\]$", check.detail or "")
    return check.source or (m[1] if m else None)


def fixes(report: QAReport) -> list[dict[str, Any]]:
    """What ``revise`` has to do, most urgent first, without repeats."""
    order = {("fail", True): 0, ("fail", False): 1, ("warn", True): 2, ("warn", False): 3}
    todo = [(order[(c.status, c.hard)], c) for c in report.checks if (c.status, c.hard) in order and fix_action(c)]
    out: list[dict[str, Any]] = []
    for _, c in sorted(todo, key=lambda x: x[0]):
        a = {**(fix_action(c) or {}), "check": c.name, "must": c.hard and c.status == "fail"}
        if not any({k: v for k, v in b.items() if k not in ("check", "must")} == {k: v for k, v in a.items() if k not in ("check", "must")} for b in out):
            out.append(a)
    return out


class Sheet:
    """Collects checks. Each name in ``qa.yaml`` is reported exactly once."""

    def __init__(self, limits: Limits) -> None:
        self.limits, self.checks = limits, dict[str, Check]()

    def limit(self, name: str) -> Limit:
        return self.limits.checks[name]

    def add(self, name: str, value: float | str | None, detail: str = "", *, status: Status | None = None, limit: str | float | None = None,
            at: tuple[float, float] | None = None, fix: Fix | None = None, hard: bool | None = None) -> Check:
        rule = self.limits.checks[name]
        if name in self.checks:
            raise RuntimeError(f"{name} was reported twice")
        if status is None:
            if not isinstance(value, (int, float)):
                raise TypeError(f"{name} needs a number or a status")
            status = rule.judge(float(value))
        wrong = fix is not None and status != "pass"
        c = Check(name=name, status=status, hard=rule.hard if hard is None else hard,
                  value=round(float(value), 3) if isinstance(value, float) else value, limit=limit if limit is not None else rule.text(),
                  detail=detail.strip() or None, source=rule.source, fix=fix.words if wrong else None, action=fix.action if wrong else None,
                  out_start=round(max(0.0, at[0]), 2) if at else None, out_end=round(at[1], 2) if at else None)
        self.checks[name] = c
        return c

    def none(self, name: str, why: str) -> Check:
        """The question does not arise for this clip."""
        return self.add(name, None, f"Does not apply: {why}.", status="pass")

    def unsure(self, name: str, why: str, *, value: float | str | None = None, at: tuple[float, float] | None = None, fix: Fix | None = None) -> Check:
        """Could not be settled. On a hard check this keeps the clip from passing and sends it to a person."""
        return self.add(name, value, why, status="skip", at=at, fix=fix)

    def missing(self) -> list[str]:
        return [n for n in self.limits.checks if n not in self.checks]
