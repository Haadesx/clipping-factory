from pathlib import Path

import pytest

from clipfactory.core.config import Config, ConfigError

FAKE_KEY = "sk-" + "a1B2" * 8


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "c.yaml"
    path.write_text(text)
    return path


LLM = """
llm:
  providers:
    rig: {kind: openai_compat, base_url_env: RIG_URL, api_key_env: RIG_KEY}
  models:
    qwen: {provider: rig, model: q, context: 1000, billing: electricity, watts: 500}
  routes: {default: [qwen, none]}
"""


def test_dangerous_defaults_are_off():
    cfg = Config.load(env={})
    assert cfg.publishing.enabled is False and cfg.operator.commercial_activation is False


@pytest.mark.parametrize("name,section", [("CLIPFACTORY__PUBLISHING__ENABLED", "publishing.enabled"),
                                          ("CLIPFACTORY__OPERATOR__COMMERCIAL_ACTIVATION", "operator.commercial_activation")])
def test_environment_can_turn_a_switch_off_but_not_on(tmp_path, name, section):
    for on in ("true", "1", "yes", '"true"'):
        with pytest.raises(ConfigError, match="only be switched on in the config file"):
            Config.load(env={name: on})
    top, leaf = section.split(".")
    path = write(tmp_path, f"{top}: {{{leaf}: true}}")
    assert getattr(getattr(Config.load(path, env={}), top), leaf) is True
    assert getattr(getattr(Config.load(path, env={name: "false"}), top), leaf) is False


def test_a_whole_section_from_the_environment_cannot_smuggle_the_switch():
    with pytest.raises(ConfigError, match="config file"):
        Config.load(env={"CLIPFACTORY__PUBLISHING": "{enabled: true}"})


def test_file_then_environment(tmp_path):
    path = write(tmp_path, "queue: {lease_s: 5}\nllm: {budget: {daily_usd: 3}}")
    cfg = Config.load(path, env={"CLIPFACTORY__LLM__BUDGET__DAILY_USD": "0.5", "UNRELATED": "x"})
    assert cfg.queue.lease_s == 5 and str(cfg.llm.budget.daily_usd) == "0.5"
    assert Config.load(env={"CLIPFACTORY_CONFIG": str(path)}).queue.lease_s == 5


def test_relative_paths_follow_the_file(tmp_path):
    cfg = Config.load(write(tmp_path, "paths: {data_dir: state}"), env={})
    assert cfg.paths.resolved("db") == tmp_path / "state" / "clipfactory.db"
    assert cfg.llm.tasks_file == tmp_path / "tasks.yaml"


@pytest.mark.parametrize("text,words", [
    ("quue: {}", "quue: is not a known setting"),
    ("queue: {lease_s: soon}", "queue.lease_s: must be a number"),
    ("publishing: {enabled: maybe}", "publishing.enabled: must be true or false"),
    ("queue: {lease_s: 1}\nqueue: {lease_s: 2}", "'queue' is given twice"),
    ("a: [", "not valid YAML"),
    ("- a", "name: value"),
    ("llm: {routes: {default: [ghost]}}", "names 'ghost', which is not listed under llm.models"),
    ("llm: {models: {m: {provider: p, model: x, context: 1000, billing: electricity, watts: 1}}}", "not listed under llm.providers"),
    ("llm: {providers: {p: {kind: openai_compat, base_url: 'ftp://x'}}}", "http"),
    ("llm: {providers: {p: {kind: openai_compat}}}", "exactly one of base_url or base_url_env"),
])
def test_errors_are_explained_in_plain_words(tmp_path, text, words):
    with pytest.raises(ConfigError) as e:
        Config.load(write(tmp_path, text), env={})
    assert words in str(e.value)


def test_missing_file():
    with pytest.raises(ConfigError, match="not found"):
        Config.load("/nope.yaml", env={})


@pytest.mark.parametrize("text", [
    f"llm: {{providers: {{p: {{kind: openai_compat, base_url: 'https://x.example', api_key: {FAKE_KEY}}}}}}}",
    f"stages: {{x: {{note: {FAKE_KEY}}}}}",
    "llm: {providers: {p: {kind: openai_compat, base_url: 'https://x.example', api_key: hunter2}}}",
    "stages: {upload: {password: hunter2}}",
    "llm: {providers: {p: {kind: openai_compat, base_url: 'https://me" + ":hunter2@x.example'}}}",
])
def test_literal_secrets_are_refused_and_never_repeated(tmp_path, text):
    with pytest.raises(ConfigError) as e:
        Config.load(write(tmp_path, text), env={})
    assert FAKE_KEY not in str(e.value) and "hunter2" not in str(e.value)
    assert "_env" in str(e.value)


def test_key_from_environment_or_command(tmp_path):
    cfg = Config.load(write(tmp_path, LLM), env={})
    rig = cfg.llm.providers["rig"]
    assert rig.api_key({"RIG_KEY": "k"}).get_secret_value() == "k"
    assert "k" not in repr(rig.api_key({"RIG_KEY": "k"}))
    with pytest.raises(ConfigError, match="RIG_KEY is not set"):
        rig.api_key({})
    with pytest.raises(ConfigError, match="RIG_URL is not set"):
        rig.url({})
    by_cmd = rig.model_copy(update={"api_key_env": None, "api_key_cmd": ["printf", "abc"]})
    assert by_cmd.api_key({}).get_secret_value() == "abc"
    with pytest.raises(ConfigError, match="gave no key"):
        by_cmd.model_copy(update={"api_key_cmd": ["false"]}).api_key({})


def test_no_key_over_plain_http_to_a_public_host(tmp_path):
    rig = Config.load(write(tmp_path, LLM), env={}).llm.providers["rig"]
    assert rig.url({"RIG_URL": "http://ai-rig:1/v1/"}) == "http://ai-rig:1/v1"
    assert rig.url({"RIG_URL": "http://127.0.0.1:1/v1"})
    with pytest.raises(ConfigError, match="plain http"):
        rig.url({"RIG_URL": "http://api.example.com/v1"})


def test_config_hash_ignores_order_and_spelled_out_defaults(tmp_path):
    a = Config.load(write(tmp_path, "queue: {max_attempts: 4, lease_s: 60}\nstages: {render: {crf: 18, q: {a: 1, b: 2}}}"), env={})
    b = Config.load(write(tmp_path, "stages: {render: {q: {b: 2, a: 1.0}, crf: 18}}\nqueue: {lease_s: 60.0}"), env={})
    c = Config.load(write(tmp_path, "stages: {render: {crf: 19}}"), env={})
    assert a.config_hash("queue", "stages.render") == b.config_hash("stages.render", "queue")
    assert a.config_hash("stages.render") != c.config_hash("stages.render")
    assert a.config_hash("artifacts") == c.config_hash("artifacts")
    assert a.section("stages.unset") == {}
    with pytest.raises(ConfigError, match="no config section"):
        a.config_hash("nope")
