from datetime import UTC, datetime, timedelta

import pytest

from clipfactory.core.models import MICRO
from clipfactory.core.models import LedgerKind as K
from clipfactory.finance.ledger import Ledger, LedgerError
from clipfactory.finance.reconcile import StatementFormat, post, read_statement, reconcile, report_markdown

D = MICRO
FMT = StatementFormat(provider="demo", payout_id="id", amount="amount", currency="cur", status="status", paid_on="date",
                      reference="ref", clip_id="clip", campaign_id="camp")
HEAD = "id,amount,cur,status,date,ref,clip,camp\n"
T0 = datetime(2026, 11, 1, tzinfo=UTC)


@pytest.fixture
def led():
    x = Ledger()
    for i, amount in enumerate((10, 20, 30, 40), 1):
        x.claim(f"e{i}", amount * D, "campaign", kind=K.APPROVED, clip_id=f"c{i}", campaign_id="k", at=T0)
    return x


def run(led, body, **kw):
    return reconcile(led, read_statement(HEAD + body, FMT), on=T0 + timedelta(days=30), **kw)


def outcomes(r):
    return [m.outcome for m in r.matches]


def test_exact_match_posts_once_even_across_overlapping_statements(led):
    r = run(led, "p1,$10.00,usd,Paid,2026-11-20,e1,,\n")
    assert outcomes(r) == ["exact"] and r.clean
    assert post(led, r) == ["e1#2"] and post(led, r) == ["e1#2"]
    again = run(led, "p0,20,USD,paid,2026-11-19,e2,,\np1,10,USD,paid,2026-11-20,e1,,\n")
    assert outcomes(again) == ["exact", "already_recorded"]
    post(led, again)
    assert led.totals().received_micros == 30 * D
    entry = led.repo.entries()[4]
    assert entry.external_ref == "demo:p1" and entry.earning_id == "e1" and entry.occurred_at.date().isoformat() == "2026-11-20" and "sha256" in entry.evidence


@pytest.mark.parametrize("row,want", [
    ("p,9,USD,paid,,e1,,", "short"), ("p,11,USD,paid,,e1,,", "over"), ("p,-1,USD,paid,,e1,,", "reversal"),
    ("p,10,USD,paid,,nope,,", "unknown"), ("p,10,USD,paid,,,,", "unknown"), ("p,10,EUR,paid,,e1,,", "wrong_currency"),
    ("p,10,,paid,,e1,,", "wrong_currency"), ("p,10,USD,pending,,e1,,", "not_paid_yet"), ("p,10,USD,failed,,e1,,", "refused_by_provider"),
    ("p,10,USD,weird,,e1,,", "unknown_status"), ("p,10,USD,paid,,,c1,k", "exact"), ("p,10,USD,paid,,,c1,other", "unknown"),
])
def test_outcomes(led, row, want):
    assert outcomes(run(led, row + "\n")) == [want]


def test_repeated_and_conflicting_rows(led):
    r = run(led, "p,10,USD,paid,,e1,,\np,10,USD,paid,,e1,,\np,12,USD,paid,,e1,,\n")
    assert outcomes(r) == ["exact", "duplicate_row", "conflicting_id"]
    post(led, r)
    assert led.totals().received_micros == 10 * D


def test_one_payout_can_cover_many_clips(led):
    r = run(led, "batch,10,USD,paid,,,c1,k\nbatch,20,USD,paid,,,c2,k\n")
    assert outcomes(r) == ["exact", "exact"]
    post(led, r)
    assert led.totals().received_micros == 30 * D
    assert outcomes(run(led, "batch,10,USD,paid,,,c1,k\nbatch,20,USD,paid,,,c2,k\n")) == ["already_recorded"] * 2


def test_reimport_does_not_slide_onto_another_open_earning(led):
    post(led, run(led, "p1,10,USD,paid,,,c1,k\n"))
    led.claim("e1b", 10 * D, "campaign", kind=K.APPROVED, clip_id="c1", campaign_id="k", at=T0)
    assert outcomes(run(led, "p1,10,USD,paid,,,c1,k\n")) == ["already_recorded"]
    assert run(led, "p2,10,USD,paid,,,c1,k\n").matches[0].earning_id == "e1b"


def test_two_open_earnings_for_one_clip_are_not_guessed(led):
    led.claim("e1b", 10 * D, "campaign", kind=K.APPROVED, clip_id="c1", campaign_id="k", at=T0)
    r = run(led, "p1,10,USD,paid,,,c1,k\n")
    assert outcomes(r) == ["ambiguous"] and post(led, r) == []


def test_part_payments_in_one_statement(led):
    r = run(led, "a,4,USD,paid,,e1,,\nb,6,USD,paid,,e1,,\n")
    assert outcomes(r) == ["short", "exact"]
    post(led, r, ("exact", "short"))
    assert led.position("e1").stage == K.RECEIVED and led.totals().received_micros == 10 * D


def test_amount_changed_after_we_recorded_it(led):
    post(led, run(led, "p,10,USD,paid,,e1,,\n"))
    r = run(led, "p,8,USD,paid,,e1,,\n")
    assert outcomes(r) == ["changed_after_recording"] and "$10.00" in r.matches[0].note


def test_reversals_and_refusals_need_a_choice(led):
    post(led, run(led, "p,10,USD,paid,,e1,,\n"))
    r = run(led, "rv,-10,USD,paid,,e1,,\nx,20,USD,failed,,e2,,\n")
    assert post(led, r) == []
    post(led, r, ("reversal", "refused_by_provider"))
    t = led.totals()
    assert (t.received_micros, t.rejected_micros) == (0, 20 * D)
    with pytest.raises(LedgerError):
        post(led, r, ("unknown",))


def test_overdue(led):
    r = run(led, "p,10,USD,paid,,e1,,\nq,20,USD,pending,,e2,,\n", overdue_after_days=20)
    assert [o.earning_id for o in r.overdue] == ["e3", "e4"] and r.overdue[0].days_waiting == 30
    assert run(led, "", overdue_after_days=31).overdue == []


def test_unreadable_rows_do_not_hide_good_ones(led):
    r = run(led, "p,ten,USD,paid,,e1,,\n,10,USD,paid,,e1,,\nq,10,USD,paid,31/12/2026,e1,,\nz,20,USD,paid,,e2,,\n")
    assert outcomes(r) == ["exact"] and [e.row for e in r.row_errors] == [2, 3, 4] and not r.clean


def test_missing_column_is_an_error():
    with pytest.raises(ValueError, match="amount"):
        read_statement("id,cur\n", FMT)


def test_excel_byte_order_mark_and_file(tmp_path):
    f = tmp_path / "s.csv"
    f.write_bytes(b"\xef\xbb\xbfid,amount\r\np,\"1,000.50\"\r\n")
    s = read_statement(f, StatementFormat(provider="d", payout_id="id", amount="amount"))
    assert s.records[0].amount_micros == 1_000_500_000 and s.records[0].currency == "USD" and s.records[0].status == "paid"


def test_report_is_readable_and_safe(led):
    text = report_markdown(run(led, 'p|x,9,USD,paid,,e1,,\n', overdue_after_days=20))
    assert "| short |" in text and "p\\|x" in text and "$1.00 less than expected" in text and "3 payments overdue" in text
    assert "Everything matches" in report_markdown(run(led, "p,10,USD,paid,,e1,,\n"))
