"""A measured score, written by the evaluation, stops the router from asking a model that is not good enough."""
from pathlib import Path

import pytest
import yaml

from clipfactory.core.config import Config, ConfigError
from clipfactory.core.db import Store
from clipfactory.intelligence import evals
from clipfactory.providers import LLM, NoProvider

TASKS = Path(__file__).resolve().parents[3] / "config" / "tasks.yaml"


@pytest.fixture
def cfg(tmp_path):
    (tmp_path / "answers").mkdir()
    model = {"provider": "recorded", "model": "m", "context": 100000, "billing": "subscription"}
    return Config.model_validate({"paths": {"data_dir": str(tmp_path / "var")}, "llm": {
        "tasks_file": str(TASKS), "providers": {"recorded": {"kind": "replay", "dir": str(tmp_path / "answers")}},
        "models": {"weak": model, "other-model": model}, "routes": {"default": ["weak", "none"]}}})


VARS = {"source_title": "t", "lines": "[0] 0:01 A: hi", "sentence_ids": [0], "min_s": 1, "max_s": 2}


def why(cfg, tmp_path):
    with Store(tmp_path / "x.db") as store, LLM(cfg, store, sleep=lambda _: None) as llm, pytest.raises(NoProvider) as e:
        llm.complete("select_moments", VARS)
    return str(e.value)


def test_the_router_skips_a_model_measured_too_low(cfg, tmp_path):
    assert "no recording" in why(evals.with_measured(cfg), tmp_path)                       # not measured: it is asked
    file = evals.write(evals.evals_file(cfg), "weak", {"select_moments": 0.1})
    assert "measured 0.10 on this task" in why(evals.with_measured(cfg), tmp_path)
    evals.write(file, "weak", {"select_moments": 0.99})
    assert "no recording" in why(evals.with_measured(cfg), tmp_path)


def test_writing_keeps_other_models_and_tasks(tmp_path):
    f = tmp_path / "models.yaml"
    evals.write(f, "a", {"select_moments": 0.5, "compare_moments": 0.6}, note={"split": "dev"})
    evals.write(f, "b", {"select_moments": 0.7})
    evals.write(f, "a", {"select_moments": 0.4})
    assert evals.read(f) == {"a": {"select_moments": 0.4, "compare_moments": 0.6}, "b": {"select_moments": 0.7}}
    block = yaml.safe_load(f.read_text())["llm"]
    assert set(block) == {"models"}                       # the same shape as in the config file


def test_unknown_models_are_ignored_and_a_broken_file_is_explained(cfg, tmp_path):
    f = evals.write(tmp_path / "m.yaml", "gone", {"select_moments": 0.5})
    assert evals.with_measured(cfg, f).llm.models == cfg.llm.models and evals.read(tmp_path / "none.yaml") == {}
    f.write_text("llm: {models: {a: {evals: {x: 7}}}}")
    with pytest.raises(ConfigError, match="between 0 and 1"):
        evals.read(f)
    f.write_text("models: 1")
    with pytest.raises(ConfigError, match="does not hold"):
        evals.read(f)


def test_the_stage_key_follows_the_selector_and_its_prompts(cfg, tmp_path):
    from clipfactory.intelligence import STAGE, fingerprints
    with Store(tmp_path / "x.db") as store, LLM(cfg, store) as llm:
        one, both = (fingerprints({"selector": s}, llm) for s in ("single_llm", "hybrid"))
        assert one and both and one != both
        assert fingerprints({"selector": "deterministic"}, llm) is None and fingerprints(None, None) is None
    other = cfg.model_copy(update={"stages": {"select": {"min_s": 20}}})
    assert STAGE.key({}, cfg, model=one) != STAGE.key({}, other, model=one) != STAGE.key({}, other, model=both)
