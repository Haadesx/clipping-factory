import json
import os
import shutil
import subprocess
import time

import orch_fakes as fk
import pytest

from clipfactory.core.models import Campaign, Source, SourceUse
from clipfactory.orchestrator.ingest import Ingest, StillChanging
from clipfactory.orchestrator.records import Provenance
from clipfactory.orchestrator.watch import scan


def quarantine_is_empty(f):
    return not list((f.cfg.paths.data_dir / "quarantine").glob("*"))


def test_add(factory, talk):
    fk.allow(factory)
    before = talk.stat()
    r = factory.add(talk, creator_id="c1", grant_id="g1", niche="podcast")
    assert (r["ok"], r["state"], r["blocked_by"]) == (True, "added", [])
    assert r["next"] == [f"clipfactory run {r['data']['use_id']}"]
    s = factory.store.get(Source, r["data"]["source_id"])
    assert (s.width, s.height, s.has_audio, s.niche, s.acquisition_method) == (640, 360, True, "podcast", "self_made")
    assert factory.artifacts.get(s.sha256, verify=True) and s.path == str(factory.artifacts.get(s.sha256))
    assert talk.stat() == before                         # the original is left alone
    assert quarantine_is_empty(factory)
    chain = Provenance(factory.store).chain
    assert chain.verify() == [] and chain.repo.all()[0].payload["grant"] == "g1"
    again = factory.add(talk, creator_id="c1", grant_id="g1")
    assert (again["state"], again["data"]["use_id"]) == ("already_added", r["data"]["use_id"])
    assert len(chain.repo.all()) == 1


def test_a_renamed_copy_is_the_same_file(factory, talk, tmp_path):
    fk.allow(factory)
    a = factory.add(talk, creator_id="c1", grant_id="g1")
    copy = shutil.copy(talk, tmp_path / "other name.mp4")
    b = factory.add(copy, creator_id="c1", grant_id="g1")
    assert b["state"] == "already_added" and a["data"]["use_id"] == b["data"]["use_id"]


def test_one_file_two_campaigns(factory, talk):
    fk.allow(factory)
    factory.store.put(Campaign(id="k1", name="K", marketplace="m", status="active", budget_remaining_micros=10 ** 9, operator_accepted_terms=True, allows_ai_editing=True, allows_automation=True))
    a = factory.add(talk, creator_id="c1", grant_id="g1")
    b = factory.add(talk, creator_id="c1", grant_id="g1", campaign_id="k1", paid=True)
    assert b["ok"], b
    assert a["data"]["source_id"] == b["data"]["source_id"] and a["data"]["use_id"] != b["data"]["use_id"]


@pytest.mark.parametrize(("kw", "what"), [
    ({"creator_id": "nobody"}, "creator nobody"), ({"grant_id": "g9"}, "permission g9"), ({"campaign_id": "k9"}, "campaign k9"), ({"grant_id": "g2"}, "permission g2"),
    ({"paid": True}, "campaign")])
def test_refusals_copy_nothing(factory, talk, kw, what):
    fk.allow(factory, fk.grant(), fk.grant("g2", creator_id="c2"))
    r = factory.add(talk, **({"creator_id": "c1", "grant_id": "g1"} | kw))
    assert not r["ok"] and r["blocked_by"][0]["what"] == what
    assert all(b["why"] and b["fix"] and b["who"] for b in r["blocked_by"])
    assert factory.store.list(Source) == [] and quarantine_is_empty(factory)


@pytest.mark.parametrize("change", [{"permission": "unclear"}, {"permission": "prohibited"}, {"permission": "noncommercial_only"}, {"expires_on": "2026-01-01"}])
def test_no_grant_no_work(factory, talk, change):
    fk.allow(factory, fk.licence(**change))
    r = factory.add(talk, creator_id="c1", grant_id="g1")
    assert r["state"] == "blocked" and "permission g1" in r["blocked_by"][0]["what"]
    assert factory.store.list(Source) == []


def test_unconfirmed_permission_waits_for_a_person(factory, talk):
    fk.allow(factory, confirmed=False)
    r = factory.add(talk, creator_id="c1", grant_id="g1")
    assert r["state"] == "blocked" and "No person has confirmed" in r["blocked_by"][0]["why"]


@pytest.mark.parametrize(("name", "why"), [("empty", "0 bytes"), ("garbage", "damaged"), ("head", "damaged"), ("half", "stops after"), ("sound", "no picture"), ("playlist", "not accepted|damaged")])
def test_bad_files_are_quarantined(factory, talk, tmp_path, name, why):
    fk.allow(factory)
    whole, bad = talk.read_bytes(), tmp_path / f"{name}.mp4"
    if name == "sound":
        fk.video(bad, 5, picture=False)
    else:
        bad.write_bytes({"empty": b"", "garbage": os.urandom(5000), "head": whole[:3000], "half": whole[:len(whole) // 2],
                         "playlist": b"#EXTM3U\n#EXT-X-VERSION:3\n#EXTINF:1,\n/etc/passwd\n"}[name])
    r = factory.add(bad, creator_id="c1", grant_id="g1")
    assert r["state"] == "quarantined"
    import re
    assert re.search(why, r["blocked_by"][0]["why"]) and r["blocked_by"][0]["fix"]
    qid = r["data"]["id"]
    assert factory.status(qid)["state"] == "quarantined"
    assert [q["id"] for q in factory.status()["data"]["quarantined"]] == [qid]
    assert factory.store.list(Source) == [] and bad.exists()
    assert [p.name for p in (factory.cfg.paths.data_dir / "quarantine" / qid).iterdir()] == ["why.json"]
    bad.write_bytes(whole)                               # mended
    assert factory.retry(qid)["state"] == "added"
    assert quarantine_is_empty(factory)


def test_rare_key_frames_are_not_a_cut_off_file(factory, tmp_path):
    """One key frame in 40 seconds: the media module stops looking for the end too early there."""
    fk.allow(factory)
    f = tmp_path / "rare.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=40", "-c:v", "libx264", "-preset", "ultrafast", "-g", "2000", "-sc_threshold", "0", "-pix_fmt", "yuv420p", str(f)], check=True)
    assert factory.add(f, creator_id="c1", grant_id="g1")["state"] == "added"


def test_a_file_that_is_still_growing(factory, talk, monkeypatch):
    fk.allow(factory)
    real = shutil.copyfile

    def grow(a, b):
        real(a, b)
        os.utime(a, ns=(1, time.time_ns()))
    monkeypatch.setattr("clipfactory.orchestrator.ingest.shutil.copyfile", grow)
    r = factory.add(talk, creator_id="c1", grant_id="g1")
    assert (r["ok"], r["state"]) == (False, "busy")
    assert quarantine_is_empty(factory)
    i = Ingest(factory.cfg, factory.store, factory.artifacts, factory.events, factory.gate)
    with pytest.raises(StillChanging):
        i.finish(i.ticket(talk, creator_id="c1", grant_id="g1"))


def test_the_same_video_for_another_creator_is_refused(factory, talk):
    fk.allow(factory, fk.grant(), fk.grant("g2", creator_id="c2"))
    factory.add(talk, creator_id="c1", grant_id="g1")
    r = factory.add(talk, creator_id="c2", grant_id="g2")
    assert r["state"] == "blocked" and "already registered" in r["blocked_by"][0]["why"]


def test_watch_folder(tmp_path, talk, clock):
    from clipfactory.service import Factory
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    cfg = fk.config(tmp_path / "data", pipeline={"settle_s": 5, "watch": [{"path": str(inbox), "creator_id": "c1", "grant_id": "g1", "run": True}]})
    with Factory(cfg) as f:
        look = lambda: scan(f.cfg, f.store, f.artifacts, f.events)  # noqa: E731
        shutil.copy(talk, inbox / "a.mp4")
        (inbox / "notes.txt").write_text("not a video")
        (inbox / ".hidden.mp4").write_bytes(b"x")
        assert look() == []                              # just written: maybe still being copied
        os.utime(inbox / "a.mp4", (time.time() - 60, time.time() - 60))
        assert look() == [] and look() == []             # no permission yet; said once
        said = f.store.conn.execute("SELECT json FROM events WHERE kind='watch.blocked'").fetchall()
        assert len(said) == 1 and "g1" in json.loads(said[0][0])["blocked_by"][-1]["why"]
        fk.allow(f)
        jobs = look()
        assert len(jobs) == 1 and look() == []           # added once
        assert f.store.job(jobs[0]).payload["method"] == "self_made" and f.store.job(jobs[0]).payload["then_run"]["clips"] == 3
        (inbox / "a.mp4").unlink()
        look()
        shutil.copy(talk, inbox / "a.mp4")
        os.utime(inbox / "a.mp4", (time.time() - 30, time.time() - 30))
        assert len(look()) <= 1


def test_worker_takes_a_watched_file_all_the_way(rig, talk, tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    r = rig(pipeline={"settle_s": 0.0, "watch": [{"path": str(inbox), "creator_id": "c1", "grant_id": "g1", "run": True}]})
    shutil.copy(talk, inbox / "b.mp4")
    from orch_fakes import until

    from clipfactory.core.models import Clip, ClipState
    w = r.worker("", "--forever")
    until(lambda: len(r.f.store.list(Clip, state=ClipState.AWAITING_APPROVAL)) == 3, 90, "three clips")
    w.terminate()
    w.wait(20)
    assert (inbox / "b.mp4").exists() and len(r.f.store.list(SourceUse)) == 1
