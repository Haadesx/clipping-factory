"""The factory's own repairs, a person's changes, and what happens after an approval."""
import json

import orch_fakes as fk
import pytest
from test_gate import WORDS, drain
from test_service import shape

from clipfactory.core.models import Candidate, Check, Clip, ClipState, EditPlan, Preference
from clipfactory.distribution import review
from clipfactory.orchestrator import revise as ed
from clipfactory.qa.limits import fix


def check(name, do, *, hard=True, status="fail", **args):
    f = fix(do, "Do it.", **args) if do else None
    return Check(name=name, status=status, hard=hard, action=f.action if f else None, fix=f.words if f else None)


CAND = Candidate(id="c", source_id="s", start=20, end=50, hook_start=21, hook_end=23)


@pytest.mark.parametrize("made,changes", [
    (check("captions.timing", "shift_captions", by_ms=140), {"tweaks": {"caption_shift_ms": 140}}),
    (check("captions.contrast", "restyle", out_t=3.0), {"tweaks": {"caption_bed": 1}}),
    (check("captions.speed", "recaption", max_cps=24, hard=False), {"tweaks": {"calm": True}}),
    (check("captions.over_text", "move_text", group="caption", out_t=3.0), {"tweaks": {"caption_y": 0.05}}),
    (check("framing.content_cut", "reframe", content_fit="contain"), {"tweaks": {"loose": True}}),
    (check("technical.sharpness", "rerender", quality="higher"), {"tweaks": {"quality": 3}}),
    (check("narrative.removed_words", "keep_words", src_start=30.0, src_end=31.0), {"tweaks": {"keep": [[30.0, 31.0]]}}),
    (check("narrative.end", "rebound", end_s=52.4), {"end": 52.4}),
    (check("narrative.opening", "rebound", start_s=14.0), {"start": 14.0}),
])
def test_each_thing_the_check_can_ask_for(made, changes):
    report = fk.QAReport(clip_id="c", render_sha256="0" * 64, scorer="t", checks=[made], score=50, verdict="revise")
    got, why = ed.repairs(report, CAND, {"tweaks": {}})
    assert json.loads(json.dumps(got)) == changes and why is None


@pytest.mark.parametrize("made", [
    check("technical.format", "rerender"), check("integrity.flags", "ask_operator"), check("captions.text", "recaption"), check("x", None),
    check("narrative.context", "rebound", start_s=2.0),  # that far away is another clip
    check("captions.over_face", "move_text", group="title"), check("captions.safe_area", "move_text", group="caption")])
def test_what_code_cannot_repair_stops_the_whole_repair(made):
    good = check("captions.contrast", "restyle")
    report = fk.QAReport(clip_id="c", render_sha256="0" * 64, scorer="t", checks=[good, made], score=50, verdict="revise")
    got, why = ed.repairs(report, CAND, {"tweaks": {}})
    assert got == {} and made.name in why


def test_a_repair_goes_only_so_far():
    report = fk.QAReport(clip_id="c", render_sha256="0" * 64, scorer="t", checks=[check("captions.contrast", "restyle")], score=50, verdict="revise")
    assert ed.repairs(report, CAND, {"tweaks": {"caption_bed": 3}})[0] == {}


@pytest.fixture
def judged(factory, talk, monkeypatch):
    """A clip whose quality is what the test says about its plan."""
    fk.allow(factory)
    real = fk.FakeTools.qa

    def start(judge):
        def qa(self, clip, render, plan, *a):
            verdict, score, *checks = judge(plan)
            return real(self, clip, render, plan, *a)[0].model_copy(update={"verdict": verdict, "score": score, "checks": checks or [Check(name="fine", status="pass")]}), None
        monkeypatch.setattr(fk.FakeTools, "qa", qa)
        factory.run(factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"], clips=1)
        drain(factory)
        return factory.store.list(Clip)[0]
    return start


def test_one_repair_is_enough(factory, judged):
    clip = judged(lambda p: ("pass", 90) if p.tweaks.get("caption_bed") else ("revise", 60, check("captions.contrast", "restyle")))
    rows = ed.history(factory.store, clip.id)
    assert clip.state is ClipState.AWAITING_APPROVAL and [r["verdict"] for r in rows] == ["revise", "pass"]
    assert rows[1]["changes"] == {"tweaks": {"caption_bed": 1}} and rows[1]["by"] == "factory" and rows[1]["render_sha256"] == clip.render_sha256 != rows[0]["render_sha256"]
    assert factory.store.get(EditPlan, clip.plan_id).tweaks == {"caption_bed": 1}
    assert [e["verdict"] for e in shape(factory.review(clip.id))["data"]["edits"]] == ["revise", "pass"]
    assert shape(factory.status(clip.id))["data"]["watch"]


def test_never_more_than_two_and_the_best_one_stays(factory, judged):
    scores = {0: 60, 1: 70, 2: 40}
    clip = judged(lambda p: ("revise", scores[p.tweaks.get("caption_bed", 0)], check("captions.contrast", "restyle")))
    rows = ed.history(factory.store, clip.id)
    assert clip.state is ClipState.QA_FAILED and [r["score"] for r in rows] == [60, 70, 40]
    assert clip.render_sha256 == rows[1]["render_sha256"] and factory.store.get(EditPlan, clip.plan_id).tweaks == {"caption_bed": 1}
    made = fk.FakeTools.calls.count
    before = made("analyse")
    factory.store.enqueue("clip", {"clip_id": clip.id, "use_id": clip.use_id})      # the same job again finds everything done
    drain(factory)
    assert len(ed.history(factory.store, clip.id)) == 3 and made("analyse") == before
    assert factory.store.get(Clip, clip.id).render_sha256 == clip.render_sha256


def test_a_new_edge_makes_a_new_candidate_and_keeps_the_old(factory, judged):
    start = {}

    def judge(p):
        a = p.cuts[0].start
        start.setdefault("first", a)
        return ("pass", 90) if a < start["first"] - 1 else ("revise", 50, check("narrative.opening", "rebound", start_s=max(0.0, a - 3)))
    clip = judged(judge)
    rows = ed.history(factory.store, clip.id)
    assert clip.state is ClipState.AWAITING_APPROVAL and rows[0]["candidate_id"] != rows[1]["candidate_id"] == clip.candidate_id
    old, new = (factory.store.get(Candidate, r["candidate_id"]) for r in rows)
    assert new.start == pytest.approx(rows[1]["changes"]["start"]) and new.end == old.end


def test_an_edit_that_cannot_be_made_gives_way_to_the_earlier_one(factory, judged, monkeypatch):
    from clipfactory.editing import PlanError
    from clipfactory.editing.validate import Problem
    real = fk.FakeTools.plan

    def plan(self, *a):
        if a[-1]:
            raise PlanError([Problem(level="error", code="unreadable", detail="no")])
        return real(self, *a)
    monkeypatch.setattr(fk.FakeTools, "plan", plan)
    clip = judged(lambda p: ("revise", 60, check("captions.contrast", "restyle")))
    rows = ed.history(factory.store, clip.id)
    assert [r["verdict"] for r in rows] == ["revise", "impossible"] and clip.state is ClipState.QA_FAILED and clip.render_sha256 == rows[0]["render_sha256"]


def test_a_person_opens_a_new_round(factory, judged):
    clip = judged(lambda p: ("pass", 95) if p.tweaks.get("caption_bed", 0) >= 1 and p.style == "podcast_clean" else ("revise", 60, check("captions.contrast", "restyle")))
    assert clip.state is ClipState.QA_FAILED and len(ed.history(factory.store, clip.id)) == 3
    shape(factory.revise(clip.id, {"style": "podcast_clean", "tweaks": {}}))
    drain(factory)
    rows = ed.history(factory.store, clip.id)
    assert factory.store.get(Clip, clip.id).state is ClipState.AWAITING_APPROVAL
    assert [r["round"] for r in rows] == [0, 0, 0, 1, 1] and rows[3]["by"] == "asked" and rows[4]["by"] == "factory"


def test_only_hard_unfixable_things_stop_and_soft_ones_do_not(factory, judged):
    clip = judged(lambda p: ("pass", 80) if p.tweaks.get("calm") else ("revise", 60, check("captions.speed", "recaption", hard=False, max_cps=24), check("technical.long_silence", "tighten", hard=False)))
    assert clip.state is ClipState.AWAITING_APPROVAL


# ---------------------------------------------------------------- a person's changes
def test_a_signed_revision_teaches_the_edges(factory, judged):
    clip = judged(lambda p: ("pass", 90))
    factory.authority.set_passphrase("Ada", WORDS)
    c = factory.store.get(Candidate, clip.candidate_id)
    r = shape(factory.revise(clip.id, {"end": c.end - 0.4, "crop_side": "left"}, credential=WORDS, reasons=["captions", "the end drags"], seconds=31))
    assert r["ok"]
    d = review.decisions(factory.store)[-1]
    assert d["outcome"] == "revise" and d["actor"] == "Ada" and d["reasons"] == ["captions", "other"] and d["note"] == "the end drags" and d["moved"] == [0.0, -0.4] and d["seconds"] == 31
    drain(factory)
    assert factory.store.get(EditPlan, factory.store.get(Clip, clip.id).plan_id).tweaks == {"crop_side": "left"}
    out = shape(factory.report("learning"))["data"]
    assert out["edges"]["trims"] == 1 and "needed" in out["edges"]["why"] and out["weights"]["accepted"] is False
    assert factory.revise(clip.id, {"crop_side": "up"})["state"] == "usage"
    assert factory.revise(clip.id, {"tweaks": {"caption_y": 9}})["state"] == "usage"
    assert factory.revise(clip.id, {"seed": 4}, credential="wrong words here")["state"] == "needs_person"


# ---------------------------------------------------------------- after the approval
@pytest.fixture
def approved(factory, judged):
    clip = judged(lambda p: ("pass", 90))
    factory.authority.set_passphrase("Ada", WORDS)
    r = shape(factory.decide(clip.id, "approve", credential=WORDS, seconds=12))
    assert r["ok"]
    return factory.store.get(Clip, clip.id), r


def test_an_approval_covers_the_text_and_makes_the_folder(factory, approved):
    clip, r = approved
    row = factory.store.approval(clip.id)
    assert row.seconds == 12 and set(row.text_hashes) == {"youtube"}
    out = r["data"]["exports"][0]
    if not out["ok"]:                                    # the fake render is no video, and the gate reads the file
        assert {b["what"] for b in out["blocked_by"]} <= {"file"}, out
    assert shape(factory.export(clip.id))["data"]["exports"][0]["platform"] == "youtube"
    assert factory.export(clip.id, "tiktok")["state"] == "blocked"


def test_a_post_its_views_and_its_money(factory, approved, tmp_path):
    clip, _ = approved
    assert shape(factory.posted(clip.id, "youtube", "https://youtube.com/shorts/abcdefghijk", credential=None))["state"] == "needs_person"
    assert shape(factory.posted(clip.id, "youtube", "http://example.com/x", credential=WORDS))["state"] == "usage"
    r = shape(factory.posted(clip.id, "youtube", "https://youtube.com/shorts/abcdefghijk", credential=WORDS, privacy="public"))
    assert r["ok"] and r["data"]["remote_id"] == "abcdefghijk" and factory.store.get(Clip, clip.id).state is ClipState.PUBLISHED
    table = tmp_path / "views.csv"
    table.write_text("Video,Date,Views\nabcdefghijk,2026-12-23,120\nzzz,2026-12-23,5\n")
    fmt = {"name": "export", "platform": "youtube", "video_id": "Video", "captured_at": "Date", "views": "Views"}
    got = shape(factory.import_metrics(table, fmt))
    assert got["data"]["added"] == 1 and "zzz" in json.dumps(got["data"])
    assert factory.store.metrics(clip.id)[0].views == 120
    assert shape(factory.import_metrics(table, {"name": "x"}))["state"] == "usage"

    assert shape(factory.received("12.50", evidence="payout 7", source="youtube", credential=None, clip_id=clip.id))["state"] == "needs_person"
    first = shape(factory.received("12.50", evidence="payout 7", source="youtube", credential=WORDS, clip_id=clip.id))
    again = shape(factory.received("12.50", evidence="payout 7", source="youtube", credential=WORDS, clip_id=clip.id))
    assert first["data"]["received_micros"] == again["data"]["received_micros"] == 12_500_000 and factory.report("money")["data"]["has_income"]
    assert shape(factory.received("lots", evidence="x", source="y", credential=WORDS))["state"] == "usage"


def test_a_statement_is_compared_and_recorded_only_by_a_person(factory, tmp_path):
    table = tmp_path / "s.csv"
    table.write_text("id,amount\np1,5.00\n")
    fmt = {"provider": "acme", "payout_id": "id", "amount": "amount"}
    r = shape(factory.reconcile(table, fmt))
    assert r["state"] == "needs_attention" and r["data"]["recorded"] == [] and "acme" in r["data"]["report"]
    assert shape(factory.reconcile(table, fmt, record=True))["state"] == "needs_person"


def test_a_preference(factory, talk):
    fk.allow(factory)
    factory.run(factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"], clips=2)
    drain(factory)
    factory.authority.set_passphrase("Ada", WORDS)
    a, b = factory.store.list(Clip)
    assert shape(factory.prefer(a.id, b.id, credential=WORDS, reasons=["hook"], blind=True))["ok"]
    p = factory.store.list(Preference)[0]
    assert (p.winner, p.loser, p.rater.name, p.blind) == (a.id, b.id, "Ada", True)
    assert factory.prefer(a.id, a.id, credential=WORDS)["state"] == "usage" and factory.prefer(a.id, "nope", credential=WORDS)["state"] == "not_found"
    assert factory.report("learning")["data"]["pairs"] == 1


def test_a_rejection_without_a_code_is_still_counted(factory, judged):
    clip = judged(lambda p: ("pass", 90))
    factory.authority.set_passphrase("Ada", WORDS)
    assert factory.decide(clip.id, "reject", credential=WORDS, reasons=["selection", "it goes nowhere"])["ok"]
    row = factory.store.approval(clip.id)
    assert row.reasons == ["selection", "other"] and row.note == "it goes nowhere"


# ---------------------------------------------------------------- housekeeping
def test_a_copy_of_the_database_every_day(factory, clock):
    from clipfactory.core.db import Store
    from clipfactory.orchestrator.worker import Worker
    w = Worker(factory.cfg.model_copy(update={"pipeline": factory.cfg.pipeline.model_copy(update={"backups_kept": 2})}), store=factory.store)
    folder = factory.cfg.paths.resolved("backups")
    for _ in range(4):
        w._backup_at = 0.0
        w._back_up()
        w._backup_at = 0.0
        w._back_up()                                     # the same day: nothing
        clock.days(1)
    files = sorted(folder.glob("*.db"))
    assert [f.name[:20] for f in files] == ["clipfactory-20261225", "clipfactory-20261226"]
    with Store(files[-1]) as copy:
        assert copy.integrity_check() == [] and copy.schema_version == factory.store.schema_version


def test_each_stage_says_what_it_used(factory, judged):
    judged(lambda p: ("pass", 90))
    row = json.loads(factory.store.conn.execute("SELECT json FROM events WHERE kind='stage.done' LIMIT 1").fetchone()[0])
    assert row["cpu_s"] >= 0 and row["peak_mb"] > 20
    assert factory.report("throughput")["data"]["stages"]["render"]["peak_mb"] > 20


def test_the_same_moment_in_another_style_is_not_made_twice(factory, judged):
    clip = judged(lambda p: ("pass", 90))
    factory.run(clip.use_id, clips=1, style="kinetic_bold")
    drain(factory)
    assert [c.id for c in factory.store.list(Clip)] == [clip.id]
    factory.run(clip.use_id, clips=1, profile="square")
    drain(factory)
    assert len(factory.store.list(Clip)) == 2
