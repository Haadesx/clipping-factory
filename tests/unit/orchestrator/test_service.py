"""The contract every other surface builds on."""
import json

import orch_fakes as fk
import pytest
from test_gate import WORDS, drain

from clipfactory.core.models import Campaign, Clip, ClipState
from clipfactory.orchestrator.reports import KINDS


def shape(r):
    assert set(r) == {"ok", "state", "data", "blocked_by", "next"}, r
    assert isinstance(r["ok"], bool) and isinstance(r["state"], str) and isinstance(r["data"], dict)
    for b in r["blocked_by"]:
        assert {"what", "why", "fix", "who"} <= set(b) and all(isinstance(v, str) and v for v in b.values()), b
    assert all(n.startswith(("clipfactory ", "Watch ")) for n in r["next"])
    json.dumps(r, allow_nan=False)
    return r


@pytest.fixture
def made(factory, talk):
    fk.allow(factory)
    use_id = factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"]
    job_id = factory.run(use_id, clips=2)["data"]["job_id"]
    drain(factory)
    return factory, use_id, job_id, factory.store.list(Clip, order="id")


def test_every_answer_has_one_shape(made, tmp_path):
    f, use_id, job_id, (one, two) = made
    bad = tmp_path / "x.json"
    bad.write_text("{}")
    for r in (f.status(), f.status(use_id), f.status(job_id), f.status(one.id), f.status("nope"), f.status(one.source_id), f.review(), f.review(one.id), f.review("nope"),
              f.run(use_id), f.run("nope"), f.run(use_id, style="nope"), f.run(use_id, clips=0), f.retry("nope"), f.retry(one.id), f.cancel(use_id), f.cancel("nope"), f.pause("all"), f.pause("nope"),
              f.resume("all"), f.decide(one.id, "approve"), f.revise(one.id, {}), f.revise(one.id, {"colour": 1}), f.revise("nope", {"style": "auto"}), f.doctor(), f.opportunities(),
              f.report("nope"), *(f.report(k) for k in KINDS), f.add(tmp_path / "missing.mp4", creator_id="c1", grant_id="g1"), f.import_records(bad), f.import_records(tmp_path / "none.json"),
              f.accept_terms("k1", credential=None), f.confirm_grants(["g1"], credential=None, note="x"), f.accept_exception("r", "g1", credential=None, reason="x")):
        shape(r)
    assert f.run("nope")["state"] == "not_found"


def test_run_answers_with_a_job_and_the_same_job(factory, talk):
    fk.allow(factory)
    use_id = factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"]
    a, b = factory.run(use_id), factory.run(use_id)
    assert a["data"]["job_id"] == b["data"]["job_id"] and a["state"] == "queued"
    assert a["blocked_by"][0]["what"] == "worker"        # nobody is working: say so at once
    assert factory.status(a["data"]["job_id"])["state"] == "queued"
    assert factory.run(use_id, clips=5)["data"]["job_id"] != a["data"]["job_id"]


def test_status_after_the_work(made):
    f, use_id, job_id, clips = made
    r = f.status(job_id)
    assert r["state"] == "done" and len(r["data"]["clips"]) == 2 and r["next"] == ["clipfactory review"]
    for c in r["data"]["clips"]:
        assert fk.Path(c["watch"]).is_file() and c["seconds"] > 10
    assert f.status(use_id)["data"]["clips"][0]["clip_id"] in {c.id for c in clips}
    assert f.status()["data"]["clips"] == {"awaiting_approval": 2}
    q = f.review()["data"]["to_decide"]
    assert len(q) == 2 and q[0]["verdict"] == "pass"
    one = f.review(clips[0].id)["data"]
    assert one["quality"]["render_sha256"] == one["render_sha256"] and one["packages"][0]["platform"] == "youtube" and one["words"]


def test_more_clips_keep_the_first_ones(made):
    f, use_id, _, clips = made
    f.run(use_id, clips=3)
    drain(f)
    now = f.store.list(Clip)
    assert len(now) == 3 and {c.id for c in clips} < {c.id for c in now}


def test_revise(made):
    f, use_id, _, (one, _) = made
    renders = fk.FakeTools.calls.count
    start = f.status(one.id)["data"]["from"][0]
    assert f.revise(one.id, {"start": 50, "end": 40})["state"] == "usage"
    assert f.revise(one.id, {"start": 0, "end": 4000})["state"] == "usage"
    assert f.revise(one.id, {"style": "nope"})["state"] == "usage"
    before = renders("analyse")
    r = f.revise(one.id, {"style": "documentary_subtle", "start": start + 1, "words": {"mistake": "blunder"}, "hook": "Nobody says this"})
    assert r["ok"] and f.store.get(Clip, one.id).state is ClipState.PLANNED
    assert ("clip", "awaiting_approval") in drain(f)
    assert renders("analyse") == before                  # the source is not understood again
    now = f.store.get(Clip, one.id)
    from clipfactory.core.models import EditPlan
    plan = f.store.get(EditPlan, now.plan_id)
    text = " ".join(w.text for p in plan.captions for ln in p.lines for w in ln)
    assert plan.style == "documentary_subtle" and now.render_sha256 != one.render_sha256
    assert "mistake" not in text
    f.revise(one.id, {"seed": 3})                        # earlier corrections stay
    drain(f)
    plan = f.store.get(EditPlan, f.store.get(Clip, one.id).plan_id)
    assert plan.style == "documentary_subtle" and "mistake" not in " ".join(w.text for p in plan.captions for ln in p.lines for w in ln)


def test_retry_upgrades_a_poor_result(factory, talk, monkeypatch):
    fk.allow(factory)
    use_id = factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"]
    factory.run(use_id, clips=1, selector="windows")
    real = fk.FakeTools.qa
    monkeypatch.setattr(fk.FakeTools, "qa", lambda self, *a: (real(self, *a)[0], "the judge was away"))
    drain(factory)
    clip = factory.store.list(Clip)[0]
    assert factory.status(clip.id)["data"]["jobs"][0]["degraded"] == ["the judge was away"]
    monkeypatch.setattr(fk.FakeTools, "qa", real)
    r = factory.retry(clip.id)
    assert r["ok"] and "the judge was away" in r["data"]["why"]
    drain(factory)
    assert factory.store.stage_runs(stage="qa", degraded=True) == []
    assert factory.retry(clip.id)["state"] == "nothing_to_do"
    assert factory.store.get(Clip, clip.id).state is ClipState.AWAITING_APPROVAL


def test_a_failed_quality_check_holds_the_clip_and_a_better_one_lets_it_go(factory, talk, monkeypatch):
    from clipfactory.core.models import Check
    fk.allow(factory)
    use_id = factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"]
    factory.run(use_id, clips=1)
    real = fk.FakeTools.qa

    def bad(self, *a):
        q = real(self, *a)[0]
        return q.model_copy(update={"verdict": "revise", "checks": [Check(name="hook", status="fail")]}), "poor judge"
    monkeypatch.setattr(fk.FakeTools, "qa", bad)
    drain(factory)
    clip = factory.store.list(Clip)[0]
    assert clip.state is ClipState.QA_FAILED and factory.store.jobs(kind="package") == []
    assert factory.review()["data"]["held_by_quality_check"][0]["clip_id"] == clip.id
    assert "revise" in factory.review(clip.id)["next"][0]
    monkeypatch.setattr(fk.FakeTools, "qa", real)
    factory.retry(clip.id)
    drain(factory)
    assert factory.store.get(Clip, clip.id).state is ClipState.AWAITING_APPROVAL


def test_same_recording_in_another_file(factory, talk, tmp_path, monkeypatch):
    """Other bytes, same sound and picture: found after analysis, before any clip is made twice."""
    from clipfactory.media.audio import SR, Pcm
    from clipfactory.media.fingerprint import VIDEO_TAG, _pack, audio_fingerprint
    np = pytest.importorskip("numpy")
    x = np.convolve(np.random.default_rng(1).normal(0, 0.2, SR * 150), np.ones(4) / 4, "same").astype(np.float32)
    sound = audio_fingerprint(Pcm.from_array(x, tmp_path / "x.s16"))
    picture = _pack(VIDEO_TAG, np.random.default_rng(2).integers(1, 2 ** 62, 150).astype("<u8"))
    real = fk.FakeTools.analyse
    monkeypatch.setattr(fk.FakeTools, "analyse", lambda self, *a: (real(self, *a)[0], {"missing": None, "audio_fingerprint": sound, "video_hash": picture}))
    fk.allow(factory)
    one = factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"]
    other = tmp_path / "copy.mp4"
    other.write_bytes(talk.read_bytes() + b"\0" * 8)
    two = factory.add(other, creator_id="c1", grant_id="g1")["data"]["use_id"]
    assert one != two
    factory.run(one, clips=1)
    drain(factory)
    factory.run(two, clips=1)
    assert drain(factory) == [("source", "blocked")]
    r = factory.status(two)
    assert r["blocked_by"][0]["what"] == "duplicate" and one in r["blocked_by"][0]["fix"]
    assert factory.retry(two)["ok"]                      # "use this copy anyway"
    assert ("clip", "awaiting_approval") in drain(factory)


def test_import(factory, tmp_path):
    f = tmp_path / "r.json"
    f.write_text(json.dumps({"creators": [{"id": "c1", "name": "C"}], "grants": [{"id": "g1", "creator_id": "c1", "permission": "owned", "human_confirmed": True}, {"id": "g2", "creator_id": "zz", "permission": "owned"}]}))
    r = shape(factory.import_records(f))
    assert r["state"] == "partly_imported" and r["data"]["to_confirm"] == ["g1"] and "zz" in r["blocked_by"][0]["why"]
    assert not factory.gate.registry.repo.get_grant("g1").human_confirmed   # a file cannot confirm itself
    c = tmp_path / "c.json"
    c.write_text(json.dumps({"campaigns": [{"id": "k1", "name": "K", "marketplace": "m", "operator_accepted_terms": True, "rate_per_1k_micros": 1_000_000}]}))
    assert factory.import_records(c)["ok"] and not factory.store.get(Campaign, "k1").operator_accepted_terms
    factory.authority.set_passphrase("Ada", WORDS)
    assert factory.accept_terms("k1", credential=WORDS)["ok"] and factory.store.get(Campaign, "k1").operator_accepted_terms


def test_real_campaign_data_can_be_ranked(factory):
    from clipfactory.editing.styles import root
    r = shape(factory.import_records(root() / "data" / "campaigns.json"))
    assert r["data"]["campaigns"] > 3
    ranked = shape(factory.opportunities())["data"]["campaigns"]
    assert [c["rank"] for c in ranked] == list(range(1, len(ranked) + 1)) and all(c["explanation"] for c in ranked)
    assert not [c for c in ranked if c["status"] == "ready"]   # no permission is on file, so nothing is


def test_reports(made):
    f, *_ = made
    assert f.report("quality")["data"]["share_that_reaches_a_person"] == 1.0
    assert f.report("throughput")["data"]["stages"]["render"]["times"] == 2
    assert f.report("rights")["data"]["provenance_problems"] == []
    assert f.report("money")["data"]["has_income"] is False
    c = f.report("costs")["data"]
    assert c["electricity_micros"] is None and "pipeline.watts" in c["note"]


def test_a_look_that_cannot_show_the_moment_gives_way(factory, talk, monkeypatch):
    from clipfactory.core.models import EditPlan
    from clipfactory.editing import PlanError
    from clipfactory.editing.validate import Problem
    from clipfactory.orchestrator.pipeline import Fatal
    fk.allow(factory)
    use_id = factory.add(talk, creator_id="c1", grant_id="g1", niche="gaming")["data"]["use_id"]
    real, refuse = fk.FakeTools.plan, {"gaming_stack"}

    def plan(self, candidate, words, analysis, source, use, style, *a):
        if style in refuse:
            raise PlanError([Problem(level="error", code="unreadable", detail="too fast")])
        return real(self, candidate, words, analysis, source, use, style, *a)
    monkeypatch.setattr(fk.FakeTools, "plan", plan)
    job_id = factory.run(use_id, clips=1)["data"]["job_id"]
    drain(factory)
    clip = factory.store.list(Clip)[0]
    assert factory.store.get(EditPlan, clip.plan_id).style == "podcast_clean"

    refuse |= {"podcast_clean", "documentary_subtle", "kinetic_bold"}
    factory.revise(clip.id, {"seed": 2})
    with pytest.raises(Fatal, match="gaming_stack.*kinetic_bold") as e:
        drain(factory)
    job = factory.store.jobs(kind="clip", state="running")[0]
    factory.store.fail_job(job, str(e.value), retry=False)
    r = factory.status(clip.id)
    assert "clipfactory revise" in r["blocked_by"][0]["fix"]  # trying the same again would not help
    assert factory.status(job_id)["data"]["clips"]
