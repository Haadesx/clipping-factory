import pytest

from clipfactory.core import models as m
from clipfactory.core.db import ConflictError
from clipfactory.distribution import (
    Answer,
    Reason,
    ReviewError,
    Trim,
    approve_text,
    decide_many,
    package_hash,
    queue,
    summary,
)
from clipfactory.distribution.review import decide, decisions, source_time, text_approved

from .conftest import AGENT, PERSON

WHO = {"actor": PERSON, "method": "web_session"}


def test_the_queue_shows_what_a_person_needs(world):
    world.package()
    (w,) = queue(world.store)
    assert (w.clip_id, w.qa, w.platforms, w.seconds) == ("clip1", "pass", ["youtube"], 2) and w.path and "train ticket" in w.text
    world.approve()
    assert queue(world.store) == []


def test_an_approval_covers_the_words_on_the_screen(world):
    p = world.package()
    d = world.approve(seconds=12)
    a = world.store.approval("clip1")
    assert d.state == "approved" and d.warnings == [] and text_approved(world.store, p, a)
    changed = world.package(title="Other")
    assert not text_approved(world.store, changed, a)
    with pytest.raises(ConflictError, match="text changed"):
        approve_text(world.store, "clip1", "youtube", text_hash=package_hash(p), **WHO)
    approve_text(world.store, "clip1", "youtube", text_hash=package_hash(changed), **WHO)
    assert text_approved(world.store, changed, a) and not text_approved(world.store, p, a)


def test_moving_the_time_does_not_void_the_approval(world):
    p = world.package()
    world.approve()
    assert text_approved(world.store, p.model_copy(update={"scheduled_for": None}), world.store.approval("clip1"))


def test_a_later_approval_does_not_inherit_the_words_of_an_earlier_one(world):
    p = world.package()
    world.approve()
    world.store.approve("clip1", actor=PERSON, method="cli", render_sha256=world.sha, outcome="revoked")
    world.store.approve("clip1", actor=PERSON, method="cli", render_sha256=world.sha)   # not through the queue: no text was shown
    assert not text_approved(world.store, p, world.store.approval("clip1"))


@pytest.mark.parametrize("kw, error", [
    ({"outcome": "reject"}, "say why"), ({"outcome": "revise"}, "say why"), ({"outcome": "approve", "reasons": ["audio"]}, "approval is for the clip as it is"),
    ({"outcome": "approve", "trim": Trim(head_s=1)}, "approval is for the clip as it is"), ({"outcome": "reject", "reasons": ["audio"], "trim": Trim(head_s=1)}, "belongs to a revision"),
    ({"outcome": "reject", "reasons": ["ugly"]}, "selection"), ({"outcome": "maybe"}, "outcome"),
])
def test_answers_that_make_no_sense(world, kw, error):
    with pytest.raises(ValueError, match=error):
        decide(world.store, "clip1", render_sha256=world.sha, **WHO, **kw)
    assert decisions(world.store) == [] and world.store.approval("clip1") is None


@pytest.mark.parametrize("outcome, reasons", [("approve", []), ("reject", ["taste"]), ("revise", ["audio"])])
def test_an_agent_cannot_answer(world, outcome, reasons):
    with pytest.raises(ReviewError, match="only a person"):
        decide(world.store, "clip1", outcome, render_sha256=world.sha, reasons=reasons, actor=AGENT, method="cli")


def test_a_rejection_keeps_its_reasons(world):
    decide(world.store, "clip1", "reject", render_sha256=world.sha, reasons=["context", "audio"], note="starts too late", seconds=20, **WHO)
    (row,) = decisions(world.store)
    assert row["reasons"] == ["context", "audio"] and row["note"] == "starts too late" and row["actor"] == "operator" and row["approval_id"]
    assert world.store.get(m.Clip, "clip1").state is m.ClipState.REJECTED
    assert summary(world.store)["reasons"] == {"context": 1, "audio": 1} and summary(world.store)["review_minutes"] == pytest.approx(20 / 60)


def test_the_answer_must_be_about_the_current_bytes(world):
    with pytest.raises(ConflictError, match="render changed"):
        decide(world.store, "clip1", "approve", render_sha256="e" * 64, **WHO)


def test_approving_what_failed_the_check_warns(world):
    world.qa("clip1", world.sha, verdict="human_review", revision=1)
    d = world.approve()
    assert any("human_review" in w for w in d.warnings) and any("no post text" in w for w in d.warnings)


# ------------------------------------------------------------- trims
def test_a_trim_becomes_new_bounds_and_the_clip_goes_back(world):
    d = decide(world.store, "clip1", "revise", render_sha256=world.sha, reasons=[Reason.SELECTION], trim=Trim(tail_s=0.5), **WHO)
    assert d.changes == {"bounds": [10, 11.5]} and d.state == "planned" and world.store.approval("clip1") is None


def test_a_trim_can_make_it_longer(world):
    assert decide(world.store, "clip1", "revise", render_sha256=world.sha, reasons=["context"], trim=Trim(head_s=-2), **WHO).changes == {"bounds": [8, 12]}


@pytest.mark.parametrize("trim, error", [(Trim(head_s=0.5), "opening line"), (Trim(tail_s=1.5), "less than a second")])
def test_a_trim_cannot_eat_the_hook_or_the_clip(world, trim, error):
    with pytest.raises(ReviewError, match=error):
        decide(world.store, "clip1", "revise", render_sha256=world.sha, reasons=["framing"], trim=trim, **WHO)
    assert world.store.get(m.Clip, "clip1").state is m.ClipState.AWAITING_APPROVAL


def test_source_time_follows_cuts_and_speed(world):
    plan = world.plan.model_copy(update={"cuts": [m.Cut(start=10, end=12), m.Cut(start=20, end=24, speed=2)]})
    assert [source_time(plan, t) for t in (0, 1, 2, 3, 4)] == [10, 11, 12, 22, 24]


# ------------------------------------------------------------- batch
def test_a_batch_records_each_clip_and_survives_a_bad_line(world):
    for i in (2, 3, 4):
        world.add_clip(f"clip{i}", world.sha)
    rows = [Answer(clip_id="clip1", render_sha256=world.sha, outcome="approve", seconds=5), Answer(clip_id="clip2", render_sha256="e" * 64, outcome="approve"),
            Answer(clip_id="clip3", render_sha256=world.sha, outcome="reject", reasons=["taste"]), Answer(clip_id="nope", render_sha256=world.sha, outcome="approve")]
    out = decide_many(world.store, rows, **WHO)
    assert [d.ok for d in out] == [True, False, True, False] and "render changed" in out[1].error
    assert [(d["clip_id"], d["outcome"]) for d in decisions(world.store)] == [("clip1", "approve"), ("clip3", "reject")]
    assert world.store.approval("clip1") and world.store.approval("clip2") is None and [w.clip_id for w in queue(world.store)] == ["clip2", "clip4"]


def test_the_same_clip_twice_in_a_batch_is_not_answered(world):
    row = Answer(clip_id="clip1", render_sha256=world.sha, outcome="approve")
    assert not any(d.ok for d in decide_many(world.store, [row, row], **WHO)) and world.store.approval("clip1") is None
