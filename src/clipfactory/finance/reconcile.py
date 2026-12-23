"""Compare what the ledger expects with what a payout statement says.

Reads a CSV export. Nothing is posted until ``post`` is called, and re-importing a statement, or an
overlapping one, never counts a payment twice: ``external_ref`` is the provider's own payout id.
"""
from __future__ import annotations

import csv
import hashlib
import io
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import Field

from clipfactory.core.models import LedgerKind, M, now

from .ledger import STAGES, Ledger, LedgerError, Position
from .money import parse_usd, usd

Outcome = Literal["exact", "short", "over", "reversal", "already_recorded", "changed_after_recording", "unknown", "ambiguous",
                  "duplicate_row", "conflicting_id", "wrong_currency", "not_paid_yet", "refused_by_provider", "unknown_status"]
NEEDS_NO_ACTION = {"exact", "already_recorded", "not_paid_yet", "duplicate_row"}


class StatementFormat(M):
    """Which column holds what. Each provider's export gets one of these in configuration."""
    provider: str = Field(min_length=1)
    payout_id: str
    amount: str
    currency: str | None = None                          # None: the statement is in USD throughout
    status: str | None = None                            # None: every row is a finished payment
    paid_on: str | None = None
    date_format: str = "%Y-%m-%d"
    reference: str | None = None                         # column holding our earning id
    clip_id: str | None = None
    campaign_id: str | None = None
    paid_words: list[str] = Field(default_factory=lambda: ["paid", "completed", "succeeded"])
    waiting_words: list[str] = Field(default_factory=lambda: ["pending", "processing", "in review"])
    refused_words: list[str] = Field(default_factory=lambda: ["rejected", "failed", "canceled", "cancelled", "denied"])


class PayoutRecord(M):
    row: int
    payout_id: str
    amount_micros: int
    currency: str = "USD"
    status: Literal["paid", "waiting", "refused", "unknown"] = "paid"
    paid_on: date | None = None
    reference: str | None = None
    clip_id: str | None = None
    campaign_id: str | None = None


class RowError(M):
    row: int
    message: str


class Statement(M):
    provider: str
    file_sha256: str
    records: list[PayoutRecord]
    errors: list[RowError]


class Match(M):
    outcome: Outcome
    record: PayoutRecord
    earning_id: str | None = None
    expected_micros: int | None = None
    note: str


class Overdue(M):
    earning_id: str
    stage: LedgerKind
    open_micros: int
    days_waiting: int


class Reconciliation(M):
    provider: str
    file_sha256: str
    matches: list[Match]
    overdue: list[Overdue]
    row_errors: list[RowError]

    @property
    def discrepancies(self) -> list[Match]:
        return [m for m in self.matches if m.outcome not in NEEDS_NO_ACTION]

    @property
    def clean(self) -> bool:
        return not (self.discrepancies or self.overdue or self.row_errors)


def read_statement(data: str | bytes | Path, fmt: StatementFormat) -> Statement:
    raw = data.read_bytes() if isinstance(data, Path) else data.encode() if isinstance(data, str) else data
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    wanted = [c for c in (fmt.payout_id, fmt.amount, fmt.currency, fmt.status, fmt.paid_on, fmt.reference, fmt.clip_id, fmt.campaign_id) if c]
    lost = [c for c in wanted if c not in (reader.fieldnames or [])]
    if lost:
        raise ValueError(f"the statement has no column called {', '.join(lost)}")
    records, errors = [], []
    for row in reader:
        n = reader.line_num

        def cell(column: str | None, row: dict[str, str | None] = row) -> str | None:
            return ((row.get(column) or "").strip() or None) if column else None

        try:
            payout_id, amount = cell(fmt.payout_id), cell(fmt.amount)
            if not payout_id or amount is None:
                raise ValueError("payout id or amount is empty")
            word = (cell(fmt.status) or "").lower()
            status: Literal["paid", "waiting", "refused", "unknown"] = (
                "paid" if fmt.status is None or word in fmt.paid_words else "waiting" if word in fmt.waiting_words
                else "refused" if word in fmt.refused_words else "unknown")
            when = cell(fmt.paid_on)
            records.append(PayoutRecord(
                row=n, payout_id=payout_id, amount_micros=parse_usd(amount), currency=(cell(fmt.currency) or "").upper() or ("USD" if not fmt.currency else "?"),
                status=status, paid_on=datetime.strptime(when, fmt.date_format).date() if when else None,
                reference=cell(fmt.reference), clip_id=cell(fmt.clip_id), campaign_id=cell(fmt.campaign_id)))
        except ValueError as e:
            errors.append(RowError(row=n, message=str(e)))
    return Statement(provider=fmt.provider, file_sha256=hashlib.sha256(raw).hexdigest(), records=records, errors=errors)


def payout_ref(provider: str, payout_id: str) -> str:
    return f"{provider}:{payout_id}"


def reconcile(ledger: Ledger, statement: Statement, *, overdue_after_days: int = 45, on: datetime | None = None) -> Reconciliation:
    """Match rows to earnings by our reference, else by clip and campaign. Never by amount, which would guess."""
    moment = on or now()
    positions = {p.earning_id: p for p in ledger.positions()}
    recorded: dict[tuple[str, bool], dict[str, int]] = {}
    for e in ledger.repo.entries():
        if e.kind == LedgerKind.RECEIVED and e.external_ref and e.earning_id:
            recorded.setdefault((e.external_ref, e.amount_micros > 0), {})[e.earning_id] = e.amount_micros
    left = {k: p.open_micros for k, p in positions.items()}
    first: dict[tuple[object, ...], PayoutRecord] = {}
    matches: list[Match] = []
    touched: set[str] = set()

    def add(outcome: Outcome, rec: PayoutRecord, note: str, pos: Position | None = None, expected: int | None = None) -> None:
        if pos:
            touched.add(pos.earning_id)
        matches.append(Match(outcome=outcome, record=rec, earning_id=pos.earning_id if pos else None, expected_micros=expected, note=note))

    for rec in statement.records:
        # one payout can cover many clips, so a row is a repeat only when it names the same clip too
        twin = first.setdefault((rec.payout_id, rec.reference, rec.clip_id, rec.campaign_id, rec.amount_micros > 0), rec)
        if twin is not rec:
            same = twin.model_dump(exclude={"row"}) == rec.model_dump(exclude={"row"})
            add("duplicate_row" if same else "conflicting_id", rec, f"Payout id already used on row {twin.row}" + ("" if same else " with other details") + ".")
            continue
        if rec.currency != "USD":
            add("wrong_currency", rec, f"The payment is in {rec.currency}; convert it with the real exchange rate first.")
            continue
        fits = _fits(rec, positions)
        holders = recorded.get((payout_ref(statement.provider, rec.payout_id), rec.amount_micros > 0), {})
        mine = [p for p in fits if p.earning_id in holders]
        if not fits and not rec.reference and not rec.clip_id and len(holders) == 1:
            mine = [positions[next(iter(holders))]]
        if mine:
            pos, booked = mine[0], holders[mine[0].earning_id]
            add("already_recorded" if booked == rec.amount_micros else "changed_after_recording", rec,
                "Already in the ledger." if booked == rec.amount_micros else f"The ledger has {usd(booked)} for this payout id.", pos, booked)
            continue
        if len(fits) > 1:
            fits = [p for p in fits if left[p.earning_id]] or fits
        pos, clash = (fits[0], False) if len(fits) == 1 else (None, bool(fits))
        if pos is None:
            add("ambiguous" if clash else "unknown", rec, "Several earnings fit this row; add a reference." if clash else "No earning in the ledger fits this row.")
            continue
        expected = left[pos.earning_id]
        if rec.status == "waiting":
            add("not_paid_yet", rec, "The provider has not paid this yet.", pos, expected)
        elif rec.status == "refused":
            add("refused_by_provider", rec, "The provider refused or cancelled this payment.", pos, expected)
        elif rec.status == "unknown":
            add("unknown_status", rec, "The status word is not in the statement settings.", pos, expected)
        elif rec.amount_micros <= 0:
            add("reversal", rec, "Money was taken back." if rec.amount_micros else "The payment is zero.", pos, expected)
        else:
            diff = rec.amount_micros - expected
            left[pos.earning_id] = max(0, -diff)
            add("exact" if not diff else "short" if diff < 0 else "over", rec,
                "Matches." if not diff else f"{usd(abs(diff))} {'less' if diff < 0 else 'more'} than expected.", pos, expected)

    limit = timedelta(days=overdue_after_days)
    overdue = [Overdue(earning_id=p.earning_id, stage=p.stage, open_micros=p.open_micros, days_waiting=(moment - _aware(p.since)).days)
               for p in positions.values() if p.stage in STAGES[1:] and p.open_micros and p.earning_id not in touched and moment - _aware(p.since) > limit]
    return Reconciliation(provider=statement.provider, file_sha256=statement.file_sha256, matches=matches, overdue=overdue, row_errors=statement.errors)


def _aware(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def _fits(rec: PayoutRecord, positions: dict[str, Position]) -> list[Position]:
    if rec.reference:
        return [positions[rec.reference]] if rec.reference in positions else []
    if not rec.clip_id:
        return []
    return [p for p in positions.values() if p.clip_id == rec.clip_id and rec.campaign_id in (None, p.campaign_id)]


def post(ledger: Ledger, result: Reconciliation, outcomes: tuple[Outcome, ...] = ("exact",)) -> list[str]:
    """Record matched payments. Only exact matches by default; anything else is a person's choice to include."""
    allowed = {"exact", "short", "over", "reversal", "refused_by_provider"}
    if set(outcomes) - allowed:
        raise LedgerError(f"cannot post {', '.join(sorted(set(outcomes) - allowed))}")
    done: list[str] = []
    for m in result.matches:
        if m.outcome not in outcomes or not m.earning_id:
            continue
        r = m.record
        at = datetime(r.paid_on.year, r.paid_on.month, r.paid_on.day, tzinfo=UTC) if r.paid_on else None
        ref, evidence = payout_ref(result.provider, r.payout_id), f"statement sha256 {result.file_sha256[:16]} row {r.row}"
        if m.outcome == "refused_by_provider":
            pos = ledger.position(m.earning_id)
            if pos and pos.open_micros:
                done.append(ledger.reject(m.earning_id, at=at, memo=f"{ref}; {evidence}").id)
        elif m.outcome == "reversal":
            if r.amount_micros:
                done.append(ledger.reverse(m.earning_id, -r.amount_micros, evidence, external_ref=ref, at=at).id)
        else:
            done.append(ledger.receive(m.earning_id, r.amount_micros, evidence, external_ref=ref, at=at).id)
    return done


def report_markdown(result: Reconciliation) -> str:
    def cell(x: object) -> str:
        return " ".join(str(x if x is not None else "").split()).replace("|", "\\|")

    lines = [f"# Payout check: {cell(result.provider)}", "",
             f"{len(result.matches)} rows read, {len(result.discrepancies)} need attention, {len(result.overdue)} payments overdue, "
             f"{len(result.row_errors)} rows unreadable.", ""]
    if result.discrepancies:
        lines += ["| Row | Payout id | Problem | Paid | Expected | Earning | Note |", "|---|---|---|---|---|---|---|"]
        lines += [f"| {m.record.row} | {cell(m.record.payout_id)} | {m.outcome.replace('_', ' ')} | "
                  f"{usd(m.record.amount_micros) if m.record.currency == 'USD' else cell(m.record.currency)} | {usd(m.expected_micros)} | "
                  f"{cell(m.earning_id)} | {cell(m.note)} |" for m in result.discrepancies] + [""]
    if result.overdue:
        lines += ["| Earning | Stage | Open | Days waiting |", "|---|---|---|---|"]
        lines += [f"| {cell(o.earning_id)} | {o.stage.value} | {usd(o.open_micros)} | {o.days_waiting} |" for o in result.overdue] + [""]
    if result.row_errors:
        lines += ["| Row | Could not read |", "|---|---|"] + [f"| {e.row} | {cell(e.message)} |" for e in result.row_errors] + [""]
    if result.clean:
        lines += ["Everything matches.", ""]
    return "\n".join(lines)
