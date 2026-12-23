"""The evaluation command, end to end on the recorded answers. No media, no network, no model."""
import json
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))

import eval_selection as ev  # noqa: E402

from clipfactory.core.config import Config  # noqa: E402
from clipfactory.core.db import Store  # noqa: E402
from clipfactory.intelligence import evals  # noqa: E402
from clipfactory.providers import LLM  # noqa: E402


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    with Store(tmp_path_factory.mktemp("db") / "e.db") as s:
        yield s


@pytest.mark.parametrize("split", ["dev", "holdout"])
def test_every_prompt_has_its_recorded_answer(split, store):
    r = ev.run("x", ev.videos(split), "hybrid", 5, LLM(ev.strong_config(), store, sleep=lambda _: None))
    assert r.stats["valid_json_first_try"] == 1.0 and r.stats["degraded_videos"] == 0, \
        "a prompt or a setting changed, so the recorded answers no longer belong to it: docs/SELECTION.md, 'Recording again'"
    assert all(c.model == ev.STRONG and not c.degraded for s in r.selections for c in s.chosen)


def test_selectors_beat_the_naive_baselines_on_dev(store):
    vs = ev.videos("dev")
    score = {r.name: ev.summarise(r.rows)["ndcg"] for r in [*ev.naive(vs, 5), ev.run("code", vs, "deterministic", 5),
                                                             ev.run("model", vs, "single_llm", 5, LLM(ev.strong_config(), store))]}
    assert score["model"] > score["code"] > max(score["loudest windows"], score["uniform chunks"], score["random (x200)"])


def test_recordings_are_labelled_and_hold_no_prompt():
    files = [f for t in ("select_moments", "compare_moments") for f in (ev.REPLAY / t).glob("*.json")]
    assert len(files) > 100
    for f in files:
        d = json.loads(f.read_text())
        assert d["request"]["model"] == d["result"]["reported_model"] == ev.STRONG and "messages" not in d["request"]


def operator_config(tmp_path, alias="my-model"):
    f = tmp_path / "clipfactory.yaml"
    f.write_text(yaml.safe_dump({"paths": {"data_dir": "var"}, "llm": {
        "tasks_file": str(ROOT / "config" / "tasks.yaml"), "breaker": {"failures": 100000}, "providers": {"recorded": {"kind": "replay", "dir": str(ev.REPLAY)}},
        "models": {alias: {"provider": "recorded", "model": ev.STRONG, "context": 1000000, "billing": "subscription", "evals": {"select_moments": 0.01}}},
        "routes": {"default": ["none"]}}}))
    return f


def test_one_command_measures_a_model_and_tells_the_router(tmp_path, capsys):
    f = operator_config(tmp_path)
    assert ev.main(["--route", "my-model", "--config", str(f), "--out", str(tmp_path / "out")]) == 0
    cfg = evals.with_measured(Config.load(f))
    got = cfg.llm.models["my-model"].evals
    assert 0.8 < got["select_moments"] <= 1 and 0.6 < got["compare_moments"] <= 1       # and the old 0.01 did not keep it from being asked
    text = (tmp_path / "out" / "dev-my-model.md").read_text()
    assert "single_llm / my-model" in text and "loudest windows" in text and text in capsys.readouterr().out
    data = json.loads((tmp_path / "out" / "dev-my-model.json").read_text())
    assert {"ndcg", "decoy_rate", "context_rate"} <= set(data["runs"]["deterministic"]["interval"])


def test_an_unreachable_model_is_not_given_a_score(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("CLIPFACTORY_RIG_URL", raising=False)
    monkeypatch.delenv("CLIPFACTORY_CONFIG", raising=False)
    assert ev.main(["--route", "rig-qwen4", "--selector", "single_llm", "--out", str(tmp_path), "--evals", str(tmp_path / "m.yaml")]) == 1
    assert "answered no request" in capsys.readouterr().out and not (tmp_path / "m.yaml").exists()


def test_an_unknown_model_is_explained():
    with pytest.raises(SystemExit, match="not under llm.models"):
        ev.only(ev.strong_config(), "nope")


@pytest.mark.parametrize("kind", ev.DAMAGE)
def test_every_simulated_failure_still_gives_clips(kind, store):
    v = ev.videos("dev")[0]
    for selector in ("single_llm", "hybrid"):
        llm = LLM(ev.strong_config(), store, sleep=lambda _: None)
        llm._adapters["recorded"] = ev.Damaged(kind, ev.REPLAY, 3)
        s = ev.run("x", [v], selector, 3, llm).selections[0]
        assert len(s.chosen) >= 2 and all(c.end > c.start and not c.vetoes for c in s.chosen)
        assert bool(s.degraded) == (kind in ("invalid_json", "missing_ids", "half_dropped"))


def test_the_prompts_fit_the_limits_the_task_promises():
    from clipfactory.intelligence import SelectConfig
    from clipfactory.intelligence.selection import window_calls
    from clipfactory.intelligence.sentences import split
    for v in ev.videos():
        ws, calls = window_calls(split(v.transcript), v.analysis, v.source, SelectConfig())
        assert max(len(w.sentences) for w in ws) <= 60
        assert all(re.findall(r"^\[(\d+)\] \d+:\d\d ", c["lines"], re.M) == [str(i) for i in c["sentence_ids"]] for c in calls)
