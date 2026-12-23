"""What happened, in order. The database is the record; a JSONL file per UTC day is a convenience copy.

Writers are serialised, so ids become visible in increasing order and a reader that remembers the last id it saw
misses nothing.
"""
from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .db import Store
from .records import Event
from .secretscan import redact_value


class Events:
    def __init__(self, store: Store, jsonl_dir: str | Path | None = None) -> None:
        self.store = store
        self.dir = Path(jsonl_dir) if jsonl_dir else None
        if self.dir:
            self.dir.mkdir(parents=True, exist_ok=True)

    def emit(self, kind: str, subject: str | None = None, *, level: str = "info", **data: Any) -> Event:
        """Record one event. Inside ``store.tx()`` it is part of that transaction. Key-like strings are masked."""
        clean = redact_value(json.loads(json.dumps(data, default=str)))
        at = self.store.clock()
        with self.store.tx() as c:
            cur = c.execute("INSERT INTO events (at, level, kind, subject, json) VALUES (?,?,?,?,?)",
                            (at, level, kind, subject, json.dumps(clean, ensure_ascii=False)))
            event = Event(id=cur.lastrowid or 0, at=at, level=level, kind=kind, subject=subject, data=clean)
            if self.dir:
                self.store.after_commit(lambda: self._append(event))
        return event

    def _append(self, event: Event) -> None:
        assert self.dir
        day = datetime.fromtimestamp(event.at, UTC).date().isoformat()
        line = (event.model_dump_json() + "\n").encode()
        try:
            fd = os.open(self.dir / f"events-{day}.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o640)
            try:
                os.write(fd, line)                       # one append call, so lines from several processes do not mix
            finally:
                os.close(fd)
        except OSError:
            pass                                         # a full disk must not fail work that is already recorded

    def tail(self, after_id: int = 0, *, kinds: Sequence[str] | None = None, subject: str | None = None, limit: int = 500) -> list[Event]:
        """Events after ``after_id``, oldest first. A kind ending in ``.`` or ``*`` matches by prefix."""
        sql, args = "SELECT * FROM events WHERE id>?", [after_id]
        if kinds:
            sql += " AND (" + " OR ".join("substr(kind, 1, ?)=?" if k.endswith(("*", ".")) else "kind=?" for k in kinds) + ")"
            for k in kinds:
                p = k.rstrip("*")
                args += [len(p), p] if k.endswith(("*", ".")) else [k]
        if subject is not None:
            sql, args = sql + " AND subject=?", [*args, subject]
        rows = self.store.conn.execute(sql + " ORDER BY id LIMIT ?", (*args, limit))
        return [Event(id=r["id"], at=r["at"], level=r["level"], kind=r["kind"], subject=r["subject"], data=json.loads(r["json"])) for r in rows]

    def last_id(self) -> int:
        return self.store.conn.execute("SELECT coalesce(max(id), 0) FROM events").fetchone()[0]

    def subscribe(self, after_id: int | None = None, *, kinds: Sequence[str] | None = None, poll_s: float = 0.5, heartbeat_s: float = 15.0,
                  stop: threading.Event | None = None) -> Iterator[Event | None]:
        """Yields events for ever, and None as a heartbeat when it is quiet. ``after_id=None`` starts now."""
        last = self.last_id() if after_id is None else after_id
        stop = stop or threading.Event()
        quiet_since = time.monotonic()
        while not stop.is_set():
            batch = self.tail(last, kinds=kinds)
            for event in batch:
                last = event.id
                yield event
            if batch:
                quiet_since = time.monotonic()
                continue
            if time.monotonic() - quiet_since >= heartbeat_s:
                quiet_since = time.monotonic()
                yield None
            stop.wait(poll_s)


def to_sse(event: Event | None) -> str:
    """Server-sent-events framing. The browser sends the id back as Last-Event-ID; pass it as ``after_id``."""
    if event is None:
        return ": keep-alive\n\n"
    return f"id: {event.id}\nevent: {event.kind}\ndata: {event.model_dump_json()}\n\n"
