"""kill -9 at every stage boundary and in the middle of a render, then a new worker: nothing twice, nothing half."""
import json
import os
import signal
from collections import Counter

import pytest
from orch_fakes import until

from clipfactory.core import host
from clipfactory.core.models import Clip, ClipState, RenderResult
from clipfactory.orchestrator import procs
from clipfactory.orchestrator.records import Provenance

SOURCE = ("prepare", "transcribe", "analyse", "select")
WHERE = [f"{when}:{s}" for s in (*SOURCE, "plan", "render", "qa", "package") for when in ("before", "after")] + ["mid:render"]


def check_finished(r, use_id, clips=2):
    found = r.f.store.list(Clip, use_id=use_id)
    assert len(found) == clips, r.logs()[-3000:]
    assert {c.state for c in found} == {ClipState.AWAITING_APPROVAL}
    for c in found:
        path = r.f.artifacts.get(c.render_sha256, verify=True)
        assert path.read_bytes().startswith(b"finished")
        assert len(r.f.store.list(RenderResult, sha256=c.render_sha256)) == 1
    assert len(r.f.store.conn.execute("SELECT * FROM qa_reports").fetchall()) == clips
    assert len(r.f.store.conn.execute("SELECT * FROM packages").fetchall()) == clips
    assert not r.f.store.jobs(state="running") and not r.f.store.jobs(state="queued") and not r.f.store.jobs(state="dead")
    kinds = Counter(j.kind for j in r.f.store.jobs())
    assert kinds == {"source": 1, "clip": clips, "package": clips}
    chain = Provenance(r.f.store).chain
    assert chain.verify() == []
    assert Counter(p.kind for p in chain.repo.all()) == {"source": 1, "candidate": clips, "clip": clips, "package": clips}
    assert r.f.artifacts.check(verify=True) == []
    assert not list((r.cfg.paths.data_dir / "work").glob("*")), "leftovers in the work folder"
    assert not list(r.f.artifacts.tmp.iterdir())
    assert procs.family(procs.home_id(r.cfg.paths.data_dir) + ":") == []


@pytest.mark.parametrize("where", WHERE)
def test_killed_worker(rig, talk, where):
    r = rig()
    use_id, _ = r.start(talk)
    assert r.finish(f"kill:{where}") == -signal.SIGKILL, r.logs()[-3000:]
    assert r.mark.read_text() == where
    when, stage = where.split(":")
    rows = r.f.store.stage_runs(stage=stage)
    assert [x.status for x in rows].count("done") == (1 if when == "after" else 0)
    done_before = {(x.stage, x.key) for x in r.f.store.stage_runs(status="done")}
    if stage == "render" and when != "after":            # nothing half-made may be on record
        assert r.f.store.list(RenderResult) == [] or when == "before"
        assert all(c.render_sha256 is None for c in r.f.store.list(Clip))

    assert r.finish() == 0, r.logs()[-3000:]
    check_finished(r, use_id)
    # Finished stages were not run again: at most the one that was cut off was done twice.
    repeats = sum(n - 1 for n in Counter(r.calls).values())
    assert repeats == (0 if when == "after" or stage in ("plan",) else 1), r.calls
    again = {(x.stage, x.key): x.attempt for x in r.f.store.stage_runs(status="done", limit=1000)}
    assert all(again[k] == 1 for k in done_before)
    # The interrupted attempt did not count against a job that had made progress, and nobody was given up on.
    assert all(j.attempts <= 2 for j in r.f.store.jobs())


def test_run_again_does_nothing_twice(rig, talk):
    r = rig()
    use_id, first = r.start(talk)
    assert r.finish() == 0
    calls = r.calls
    second = r.f.run(use_id, clips=2)["data"]["job_id"]
    assert second != first
    assert r.finish() == 0
    assert r.calls == calls
    assert r.f.status(second)["state"] == "done"
    assert len(r.f.store.list(Clip)) == 2


def test_orphans_die_with_the_worker(rig, talk):
    """A helper that made a session of its own outlives kill -9 of the worker; the next worker finds it by its tag."""
    r = rig()
    r.start(talk)
    w = r.worker("hang:render")
    until(r.mark.exists, 60, "the hang")
    helper = int(r.mark.read_text())
    w.kill()
    w.wait()
    if not host.LINUX:                                   # there the job's own watcher ends its helpers and then itself
        until(lambda: not host.alive(helper), 10, "the end of the helper")
        until(lambda: procs.family(procs.home_id(r.cfg.paths.data_dir) + ":") == [], 10, "the end of the job")
        assert r.finish() == 0
        return
    assert host.alive(helper)
    assert r.finish() == 0
    assert not host.alive(helper)
    swept = json.loads(r.f.store.conn.execute("SELECT json FROM events WHERE kind='worker.swept' ORDER BY id DESC").fetchone()[0])
    assert swept["processes"] >= 1 and swept["jobs"] == 1


def test_other_programs_are_left_alone(tmp_path):
    import subprocess
    import sys
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], env=os.environ | {procs.TAG: "somebodyelse:job_1"})
    try:
        assert procs.kill_family(procs.home_id(tmp_path) + ":") == 0
        assert other.poll() is None
    finally:
        other.kill()
        other.wait()
