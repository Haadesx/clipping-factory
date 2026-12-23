import random
from datetime import UTC, datetime, timedelta

import pytest

from clipfactory.core.models import MICRO, LedgerEntry
from clipfactory.core.models import LedgerKind as K
from clipfactory.finance.ledger import Ledger, LedgerError, MemoryLedgerRepo

D = MICRO


def columns(t):
    return (t.estimated_micros, t.pending_micros, t.approved_micros, t.received_micros, t.rejected_micros, t.cost_micros)


def test_one_payment_moves_through_the_columns_and_is_counted_once():
    led = Ledger()
    led.claim("e1", 10 * D, "campaign", clip_id="c", campaign_id="k")
    assert columns(led.totals()) == (10 * D, 0, 0, 0, 0, 0)
    led.advance("e1", K.PENDING, 9 * D)
    assert columns(led.totals()) == (0, 9 * D, 0, 0, 0, 0)
    led.advance("e1", K.APPROVED)
    assert columns(led.totals()) == (0, 0, 9 * D, 0, 0, 0)
    led.receive("e1", 9 * D, "payout:p:1")
    assert columns(led.totals()) == (0, 0, 0, 9 * D, 0, 0)
    assert led.position("e1").stage == K.RECEIVED
    assert len(led.repo.entries()) == 4, "history is kept"


@pytest.mark.parametrize("evidence", ["", "   ", "\n"])
def test_received_needs_evidence(evidence):
    led = Ledger()
    led.claim("e1", D, "ads")
    with pytest.raises(LedgerError, match="evidence"):
        led.receive("e1", D, evidence)
    assert led.totals().received_micros == 0


def test_the_same_evidence_counts_once():
    led = Ledger()
    led.claim("e1", 5 * D, "ads", kind=K.APPROVED)
    first = led.receive("e1", 5 * D, "bank-7")
    assert led.receive("e1", 5 * D, " bank-7 ") == first
    assert led.totals().received_micros == 5 * D
    with pytest.raises(LedgerError, match="different amount"):
        led.receive("e1", 4 * D, "bank-7")


def test_part_payments_then_writing_off_the_rest():
    led = Ledger()
    led.claim("e1", 10 * D, "campaign", kind=K.APPROVED)
    led.receive("e1", 4 * D, "a")
    assert columns(led.totals()) == (0, 0, 6 * D, 4 * D, 0, 0)
    led.receive("e1", 1 * D, "b")
    led.reject("e1", memo="short paid")
    assert columns(led.totals()) == (0, 0, 0, 5 * D, 5 * D, 0)
    assert led.position("e1").stage == K.RECEIVED


def test_paid_after_being_rejected_is_not_in_both_columns():
    led = Ledger()
    led.claim("e1", 10 * D, "campaign", kind=K.PENDING)
    led.reject("e1")
    assert columns(led.totals()) == (0, 0, 0, 0, 10 * D, 0)
    led.receive("e1", 10 * D, "late")
    assert columns(led.totals()) == (0, 0, 0, 10 * D, 0, 0)


def test_a_chargeback_lowers_received_and_does_not_become_expected_again():
    led = Ledger()
    led.claim("e1", 10 * D, "campaign", kind=K.APPROVED)
    led.receive("e1", 10 * D, "a")
    led.reverse("e1", 3 * D, "a-reversal")
    assert columns(led.totals()) == (0, 0, 0, 7 * D, 0, 0)
    with pytest.raises(LedgerError, match="more than was received"):
        led.reverse("e1", 8 * D, "again")
    with pytest.raises(LedgerError, match="evidence"):
        led.reverse("e1", 1 * D, " ")


def test_illegal_moves():
    led = Ledger()
    with pytest.raises(LedgerError, match="no earning"):
        led.receive("ghost", D, "x")
    with pytest.raises(LedgerError):
        led.claim("a#b", D, "ads")
    with pytest.raises(LedgerError, match="negative"):
        led.claim("e1", -1, "ads")
    led.claim("e1", D, "ads", kind=K.APPROVED)
    with pytest.raises(LedgerError, match="go back"):
        led.advance("e1", K.PENDING)
    with pytest.raises(LedgerError, match="different clip"):
        led.claim("e1", D, "campaign", kind=K.APPROVED, clip_id="z")
    with pytest.raises(LedgerError, match="still open"):
        led.reject("e1", 2 * D)
    led.receive("e1", D, "x")
    with pytest.raises(LedgerError, match="already received"):
        led.claim("e1", D, "ads", kind=K.APPROVED)
    with pytest.raises(LedgerError):
        led.claim("e2", D, "ads", kind=K.RECEIVED)


def test_repeating_a_claim_or_cost_is_harmless():
    led = Ledger()
    assert led.claim("e1", D, "ads") == led.claim("e1", D, "ads")
    c = led.cost("power-1", 2 * D, "electricity")
    assert led.cost("power-1", 2 * D, "electricity") == c
    with pytest.raises(LedgerError, match="already recorded"):
        led.cost("power-1", 3 * D, "electricity")
    assert (len(led.repo.entries()), led.totals().net_micros) == (2, -2 * D)


def test_filters_and_history():
    led = Ledger()
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    led.claim("a", D, "ads", clip_id="c1", at=t0)
    led.claim("b", 2 * D, "campaign", clip_id="c2", campaign_id="k", at=t0)
    led.advance("b", K.APPROVED, at=t0 + timedelta(days=10))
    assert led.totals(clip_id="c1").estimated_micros == D
    assert led.totals(campaign_id="k").approved_micros == 2 * D
    assert led.totals(before=t0 + timedelta(days=5)).estimated_micros == 3 * D


def test_two_writers_cannot_record_the_same_step():
    repo = MemoryLedgerRepo()
    Ledger(repo).claim("e1", D, "ads")
    with pytest.raises(LedgerError, match="already exists"):
        repo.append(repo.entries()[0])


def test_verify_reports_bad_rows_from_elsewhere():
    repo = MemoryLedgerRepo()
    repo.append(LedgerEntry(id="x", kind=K.PENDING, amount_micros=5, source="ads"))
    repo.append(LedgerEntry(id="y#2", earning_id="y", kind=K.PENDING, amount_micros=5, source="ads"))
    repo.append(LedgerEntry(id="z", kind=K.COST, amount_micros=-5, source="api"))
    assert len(Ledger(repo).verify()) == 3


@pytest.mark.parametrize("seed", range(30))
def test_random_histories_never_double_count(seed):
    """Whatever order things happen in, each earning's dollars sit in exactly one column."""
    rng, led = random.Random(seed), Ledger()
    really_in = 0
    for i in range(120):
        eid = f"e{rng.randrange(8)}"
        op = rng.choice(["claim", "pending", "approve", "receive", "receive", "reject", "reverse", "repeat"])
        try:
            if op == "claim":
                led.claim(eid, rng.randrange(1, 1000), "campaign")
            elif op in ("pending", "approve"):
                led.advance(eid, K.PENDING if op == "pending" else K.APPROVED, rng.choice([None, rng.randrange(1, 1000)]))
            elif op == "receive":
                amount = rng.randrange(1, 600)
                led.receive(eid, amount, f"ev{i}")
                really_in += amount
                led.receive(eid, amount, f"ev{i}")
            elif op == "reject":
                led.reject(eid)
            elif op == "reverse":
                amount = rng.randrange(1, 300)
                led.reverse(eid, amount, f"rv{i}")
                really_in -= amount
        except LedgerError:
            pass
        t = led.totals()
        assert t.received_micros == really_in
        for p in led.positions():
            assert p.open_micros + min(p.paid_in_micros, p.claimed_micros) + p.rejected_micros == p.claimed_micros
            assert 0 <= p.received_micros <= p.paid_in_micros
        assert t.estimated_micros + t.pending_micros + t.approved_micros == sum(p.open_micros for p in led.positions())
    assert led.verify() == []
