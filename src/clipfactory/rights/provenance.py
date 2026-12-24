"""Where every clip came from, as a tamper-evident chain.

Each record holds the hash of the record written before it (so nothing can be changed or removed from
the middle) and the hash of its parent (source -> candidate -> clip -> package). A plain hash chain cannot
show that the newest records were cut off, or that someone rewrote all of it: store ``head()`` somewhere
else and pass it to ``verify``, or give the chain a secret key.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from clipfactory.core.models import M, now

Kind = Literal["source", "candidate", "clip", "package"]
PARENT_OF: dict[str, str | None] = {"source": None, "candidate": "source", "clip": "candidate", "package": "clip"}
GENESIS = "0" * 64


class ProvenanceError(ValueError):
    pass


class ProvenanceRecord(M):
    seq: int = Field(ge=0)
    kind: Kind
    subject_id: str
    parent_hash: str | None
    prev_hash: str
    payload: dict[str, Any]
    created_at: datetime
    hash: str


class Head(M):
    count: int
    hash: str


class ProvenanceRepo(Protocol):
    def append(self, record: ProvenanceRecord) -> None:
        """Must refuse a sequence number that is already taken."""
        ...

    def all(self) -> list[ProvenanceRecord]: ...

    def last(self) -> ProvenanceRecord | None: ...

    def latest(self, kind: str, subject_id: str) -> ProvenanceRecord | None: ...


class MemoryProvenanceRepo:
    def __init__(self) -> None:
        self._rows: list[ProvenanceRecord] = []

    def append(self, record: ProvenanceRecord) -> None:
        if record.seq != len(self._rows):
            raise ProvenanceError(f"sequence {record.seq} is taken or out of order")
        self._rows.append(record.model_copy(deep=True))

    def all(self) -> list[ProvenanceRecord]:
        return [r.model_copy(deep=True) for r in self._rows]

    def last(self) -> ProvenanceRecord | None:
        return self._rows[-1].model_copy(deep=True) if self._rows else None

    def latest(self, kind: str, subject_id: str) -> ProvenanceRecord | None:
        return next((r.model_copy(deep=True) for r in reversed(self._rows) if (r.kind, r.subject_id) == (kind, subject_id)), None)


def canonical(value: Any) -> bytes:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
    except (TypeError, ValueError) as e:
        raise ProvenanceError(f"payload is not plain JSON: {e}") from None


class ProvenanceChain:
    def __init__(self, repo: ProvenanceRepo | None = None, key: bytes | None = None):
        self.repo: ProvenanceRepo = repo if repo is not None else MemoryProvenanceRepo()
        self._key = key

    def _digest(self, record: ProvenanceRecord) -> str:
        body = canonical(record.model_dump(mode="json", exclude={"hash"}))
        return hmac.new(self._key, body, hashlib.sha256).hexdigest() if self._key else hashlib.sha256(body).hexdigest()

    def append(self, kind: Kind, subject_id: str, payload: BaseModel | dict[str, Any], parent_id: str | None = None,
               at: datetime | None = None) -> ProvenanceRecord:
        last = self.repo.last()                          # the whole chain is only read by ``verify``
        wants = PARENT_OF[kind]
        if (parent_id is None) != (wants is None):
            raise ProvenanceError(f"a {kind} needs {'no parent' if wants is None else f'a {wants} as its parent'}")
        parent = self.repo.latest(wants, parent_id) if wants and parent_id is not None else None
        if wants and parent is None:
            raise ProvenanceError(f"unknown {wants} '{parent_id}'; record it before its {kind}")
        body = json.loads(canonical(payload))
        if not isinstance(body, dict):
            raise ProvenanceError("payload must be an object")
        draft = ProvenanceRecord(seq=last.seq + 1 if last else 0, kind=kind, subject_id=subject_id, parent_hash=parent.hash if parent else None,
                                 prev_hash=last.hash if last else GENESIS, payload=body, created_at=at or now(), hash="")
        record = draft.model_copy(update={"hash": self._digest(draft)})
        self.repo.append(record)
        return record

    @staticmethod
    def _latest(rows: list[ProvenanceRecord], kind: str | None, subject_id: str) -> ProvenanceRecord | None:
        return next((r for r in reversed(rows) if r.kind == kind and r.subject_id == subject_id), None)

    def head(self) -> Head:
        last = self.repo.last()
        return Head(count=last.seq + 1 if last else 0, hash=last.hash if last else GENESIS)

    def verify(self, expected: Head | None = None) -> list[str]:
        """Problems found, in plain words. Empty means the chain is intact."""
        problems: list[str] = []
        rows = self.repo.all()
        prev, seen = GENESIS, {}
        for i, r in enumerate(rows):
            where = f"record {i} ({r.kind} {r.subject_id})"
            if r.seq != i:
                problems.append(f"{where}: out of order or a record is missing before it")
            if r.prev_hash != prev:
                problems.append(f"{where}: does not follow the record before it")
            if not hmac.compare_digest(self._digest(r), r.hash):
                problems.append(f"{where}: contents were changed after it was written")
            wants = PARENT_OF[r.kind]
            if wants is None:
                if r.parent_hash is not None:
                    problems.append(f"{where}: a source cannot have a parent")
            elif seen.get(r.parent_hash) != wants:
                problems.append(f"{where}: its {wants} is not on record")
            seen[r.hash] = r.kind
            prev = r.hash
        if expected and (len(rows) < expected.count or (expected.count and rows[expected.count - 1].hash != expected.hash)):
            problems.append("records that existed earlier were removed or rewritten")
        return problems

    def lineage(self, kind: Kind, subject_id: str) -> list[ProvenanceRecord]:
        """From the original source down to this item."""
        rows = self.repo.all()
        item = self._latest(rows, kind, subject_id)
        if item is None:
            raise ProvenanceError(f"no {kind} '{subject_id}' on record")
        by_hash = {r.hash: r for r in rows}
        path = [item]
        while path[-1].parent_hash is not None:
            parent = by_hash.get(path[-1].parent_hash)
            if parent is None or parent.seq >= path[-1].seq:
                raise ProvenanceError(f"the {path[-1].kind} '{path[-1].subject_id}' has no parent on record")
            path.append(parent)
        return path[::-1]
