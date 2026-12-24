"""How checks become a verdict, and what models may and may not decide. No media is read here."""
from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import pytest
from build import ana, cand, face, say, src, tr, used

from clipfactory.core.db import Store
from clipfactory.core.models import (
    Campaign,
    Clip,
    ClipState,
    Creator,
    Evidence,
    PublishPackage,
    RenderResult,
    RightsGrant,
)
from clipfactory.editing import build_plan
from clipfactory.media.audio import Pcm
from clipfactory.media.fingerprint import audio_fingerprint
from clipfactory.providers.base import NoProvider
from clipfactory.providers.schemas import Judgement
from clipfactory.qa import fix_action, fixes, integrity, run_qa
from clipfactory.qa.run import QAConfig, _Run

SAFE = "You can stop paying the rent and nothing will happen to you."


@pytest.fixture
def store(tmp_path):
    st = Store(tmp_path / "t.db")
    st.migrate()
    ev = [Evidence(kind="contract", verified_on=date.today(), confidence="high", note="signed copy in the safe")]
    st.put(Creator(id="c", name="C"))
    base = {"creator_id": "c", "platforms": ["*"], "allows_editing": True, "allows_monetization": True, "allows_automation": True, "third_party_content": "none", "evidence": ev, "human_confirmed": True}
    st.put(RightsGrant(id="own", permission="owned", **base))
    st.put(RightsGrant(id="camp", permission="campaign_conditional", campaign_id="k", **base))
    st.put(RightsGrant(id="old", permission="commercial_authorized", expires_on=date.today() - timedelta(days=1), **base))
    st.put(RightsGrant(id="unread", permission="commercial_authorized", **{**base, "human_confirmed": False}))
    st.put(Campaign(id="k", name="K", marketplace="direct", creator_id="c", status="active", platforms=["youtube"], budget_remaining_micros=10**9, allows_ai_editing=True, allows_automation=True,
                    operator_accepted_terms=True, disclosure_required=True, evidence=ev, required_hashtags=["#ad"], forbidden_topics=["rent"], max_duration_s=60, deadline=date.today() + timedelta(days=30),
                    rate_per_1k_micros=1))
    st.put(src(1).model_copy(update={"path": "/nope.mp4"}))
    for c in ("c", "z"):
        st.put(cand(1, 4).model_copy(update={"id": c}))
    st.put(used())
    yield st
    st.close()


def run(after="We had tea.", llm=None, store=None, use=None, candidate=None, filled=True, clip="We walked home and the road was wet."):
    ws = say(f"{clip} {after}", start=1.0)
    n = len(clip.split())
    c = candidate or cand(ws[0].start, ws[n - 1].end)
    s = src()
    p = build_plan(c, tr(ws), ana(tracks=[face(0, 0.4)]), s, "podcast_clean", "shorts", use=use or used())
    r = RenderResult(plan_id=p.id, path="/nope.mp4", sha256="a" * 64, encoder="x", duration_s=1, width=1080, height=1920, fps=30, size_bytes=1, wall_s=1)
    out = _Run(Clip(id="clip", candidate_id="c", source_id="s", use_id="u", render_sha256="a" * 64), r, p, tr(ws), ana(), s, use or used(), QAConfig.of(None), llm, store, None)
    if filled:
        for name in out.cfg.limits.checks:
            if not name.startswith("narrative."):
                out.sheet.add(name, None, status="pass")
    return out


class Judge:
    def __init__(self, bad: bool | None, mismatch=False):
        self.bad, self.asked, self.mismatch = bad, [], mismatch

    def complete(self, task, variables, images=None):
        self.asked.append((task, variables))
        if self.bad is None:
            raise NoProvider(task, [])
        return (Judgement(complete=not self.bad, clarity=6, tension=5, payoff=2 if self.bad else 7, novelty=5, misleading_without_context=self.bad, reason="Because."),
                SimpleNamespace(model="judge-1", model_mismatch=self.mismatch))


def test_clean_clip_passes_and_names_its_scorer():
    x = run()
    x.narrative()
    rep = x._conclude()
    assert rep.verdict == "pass" and rep.score == 100 and "deterministic" in rep.scorer


def test_reversed_clip_is_revised_with_the_correction_inside():
    x = run("That's not true, of course.", clip=SAFE)
    x.narrative()
    rep = x._conclude()
    assert rep.verdict == "revise" and rep.reasons[0].startswith("narrative.context")
    act = next(a for a in fixes(rep) if a["check"] == "narrative.context")
    assert act["do"] == "rebound" and act["end_s"] > x.plan.cuts[-1].end + 1


@pytest.mark.parametrize("llm,verdict", [(None, "human_review"), (Judge(None), "human_review"), (Judge(False, mismatch=True), "human_review"), (Judge(False), "pass"), (Judge(True), "revise")])
def test_a_doubt_needs_an_answer(llm, verdict):
    x = run("But only if you are over sixty.", llm, clip=SAFE)
    x.narrative()
    rep = x._conclude()
    assert rep.verdict == verdict
    assert ("judge-1" in rep.scorer) == (verdict in ("pass", "revise"))


def test_the_model_only_sees_doubtful_clips():
    j = Judge(True)
    x = run(llm=j)
    x.narrative()
    assert not j.asked and x._conclude().verdict == "pass"


def test_a_missing_file_never_passes(tmp_path):
    x = run(filled=False)
    rep = run_qa(x.clip, x.render, x.plan, x.transcript, x.analysis, x.source, x.use, {"work_dir": tmp_path})
    assert rep.verdict in ("revise", "human_review") and {c.name for c in rep.checks} == set(x.cfg.limits.checks)
    assert next(c for c in rep.checks if c.name == "technical.same_file").status == "fail"


def test_a_broken_measurement_goes_to_a_person():
    x = run()
    del x.sheet.checks["framing.jitter"]
    x.narrative()
    x._part(lambda: 1 / 0, "framing.jitter")
    rep = x._conclude()
    assert rep.verdict == "human_review" and "ZeroDivisionError" in rep.reasons[0]


def test_many_soft_faults_do_not_pass():
    x = run()
    x.narrative()
    soft = [n for n, c in x.cfg.limits.checks.items() if not c.hard][:5]
    for n in soft:
        x.sheet.checks[n] = x.sheet.checks[n].model_copy(update={"status": "fail", "fix": '{"do": "restyle"} y'})
    assert x._conclude().verdict == "revise"


# ---------------------------------------------------------------- records
def records(store, use, **kw):
    x = run(store=store, use=use, filled=False, **kw)
    x.records()
    return x


@pytest.mark.parametrize("grant,status,drop", [("own", "pass", False), ("old", "fail", True), ("unread", "skip", False), ("missing", "skip", False)])
def test_permission_is_asked_again(store, grant, status, drop):
    x = records(store, used(grant_id=grant))
    c = x.sheet.checks["integrity.rights"]
    assert (c.status, x.drop) == (status, drop), c


def test_no_use_and_no_store():
    x = run(filled=False)
    x.records()
    assert x.sheet.checks["integrity.rights"].status == "skip"      # nobody to ask is not a yes
    x = run(filled=False)
    x.use = None
    x.records()
    assert x.sheet.checks["integrity.rights"].status == "fail"


def test_campaign_rules(store):
    x = records(store, used(grant_id="camp", campaign_id="k"), clip=SAFE)
    assert x.sheet.checks["integrity.rights"].status == "pass", x.sheet.checks["integrity.rights"]
    assert x.sheet.checks["integrity.forbidden_topics"].status == "fail" and x.sheet.checks["integrity.campaign"].status == "pass"
    store.put(x.clip.model_copy(update={"state": ClipState.PLANNED}))
    store.put(PublishPackage(clip_id="clip", platform="youtube", title="Walk", description="Home", hashtags=["fun"]))
    y = records(store, used(grant_id="camp", campaign_id="k"))
    c = y.sheet.checks["integrity.campaign"]
    assert y.sheet.checks["integrity.forbidden_topics"].status == "pass" and c.status == "fail" and fix_action(c)["add"] == ["#ad"]


def test_vetoed_and_flagged_moments(store):
    for kw, status in (({"vetoes": ["private person"]}, "fail"), ({"risk_flags": ["medical_claim"]}, "skip")):
        store.put(cand(1, 4, **kw))
        assert records(store, used(grant_id="own")).sheet.checks["integrity.flags"].status == status


# ---------------------------------------------------------------- duplicates
def prints(tmp_path, seed, a, b, seconds=24):
    rng = np.random.default_rng(seed)
    x = np.convolve(rng.normal(size=16000 * seconds), np.hanning(31) / 15, "same") * np.repeat(rng.uniform(0.05, 1, seconds * 8), 2000) * 0.3
    pcm = Pcm.from_array(x[int(a * 16000):int(b * 16000)], tmp_path / f"{seed}-{a}.s16")
    return integrity.Prints(audio_fingerprint(pcm), "cfv1:", b - a)


def test_twins_share_sound(tmp_path):
    c = Clip(id="old", candidate_id="x", source_id="s")
    mine = prints(tmp_path, 1, 0, 16)
    assert integrity.find_twin(mine, [(c, prints(tmp_path, 1, 4, 20))]).share == pytest.approx(0.75, abs=0.05)
    assert integrity.find_twin(mine, [(c, prints(tmp_path, 2, 0, 16))]) is None


def test_another_platform_is_a_version_not_a_copy(store):
    x = run()
    other = x.plan.model_copy(update={"id": "other", "profile": "tiktok"})
    store.put(other)
    for i, (cid, plan) in enumerate((("c", "other"), ("z", None))):
        store.put(Clip(id=f"o{i}", candidate_id=cid, source_id="s", plan_id=plan))
        store.set_clip_state(f"o{i}", ClipState.RENDERED, render_sha256=str(i) * 64)
    assert [c.id for c, _ in integrity.earlier_clips(store, x.clip, "shorts")] == ["o1"]
    assert {c.id for c, _ in integrity.earlier_clips(store, x.clip, "tiktok")} == {"o0", "o1"}


# ---------------------------------------------------------------- framing
def test_a_track_is_not_carried_across_a_camera_cut():
    x = run()
    x.analysis = ana(tracks=[face(1, 0.1, t0=0, t1=4), face(2, 0.6, t0=4.033, t1=9)], cuts=[4.0333])
    old, new = x.analysis.tracks
    assert x._same_shot(old, 3.9) and not x._same_shot(old, 4.1)
    assert x._same_shot(new, 4.05) and not x._same_shot(new, 3.9)       # the cut and the first look round differently
