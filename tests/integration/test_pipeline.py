"""The whole factory with real ffmpeg, real framing and real captions. No network, GPU, speech model or language model."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from clipfactory.core.config import Config
from clipfactory.core.models import Clip, ClipState, Creator, PermissionClass, RenderResult, RightsGrant
from clipfactory.orchestrator import procs
from clipfactory.orchestrator.demo import VOICE_MODEL, demo, draw
from clipfactory.orchestrator.worker import run_dir
from clipfactory.rights import Actor
from clipfactory.service import Factory

pytestmark = [pytest.mark.slow, pytest.mark.timeout(900)]
FAST = {"render": {"preset": "ultrafast", "move_interpolation": "linear"}}


@pytest.fixture(scope="module")
def drawn(tmp_path_factory) -> tuple[Path, Path]:
    video, words = draw(tmp_path_factory.mktemp("drawn") / "talk.mp4", voice=False)
    assert words is not None
    return video, words


def facts(path: str) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height,duration", "-of", "json", path], capture_output=True, text=True, check=True).stdout
    return {s["codec_type"]: s for s in json.loads(out)["streams"]}


def test_demo_makes_three_finished_vertical_clips(tmp_path, monkeypatch):
    for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):   # nothing is fetched; make sure of it
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.setenv("CLIPFACTORY_MODELS", str(tmp_path / "no-models"))
    r = demo(tmp_path / "demo", stages=dict(FAST))
    assert r["ok"] and r["state"] == "finished", r
    clips = [p for p in r["data"]["files"] if p.endswith(".mp4")]
    assert len(clips) == 3
    for p in clips:
        s = facts(p)
        assert (s["video"]["width"], s["video"]["height"], s["video"]["codec_name"], s["audio"]["codec_name"]) == (1080, 1920, "h264", "aac")
        assert 15 < float(s["video"]["duration"]) < 60 and abs(float(s["video"]["duration"]) - float(s["audio"]["duration"])) < 0.05
    assert all(Path(p).stat().st_size > 20_000 for p in r["data"]["files"])
    assert len(r["data"]["clips"]) == 3 and all(c["state"] in ("awaiting_approval", "qa_failed") for c in r["data"]["clips"])
    assert "tones" in r["data"]["note"]


@pytest.mark.skipif(not (Path(os.environ.get("CLIPFACTORY_MODELS", "models")) / VOICE_MODEL).is_dir(), reason="the voice model is not installed")
def test_demo_with_a_voice_leaves_only_the_permission_open(tmp_path):
    r = demo(tmp_path / "demo", clips=1)
    assert r["ok"] and r["data"]["clips_with_nothing_wrong"] == 1, r["data"]["clips"]
    assert r["data"]["clips"][0]["open"] == ["integrity.rights"] and r["data"]["clips"][0]["score"] >= 90
    made = (tmp_path / "demo" / "demo-talk.mp4").stat().st_mtime_ns
    assert draw(tmp_path / "demo" / "demo-talk.mp4") == (tmp_path / "demo" / "demo-talk.mp4", None) and (tmp_path / "demo" / "demo-talk.mp4").stat().st_mtime_ns == made


def build(home: Path, media: tuple[Path, Path] | Path, clips: int) -> tuple[Config, str]:
    stages = dict(FAST)
    if isinstance(media, tuple):
        media, words = media
        stages["asr"] = {"engine": "sidecar", "sidecar": str(words)}
    cfg = Config.model_validate({"paths": {"data_dir": str(home / "data")}, "artifacts": {"min_free_gb": 1}, "stages": stages,
                                 "resources": {"gpu": "off", "cpu_max_busy": 100, "ram_free_mb": 0}, "queue": {"backoff_base_s": 0.1}})
    (home / "cfg.yaml").write_text(cfg.model_dump_json())
    me = Actor(name="Test Person", kind="human")
    with Factory(cfg) as f:
        f.gate.registry.add_creator(Creator(id="us", name="Us"), me)
        f.gate.registry.add_grant(RightsGrant(id="ours", creator_id="us", permission=PermissionClass.OWNED, third_party_content="none"), me)
        f.gate.registry.confirm_grant("ours", me, "we made it")
        added = f.add(media, creator_id="us", grant_id="ours")
        assert added["ok"], added
        job = f.run(added["data"]["use_id"], clips=clips, selector="windows")["data"]["job_id"]
    return cfg, job


def worker(home: Path) -> subprocess.Popen:
    log = open(home / "worker.log", "ab")  # noqa: SIM115
    return subprocess.Popen([sys.executable, "-m", "clipfactory.cli", "worker", "--until-idle", "--config", str(home / "cfg.yaml")], stdout=log, stderr=log, env=dict(os.environ))


def test_kill_in_the_middle_of_a_real_render(tmp_path, drawn):
    cfg, job = build(tmp_path, drawn, clips=2)
    w = worker(tmp_path)
    end = time.monotonic() + 300
    caught = None
    while caught is None and time.monotonic() < end:
        assert w.poll() is None, (tmp_path / "worker.log").read_text()[-2000:]
        for f in run_dir(cfg).glob("progress-*.json"):
            try:
                p = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            if p["stage"] == "render" and 0.15 < (p["fraction"] or 0) < 0.9:
                caught = p
        time.sleep(0.05)
    assert caught, "no render was seen"
    w.send_signal(signal.SIGKILL)
    w.wait()
    with Factory(cfg) as f:
        assert f.store.stage_runs(stage="render", status="done") == [] and f.store.list(RenderResult) == []
        assert all(c.render_sha256 is None for c in f.store.list(Clip))
        assert not list(f.artifacts.objects.glob("*/*.mp4")) or len(list(f.artifacts.objects.glob("*/*.mp4"))) == 1   # only the source
        first = {(s.stage, s.key): s.attempt for s in f.store.stage_runs(status="done")}
        assert {s for s, _ in first} >= {"prepare", "transcribe", "analyse", "select", "plan"}
    assert worker(tmp_path).wait(600) == 0, (tmp_path / "worker.log").read_text()[-3000:]
    with Factory(cfg) as f:
        r = f.status(job)
        assert r["state"] == "done", r
        clips = f.store.list(Clip)
        assert len(clips) == 2 and {c.state for c in clips} <= {ClipState.AWAITING_APPROVAL, ClipState.QA_FAILED}
        assert len(f.store.list(RenderResult)) == 2
        for c in r["data"]["clips"]:
            assert facts(c["watch"])["video"]["height"] == 1920
        now = {(s.stage, s.key): s.attempt for s in f.store.stage_runs(limit=500)}
        assert all(now[k] == 1 for k in first)           # nothing that was finished ran again
        assert sum(n > 1 for n in now.values()) == 1     # only the render that was cut off
        assert f.artifacts.check(verify=True) == []
    assert procs.family(procs.home_id(cfg.paths.data_dir) + ":") == []
    left = [p.relative_to(cfg.paths.data_dir / "work").as_posix() for p in (cfg.paths.data_dir / "work").rglob("*") if p.is_file()]
    assert all(p.startswith("qa/prints/") for p in left), left    # small fingerprints, kept to find copies


def test_a_video_without_sound(tmp_path):
    mute = tmp_path / "mute.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=30", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(mute)], check=True)
    cfg, job = build(tmp_path, mute, clips=1)
    assert worker(tmp_path).wait(400) == 0, (tmp_path / "worker.log").read_text()[-3000:]
    with Factory(cfg) as f:
        r = f.status(job)
        assert r["state"] == "done" and len(r["data"]["clips"]) == 1, r
        assert facts(r["data"]["clips"][0]["watch"])["video"]["height"] == 1920


def test_variable_frame_rate_gets_a_working_copy(tmp_path):
    odd = tmp_path / "odd.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=30", "-f", "lavfi", "-i", "sine=d=30", "-vf", "select='if(lt(mod(t,4),2),1,not(mod(n,3)))'",
                    "-fps_mode", "vfr", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(odd)], check=True)
    stages = {"stages": {**FAST, "asr": {"engine": "sherpa_onnx", "models_dir": str(tmp_path / "none")}}}
    cfg, job = build(tmp_path, odd, clips=1)
    cfg = cfg.model_copy(update=stages)
    (tmp_path / "cfg.yaml").write_text(cfg.model_dump_json())
    assert worker(tmp_path).wait(400) == 0, (tmp_path / "worker.log").read_text()[-3000:]
    with Factory(cfg) as f:
        r = f.status(job)
        assert r["state"] == "done", r
        assert f.store.stage_runs(stage="prepare")[0].output["why"] == ["variable frame rate"]
        assert any("no speech recognition" in d for d in r["data"]["job"]["degraded"])   # marked, and can be upgraded later
        again = f.retry(f.store.list(Clip)[0].use_id)
        assert again["ok"] and "no speech recognition" in again["data"]["why"]
