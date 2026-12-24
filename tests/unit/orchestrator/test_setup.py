"""The set-up as a person goes through it: scripted answers, a real terminal, a pretend model server."""
import json
import os
import re
import stat
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import orch_fakes as fk
import pytest

from clipfactory.cli import main
from clipfactory.core.config import Config
from clipfactory.orchestrator import background, sample
from clipfactory.orchestrator.setup import Person, Setup, _read_env, _set_model
from clipfactory.service import Factory

REPO = Path(__file__).resolve().parents[3]
WORDS = "a quiet test phrase"


class Script:
    """Answers by the question's own words; a question nobody expected fails the test."""

    def __init__(self, **answers):
        self.answers, self.asked, self.said = answers, [], []

    def person(self) -> Person:
        return Person(self.said.append, self._answer, self._answer)

    def _answer(self, question):
        self.asked.append(question)
        for key, a in sorted(self.answers.items(), key=lambda x: -len(x[0])):   # "keep the address" before "address"
            if key.replace("_", " ") in question.lower():
                a = a.pop(0) if isinstance(a, list) else a
                if isinstance(a, BaseException):
                    raise a
                return a
        raise AssertionError(f"not expected: {question}")


ALL = {"your_name": "Pat", "new_passphrase": WORDS, "again": WORDS, "own_footage": "y", "practise": "", "address": ""}


@pytest.fixture
def place(tmp_path, monkeypatch):
    text = (REPO / "config/clipfactory.example.yaml").read_text().replace("data_dir: ../var ", f"data_dir: {tmp_path}/data ").replace("tasks_file: tasks.yaml", f"tasks_file: {REPO}/config/tasks.yaml").replace("min_free_gb: 50", "min_free_gb: 0")
    (tmp_path / "config.yaml").write_text(text)
    (tmp_path / "clipfactory.env").write_text("# mine\nOTHER=1\n#CLIPFACTORY_RIG_URL=http://HOST:PORT/v1\n")
    for v in ("CLIPFACTORY_RIG_URL", "CLIPFACTORY_RIG_KEY", "CLIPFACTORY_SERVICE"):
        monkeypatch.setenv(v, "")                        # so that monkeypatch puts it back afterwards
    starts = []
    monkeypatch.setattr(background, "start", lambda cfg, file, again=False: (starts.append(again) or True, "the worker is running"))

    def go(script):
        with Factory(Config.load(tmp_path / "config.yaml")) as f:
            out = Setup(f, script.person(), config_file=tmp_path / "config.yaml", env_file=tmp_path / "clipfactory.env").run()
            return out, {g.id: g for g in f.gate.registry.repo.list_grants()}, f.gate.registry.repo.events("own-footage")
    go.home, go.starts = tmp_path, starts
    return go


@pytest.fixture
def server():
    state = {"ids": ["some-model", "qwen4-35b-uncensored-basalt"], "key": "", "paths": []}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            state["paths"].append(self.path)
            ok = self.headers.get("authorization", "").removeprefix("Bearer ") == state["key"] or not state["key"]
            body = json.dumps({"data": [{"id": i} for i in state["ids"]]}).encode()
            self.send_response(200 if ok else 401)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{s.server_port}"
    yield state
    s.shutdown()


def test_from_nothing_to_ready_and_again(place):
    s = Script(**ALL)
    out, grants, events = place(s)
    assert out["own_footage"] and out["sample"] and out["worker"] and out["model_server"] == "none"
    assert grants["own-footage"].human_confirmed and grants["own-footage"].permission.value == "owned" and grants["own-footage"].files == []
    assert grants["bundled-sample"].human_confirmed and grants["bundled-sample"].files == [sample.SHA256]
    assert events[-1].by.name == "Pat" and events[-1].by.kind == "human"
    assert "--creator self --grant own-footage" in out["tell_hermes"] and WORDS not in json.dumps(out) + "".join(s.said)
    again = Script(address="")                           # everything is there: one question, about the server
    out, grants, events2 = place(again)
    assert out["own_footage"] and len(again.asked) == 1 and len(events2) == len(events)


@pytest.mark.parametrize("stop_at", ["your_name", "again", "own_footage", "practise", "address"])
def test_it_can_be_stopped_at_any_question(place, stop_at):
    with pytest.raises(KeyboardInterrupt):
        place(Script(**ALL | {stop_at: KeyboardInterrupt()}))
    done = Script(**ALL | {"your_passphrase": WORDS})
    out, grants, _ = place(done)
    assert out["own_footage"] and out["sample"] and all(g.human_confirmed for g in grants.values())
    assert any("your passphrase" in q.lower() for q in done.asked) == (stop_at in ("own_footage", "practise"))   # typed again only where a step needs it


def test_slips_are_asked_again(place):
    s = Script(**ALL | {"new_passphrase": ["short", WORDS, WORDS], "again": ["something else entirely", WORDS], "own_footage": ["what?", "n"]})
    out, grants, _ = place(s)
    assert not out["own_footage"] and "own-footage" not in grants and "Ask me for the creator" in out["tell_hermes"]


def test_a_wrong_passphrase_confirms_nothing(place):
    with pytest.raises(KeyboardInterrupt):
        place(Script(**ALL | {"own_footage": KeyboardInterrupt()}))
    with pytest.raises(KeyboardInterrupt):
        place(Script(**ALL | {"your_passphrase": ["not the right one", KeyboardInterrupt()]}))
    with Factory(Config.load(place.home / "config.yaml")) as f:
        assert not any(g.human_confirmed for g in f.gate.registry.repo.list_grants())


def test_a_permission_that_says_something_else_stays(place):
    with Factory(Config.load(place.home / "config.yaml")) as f:
        fk.allow(f, fk.licence("own-footage", creator_id="self"), confirmed=False)
    out, grants, _ = place(Script(**ALL))
    assert not out["own_footage"] and grants["own-footage"].permission.value == "commercial_authorized" and not grants["own-footage"].human_confirmed


# -------------------------------------------------------------- the model server
def test_the_address_goes_into_the_env_file_only(place, server):
    server["key"] = "sekret-123"
    s = Script(**ALL | {"address": ["ftp://x", "http://me" + ":pw@example.com/v1", server["url"]], "its_key": "sekret-123"})
    out, _, _ = place(s)
    env = place.home / "clipfactory.env"
    assert out["model_server"] == "answers" and server["paths"] == ["/v1/models"]      # no model was asked for a word
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    assert _read_env(env) == {"OTHER": "1", "CLIPFACTORY_RIG_URL": server["url"] + "/v1", "CLIPFACTORY_RIG_KEY": "sekret-123"} and "# mine" in env.read_text()
    import subprocess
    assert subprocess.run(["sh", "-c", f". '{env}'; echo $CLIPFACTORY_RIG_KEY"], capture_output=True, text=True).stdout == "sekret-123\n"
    text = (place.home / "config.yaml").read_text() + json.dumps(out) + "".join(s.said)
    assert "sekret" not in text and server["url"] not in (place.home / "config.yaml").read_text()
    assert place.starts == [True] and any("rig-qwen4" in x for x in s.said)            # the worker is started anew to read it


def test_another_model_can_be_picked(place, server):
    server["ids"] = ["my-own-27b", "other:7b"]
    before = (place.home / "config.yaml").read_text()
    place(Script(**ALL | {"address": server["url"], "its_key": "", "which_one": "2"}))
    after = (place.home / "config.yaml").read_text()
    assert Config.load(place.home / "config.yaml").llm.models["rig-qwen4"].model == "other:7b"
    changed = [(a, b) for a, b in zip(before.splitlines(), after.splitlines(), strict=True) if a != b]
    assert len(changed) == 1 and (place.home / "config.yaml.before-setup").read_text() == before


def test_a_server_that_is_off(place):
    out, _, _ = place(Script(**ALL | {"address": "http://127.0.0.1:9", "its_key": "", "keep_the_address": "n"}))
    assert out["model_server"] == "does not answer" and "CLIPFACTORY_RIG_URL='" not in (place.home / "clipfactory.env").read_text() and place.starts == [False]


def test_the_config_is_changed_only_when_that_is_safe(tmp_path):
    f = tmp_path / "c.yaml"
    f.write_text("llm:\n  models:\n    a: {model: x, provider: p}\n")
    assert not _set_model(f, "a", "x", "y") and "model: x" in f.read_text()


# -------------------------------------------------------------- the command
def test_an_agent_cannot_run_it(capsys):
    assert main(["operator", "setup", "--json"]) == 3
    assert json.loads(capsys.readouterr().out)["state"] == "needs_person"


def test_at_a_real_terminal(tmp_path):
    cfg = tmp_path / "c.yaml"
    cfg.write_text(json.dumps(fk.config(tmp_path / "d").model_dump(mode="json")))
    answers = {"on record: ": "Pat", "is good: ": WORDS, "same again: ": WORDS, "own footage'? [Y/n] ": "y", "practise with? [Y/n] ": "n"}
    code, seen = _talk(["operator", "setup", "--config", str(cfg), "--text"], answers, {**os.environ, "CLIPFACTORY_SERVICE": str(tmp_path / "none")})
    try:
        assert "Tell Hermes this" in seen and WORDS not in seen and code in (0, 5), seen    # 5: no speech models where only names are there
        with Factory(Config.load(cfg)) as f:
            assert f.gate.registry.repo.get_grant("own-footage").human_confirmed
            from clipfactory.orchestrator.worker import is_running
            assert is_running(f.cfg)                     # it goes on although the terminal is gone
    finally:
        pid = json.loads((tmp_path / "d/run/worker.json").read_text())["pid"]
        os.kill(pid, 15)


def _talk(args, answers, env):
    """Like ``terminal`` of test_approval, with a different answer for each question."""
    import pty
    import sys
    pid, fd = pty.fork()
    if pid == 0:
        os.execvpe(sys.executable, [sys.executable, "-m", "clipfactory.cli", *args], env)
    seen, since = "", ""
    while True:
        try:
            chunk = os.read(fd, 4096).decode(errors="replace")
        except OSError:
            break
        if not chunk:
            break
        seen, since = seen + chunk, since + chunk
        for q, a in answers.items():
            if since.endswith(q):
                os.write(fd, (a + "\n").encode())
                since = ""
    os.close(fd)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), re.sub(r"\r", "", seen)


