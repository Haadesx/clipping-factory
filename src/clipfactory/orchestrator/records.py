"""Permissions history and provenance on top of ``Store``.

Both live in the ``events`` table, which the database itself keeps append-only. Exceptions a person accepted
("clearances") are one settings row, because they can be voided.
"""
from __future__ import annotations

import json
from typing import Any

from clipfactory.core.db import Store
from clipfactory.core.models import Creator, LedgerEntry, RightsGrant
from clipfactory.finance import LedgerError
from clipfactory.rights import Clearance, ProvenanceChain, ProvenanceError, ProvenanceRecord, RightsEvent
from clipfactory.rights.provenance import GENESIS

_CLEARANCES = "rights.clearances"
_PROVENANCE = "provenance.record"


def _append(store: Store, kind: str, subject: str, text: str) -> None:
    """Written as it is: ``Events.emit`` masks key-like strings, which would break a hash."""
    with store.tx() as c:
        c.execute("INSERT INTO events (at, level, kind, subject, json) VALUES (?,'info',?,?,?)", (store.clock(), kind, subject, text))


class SqliteRightsRepo:
    def __init__(self, store: Store) -> None:
        self.store = store

    def get_creator(self, creator_id: str) -> Creator | None:
        return self.store.get(Creator, creator_id)

    def put_creator(self, creator: Creator) -> None:
        self.store.put(creator)

    def list_creators(self) -> list[Creator]:
        return self.store.list(Creator, limit=100_000)

    def get_grant(self, grant_id: str) -> RightsGrant | None:
        return self.store.get(RightsGrant, grant_id)

    def put_grant(self, grant: RightsGrant) -> None:
        self.store.put(grant)

    def list_grants(self) -> list[RightsGrant]:
        return self.store.list(RightsGrant, limit=100_000)

    def list_clearances(self) -> list[Clearance]:
        return [Clearance.model_validate(c) for c in self.store.get_setting(_CLEARANCES, [])]

    def put_clearance(self, clearance: Clearance) -> None:
        with self.store.tx():
            self._save([*self.list_clearances(), clearance])

    def void_clearances(self, subject_id: str) -> None:
        with self.store.tx():
            self._save([c.model_copy(update={"void": True}) if c.subject_id == subject_id else c for c in self.list_clearances()])

    def _save(self, rows: list[Clearance]) -> None:
        self.store.set_setting(_CLEARANCES, [c.model_dump(mode="json") for c in rows])

    def append_event(self, event: RightsEvent) -> None:
        _append(self.store, f"rights.{event.kind}", event.subject_id, event.model_dump_json())

    def events(self, subject_id: str | None = None) -> list[RightsEvent]:
        kinds = [f"rights.{k}" for k in RightsEvent.model_fields["kind"].annotation.__args__]  # type: ignore[union-attr]
        rows = self.store.conn.execute(f"SELECT json FROM events WHERE kind IN ({','.join('?' * len(kinds))}) AND (? IS NULL OR subject=?) ORDER BY id",
                                       (*kinds, subject_id, subject_id))
        return [RightsEvent.model_validate_json(r[0]) for r in rows]


class SqliteProvenanceRepo:
    def __init__(self, store: Store) -> None:
        self.store = store

    def append(self, record: ProvenanceRecord) -> None:
        with self.store.tx():
            last = self.last()
            if (record.seq, record.prev_hash) != ((last.seq + 1, last.hash) if last else (0, GENESIS)):
                raise ProvenanceError(f"sequence {record.seq} is taken or out of order")
            _append(self.store, _PROVENANCE, f"{record.kind}:{record.subject_id}", record.model_dump_json())

    def all(self) -> list[ProvenanceRecord]:
        return [ProvenanceRecord.model_validate_json(r[0])
                for r in self.store.conn.execute("SELECT json FROM events WHERE kind=? ORDER BY id", (_PROVENANCE,))]

    def last(self) -> ProvenanceRecord | None:
        return self._one("kind=?", _PROVENANCE)

    def latest(self, kind: str, subject_id: str) -> ProvenanceRecord | None:
        return self._one("kind=? AND subject=?", _PROVENANCE, f"{kind}:{subject_id}")

    def _one(self, where: str, *args: str) -> ProvenanceRecord | None:
        row = self.store.conn.execute(f"SELECT json FROM events WHERE {where} ORDER BY id DESC LIMIT 1", args).fetchone()
        return ProvenanceRecord.model_validate_json(row[0]) if row else None


class SqliteLedger:
    """The ledger table behind ``finance.Ledger``. Entries are only ever added."""

    def __init__(self, store: Store) -> None:
        self.store = store

    def append(self, entry: LedgerEntry) -> None:
        if not self.store.add_ledger(entry):
            raise LedgerError(f"entry '{entry.id}' already exists")

    def entries(self) -> list[LedgerEntry]:
        return self.store.ledger(limit=-1)


class Provenance:
    """source -> candidate -> clip -> package. The subject of a source is the *use* of a file: permission belongs to it."""

    def __init__(self, store: Store) -> None:
        self.store = store
        self.chain = ProvenanceChain(SqliteProvenanceRepo(store))

    def add(self, kind: str, subject: str, payload: dict[str, Any], parent: str | None = None) -> None:
        """Once per fact: doing the same work again after a crash adds nothing."""
        body = json.loads(json.dumps(payload))
        with self.store.tx():
            known = self.chain.repo.latest(kind, subject)
            if known and known.payload == body:
                return
            self.chain.append(kind, subject, body, parent)  # type: ignore[arg-type]
