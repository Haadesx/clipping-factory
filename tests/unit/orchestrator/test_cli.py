"""What an agent's shell sees."""
import json
import os
import subprocess
import sys

import pytest

from clipfactory import cli


@pytest.fixture
def shell(rig):
    r = rig()

    def run(*args, **env):
        t0 = os.times()
        p = subprocess.run([sys.executable, "-m", "clipfactory.cli", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, env=os.environ | {"CLIPFACTORY_CONFIG": str(r.config_file)} | env)
        t1 = os.times()
        p.seconds = t1.children_user + t1.children_system - t0.children_user - t0.children_system
        return p
    run.rig = r
    return run


def test_one_json_object_and_an_exit_code(shell, talk):
    p = shell("add", str(talk), "--creator", "c1", "--grant", "g1")
    assert p.returncode == 0, p.stderr
    use_id = json.loads(p.stdout)["data"]["use_id"]
    p = shell("run", use_id, "--clips", "2")
    job = json.loads(p.stdout)["data"]["job_id"]
    for args, code in ((["status"], 0), (["status", job], 0), (["status", "nope"], 4), (["review"], 0), (["retry", use_id], 3), (["doctor"], 0), (["report", "throughput"], 0), (["report", "x"], 2),
                       (["opportunities"], 0), (["config", "check"], 0), (["run", use_id, "--style", "x"], 2), (["add", "/nope.mp4", "--creator", "c1", "--grant", "g1"], 4),
                       (["add", str(talk), "--creator", "c1", "--grant", "g9"], 3), (["decide", "nope", "approve"], 4), (["pause"], 0), (["resume"], 0), (["cancel", job], 0),
                       (["add"], 2), (["frobnicate"], 2), (["run", use_id, "--clips", "many"], 2)):
        p = shell(*args)
        assert p.returncode == code, (args, p.stdout, p.stderr[-800:])
        assert p.stdout.count("\n") == 1
        r = json.loads(p.stdout)
        assert {"ok", "state", "data", "blocked_by", "next"} == set(r) and r["ok"] == (code == 0), (args, r)


@pytest.mark.slow
def test_fast_enough_for_an_agent(shell, talk):
    """Under two seconds of computing each. Wall time is not judged here, because other tests use the same cores."""
    use_id = json.loads(shell("add", str(talk), "--creator", "c1", "--grant", "g1").stdout)["data"]["use_id"]
    for args in (["add", str(talk), "--creator", "c1", "--grant", "g1"], ["run", use_id], ["status"], ["review"], ["doctor"], ["report", "quality"], ["opportunities"]):
        assert min(shell(*args).seconds for _ in range(3)) < 2.0, args


def test_text_for_people(shell, talk):
    out = shell("status", "--text").stdout
    assert out.startswith("Idle:") and "worker: not running" in out and "{" not in out
    assert "No person" not in shell("doctor", "--text").stdout
    p = shell("add", str(talk), "--creator", "c1", "--grant", "nope", "--text")
    assert "! There is no permission called nope" in p.stdout and p.returncode == 3


def test_wait(shell, talk):
    use_id = json.loads(shell("add", str(talk), "--creator", "c1", "--grant", "g1").stdout)["data"]["use_id"]
    p = shell("run", use_id, "--wait")                   # nobody works: do not hang
    assert p.returncode == 3 and json.loads(p.stdout)["state"] == "stopped"
    w = shell.rig.worker("", "--forever")
    from orch_fakes import until

    from clipfactory.orchestrator.worker import is_running
    until(lambda: is_running(shell.rig.cfg))
    p = shell("run", use_id, "--wait", "--clips", "1")
    assert p.returncode == 0 and json.loads(p.stdout)["state"] == "done"
    w.terminate()
    w.wait(20)


def test_bad_config_is_an_answer(shell, tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("resources: {thread: 3}\n")
    p = shell("status", "--config", str(bad))
    assert p.returncode == 2 and "thread" in json.loads(p.stdout)["blocked_by"][0]["why"]


def test_the_approval_file_is_not_the_callers_choice(shell, tmp_path):
    p = shell("status", CLIPFACTORY__APPROVAL__CREDENTIAL_FILE=str(tmp_path / "mine.json"))
    assert p.returncode == 2 and "only be set in the config file" in json.loads(p.stdout)["blocked_by"][0]["why"]


def test_a_bug_is_an_answer_too(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(cli, "factory", lambda: 1 / 0)
    assert cli.main(["status"]) == 1
    out, err = capsys.readouterr()
    assert json.loads(out)["state"] == "error" and "ZeroDivisionError" in err


def test_no_passphrase_option_exists():
    import inspect
    for fn in (cli.decide, cli.confirm, cli.accept, cli.accept_terms, cli.set_passphrase):
        assert not {"passphrase", "credential", "password"} & set(inspect.signature(fn).parameters)


def test_worker_command(shell):
    p = shell("worker", "--until-idle")
    assert p.returncode == 0 and json.loads(p.stdout)["state"] == "stopped"
    w = shell.rig.worker("", "--forever")
    from orch_fakes import until

    from clipfactory.orchestrator.worker import is_running
    until(lambda: is_running(shell.rig.cfg))
    assert shell("worker", "--until-idle").returncode == 3
    w.terminate()
    w.wait(20)
