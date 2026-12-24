"""The worker with real child processes and fake media work: crashes, hangs, signals, blocks and pauses."""
import json
import signal
import subprocess
import threading
import time

import orch_fakes as fk
import pytest
from orch_fakes import until

from clipfactory.core import host
from clipfactory.core.models import Clip, ClipState, Source
from clipfactory.orchestrator import resources
from clipfactory.orchestrator.worker import AlreadyRunning, Worker, is_running


def events(r, kind):
    return [json.loads(x["json"]) for x in r.f.store.conn.execute("SELECT json FROM events WHERE kind=? ORDER BY id", (kind,))]


def test_a_clip_that_always_crashes_does_not_stop_its_siblings(rig, talk):
    r = rig(queue={"max_attempts": 3})
    use_id, job_id = r.start(talk, clips=3)
    w = r.worker("", "--forever")                       # make the clip jobs first, then choose a victim
    until(lambda: r.f.store.jobs(kind="clip"), 60)
    w.terminate()
    w.wait(30)
    victim = next(j for j in r.f.store.jobs(kind="clip") if j.state != "done")
    r.mark.write_text(victim.id)
    assert r.finish("crash:render") == 0, r.logs()[-3000:]
    dead = r.f.store.job(victim.id)
    assert (dead.state, dead.dead_reason) == ("dead", "attempts")
    assert "signal 11" in dead.error
    clips = r.f.store.list(Clip, use_id=use_id)
    assert sorted(c.state.value for c in clips) == ["awaiting_approval", "awaiting_approval", "planned"]
    now = r.f.status(job_id)
    assert now["state"] == "done_with_failures" and any("retry" in b["fix"] for b in now["blocked_by"])
    assert r.f.status()["data"]["failed"][0]["job_id"] == victim.id
    r.mark.unlink()
    assert r.f.retry(dead.payload["clip_id"])["ok"]     # the cause is gone
    assert r.finish() == 0
    assert all(c.state is ClipState.AWAITING_APPROVAL for c in r.f.store.list(Clip, use_id=use_id))


def test_watchdog_kills_a_job_that_stands_still_with_all_its_helpers(rig, talk):
    r = rig(pipeline={"stall_s": 2.0})
    use_id, _ = r.start(talk, clips=1)
    t0 = time.monotonic()
    assert r.finish("hang:render") == 0, r.logs()[-3000:]
    assert time.monotonic() - t0 < 60
    helper = int(r.mark.read_text())
    assert not host.alive(helper)       # it had a session of its own
    died = events(r, "job.died")
    assert len(died) == 1 and "watchdog in stage render" in died[0]["why"] and "stood still" in died[0]["why"]
    assert r.f.store.list(Clip, use_id=use_id)[0].state is ClipState.AWAITING_APPROVAL


def test_a_job_that_runs_too_long_is_stopped(rig, talk):
    r = rig(pipeline={"job_timeout_s": 3.0}, queue={"max_attempts": 1})
    r.start(talk, clips=1)
    assert r.finish("spin") == 0
    assert "longer than" in r.f.store.jobs(state="dead")[0].error


def test_sigterm_gives_the_job_back(rig, talk):
    r = rig()
    use_id, job_id = r.start(talk, clips=1)
    w = r.worker("hang:render")
    until(r.mark.exists, 60)
    t0 = time.monotonic()
    w.send_signal(signal.SIGTERM)
    assert w.wait(20) == 0
    assert time.monotonic() - t0 < 10
    clip_job = r.f.store.jobs(kind="clip")[0]
    assert (clip_job.state, clip_job.attempts) == ("queued", 0)   # not a failed attempt
    assert "worker was stopped" in clip_job.error
    assert not is_running(r.cfg)
    assert r.finish() == 0
    assert r.f.store.list(Clip, use_id=use_id)[0].state is ClipState.AWAITING_APPROVAL
    assert r.calls.count("analyse") == 1


def test_only_one_worker(rig):
    r = rig()
    w = r.worker("", "--forever")
    until(lambda: is_running(r.cfg))
    with pytest.raises(AlreadyRunning):
        Worker(r.cfg).run(until_idle=True)
    w.terminate()
    assert w.wait(20) == 0
    assert not is_running(r.cfg)


def test_cancel_reaches_a_running_job(rig, talk):
    r = rig()
    use_id, job_id = r.start(talk, clips=1)
    w = r.worker("hang:render", "--forever")
    until(r.mark.exists, 60)
    helper = int(r.mark.read_text())
    assert r.f.cancel(use_id)["state"] == "cancelled"
    until(lambda: not host.alive(helper), 15, "the end of the helper")
    assert r.f.store.jobs(kind="clip")[0].state == "cancelled"
    w.terminate()
    w.wait(20)


def test_pause_and_resume(rig, talk):
    r = rig()
    r.start(talk, clips=1)
    r.f.pause("all")
    w = r.worker("", "--forever")
    until(lambda: is_running(r.cfg))
    time.sleep(1.5)
    assert r.calls == [] and r.f.status()["state"] == "paused"
    r.f.resume("all")
    until(lambda: r.f.store.list(Clip, state=ClipState.AWAITING_APPROVAL), 60)
    w.terminate()
    w.wait(20)


def test_blocked_work_waits_names_the_blocker_and_goes_on_by_itself(rig, talk):
    """A permission is withdrawn while the queue is full. Nothing dies; the alarm says why; a new yes is enough."""
    r = rig(pipeline={"recheck_s": 1.0})
    use_id, job_id = r.start(talk, clips=1)
    g = r.f.gate.registry.change_grant("g1", fk.ME, restrictions=["no music"])   # any change cancels the confirmation
    assert not g.human_confirmed
    w = r.worker("", "--forever")
    until(lambda: events(r, "alarm.idle_blocked"), 60, "the alarm")
    assert r.calls == []
    now = r.f.status()
    assert now["state"] == "blocked" and "g1" in now["blocked_by"][0]["what"] and "g1" in now["data"]["alarms"][0]["why"]
    assert r.f.status(job_id)["state"] == "blocked"
    assert r.f.store.job(job_id).attempts == 0
    r.f.gate.registry.change_grant("g1", fk.ME, restrictions=[])
    r.f.gate.registry.confirm_grant("g1", fk.ME, "read it again")
    until(lambda: r.f.store.list(Clip, state=ClipState.AWAITING_APPROVAL), 60)
    assert len(events(r, "alarm.idle_blocked")) == 1
    w.terminate()
    w.wait(20)


def test_bad_files_do_not_hold_up_a_good_one(rig, talk, tmp_path):
    """Zero bytes, cut off, no picture, no sound: each ends somewhere sensible while the good video finishes."""
    r = rig(pipeline={"inline_ingest_mb": 0})            # everything through the queue
    files = {"empty": tmp_path / "empty.mp4", "cut": tmp_path / "cut.mp4", "tail": tmp_path / "tail.mp4", "song": fk.video(tmp_path / "song.mp4", 20, picture=False),
             "mute": fk.video(tmp_path / "mute.mp4", 40, sound=False), "good": talk}
    files["empty"].write_bytes(b"")
    whole = talk.read_bytes()
    files["cut"].write_bytes(whole[:4000])
    files["tail"].write_bytes(whole[:len(whole) // 2])
    ids = {}
    for name, path in files.items():
        added = r.f.add(path, creator_id="c1", grant_id="g1")
        assert added["state"] == "queued"
        ids[name] = added["data"]["use_id"]
        assert r.f.run(ids[name], clips=1)["ok"]
    assert r.finish(timeout=150) == 0, r.logs()[-3000:]
    for name in ("empty", "cut", "tail", "song"):
        now = r.f.status(ids[name])
        assert now["state"] == "quarantined", (name, now)
        assert now["blocked_by"][0]["fix"]
    assert "0 bytes" in r.f.status(ids["empty"])["blocked_by"][0]["why"]
    assert "stops after" in r.f.status(ids["tail"])["blocked_by"][0]["why"]
    assert "no picture" in r.f.status(ids["song"])["blocked_by"][0]["why"]
    for name in ("mute", "good"):
        assert r.f.status(ids[name])["data"]["clips"][0]["state"] == "awaiting_approval", r.f.status(ids[name])
    assert len(r.f.store.list(Source)) == 2
    files["empty"].write_bytes(whole + b"\0" * 16)       # a proper copy arrives, retry picks it up
    assert r.f.retry(ids["empty"])["ok"]
    assert r.finish() == 0
    assert not [q for q in r.f.status()["data"]["quarantined"] if q["id"] == ids["empty"]]


def test_heavy_work_waits_for_room_and_says_why(rig, talk):
    r = rig()
    r.start(talk, clips=1)
    flag = r.tmp / "render-farm-busy"
    flag.write_text("")
    r.config_file.write_text(r.cfg.model_copy(update={"resources": r.cfg.resources.model_copy(update={"yield_to_files": [flag]})}).model_dump_json())
    w = r.worker("", "--forever")
    waits = until(lambda: events(r, "worker.waiting"))
    assert "render-farm-busy" in waits[0]["why"] and r.calls == []
    until(lambda: r.f.status()["data"]["worker"].get("waiting"))
    w.terminate()
    w.wait(20)
    flag.unlink()
    assert r.finish() == 0
    assert r.calls.count("analyse") == 1


def test_one_heavy_job_at_a_time(rig, talk):
    r = rig()
    r.start(talk, clips=3)
    w, most = r.worker("", "--forever"), 0
    end = time.monotonic() + 60
    while time.monotonic() < end and len(r.f.store.list(Clip, state=ClipState.AWAITING_APPROVAL)) < 3:
        most = max(most, r.f.store.conn.execute("SELECT count(*) FROM jobs WHERE state='running' AND kind IN ('source', 'clip')").fetchone()[0])
        time.sleep(0.01)
    w.terminate()
    w.wait(20)
    assert most == 1


def test_run_in_this_process_for_the_demo(tmp_path, talk):
    """The worker also runs outside the main thread, where it cannot set signal handlers."""
    from clipfactory.service import Factory
    with Factory(fk.config(tmp_path / "d", pipeline={"mode": "research"})) as f:
        fk.allow(f, confirmed=False)
        use_id = f.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"]
        f.run(use_id, clips=1)
        w = Worker(f.cfg, child=fk.CHILD, policy=resources.Policy(f.cfg))
        t = threading.Thread(target=w.run, kwargs={"until_idle": True})
        t.start()
        t.join(60)
        assert not t.is_alive()
        clip = f.store.list(Clip)[0]
        assert clip.state is ClipState.AWAITING_APPROVAL
        assert f.store.jobs(kind="package") == []        # research work stays here
        w.store.close()


def test_eight_claimers(tmp_path):
    """Eight processes empty one queue: every job runs once, and every stage is worked on by one of them."""
    script = tmp_path / "claim.py"
    script.write_text(
        "import sys, time\n"
        "from clipfactory.core.db import Store\n"
        "from clipfactory.core.events import Events\n"
        "from clipfactory.core.config import Config\n"
        "from clipfactory.core.ids import Stage\n"
        "from clipfactory.orchestrator.stages import Busy, Runner\n"
        "s = Store(sys.argv[1]); me = sys.argv[2]\n"
        "while (j := s.claim(me, ['clip', 'source'])) is not None:\n"
        "    r = Runner(Config(), s, Events(s), j.id)\n"
        "    def work():\n"
        "        open(sys.argv[3], 'a').write(j.payload['what'] + '\\n'); time.sleep(0.01); return {'by': me}, None\n"
        "    while True:\n"
        "        try:\n"
        "            r.run(Stage('x', 1), j.payload['what'], j.id, work); break\n"
        "        except Busy:\n"
        "            time.sleep(0.01)\n"
        "    s.complete_job(j, {'by': me})\n")
    from clipfactory.core.db import Store
    with Store(tmp_path / "q.db") as s:
        for i in range(120):
            s.enqueue("clip" if i % 2 else "source", {"what": f"k{i // 2}"})   # two jobs share each stage
        log = tmp_path / "log"
        ps = [subprocess.Popen([fk.sys.executable, str(script), str(s.path), f"w{n}", str(log)]) for n in range(8)]
        assert [p.wait(90) for p in ps] == [0] * 8
        assert {j.state for j in s.jobs(limit=500)} == {"done"} and {j.attempts for j in s.jobs(limit=500)} == {1}
        lines = log.read_text().split()
        assert sorted(lines) == sorted({f"k{i}" for i in range(60)})
        assert len({r.output["by"] for r in s.stage_runs(limit=500)}) > 1
