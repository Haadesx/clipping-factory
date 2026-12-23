"""What the contracts refuse, and how stored rows of other versions are read."""
import json
import math

import pytest
from pydantic import ValidationError

from clipfactory.core import models as m
from clipfactory.core import records

SHA = "a" * 64
CAND = {"id": "c", "source_id": "s", "start": 10, "end": 40}
ME = m.Actor(name="op", kind="human")


def words(*spans, first=0):
    return [m.Word(text=f"w{first + i}", start=a, end=b) for i, (a, b) in enumerate(spans)]


# ------------------------------------------------------------------ numbers and ranges
@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_no_number_is_nan_or_infinite(bad):
    for make in (lambda: m.Word(text="x", start=bad, end=1), lambda: m.SignalSeries(name="motion", hop_s=1, values=[0, bad]),
                 lambda: m.Analysis(source_id="s", silences=[(0, bad)]), lambda: m.Check(name="x", status="pass", value=bad),
                 lambda: m.ScorePart(name="x", value=bad, weight=1, source="model"), lambda: m.Submission(id="s", clip_id="c", platform="p", details={"a": [bad]})):
        with pytest.raises(ValidationError):
            make()


@pytest.mark.parametrize("kw", [{"start": 2, "end": 2}, {"start": 3, "end": 2}, {"start": 1, "end": 2, "speed": 0}, {"start": 1, "end": 2, "speed": -1},
                                {"start": 1, "end": 2, "audio_fade_ms": -1}])
def test_a_cut_keeps_something(kw):
    with pytest.raises(ValidationError):
        m.Cut(**kw)


def test_a_refused_assignment_changes_nothing():
    cut = m.Cut(start=1, end=2)
    with pytest.raises(ValidationError):
        cut.end = 0.5
    assert cut.end == 2


def test_a_missing_score_is_not_zero():
    assert m.ScorePart(name="laughter", value=None, weight=1, source="deterministic").value is None


# ------------------------------------------------------------------ candidates
def test_the_hook_and_the_payoff_lie_inside_the_candidate():
    m.Candidate(**CAND, hook_start=10, hook_end=13, payoff_start=35, payoff_end=40)
    for bad in ({"hook_start": 9, "hook_end": 13}, {"payoff_start": 35, "payoff_end": 41}, {"hook_start": 12, "hook_end": 11}, {"hook_start": 12}):
        with pytest.raises(ValidationError):
            m.Candidate(**CAND, **bad)


def test_new_bounds_bring_their_own_words_and_keep_the_payoff():
    tr = m.Transcript(source_id="s", engine="e", segments=[
        m.Segment(id=0, start=0, end=9, text="", sentence_id=0, words=words((0, 4), (5, 9))),
        m.Segment(id=1, start=10, end=39, text="", sentence_id=1, words=words((10, 20), (30, 39), first=2)),
        m.Segment(id=2, start=41, end=50, text="", sentence_id=2, words=words((41, 50), first=4))])
    c = m.Candidate(**CAND, payoff_start=30, payoff_end=39, transcript_text="old", sentence_ids=[1], score=0.7)
    wider = c.with_bounds(4.5, 50, tr)
    assert (wider.start, wider.end, wider.transcript_text, wider.sentence_ids, wider.score) == (4.5, 50, "w1 w2 w3 w4", [0, 1, 2], 0.7)
    assert c.start == 10
    with pytest.raises(ValidationError, match="payoff"):
        c.with_bounds(10, 35, tr)


# ------------------------------------------------------------------ analysis
def test_scene_cuts_stay_simple():
    a = m.Analysis(source_id="s", cuts=[9, {"t": 4, "kind": "slide"}, 6.5, {"t": 1, "kind": "camera"}])
    assert a.scene_cuts == [1, 4, 6.5, 9] and a.camera_cuts == [1, 6.5, 9]


def test_a_region_answers_only_for_time_it_covers():
    box = m.Box(x=0, y=0, w=0.2, h=0.2)
    a = m.Analysis(source_id="s", regions=[m.Region(start=0, end=10, kind="facecam", box=box), m.Region(start=10, end=30, kind="screen", box=box)])
    assert a.region("facecam", 2, 8) and a.region("facecam", 6, 13) and not a.region("facecam", 8, 20) and a.region("screen", 8, 20)


# ------------------------------------------------------------------ gates
def report(*checks, verdict="pass", **kw):
    return m.QAReport(clip_id="c", render_sha256=SHA, scorer="rules/1", checks=list(checks), score=1, verdict=verdict, **kw)


def check(status, hard=True):
    return m.Check(name="sync", status=status, hard=hard)


def test_a_pass_has_to_be_earned():
    report(check("pass"), check("warn"), check("fail", hard=False), check("skip", hard=False))
    for bad in ([], [check("pass"), check("fail")], [check("pass"), check("skip")]):
        with pytest.raises(ValidationError):
            report(*bad)
        assert report(*bad, verdict="revise").verdict == "revise"
    r = report(check("fail"), verdict="revise")
    with pytest.raises(ValidationError):
        r.verdict = "pass"
    assert r.verdict == "revise"


def test_a_report_and_an_approval_name_the_bytes():
    for sha in ("", "abc", "A" * 64):
        with pytest.raises(ValidationError):
            m.QAReport(clip_id="c", render_sha256=sha, scorer="x", checks=[], score=0, verdict="reject")
        with pytest.raises(ValidationError):
            m.Approval(id=1, clip_id="c", render_sha256=sha, outcome="approved", actor=ME, method="cli", created_at=0)


def test_only_a_person_approves():
    kw = {"id": 1, "clip_id": "c", "render_sha256": SHA, "method": "api_token", "created_at": 0}
    robot = m.Actor(name="agent", kind="agent")
    assert m.Approval(outcome="rejected", actor=robot, **kw) and m.Approval(outcome="approved", actor=ME, **kw)
    with pytest.raises(ValidationError, match="only a person"):
        m.Approval(outcome="approved", actor=robot, **kw)


def test_an_allow_names_its_rule():
    with pytest.raises(ValidationError, match="name the rule"):
        m.Decision(outcome="allow", action="publish", reasons=["looks fine"])
    assert m.Decision(outcome="block", action="publish", reasons=["no"])


def test_received_money_has_evidence():
    kw = {"id": "e#1", "earning_id": "e", "amount_micros": 5, "source": "ads"}
    for evidence in (None, "", "  "):
        with pytest.raises(ValidationError, match="evidence"):
            m.LedgerEntry(kind="received", evidence=evidence, **kw)
    assert m.LedgerEntry(kind="received", evidence="statement 4", external_ref="p1", **kw)


def test_a_post_is_private_until_someone_says_public():
    p = m.PublishPackage(clip_id="c", platform="youtube", title="t", description="d")
    assert (p.privacy, p.paid_label) == ("private", None)
    with pytest.raises(ValidationError):
        p.privacy = None


def test_a_preference_compares_two_clips():
    kw = {"id": "p", "winner": "a", "rater": ME}
    assert m.Preference(loser="b", blind=True, **kw)
    for bad in ({"loser": "a", "blind": True}, {"loser": "b"}):
        with pytest.raises(ValidationError):
            m.Preference(**kw, **bad)


def test_usage_says_which_model_answered():
    u = m.Usage(task="t", provider="p", requested_model="big")
    assert u.model == "big" and u.model_copy(update={"reported_model": "small"}).model == "small"


# ------------------------------------------------------------------ versions
def test_newer_minor_rows_are_read_without_their_new_fields():
    row = json.loads(m.EditPlan(id="p", candidate_id="c", source_id="s", style="x", profile="y", out_width=2, out_height=2, fps=30, cuts=[m.Cut(start=0, end=1)],
                                layouts=[]).model_dump_json())
    row |= {"schema_version": "2.9", "new_thing": 1}
    row["cuts"][0]["new_nested_thing"] = {"a": 1}
    got = m.load(m.EditPlan, json.dumps(row))
    assert got.schema_version == "2.9" and got.cuts[0].end == 1
    row["cuts"][0]["end"] = -1                           # tolerant of new fields, not of wrong values
    with pytest.raises(ValidationError):
        m.load(m.EditPlan, json.dumps(row))


def test_unknown_fields_in_rows_of_our_own_version_are_errors():
    row = json.loads(m.Creator(id="c", name="C").model_dump_json()) | {"nmae": "typo"}
    with pytest.raises(ValidationError):
        m.load(m.Creator, json.dumps(row))
    with pytest.raises(ValidationError):
        m.Creator(**row)


def test_another_major_version_is_refused_and_an_older_minor_becomes_ours(monkeypatch):
    row = {"id": "c", "name": "C"}
    with pytest.raises(m.SchemaError, match="Update the program"):
        m.load(m.Creator, json.dumps(row | {"schema_version": "3.0"}))
    for odd in (2, "two", None):
        if odd is not None:
            with pytest.raises(m.SchemaError):
                m.load(m.Creator, json.dumps(row | {"schema_version": odd}))
    monkeypatch.setattr(m, "SCHEMA_VERSION", "2.4")
    assert m.load(m.Creator, json.dumps(row | {"schema_version": "2.0"})).schema_version == "2.4"


def test_every_stored_type_carries_a_version():
    for t in (m.Creator, m.RightsGrant, m.Campaign, m.Source, m.SourceUse, m.Transcript, m.Analysis, m.Candidate, m.EditPlan, m.RenderResult, m.QAReport,
              m.Preference, m.Clip, m.PublishPackage, m.Submission, m.MetricsSnapshot, m.Decision, m.LedgerEntry):
        assert t.model_fields["schema_version"].default == m.SCHEMA_VERSION, t


def test_old_import_path_still_works():
    assert all(getattr(records, n) is getattr(m, n) for n in records.__all__) and len(records.__all__) == 8
