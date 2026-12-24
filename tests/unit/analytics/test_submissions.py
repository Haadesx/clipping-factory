from datetime import timedelta

import pytest
from distribution.conftest import AGENT, NOW, PERSON

from clipfactory.analytics.submissions import (
    SubmissionError,
    amount_named,
    cross_check,
    earning_id,
    estimate,
    ledger,
    money,
    move,
    open_submission,
)
from clipfactory.core import models as m
from clipfactory.core.db import ConflictError
from clipfactory.finance import StatementFormat, read_statement, reconcile
from clipfactory.finance import post as post_statement

from .conftest import post, snap

D = m.MICRO


@pytest.fixture
def camp(world):
    """A paid clip, posted ten minutes ago."""
    world.campaign(platform_fee_bps=1000)
    use = world.store.put(m.SourceUse(id="use2", source_id="src", grant_id="g", campaign_id="k"))
    world.add_clip("paid", world.sha, use=use)
    post(world, "paid", age_days=10 / 1440)
    return world


def go(w, status, sub, **kw):
    return move(w.store, w.cfg, sub.id, status, actor=PERSON, **kw)


def test_money_moves_only_as_far_as_the_evidence(camp):
    w = camp
    sub = open_submission(w.store, w.cfg, "paid", "youtube")
    assert open_submission(w.store, w.cfg, "paid", "youtube") == sub
    _, warnings = go(w, "submitted", sub, at=NOW)
    assert "No qualified views are known" in warnings[0] and money(w.store)["estimated_micros"] == 0
    snap(w, "paid", views=9000)
    assert "9,000 plain views, which are not the same" in estimate(w.store, sub.id)[1][0] and money(w.store)["estimated_micros"] == 0
    snap(w, "paid", source="campaign_dashboard", age_days=-0.1, qualified_views=5000)
    assert estimate(w.store, sub.id)[0] == 4_500_000 and money(w.store)["estimated_micros"] == 4_500_000
    go(w, "accepted", sub)
    assert (money(w.store)["estimated_micros"], money(w.store)["pending_micros"]) == (0, 4_500_000)
    amount_named(w.store, sub.id, 4_000_000, actor=PERSON, memo="payout page")
    assert (money(w.store)["pending_micros"], money(w.store)["approved_micros"], money(w.store)["received_micros"]) == (0, 4_000_000, 0)
    with pytest.raises(SubmissionError, match="no received money"):
        go(w, "paid", sub)
    led = ledger(w.store)
    fmt = StatementFormat(provider="demo", payout_id="id", amount="amount", reference="ref")
    post_statement(led, reconcile(led, read_statement(f"id,amount,ref\np1,4.00,{earning_id(sub)}\n", fmt)))
    assert "was received and the submission still says accepted" in cross_check(w.store)[0].what
    go(w, "paid", sub)
    assert cross_check(w.store) == [] and money(w.store)["received_micros"] == 4 * D and money(w.store)["approved_micros"] == 0


def test_a_rejection_clears_what_was_expected(camp):
    sub = open_submission(camp.store, camp.cfg, "paid", "youtube")
    snap(camp, "paid", qualified_views=1000)
    go(camp, "submitted", sub, at=NOW)
    go(camp, "rejected", sub, note="wrong hashtag")
    t = money(camp.store)
    assert t["estimated_micros"] == 0 and t["rejected_micros"] == 900_000 and cross_check(camp.store) == []
    with pytest.raises(ConflictError):
        go(camp, "submitted", sub)


def test_the_rate_on_the_day_counts(camp):
    sub = open_submission(camp.store, camp.cfg, "paid", "youtube")
    snap(camp, "paid", qualified_views=1000)
    go(camp, "submitted", sub, at=NOW)
    camp.campaign(platform_fee_bps=1000, rate_per_1k_micros=500_000)
    assert estimate(camp.store, sub.id)[0] == 900_000


def test_late_submissions_are_called_late(camp):
    sub = open_submission(camp.store, camp.cfg, "paid", "youtube")
    _, warnings = go(camp, "submitted", sub, at=NOW + timedelta(minutes=50))
    assert "60 minutes after posting; Content Rewards allows 30" in warnings[0]


def test_what_cannot_be_submitted(camp, world):
    off = camp.switches(activation=False)
    with pytest.raises(SubmissionError, match="earning is not switched on"):
        open_submission(camp.store, off, "paid", "youtube")
    with pytest.raises(SubmissionError, match="no campaign"):
        open_submission(camp.store, camp.cfg, "clip1", "youtube")
    with pytest.raises(SubmissionError, match="no post"):
        open_submission(camp.store, camp.cfg, "paid", "tiktok")
    sub = open_submission(camp.store, camp.cfg, "paid", "youtube")
    with pytest.raises(SubmissionError, match="a person"):
        move(camp.store, camp.cfg, sub.id, "submitted", actor=AGENT)


def test_disagreements_are_found(camp):
    w = camp
    sub = open_submission(w.store, w.cfg, "paid", "youtube")
    go(w, "submitted", sub, at=NOW)
    go(w, "accepted", sub)
    assert "no amount is expected" in cross_check(w.store)[0].what
    w.store.put(w.store.get(m.Submission, sub.id).model_copy(update={"status": "paid"}))
    ledger(w.store).claim("stray", D, "campaign", clip_id="x")
    whats = " ".join(x.what for x in cross_check(w.store))
    assert "says paid and no money was received" in whats and "stray belongs to no submission" in whats
