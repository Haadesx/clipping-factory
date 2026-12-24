"""The sample's permission opens one file and no other, and quickstart answers an agent at once."""
import fcntl
import json
import shutil
import subprocess
import sys
from pathlib import Path

import orch_fakes as fk
import pytest

from clipfactory.cli import main
from clipfactory.core.models import Clip, SourceUse
from clipfactory.orchestrator import quickstart as q
from clipfactory.orchestrator import sample
from clipfactory.rights import RightsError
from clipfactory.service import Factory


@pytest.fixture
def cfg(tmp_path):
    return fk.config(tmp_path / "data")


def test_the_sample_is_the_one_we_made():
    assert sample.path().is_file()


@pytest.mark.parametrize("mode", ["production", "research"])
def test_the_samples_permission_covers_no_other_file(tmp_path, talk, mode):
    with Factory(fk.config(tmp_path / "d", pipeline={"mode": mode})) as f:
        sample.register(f.gate.registry)
        f.gate.registry.confirm_grant(sample.GRANT.id, sample.MAKERS, sample.NOTE)
        for renamed in (talk, Path(shutil.copy(talk, tmp_path / "bakery-podcast.mp4"))):
            r = f.add(renamed, creator_id=sample.CREATOR.id, grant_id=sample.GRANT.id)
            assert r["state"] == "blocked" and "one exact file" in r["blocked_by"][0]["why"]
        assert f.store.list(SourceUse) == []
        ok = f.add(sample.path(), creator_id=sample.CREATOR.id, grant_id=sample.GRANT.id)
        assert ok["state"] == "added"
        # Widening it cancels the confirmation, and then it is not ours any more.
        f.gate.registry.change_grant(sample.GRANT.id, sample.MAKERS, files=[])
        assert not sample.intact(f.gate.registry) and not f.gate.registry.repo.get_grant(sample.GRANT.id).human_confirmed
        with pytest.raises(RightsError):
            f.gate.registry.add_grant(sample.GRANT, sample.MAKERS)


def swapped(monkeypatch, tmp_path, talk):
    root = tmp_path / "root"
    (root / "examples").mkdir(parents=True)
    for d in ("config", "assets"):
        (root / d).symlink_to(sample.path().parents[1] / d)
    shutil.copy(talk, root / sample.FILE)
    monkeypatch.setenv("CLIPFACTORY_ROOT", str(root))


def test_another_file_in_the_samples_place_is_refused(cfg, tmp_path, talk, monkeypatch):
    swapped(monkeypatch, tmp_path, talk)
    r = q.quickstart(cfg)
    assert not r["ok"] and "not the video that comes with" in r["blocked_by"][0]["why"]
    assert not (q.home(cfg) / "data").exists() and not list(q.home(cfg).glob("*.mp4"))


def test_a_file_name_cannot_be_given(capsys):
    assert main(["quickstart", "/x.mp4", "--json"]) == 2 and main(["quickstart", "--video", "/x.mp4", "--json"]) == 2


def pretend(monkeypatch, tmp_path, talk):
    """The real quickstart, worker and children included, with fake media work and a short film in place of the sample."""
    from clipfactory.core.ids import sha256_file
    from clipfactory.orchestrator import worker
    sha = sha256_file(talk)
    monkeypatch.setattr(sample, "path", lambda: talk)
    monkeypatch.setattr(sample, "GRANT", sample.GRANT.model_copy(update={"files": [sha]}))
    monkeypatch.setattr(worker, "CHILD", (sys.executable, fk.__file__))
    monkeypatch.setattr(worker.Worker.__init__, "__defaults__", None, raising=False)
    kw = worker.Worker.__init__.__kwdefaults__
    monkeypatch.setitem(kw, "child", (sys.executable, fk.__file__))
    monkeypatch.setattr("clipfactory.orchestrator.reports.doctor", lambda f: [{"what": "speech recognition", "status": "good", "why": "yes"}])


def test_three_clips_and_the_second_time_at_once(cfg, tmp_path, talk, monkeypatch, capsys):
    pretend(monkeypatch, tmp_path, talk)
    said = []
    r = q.quickstart(cfg, say=said.append)
    assert r["ok"] and r["state"] == "finished", r
    assert len(r["data"]["clips"]) == 3 and r["data"]["passed_the_check"] == 3 and all(Path(c["watch"]).is_file() for c in r["data"]["clips"])
    assert "Ctrl-C" in " ".join(said)
    with Factory(q.config(cfg)) as f:
        clips = f.store.list(Clip)
        assert len(clips) == 3 and not f.store.conn.execute("SELECT 1 FROM packages").fetchall()     # nothing can leave
    assert not cfg.paths.resolved("db").exists()          # the real factory never hears of it
    monkeypatch.setattr(q, "_work", lambda *a: pytest.fail("it did the work twice"))
    assert q.quickstart(cfg) == r == q.ask(cfg)
    f = tmp_path / "c.json"
    f.write_text(cfg.model_dump_json())
    assert main(["quickstart", "--text", "--config", str(f)]) == 0 and "watch:" in capsys.readouterr().out


def test_an_agent_gets_an_answer_at_once_and_starts_it_once(cfg, monkeypatch):
    started, kept = [], []

    class P:
        returncode = None

        def __init__(self, args, **kw):
            started.append(args)
            kept.append(open(q.home(cfg) / ".lock", "w"))
            fcntl.flock(kept[-1], fcntl.LOCK_EX)

        def poll(self):
            return None
    monkeypatch.setattr(q.subprocess, "Popen", P)
    first = q.ask(cfg, config_file="/c.yaml")
    assert first["ok"] and first["state"] == "running" and first["next"] == ["clipfactory quickstart"]
    assert started[0][2:] == ["clipfactory.cli", "quickstart", "--wait", "--json", "--config", "/c.yaml"]
    assert q.ask(cfg)["state"] == "running" and len(started) == 1


def test_a_failure_is_told_once_and_then_tried_again(cfg, monkeypatch):
    folder = q.home(cfg)
    folder.mkdir(parents=True)
    bad = {"ok": False, "state": "failed", "data": {}, "blocked_by": [{"what": "x", "why": "it broke", "fix": "f", "who": "operator"}], "next": []}
    (folder / "result.json").write_text(json.dumps(bad))
    monkeypatch.setattr(q.time, "sleep", lambda s: None)
    monkeypatch.setattr(q.subprocess, "Popen", lambda *a, **k: subprocess.CompletedProcess(a, 0) if False else type("P", (), {"poll": lambda s: 0, "returncode": 0})())
    assert "it broke" in q.ask(cfg)["blocked_by"][0]["why"]
    (folder / "result.json").unlink()                    # what a new start does first
    assert q.ask(cfg)["state"] == "running"


def test_its_config_keeps_the_machine_and_drops_the_model(tmp_path):
    cfg = fk.config(tmp_path / "d", resources={"threads": 3, "windows": ["01:00-02:00"], "ram_free_mb": 9000}, artifacts={"min_free_gb": 50},
                    llm={"providers": {"p": {"kind": "openai_compat", "base_url": "http://127.0.0.1:9/v1"}}, "models": {"m": {"provider": "p", "model": "x", "context": 4096, "billing": "electricity", "watts": 1}}, "routes": {"default": ["m", "none"]}})
    mine = q.config(cfg)
    assert (mine.resources.threads, mine.resources.windows, mine.resources.ram_free_mb, mine.artifacts.min_free_gb) == (3, [], 500, 2)
    assert not mine.llm.models and mine.pipeline.mode == "research" and not mine.publishing.enabled
