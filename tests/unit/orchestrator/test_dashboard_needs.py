"""What the dashboard asked of the service: no work for nothing, refusals that stay visible, looking without locks, and the blind test."""
import json
import os
import time

import orch_fakes as fk
import pytest
from test_gate import drain

from clipfactory.core.models import Candidate, Clip, Decision
from clipfactory.orchestrator import alive
from clipfactory.orchestrator.gate import Answer, blocker
from clipfactory.orchestrator.worker import lock

PHRASE = "a sentence for tests"


def no_render(monkeypatch, factory):
    real = factory.gate.ask

    def ask(action, ctx):
        if action != "render":
            return real(action, ctx)
        return Answer(False, Decision(action=action, outcome="block", reasons=["no"]), [blocker("permission g1", "clips of this may not be made", "Ask the owner.")])
    monkeypatch.setattr(factory.gate, "ask", ask)


# ---------------------------------------------------------------- no hours of listening for nothing
def test_run_refuses_at_once_when_no_clip_may_be_made(factory, talk, monkeypatch):
    fk.allow(factory)
    use = factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"]
    no_render(monkeypatch, factory)
    r = factory.run(use)
    assert (r["ok"], r["state"]) == (False, "blocked") and r["blocked_by"][0]["why"] == "clips of this may not be made"
    assert not factory.store.jobs(kind="source")


def test_the_worker_asks_too_before_it_listens(factory, talk, monkeypatch):
    """A big file gets its permission checked after the queue took the job, so the job itself has to ask."""
    from clipfactory.orchestrator.gate import Blocked
    from clipfactory.orchestrator.pipeline import Pipeline
    fk.allow(factory)
    use = factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"]
    factory.run(use)
    no_render(monkeypatch, factory)
    fk.FakeTools.calls = []
    job = factory.store.claim("test", ("source",))
    with pytest.raises(Blocked):
        Pipeline(factory.cfg, factory.store, factory.artifacts, factory.events, tools=fk.FakeTools(factory.cfg, store=factory.store), gate=factory.gate).execute(job)
    assert fk.FakeTools.calls == []


# ---------------------------------------------------------------- a refused file leaves a trace
def test_a_refused_file_stays_on_the_list_until_it_comes_in(factory, talk):
    r = factory.add(talk, creator_id="c1", grant_id="g1", title="My talk")
    assert not r["ok"]
    factory.add(talk, creator_id="c1", grant_id="g1", title="My talk")          # twice the same: one line, one event
    (row,) = factory.status()["data"]["refused_adds"]
    assert row["file"] == str(talk) and row["blocked_by"] == r["blocked_by"] and row["can_retry"]
    (event,) = factory.events.tail(kinds=["ingest.refused"])
    assert event.data["file"] == "talk.mp4" and str(talk.parent) not in json.dumps(event.data)
    assert factory.status(row["id"])["state"] == "refused" and factory.retry(row["id"])["ok"] is False
    fk.allow(factory)
    again = factory.retry(row["id"])
    assert again["state"] == "added" and again["data"]["title"] == "My talk"
    assert factory.status()["data"]["refused_adds"] == []


def test_paid_work_without_a_campaign_and_a_missing_file_are_kept_too(factory, talk, tmp_path):
    fk.allow(factory)
    factory.add(talk, creator_id="c1", grant_id="g1", paid=True)
    factory.add(tmp_path / "gone.mp4", creator_id="c1", grant_id="g1")
    rows = factory.status()["data"]["refused_adds"]
    assert [os.path.basename(r["file"]) for r in rows] == ["talk.mp4", "gone.mp4"]
    assert factory.retry(rows[0]["id"])["ok"] is False                          # it asks for paid work again, not quietly for free work
    assert factory.dismiss(rows[0]["id"])["ok"] and factory.dismiss(rows[1]["id"])["ok"] and factory.dismiss("add_none")["state"] == "not_found"
    assert factory.status()["data"]["refused_adds"] == [] and len(factory.events.tail(kinds=["ingest.refused"])) == 2


def test_a_file_refused_for_its_folder_cannot_come_in_by_trying_again(factory, talk):
    fk.allow(factory)
    some_id = factory.note_refused(talk, [blocker("file", "not a hand-over folder", "Move it.")])
    assert factory.retry(some_id)["state"] == "needs_person" and not factory.status()["data"]["sources"]
    factory.add(talk, creator_id="c1", grant_id="g1")                            # a person may
    assert factory.status()["data"]["refused_adds"] == []


def test_the_list_has_an_end(factory, tmp_path):
    for i in range(60):
        factory.add(tmp_path / f"{i}.mp4", creator_id="c1", grant_id="g1")
    assert len(factory.store.get_setting("adds.refused")) == 50


# ---------------------------------------------------------------- looking without the lock
def test_looking_never_takes_the_workers_lock(factory, monkeypatch):
    monkeypatch.setattr("clipfactory.orchestrator.worker.fcntl.flock", lambda *_: pytest.fail("a look took the lock"))
    d = alive.run_dir(factory.cfg)
    d.mkdir(parents=True, exist_ok=True)
    (d / "worker.lock").touch()
    assert factory.status()["data"]["worker"] == {"running": False}
    factory.doctor()


def test_a_worker_can_always_start_while_pages_look(factory):
    """Before, a look held the lock for a moment, and a worker that started then gave up."""
    import threading
    stop, d = threading.Event(), alive.run_dir(factory.cfg)
    d.mkdir(parents=True, exist_ok=True)
    (d / "worker.lock").touch()

    def look():
        while not stop.is_set():
            alive.is_running(factory.cfg)
    t = threading.Thread(target=look)
    t.start()
    try:
        for _ in range(300):
            fd = lock(factory.cfg)
            assert fd is not None
            os.close(fd)
    finally:
        stop.set()
        t.join()


@pytest.mark.parametrize(("note", "running"), [
    (lambda: {"pid": os.getpid(), "at": time.time(), "doing": [], "waiting": None}, True), (lambda: {"pid": 2**22 + 5, "at": time.time(), "doing": [], "waiting": None}, False),
    (lambda: {"pid": os.getpid(), "at": time.time() - 3600, "doing": [], "waiting": None}, False), (lambda: {"pid": -1, "at": time.time()}, False), (lambda: ["?"], False), (lambda: {}, False)])
def test_what_counts_as_a_worker(factory, note, running):
    d = alive.run_dir(factory.cfg)
    d.mkdir(parents=True, exist_ok=True)
    (d / "worker.json").write_text(json.dumps(note()))
    assert alive.is_running(factory.cfg) is running
    assert factory.status()["data"]["worker"]["running"] is running


# ---------------------------------------------------------------- what a person said, in full
def test_the_decision_shows_reasons_note_and_time(factory, talk):
    fk.allow(factory)
    factory.authority.set_passphrase("Test Person", PHRASE)
    factory.run(factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"], clips=1)
    drain(factory)
    (c,) = factory.store.list(Clip)
    factory.decide(c.id, "reject", credential=PHRASE, reasons=["audio", "framing"], note="too close", seconds=12)
    d = factory.review(c.id)["data"]["decision"]
    assert (d["reasons"], d["note"], d["seconds"]) == (["audio", "framing"], "too close", 12)


# ---------------------------------------------------------------- the blind test
def test_the_pack_needs_enough_clips_a_person_and_is_dealt_once(factory, talk, monkeypatch):
    from clipfactory.analytics import validation as v
    fk.allow(factory)
    factory.authority.set_passphrase("Test Person", PHRASE)
    factory.run(factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"], clips=4)
    drain(factory)
    clips = factory.store.list(Clip, order="id")
    assert len(clips) >= 3
    for c in clips[1:]:                                                          # the stand-in tools choose everything by the simple rule
        factory.store.put(factory.store.get(Candidate, c.candidate_id).model_copy(update={"method": "deterministic"}))
    assert factory.rating_pack(credential=None)["state"] == "needs_person"
    short = factory.rating_pack(credential=PHRASE)
    assert short["state"] == "not_enough" and f"{100 - len(clips) + 1} more clips chosen by the factory" in short["blocked_by"][0]["why"] and not factory.rating_folder.exists()
    monkeypatch.setattr(v, "CLIPS", len(clips) - 1)
    monkeypatch.setattr(v, "BASELINE", 1)
    r = factory.rating_pack(credential=PHRASE)
    assert r["ok"] and r["data"] == {"clips": len(clips), "recordings": 1}
    key = json.loads((factory.rating_folder / "key.json").read_text())["clips"]
    assert sorted(k["clip_id"] for k in key.values()) == [c.id for c in clips] and [k["method"] for k in key.values()].count("windows") == 1
    assert len(list((factory.rating_folder / "clips").iterdir())) == len(clips) and (factory.rating_folder.parent / "e1_ratings.csv").is_file()
    assert factory.rating_pack(credential=PHRASE)["state"] == "changed"


def test_what_a_person_changed_is_not_the_factorys_own_work(factory, talk):
    fk.allow(factory)
    factory.run(factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"], clips=2)
    drain(factory)
    a, b = factory.store.list(Clip, order="id")
    factory.revise(a.id, {"seed": 3})
    drain(factory)
    assert [i.clip_id for group in factory.rating_pool().values() for i in group] == [b.id]
