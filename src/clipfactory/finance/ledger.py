"""Append-only money ledger.

An *earning* is one expected payment. It moves estimated -> pending -> approved -> received, or is rejected.
Every step is a new entry and nothing is edited, so entries must not be added up directly: a dollar that was
estimated, then approved, then received appears three times. ``totals`` counts each dollar once, in the
column where it is now.

``earning_id`` joins the steps. An entry's own id is ``<earning id>#<step number>``, so two writers cannot both
record the same step.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Protocol

from clipfactory.core.models import LedgerEntry, LedgerKind, M, now

STAGES = (LedgerKind.ESTIMATED, LedgerKind.PENDING, LedgerKind.APPROVED)


class LedgerError(ValueError):
    pass


class LedgerRepo(Protocol):
    def append(self, entry: LedgerEntry) -> None:
        """Must refuse an id that already exists; that is what stops two writers counting one payment twice."""
        ...

    def entries(self) -> list[LedgerEntry]:
        """In the order written."""
        ...


class MemoryLedgerRepo:
    def __init__(self) -> None:
        self._rows: dict[str, LedgerEntry] = {}

    def append(self, entry: LedgerEntry) -> None:
        if entry.id in self._rows:
            raise LedgerError(f"entry '{entry.id}' already exists")
        self._rows[entry.id] = entry.model_copy(deep=True)

    def entries(self) -> list[LedgerEntry]:
        return [e.model_copy(deep=True) for e in self._rows.values()]


class Position(M):
    """Where one earning stands now."""
    earning_id: str
    stage: LedgerKind
    claimed_micros: int                                  # latest amount at the latest stage
    received_micros: int = 0                             # net of reversals
    paid_in_micros: int = 0                              # before reversals
    rejected_micros: int = 0
    clip_id: str | None = None
    campaign_id: str | None = None
    source: str
    since: datetime
    steps: int = 1

    @property
    def open_micros(self) -> int:
        """Still expected. A reversal does not make money expected again."""
        return max(0, self.claimed_micros - self.paid_in_micros - self.rejected_micros)


class Totals(M):
    estimated_micros: int = 0
    pending_micros: int = 0
    approved_micros: int = 0
    received_micros: int = 0
    rejected_micros: int = 0
    cost_micros: int = 0

    @property
    def net_micros(self) -> int:
        """Money in hand minus costs. Expected money is not counted."""
        return self.received_micros - self.cost_micros


def _step(pos: Position | None, e: LedgerEntry) -> Position:
    """Apply one entry, or refuse it. The only place that knows which moves are legal."""
    earning, step = e.earning_id, (pos.steps if pos else 0) + 1
    if not earning:
        raise LedgerError(f"'{e.id}' does not say which earning it belongs to")
    if e.id != f"{earning}#{step}":
        raise LedgerError(f"'{e.id}' is out of order for '{earning}'")
    if pos is None:
        if e.kind == LedgerKind.REJECTED:
            raise LedgerError(f"'{earning}': nothing to reject yet")
        if e.amount_micros < 0:
            raise LedgerError(f"'{earning}': an amount cannot be negative")
        got = e.amount_micros if e.kind == LedgerKind.RECEIVED else 0
        return Position(earning_id=earning, stage=e.kind, claimed_micros=e.amount_micros, received_micros=got, paid_in_micros=got,
                        clip_id=e.clip_id, campaign_id=e.campaign_id, source=e.source, since=e.occurred_at)
    if (e.source, e.clip_id, e.campaign_id) != (pos.source, pos.clip_id, pos.campaign_id):
        raise LedgerError(f"'{earning}' belongs to a different clip, campaign or source")
    new = pos.model_copy(update={"steps": step, "since": e.occurred_at})
    if e.kind in STAGES:
        if pos.stage not in STAGES or pos.paid_in_micros or pos.rejected_micros:
            raise LedgerError(f"'{earning}' is already {pos.stage.value}; record new money as a new earning")
        if STAGES.index(e.kind) < STAGES.index(pos.stage):
            raise LedgerError(f"'{earning}' cannot go back from {pos.stage.value} to {e.kind.value}")
        if e.amount_micros < 0:
            raise LedgerError(f"'{earning}': an amount cannot be negative")
        return new.model_copy(update={"stage": e.kind, "claimed_micros": e.amount_micros})
    if e.kind == LedgerKind.RECEIVED:
        if e.amount_micros < 0:
            if -e.amount_micros > pos.received_micros:
                raise LedgerError(f"'{earning}': cannot take back more than was received")
            return new.model_copy(update={"received_micros": pos.received_micros + e.amount_micros})
        paid = pos.paid_in_micros + e.amount_micros
        rejected = min(pos.rejected_micros, max(0, pos.claimed_micros - paid))   # paid after all: no longer rejected
        return new.model_copy(update={"received_micros": pos.received_micros + e.amount_micros, "paid_in_micros": paid,
                                      "rejected_micros": rejected,
                                      "stage": LedgerKind.RECEIVED if paid + rejected >= pos.claimed_micros else pos.stage})
    if e.kind == LedgerKind.REJECTED:
        if not 0 < e.amount_micros <= pos.open_micros:
            raise LedgerError(f"'{earning}': can only reject what is still open ({pos.open_micros} micro-USD)")
        closed = e.amount_micros == pos.open_micros
        stage = pos.stage if not closed else LedgerKind.RECEIVED if pos.paid_in_micros else LedgerKind.REJECTED
        return new.model_copy(update={"rejected_micros": pos.rejected_micros + e.amount_micros, "stage": stage})
    raise LedgerError(f"'{earning}': {e.kind.value} is not a step of an earning")


class Ledger:
    def __init__(self, repo: LedgerRepo | None = None):
        self.repo: LedgerRepo = repo if repo is not None else MemoryLedgerRepo()

    # -------------------------------------------------------- writing
    def claim(self, earning_id: str, amount_micros: int, source: str, *, kind: LedgerKind = LedgerKind.ESTIMATED,
              clip_id: str | None = None, campaign_id: str | None = None, at: datetime | None = None,
              memo: str | None = None) -> LedgerEntry:
        """Start an earning, or move it to a later stage or a new amount."""
        if kind not in STAGES:
            raise LedgerError("use receive() or reject() for that")
        pos = self.position(earning_id)
        if pos:
            clip_id, campaign_id = clip_id or pos.clip_id, campaign_id or pos.campaign_id
        if pos and (pos.stage, pos.claimed_micros, pos.source, pos.clip_id, pos.campaign_id) == (
                kind, amount_micros, source, clip_id, campaign_id) and not pos.paid_in_micros and not pos.rejected_micros:
            return self._last(earning_id)                # the same news twice is one entry
        return self._write(pos, earning_id, kind, amount_micros, source, clip_id, campaign_id, at, None, memo)

    def advance(self, earning_id: str, kind: LedgerKind, amount_micros: int | None = None, *, at: datetime | None = None,
                memo: str | None = None) -> LedgerEntry:
        pos = self._need(earning_id)
        return self.claim(earning_id, pos.claimed_micros if amount_micros is None else amount_micros, pos.source, kind=kind, at=at, memo=memo)

    def receive(self, earning_id: str, amount_micros: int, evidence: str, *, external_ref: str | None = None, at: datetime | None = None,
                memo: str | None = None) -> LedgerEntry:
        """Record money that arrived. The same ``external_ref`` (the payer's id for the payment), or without one the
        same evidence, is only ever counted once per earning."""
        if amount_micros <= 0:
            raise LedgerError("a receipt must be positive; use reverse() for a chargeback")
        return self._receipt(earning_id, amount_micros, evidence, external_ref, at, memo)

    def reverse(self, earning_id: str, amount_micros: int, evidence: str, *, external_ref: str | None = None, at: datetime | None = None,
                memo: str | None = None) -> LedgerEntry:
        if amount_micros <= 0:
            raise LedgerError("say how much was taken back as a positive amount")
        return self._receipt(earning_id, -amount_micros, evidence, external_ref, at, memo)

    def reject(self, earning_id: str, amount_micros: int | None = None, *, at: datetime | None = None, memo: str | None = None) -> LedgerEntry:
        pos = self._need(earning_id)
        amount = pos.open_micros if amount_micros is None else amount_micros
        return self._write(pos, earning_id, LedgerKind.REJECTED, amount, pos.source, pos.clip_id, pos.campaign_id, at, None, memo)

    def cost(self, cost_id: str, amount_micros: int, source: str, *, clip_id: str | None = None, campaign_id: str | None = None,
             at: datetime | None = None, evidence: str | None = None, memo: str | None = None) -> LedgerEntry:
        if amount_micros < 0:
            raise LedgerError("a cost cannot be negative")
        old = next((e for e in self.repo.entries() if e.id == cost_id), None)
        entry = LedgerEntry(id=cost_id, kind=LedgerKind.COST, amount_micros=amount_micros, source=source, clip_id=clip_id,
                            campaign_id=campaign_id, occurred_at=at or now(), evidence=evidence, memo=memo)
        if old:
            if (old.kind, old.amount_micros, old.source, old.clip_id) == (entry.kind, amount_micros, source, clip_id):
                return old
            raise LedgerError(f"cost '{cost_id}' was already recorded with different details")
        self.repo.append(entry)
        return entry

    # -------------------------------------------------------- reading
    def positions(self) -> list[Position]:
        out: dict[str, Position] = {}
        for e in self.repo.entries():
            if e.kind != LedgerKind.COST:
                key = e.earning_id or e.id
                out[key] = _step(out.get(key), e)
        return list(out.values())

    def position(self, earning_id: str) -> Position | None:
        pos: Position | None = None
        for e in self._steps(earning_id):
            pos = _step(pos, e)
        return pos

    def totals(self, *, clip_id: str | None = None, campaign_id: str | None = None, source: str | None = None,
               before: datetime | None = None) -> Totals:
        """Every dollar once, in the column where it is now (or was, with ``before``)."""
        def wanted(x: LedgerEntry | Position) -> bool:
            return ((clip_id is None or x.clip_id == clip_id) and (campaign_id is None or x.campaign_id == campaign_id)
                    and (source is None or x.source == source))

        view = self if before is None else Ledger(_Snapshot(e for e in self.repo.entries() if e.occurred_at < before))
        t = Totals()
        for p in filter(wanted, view.positions()):
            if p.stage in STAGES and p.open_micros:
                name = f"{p.stage.value}_micros"
                setattr(t, name, getattr(t, name) + p.open_micros)
            t.received_micros += p.received_micros
            t.rejected_micros += p.rejected_micros
        t.cost_micros = sum(e.amount_micros for e in view.repo.entries() if e.kind == LedgerKind.COST and wanted(e))
        return t

    def verify(self) -> list[str]:
        """Problems in stored entries, for a database that something else may have written to."""
        problems: list[str] = []
        state: dict[str, Position] = {}
        for e in self.repo.entries():
            if e.kind == LedgerKind.COST:
                if e.amount_micros < 0:
                    problems.append(f"cost '{e.id}' is negative")
                continue
            key = e.earning_id or e.id
            try:
                state[key] = _step(state.get(key), e)
            except LedgerError as err:
                problems.append(str(err))
        return problems

    # -------------------------------------------------------- internals
    def _steps(self, earning_id: str) -> list[LedgerEntry]:
        return [e for e in self.repo.entries() if e.kind != LedgerKind.COST and e.earning_id == earning_id]

    def _last(self, earning_id: str) -> LedgerEntry:
        return self._steps(earning_id)[-1]

    def _need(self, earning_id: str) -> Position:
        pos = self.position(earning_id)
        if pos is None:
            raise LedgerError(f"no earning called '{earning_id}'")
        return pos

    def _receipt(self, earning_id: str, amount: int, evidence: str, external_ref: str | None, at: datetime | None, memo: str | None) -> LedgerEntry:
        pos, evidence = self._need(earning_id), evidence.strip()
        if not evidence:
            raise LedgerError(f"'{earning_id}': money received needs evidence, such as a payout id or statement")
        ref = external_ref or evidence
        for e in self._steps(earning_id):
            if e.kind == LedgerKind.RECEIVED and (e.external_ref or e.evidence) == ref and (e.amount_micros > 0) == (amount > 0):
                if e.amount_micros != amount:
                    raise LedgerError(f"'{earning_id}': '{ref}' was already recorded with a different amount")
                return e
        return self._write(pos, earning_id, LedgerKind.RECEIVED, amount, pos.source, pos.clip_id, pos.campaign_id, at, evidence, memo, external_ref)

    def _write(self, pos: Position | None, earning_id: str, kind: LedgerKind, amount: int, source: str, clip_id: str | None,
               campaign_id: str | None, at: datetime | None, evidence: str | None, memo: str | None, external_ref: str | None = None) -> LedgerEntry:
        if not earning_id or "#" in earning_id:
            raise LedgerError("an earning id cannot be empty or contain '#'")
        entry = LedgerEntry(id=f"{earning_id}#{(pos.steps if pos else 0) + 1}", kind=kind, earning_id=earning_id, amount_micros=amount,
                            clip_id=clip_id, campaign_id=campaign_id, source=source, occurred_at=at or now(), evidence=evidence,
                            external_ref=external_ref, memo=memo)
        _step(pos, entry)
        self.repo.append(entry)
        return entry


class _Snapshot:
    def __init__(self, rows: Iterable[LedgerEntry]):
        self._rows = list(rows)

    def append(self, entry: LedgerEntry) -> None:
        raise LedgerError("a snapshot is read-only")

    def entries(self) -> list[LedgerEntry]:
        return self._rows
