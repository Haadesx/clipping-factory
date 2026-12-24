"""Measured scores of models, in a file the provider router can act on.

``scripts/eval_selection.py`` writes ``<data_dir>/evals/models.yaml`` in the shape of the config file:

    llm: {models: {rig-qwen4: {evals: {select_moments: 0.61, compare_moments: 0.72}}}}

``with_measured(cfg)`` puts those numbers into the config that ``LLM`` is built from. From then on the router skips a model
whose score is below the task's ``quality.min_eval``. The block may also be pasted into clipfactory.yaml; the file wins.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from ..core.artifacts import atomic_write
from ..core.config import Config, ConfigError, load_yaml


def evals_file(cfg: Config) -> Path:
    return cfg.paths.data_dir / "evals" / "models.yaml"


def read(path: str | Path) -> dict[str, dict[str, float]]:
    path = Path(path)
    if not path.is_file():
        return {}
    try:
        models = load_yaml(path)["llm"]["models"]
        out = {alias: {task: float(x) for task, x in (body.get("evals") or {}).items()} for alias, body in models.items()}
    except (KeyError, TypeError, AttributeError, ValueError):
        raise ConfigError(f"{path} does not hold llm.models.<alias>.evals") from None
    if bad := [f"{a}.{t}" for a, scores in out.items() for t, x in scores.items() if not 0 <= x <= 1]:
        raise ConfigError(f"{path}: {bad[0]} is not between 0 and 1")
    return out


def write(path: str | Path, alias: str, scores: Mapping[str, float], *, note: Mapping[str, Any] | None = None) -> Path:
    """Add or replace the scores of one model; everything else in the file stays."""
    path = Path(path)
    data: dict[str, Any] = load_yaml(path) if path.is_file() else {}
    models = data.setdefault("llm", {}).setdefault("models", {})
    models.setdefault(alias, {}).setdefault("evals", {}).update({t: round(float(x), 4) for t, x in scores.items()})
    data.setdefault("measured", {})[alias] = {"at": datetime.now(UTC).isoformat(timespec="seconds"), **(note or {})}
    atomic_write(path, "# Written by scripts/eval_selection.py. Read by clipfactory.intelligence.evals.with_measured.\n"
                 + yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
    return path


def with_measured(cfg: Config, path: str | Path | None = None) -> Config:
    """The same config, knowing the measured scores. Models it does not list are ignored."""
    scores = read(path or evals_file(cfg))
    models = {a: m.model_copy(update={"evals": {**m.evals, **scores[a]}}) if a in scores else m for a, m in cfg.llm.models.items()}
    return cfg.model_copy(update={"llm": cfg.llm.model_copy(update={"models": models})})
