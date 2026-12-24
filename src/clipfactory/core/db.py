"""One SQLite file holds all state: records, queue, audit trail, money and leases.

How it stays correct with several worker processes:

* WAL, ``synchronous=FULL``: a killed process loses at most its open transaction.
* Every write is a short ``BEGIN IMMEDIATE`` transaction taken under an OS file lock (``<db>.lock``). The lock also
  covers checkpoints. SQLite before 3.51.3 can corrupt a WAL database when two connections write or checkpoint at
  the same instant (https://www.sqlite.org/wal.html, "WAL-reset bug") and Ubuntu 24.04 ships 3.45. So write through
  ``Store.tx()``, not through a connection of your own.
* Jobs, stages and permits are leases with a random token. Work is handed to one holder at a time; a holder whose
  lease expired and was taken over cannot record a result (``LeaseLost``). Effects outside the database are therefore
  at-least-once and must be idempotent, which content-addressed stages are.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import random
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from importlib import resources
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from . import host
from . import models as m
from .config import Config, ConfigError
from .ids import content_hash, new_id
from .models import Approval, Clip, Job, MetricsSnapshot, Permit, StageRun, load

T = TypeVar("T", bound=BaseModel)


class StoreError(RuntimeError):
    pass


class LeaseLost(StoreError):
    """Someone else owns this work now. Throw your result away."""


class ConflictError(StoreError):
    """The record is not in the state this change expected."""


# ------------------------------------------------------------------ how objects map to rows
@dataclass(frozen=True)
class _Table:
    name: str
    key: tuple[str, ...]
    columns: Callable[[Any], dict[str, Any]]


def _iso(d: date | datetime | None) -> str | None:
    return d.isoformat() if d else None


_TABLES: dict[type[BaseModel], _Table] = {
    m.Creator: _Table("creators", ("id",), lambda o: {"id": o.id, "name": o.name, "niche": o.niche}),
    m.Campaign: _Table("campaigns", ("id",), lambda o: {
        "id": o.id, "name": o.name, "marketplace": o.marketplace, "creator_id": o.creator_id, "status": o.status,
        "deadline": _iso(o.deadline), "operator_accepted_terms": int(o.operator_accepted_terms)}),
    m.RightsGrant: _Table("grants", ("id",), lambda o: {
        "id": o.id, "creator_id": o.creator_id, "campaign_id": o.campaign_id, "permission": o.permission.value,
        "expires_on": _iso(o.expires_on), "human_confirmed": int(o.human_confirmed)}),
    m.Source: _Table("sources", ("id",), lambda o: {"id": o.id, "creator_id": o.creator_id, "sha256": o.sha256}),
    m.SourceUse: _Table("source_uses", ("id",), lambda o: {
        "id": o.id, "source_id": o.source_id, "grant_id": o.grant_id, "campaign_id": o.campaign_id}),
    m.Candidate: _Table("candidates", ("id",), lambda o: {
        "id": o.id, "source_id": o.source_id, "start_s": o.start, "end_s": o.end, "score": o.score, "method": o.method}),
    m.EditPlan: _Table("plans", ("id",), lambda o: {
        "id": o.id, "candidate_id": o.candidate_id, "source_id": o.source_id, "style": o.style, "profile": o.profile}),
    m.RenderResult: _Table("renders", ("plan_id", "sha256"), lambda o: {
        "plan_id": o.plan_id, "sha256": o.sha256, "encoder": o.encoder, "size_bytes": o.size_bytes}),
    Clip: _Table("clips", ("id",), lambda o: {
        "id": o.id, "candidate_id": o.candidate_id, "source_id": o.source_id, "use_id": o.use_id, "plan_id": o.plan_id,
        "campaign_id": o.campaign_id, "render_sha256": o.render_sha256, "state": o.state.value}),
    m.QAReport: _Table("qa_reports", ("clip_id", "revision"), lambda o: {
        "clip_id": o.clip_id, "revision": o.revision, "render_sha256": o.render_sha256, "verdict": o.verdict, "score": o.score}),
    m.Preference: _Table("preferences", ("id",), lambda o: {
        "id": o.id, "winner": o.winner, "loser": o.loser, "rater": o.rater.name, "blind": int(o.blind)}),
    m.PublishPackage: _Table("packages", ("clip_id", "platform"), lambda o: {
        "clip_id": o.clip_id, "platform": o.platform, "scheduled_for": _iso(o.scheduled_for)}),
    m.Publication: _Table("publications", ("id",), lambda o: {
        "id": o.id, "clip_id": o.clip_id, "platform": o.platform, "account": o.account, "state": o.state, "render_sha256": o.render_sha256,
        "remote_id": o.remote_id, "posted_at": _iso(o.posted_at)}),
    m.Submission: _Table("submissions", ("id",), lambda o: {
        "id": o.id, "clip_id": o.clip_id, "campaign_id": o.campaign_id, "platform": o.platform, "status": o.status,
        "post_url": o.post_url}),
}

S = m.ClipState
_MOVES: dict[m.ClipState, set[m.ClipState]] = {
    S.PLANNED: {S.RENDERED, S.REJECTED, S.RETIRED},
    S.RENDERED: {S.PLANNED, S.QA_FAILED, S.AWAITING_APPROVAL, S.REJECTED, S.RETIRED},
    S.QA_FAILED: {S.PLANNED, S.RENDERED, S.REJECTED, S.RETIRED},
    S.AWAITING_APPROVAL: {S.PLANNED, S.APPROVED, S.REJECTED, S.RETIRED},
    S.APPROVED: {S.AWAITING_APPROVAL, S.PUBLISHED, S.REJECTED, S.RETIRED},
    S.REJECTED: {S.PLANNED, S.RETIRED},
    S.PUBLISHED: {S.SUBMITTED, S.RETIRED},
    S.SUBMITTED: {S.RETIRED},
    S.RETIRED: set(),
}
_FROZEN = {S.APPROVED, S.PUBLISHED, S.SUBMITTED}         # the approved bytes may no longer be swapped


class _Local(threading.local):
    conn: sqlite3.Connection | None = None
    lock_fd: int = -1
    pid: int = 0
    depth: int = 0
    after: list[Callable[[], None]]


_ABANDONED: list[Any] = []                               # connections inherited over fork(): never touch, never close


class Store:
    def __init__(self, path: str | Path, *, busy_timeout_s: float = 15.0, clock: Callable[[], float] = time.time,
                 lease_s: float = 120.0, max_attempts: int = 4, backoff_base_s: float = 10.0, backoff_max_s: float = 1800.0,
                 migrate: bool = True, migrations: Sequence[tuple[int, str, str]] | None = None) -> None:
        self.path = Path(path)
        self.clock = clock
        self.busy_timeout_s = busy_timeout_s
        self.lease_s, self.max_attempts = lease_s, max_attempts
        self.backoff_base_s, self.backoff_max_s = backoff_base_s, backoff_max_s
        self._migrations = list(migrations) if migrations is not None else load_migrations()
        self._local = _Local()
        self._open: list[tuple[threading.Thread, sqlite3.Connection, int]] = []
        self._open_guard = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if migrate:
            self.migrate()

    @classmethod
    def open(cls, cfg: Config, **kw: Any) -> Store:
        q = cfg.queue
        if why := host.disk_problem(cfg.paths.resolved("db")):
            raise ConfigError(f"{why}. Put paths.data_dir on a disk of this machine: {cfg.paths.data_dir}")
        return cls(cfg.paths.resolved("db"), busy_timeout_s=cfg.db.busy_timeout_s, lease_s=q.lease_s,
                   max_attempts=q.max_attempts, backoff_base_s=q.backoff_base_s, backoff_max_s=q.backoff_max_s, **kw)

    # -------------------------------------------------------------- connections and transactions
    @property
    def conn(self) -> sqlite3.Connection:
        """This thread's connection. Use it to read; write inside ``tx()``."""
        loc = self._local
        if loc.conn is not None and loc.pid == os.getpid():
            return loc.conn
        if loc.conn is not None:
            _ABANDONED.append(loc.conn)
            with contextlib.suppress(OSError):
                os.close(loc.lock_fd)
        loc.pid, loc.depth, loc.after = os.getpid(), 0, []
        loc.lock_fd = os.open(f"{self.path}.lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
        conn = sqlite3.connect(self.path, timeout=self.busy_timeout_s, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        with self._locked(loc.lock_fd):
            conn.execute("PRAGMA journal_mode=WAL").fetchone()
            conn.execute("PRAGMA synchronous=FULL")
            if host.MAC:                                 # past the disk's own cache; plain fsync stops there on a Mac
                conn.execute("PRAGMA fullfsync=ON")
                conn.execute("PRAGMA checkpoint_fullfsync=ON")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA recursive_triggers=ON")
        loc.conn = conn
        self._reap_dead_threads()
        with self._open_guard:
            self._open.append((threading.current_thread(), conn, loc.lock_fd))
        return conn

    def _reap_dead_threads(self) -> None:
        with self._open_guard:
            dead = [x for x in self._open if not x[0].is_alive()]
            self._open = [x for x in self._open if x[0].is_alive()]
        for _, conn, fd in dead:
            self._close(conn, fd)

    def _close(self, conn: sqlite3.Connection, fd: int) -> None:
        try:
            with self._locked(fd):                       # the last close checkpoints
                conn.close()
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)

    def close(self) -> None:
        with self._open_guard:
            everything, self._open = self._open, []
        if self._local.pid not in (0, os.getpid()):
            return
        for _, conn, fd in everything:
            self._close(conn, fd)
        self._local = _Local()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @contextlib.contextmanager
    def _locked(self, fd: int) -> Iterator[None]:
        deadline = time.monotonic() + self.busy_timeout_s
        pause = 0.0005
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise StoreError(f"database busy for more than {self.busy_timeout_s:g} s: {self.path}") from None
                time.sleep(pause * random.uniform(0.5, 1.5))
                pause = min(pause * 2, 0.01)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)

    @contextlib.contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        """A write transaction. Keep it short: no model calls, no rendering. Nested use is a savepoint."""
        conn, loc = self.conn, self._local
        if loc.depth:
            name, mark = f"sp{loc.depth}", len(loc.after)
            conn.execute(f"SAVEPOINT {name}")
            loc.depth += 1
            try:
                yield conn
            except BaseException:
                conn.execute(f"ROLLBACK TO {name}")
                conn.execute(f"RELEASE {name}")
                del loc.after[mark:]
                raise
            else:
                conn.execute(f"RELEASE {name}")
            finally:
                loc.depth -= 1
            return
        with self._locked(loc.lock_fd):
            conn.execute("BEGIN IMMEDIATE")
            loc.depth, loc.after = 1, []
            try:
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                loc.after = []
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            finally:
                loc.depth = 0
        done, loc.after = loc.after, []
        for fn in done:
            fn()

    def after_commit(self, fn: Callable[[], None]) -> None:
        """Run ``fn`` once the surrounding transaction is durable, or now if there is none."""
        if self._local.depth and self._local.pid == os.getpid():
            self._local.after.append(fn)
        else:
            fn()

    # -------------------------------------------------------------- schema, health, backup
    @property
    def schema_version(self) -> int:
        has = self.conn.execute("SELECT 1 FROM sqlite_master WHERE name='schema_migrations'").fetchone()
        return self.conn.execute("SELECT coalesce(max(version), 0) FROM schema_migrations").fetchone()[0] if has else 0

    def migrate(self) -> list[int]:
        """Apply missing migrations, each in its own transaction. Never backwards, never edited in place."""
        known = {v: (name, content_hash(sql)) for v, name, sql in self._migrations}
        if self.schema_version and any(v > self.schema_version for v in known):
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
            self.backup(self.path.with_name(f"{self.path.name}.pre-migration-v{self.schema_version}-{stamp}"))
        applied = []
        with self.tx() as c:
            c.execute("CREATE TABLE IF NOT EXISTS schema_migrations "
                      "(version INTEGER PRIMARY KEY, name TEXT NOT NULL, hash TEXT NOT NULL, applied_at REAL NOT NULL) STRICT")
            for row in c.execute("SELECT version, name, hash FROM schema_migrations").fetchall():
                if row["version"] not in known:
                    raise StoreError(f"this database is at schema {row['version']}, newer than this program knows; update the program")
                if known[row["version"]][1] != row["hash"]:
                    raise StoreError(f"migration {row['name']} was edited after it was applied; add a new migration instead")
        for version, name, sql in self._migrations:
            with self.tx() as c:                         # re-check inside: another process may have won
                if c.execute("SELECT 1 FROM schema_migrations WHERE version=?", (version,)).fetchone():
                    continue
                for statement in split_sql(sql):
                    c.execute(statement)
                c.execute("INSERT INTO schema_migrations VALUES (?,?,?,?)", (version, name, known[version][1], self.clock()))
                applied.append(version)
        return applied

    def integrity_check(self) -> list[str]:
        """Empty means healthy."""
        problems = [r[0] for r in self.conn.execute("PRAGMA integrity_check") if r[0] != "ok"]
        problems += [f"{r[0]} row {r[1]} points to a missing {r[2]}" for r in self.conn.execute("PRAGMA foreign_key_check")]
        return problems

    def backup(self, dest: str | Path) -> Path:
        """A consistent single-file copy while workers keep running. The name appears only once it checks out."""
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f".{dest.name}.{os.getpid()}.tmp")
        tmp.unlink(missing_ok=True)
        try:
            with contextlib.closing(sqlite3.connect(tmp)) as out:
                self.conn.backup(out, pages=2000, sleep=0.01)
                out.execute("PRAGMA journal_mode=DELETE").fetchone()
                if (state := out.execute("PRAGMA integrity_check").fetchone()[0]) != "ok":
                    raise StoreError(f"backup failed its integrity check: {state}")
            fd = os.open(tmp, os.O_RDONLY)
            try:
                host.fsync(fd)
            finally:
                os.close(fd)
            os.replace(tmp, dest)
            fsync_dir(dest.parent)
        finally:
            tmp.unlink(missing_ok=True)
        return dest

    # -------------------------------------------------------------- records
    def put(self, obj: T) -> T:
        """Insert or update any contract object that has its own identity."""
        table, obj = _table(type(obj)), _sound(obj)
        cols = table.columns(obj)
        now = self.clock()
        with self.tx() as c:
            if isinstance(obj, Clip):
                self._guard_clip(obj)
            cols |= {"json": obj.model_dump_json(), "created_at": now, "updated_at": now}
            sets = ", ".join(f"{k}=excluded.{k}" for k in cols if k not in (*table.key, "created_at"))
            c.execute(f"INSERT INTO {table.name} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))}) "
                      f"ON CONFLICT ({', '.join(table.key)}) DO UPDATE SET {sets}", tuple(cols.values()))
        return obj

    def get(self, model: type[T], *key: str | int) -> T | None:
        table = _table(model)
        if len(key) != len(table.key):
            raise TypeError(f"{model.__name__} is found by {', '.join(table.key)}")
        row = self.conn.execute(f"SELECT json FROM {table.name} WHERE {' AND '.join(f'{k}=?' for k in table.key)}", key).fetchone()
        return load(model, row[0]) if row else None

    def list(self, model: type[T], *, order: str = "created_at", desc: bool = False, limit: int = 1000, offset: int = 0,
             **where: Any) -> list[T]:
        """``store.list(Candidate, source_id=x, order="score", desc=True)``. A sequence value means any of them."""
        table = _table(model)
        allowed = {r["name"] for r in self.conn.execute(f"PRAGMA table_info({table.name})")}
        if unknown := {order, *where} - allowed:
            raise ValueError(f"{table.name} has no column {', '.join(sorted(unknown))}")
        sql, args = _where(where)
        rows = self.conn.execute(f"SELECT json FROM {table.name}{sql} ORDER BY {order} {'DESC' if desc else 'ASC'}, rowid "
                                 "LIMIT ? OFFSET ?", (*args, limit, offset))
        return [load(model, r[0]) for r in rows]

    # -------------------------------------------------------------- clips and approval
    def _guard_clip(self, clip: Clip) -> None:
        old = self.get(Clip, clip.id)
        if old is None:
            if clip.state is not S.PLANNED:
                raise ConflictError("a new clip starts as 'planned'; use set_clip_state to move it")
        elif clip.state is not old.state:
            raise ConflictError("put() does not change a clip's state; use set_clip_state or approve")
        elif old.state in _FROZEN and (clip.render_sha256, clip.plan_id) != (old.render_sha256, old.plan_id):
            raise ConflictError(f"clip {clip.id} is {old.state}: its render cannot be replaced without a new approval")

    def set_clip_state(self, clip_id: str, state: m.ClipState, *, expected: m.ClipState | None = None,
                       render_sha256: str | None = None) -> Clip:
        """Move a clip along the allowed path. ``approved`` and ``published`` need a human approval of these bytes."""
        with self.tx() as c:
            clip = self.get(Clip, clip_id)
            if clip is None:
                raise ConflictError(f"no clip {clip_id}")
            if expected is not None and clip.state is not expected:
                raise ConflictError(f"clip {clip_id} is {clip.state}, expected {expected}")
            if state not in _MOVES[clip.state]:
                raise ConflictError(f"a clip cannot go from {clip.state} to {state}")
            if render_sha256:
                if clip.state in _FROZEN or state in _FROZEN:
                    raise ConflictError("the render cannot be changed at or after approval")
                clip.render_sha256 = render_sha256
            if state in (S.APPROVED, S.PUBLISHED):
                last = self.approval(clip_id)
                if not (last and last.outcome == "approved" and last.render_sha256 == clip.render_sha256):
                    raise ConflictError(f"clip {clip_id} has no human approval for its current render")
            clip.state = state
            clip = _sound(clip)
            c.execute("UPDATE clips SET state=?, render_sha256=?, json=?, updated_at=? WHERE id=?",
                      (state.value, clip.render_sha256, clip.model_dump_json(), self.clock(), clip_id))
        return clip

    def approve(self, clip_id: str, *, actor: m.Actor, method: str, render_sha256: str, outcome: str = "approved", note: str | None = None,
                reasons: Sequence[str] = (), seconds: float | None = None, text_hashes: Mapping[str, str] | None = None) -> Clip:
        """Record an answer about exactly these bytes and move the clip. Outcomes: approved, rejected, revoked.

        ``actor`` is who the caller authenticated and ``method`` is how (web_session, api_token, cli). Anyone may
        reject or revoke; only a person can approve. ``text_hashes`` says which words were shown with the clip.
        """
        target = {"approved": S.APPROVED, "rejected": S.REJECTED, "revoked": S.AWAITING_APPROVAL}.get(outcome)
        if target is None:
            raise ValueError("outcome must be approved, rejected or revoked")
        if not actor.name.strip():
            raise ValueError("an approval needs the name of the person who gave it")
        if method == "unrecorded":
            raise ValueError("an approval needs to say how the person was authenticated")
        answer = Approval(id=0, clip_id=clip_id, render_sha256=render_sha256, outcome=outcome, actor=actor, method=method, note=note,
                          reasons=list(reasons), seconds=seconds, text_hashes=dict(text_hashes or {}), created_at=self.clock())
        with self.tx() as c:
            clip = self.get(Clip, clip_id)
            if clip is None:
                raise ConflictError(f"no clip {clip_id}")
            if clip.render_sha256 != render_sha256:
                raise ConflictError("the render changed after it was reviewed; look at the current one")
            if outcome == "revoked" and clip.state is not S.APPROVED:
                raise ConflictError("only an approved clip can have its approval revoked")
            c.execute("INSERT INTO approvals (clip_id, render_sha256, outcome, approver, actor_kind, method, note, reasons, seconds, text_hashes, created_at) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (clip_id, render_sha256, outcome, actor.name, actor.kind, answer.method, note, json.dumps(answer.reasons), seconds,
                       json.dumps(answer.text_hashes), answer.created_at))
            return self.set_clip_state(clip_id, target)

    def approval(self, clip_id: str) -> Approval | None:
        """The latest answer. Compare its render hash with what you are about to act on."""
        row = self.conn.execute("SELECT * FROM approvals WHERE clip_id=? ORDER BY id DESC LIMIT 1", (clip_id,)).fetchone()
        return _approval(row) if row else None

    def approvals(self, clip_id: str | None = None) -> list[Approval]:
        """Every answer in the order it was given."""
        return [_approval(r) for r in self.conn.execute("SELECT * FROM approvals WHERE ? IS NULL OR clip_id=? ORDER BY id", (clip_id, clip_id))]

    # -------------------------------------------------------------- audit, money, metrics
    def add_decision(self, subject: str, decision: m.Decision) -> int:
        decision = _sound(decision)
        with self.tx() as c:
            return c.execute("INSERT INTO decisions (subject, action, outcome, json, created_at) VALUES (?,?,?,?,?)",
                             (subject, decision.action, decision.outcome, decision.model_dump_json(), self.clock())).lastrowid or 0

    def decisions(self, subject: str, limit: int = 100) -> list[m.Decision]:
        rows = self.conn.execute("SELECT json FROM decisions WHERE subject=? ORDER BY id DESC LIMIT ?", (subject, limit))
        return [load(m.Decision, r[0]) for r in rows]

    def add_ledger(self, entry: m.LedgerEntry) -> bool:
        """Append. True if new, False if this exact entry was already there. Same id with other content is an error."""
        entry = _sound(entry)
        with self.tx() as c:
            row = c.execute("SELECT json FROM ledger WHERE id=?", (entry.id,)).fetchone()
            if row:
                if load(m.LedgerEntry, row[0]) == entry:
                    return False
                raise ConflictError(f"ledger entry {entry.id} exists with other content; add a correcting entry")
            c.execute("INSERT INTO ledger (id, kind, earning_id, amount_micros, clip_id, campaign_id, source, occurred_at, evidence, external_ref, "
                      "json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                      (entry.id, entry.kind.value, entry.earning_id, entry.amount_micros, entry.clip_id, entry.campaign_id, entry.source,
                       entry.occurred_at.timestamp(), entry.evidence, entry.external_ref, entry.model_dump_json(), self.clock()))
        return True

    def ledger(self, *, limit: int = 1000, **where: Any) -> list[m.LedgerEntry]:
        _only(where, {"kind", "earning_id", "clip_id", "campaign_id", "source", "external_ref"})
        sql, args = _where(where)
        rows = self.conn.execute(f"SELECT json FROM ledger{sql} ORDER BY seq LIMIT ?", (*args, limit))
        return [load(m.LedgerEntry, r[0]) for r in rows]

    def ledger_totals(self, **where: Any) -> dict[str, int]:
        """Micro-USD per kind. The kinds are never added together here: an estimate is not income."""
        _only(where, {"clip_id", "campaign_id", "source"})
        sql, args = _where(where)
        rows = self.conn.execute(f"SELECT kind, sum(amount_micros) FROM ledger{sql} GROUP BY kind", args)
        return {k.value: 0 for k in m.LedgerKind} | {r[0]: r[1] for r in rows}

    def add_metrics(self, snap: MetricsSnapshot) -> None:
        snap = _sound(snap)
        with self.tx() as c:
            c.execute("INSERT INTO metrics (clip_id, platform, captured_at, views, qualified_views, json, created_at) VALUES (?,?,?,?,?,?,?) "
                      "ON CONFLICT DO UPDATE SET views=excluded.views, qualified_views=excluded.qualified_views, json=excluded.json",
                      (snap.clip_id, snap.platform, snap.captured_at.timestamp(), snap.views, snap.qualified_views,
                       snap.model_dump_json(), self.clock()))

    def metrics(self, clip_id: str, platform: str | None = None) -> list[MetricsSnapshot]:
        sql, args = _where({"clip_id": clip_id} | ({"platform": platform} if platform else {}))
        return [load(MetricsSnapshot, r[0])
                for r in self.conn.execute(f"SELECT json FROM metrics{sql} ORDER BY captured_at", args)]

    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        with self.tx() as c:
            c.execute("INSERT INTO settings VALUES (?,?,?) ON CONFLICT DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                      (key, json.dumps(value), self.clock()))

    # -------------------------------------------------------------- queue
    def enqueue(self, kind: str, payload: dict[str, Any] | None = None, *, priority: int = 0, depends_on: Iterable[str] = (),
                delay_s: float = 0.0, max_attempts: int | None = None, dedupe_key: str | None = None) -> str:
        """Returns the job id. With a ``dedupe_key`` that is already queued or running, returns that job instead."""
        now, job_id = self.clock(), new_id("job")
        deps = sorted(set(depends_on))
        with self.tx() as c:
            if dedupe_key and (row := c.execute("SELECT id FROM jobs WHERE dedupe_key=? AND state IN ('queued','running')",
                                                (dedupe_key,)).fetchone()):
                return row["id"]
            states = {r["id"]: r["state"] for d in deps for r in c.execute("SELECT id, state FROM jobs WHERE id=?", (d,))}
            if missing := set(deps) - set(states):
                raise ValueError(f"unknown job in depends_on: {', '.join(sorted(missing))}")
            doomed = any(s in ("dead", "cancelled") for s in states.values())
            c.execute("INSERT INTO jobs (id, kind, payload, priority, state, max_attempts, run_after, dedupe_key, dead_reason, created_at, "
                      "updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (job_id, kind, json.dumps(payload or {}, allow_nan=False), priority, "dead" if doomed else "queued", max_attempts or self.max_attempts,
                       now + delay_s, dedupe_key, "dependency" if doomed else None, now, now))
            c.executemany("INSERT INTO job_deps VALUES (?,?)", [(job_id, d) for d in deps])
        return job_id

    def claim(self, worker: str, kinds: Sequence[str] | None = None, *, lease_s: float | None = None) -> Job | None:
        """Take the best ready job, or None. The job is ours until the lease runs out; renew it for long work."""
        now = self.clock()
        paused = set(self.get_setting("queue.paused", []))
        if "*" in paused or (kinds is not None and not set(kinds) - paused):
            return None
        with self.tx() as c:
            self._reap(c, now)
            sql, args = "", []
            if kinds is not None:
                sql += f" AND kind IN ({','.join('?' * len(kinds))})"
                args += list(kinds)
            if paused:
                sql += f" AND kind NOT IN ({','.join('?' * len(paused))})"
                args += sorted(paused)
            row = c.execute(
                "SELECT id FROM jobs j WHERE state='queued' AND paused=0 AND run_after<=?" + sql +
                " AND NOT EXISTS (SELECT 1 FROM job_deps d JOIN jobs p ON p.id=d.depends_on WHERE d.job_id=j.id AND p.state<>'done')"
                " ORDER BY priority DESC, created_at, rowid LIMIT 1", (now, *args)).fetchone()
            if row is None:
                return None
            c.execute("UPDATE jobs SET state='running', attempts=attempts+1, lease_owner=?, lease_token=?, lease_until=?, updated_at=? WHERE id=?",
                      (worker, new_id("lease"), now + (lease_s or self.lease_s), now, row["id"]))
            return self.job(row["id"])

    def _reap(self, c: sqlite3.Connection, now: float) -> None:
        for r in c.execute("SELECT id, attempts, max_attempts, lease_owner FROM jobs WHERE state='running' AND lease_until<?", (now,)).fetchall():
            self._failed(c, r["id"], r["attempts"], r["max_attempts"], f"worker {r['lease_owner']} stopped answering", None, True)

    def _failed(self, c: sqlite3.Connection, job_id: str, attempts: int, max_attempts: int, error: str, retry_after_s: float | None,
                retry: bool) -> str:
        now = self.clock()
        if not retry or attempts >= max_attempts:
            c.execute("UPDATE jobs SET state='dead', dead_reason=?, error=?, lease_owner=NULL, lease_token=NULL, lease_until=NULL, updated_at=? WHERE id=?",
                      ("attempts" if retry else "fatal", error, now, job_id))
            self._doom(c, job_id, now)
            return "dead"
        wait = retry_after_s
        if wait is None:
            wait = min(self.backoff_max_s, self.backoff_base_s * 2 ** (attempts - 1)) * random.uniform(0.75, 1.25)
        c.execute("UPDATE jobs SET state='queued', error=?, run_after=?, lease_owner=NULL, lease_token=NULL, lease_until=NULL, updated_at=? WHERE id=?",
                  (error, now + wait, now, job_id))
        return "queued"

    def _doom(self, c: sqlite3.Connection, job_id: str, now: float) -> None:
        """Whatever waits on a job that will never finish is dead too, and says why."""
        c.execute("WITH RECURSIVE down(id) AS (SELECT job_id FROM job_deps WHERE depends_on=? UNION "
                  "SELECT d.job_id FROM job_deps d JOIN down ON d.depends_on=down.id) "
                  "UPDATE jobs SET state='dead', dead_reason='dependency', error=?, updated_at=? WHERE state='queued' AND id IN down",
                  (job_id, f"needs job {job_id}, which did not finish", now))

    def _owned(self, c: sqlite3.Connection, job: Job) -> sqlite3.Row:
        row = c.execute("SELECT * FROM jobs WHERE id=? AND state='running' AND lease_token=?", (job.id, job.lease_token)).fetchone()
        if row is None:
            raise LeaseLost(f"job {job.id} is no longer held by this worker")
        return row

    def complete_job(self, job: Job, result: Any = None) -> None:
        with self.tx() as c:
            self._owned(c, job)
            c.execute("UPDATE jobs SET state='done', result=?, error=NULL, lease_owner=NULL, lease_token=NULL, lease_until=NULL, updated_at=? WHERE id=?",
                      (json.dumps(result, allow_nan=False), self.clock(), job.id))

    def fail_job(self, job: Job, error: str, *, retry: bool = True, retry_after_s: float | None = None) -> str:
        """Returns the new state: ``queued`` (will retry after backoff) or ``dead`` (dead letter)."""
        with self.tx() as c:
            row = self._owned(c, job)
            return self._failed(c, job.id, row["attempts"], row["max_attempts"], error, retry_after_s, retry)

    def defer_job(self, job: Job, delay_s: float, reason: str) -> None:
        """Not a failure: the GPU is taken, a quota resets later. Gives the attempt back."""
        with self.tx() as c:
            self._owned(c, job)
            c.execute("UPDATE jobs SET state='queued', attempts=attempts-1, error=?, run_after=?, lease_owner=NULL, lease_token=NULL, "
                      "lease_until=NULL, updated_at=? WHERE id=?", (reason, self.clock() + delay_s, self.clock(), job.id))

    def renew_job(self, job: Job, lease_s: float | None = None) -> None:
        with self.tx() as c:
            self._owned(c, job)
            c.execute("UPDATE jobs SET lease_until=? WHERE id=?", (self.clock() + (lease_s or self.lease_s), job.id))

    @contextlib.contextmanager
    def keep_job(self, job: Job, lease_s: float | None = None) -> Iterator[threading.Event]:
        """Renew in the background while the body runs. The yielded event is set if the lease was lost: stop working."""
        lease, stop, lost = lease_s or self.lease_s, threading.Event(), threading.Event()

        def beat() -> None:
            while not stop.wait(lease / 3):
                try:
                    self.renew_job(job, lease)
                except LeaseLost:
                    lost.set()
                    return
                except (StoreError, sqlite3.Error):
                    continue                             # busy now; two more tries before the lease ends

        thread = threading.Thread(target=beat, name=f"lease-{job.id}", daemon=True)
        thread.start()
        try:
            yield lost
        finally:
            stop.set()
            thread.join()

    def job(self, job_id: str) -> Job | None:
        row = self.conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return _job(row) if row else None

    def jobs(self, *, limit: int = 200, **where: Any) -> list[Job]:
        _only(where, {"state", "kind", "dedupe_key", "dead_reason"})
        sql, args = _where(where)
        return [_job(r) for r in self.conn.execute(f"SELECT * FROM jobs{sql} ORDER BY created_at DESC, rowid DESC LIMIT ?", (*args, limit))]

    def queue_counts(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        for r in self.conn.execute("SELECT kind, state, count(*) n FROM jobs GROUP BY kind, state"):
            out.setdefault(r["kind"], {})[r["state"]] = r["n"]
        return out

    def cancel_job(self, job_id: str) -> bool:
        """Stops queued work now. A running worker finds out at its next renew or complete (LeaseLost)."""
        with self.tx() as c:
            now = self.clock()
            n = c.execute("UPDATE jobs SET state='cancelled', lease_owner=NULL, lease_token=NULL, lease_until=NULL, updated_at=? "
                          "WHERE id=? AND state IN ('queued','running')", (now, job_id)).rowcount
            if n:
                self._doom(c, job_id, now)
            return bool(n)

    def retry_job(self, job_id: str) -> bool:
        """Bring back a dead or cancelled job with fresh attempts, and whatever died only because of it."""
        with self.tx() as c:
            now, todo, revived = self.clock(), [job_id], False
            while todo:
                jid = todo.pop()
                blocked = c.execute("SELECT 1 FROM job_deps d JOIN jobs p ON p.id=d.depends_on WHERE d.job_id=? AND p.state IN ('dead','cancelled')",
                                    (jid,)).fetchone()
                if blocked:
                    continue
                cond = "state IN ('dead','cancelled')" if jid == job_id else "state='dead' AND dead_reason='dependency'"
                if c.execute(f"UPDATE jobs SET state='queued', attempts=0, run_after=?, error=NULL, dead_reason=NULL, updated_at=? WHERE id=? AND {cond}",
                             (now, now, jid)).rowcount:
                    revived = True
                    todo += [r[0] for r in c.execute("SELECT job_id FROM job_deps WHERE depends_on=?", (jid,))]
            return revived

    def pause_job(self, job_id: str, paused: bool = True) -> None:
        with self.tx() as c:
            c.execute("UPDATE jobs SET paused=?, updated_at=? WHERE id=?", (int(paused), self.clock(), job_id))

    def pause_queue(self, kind: str = "*", paused: bool = True) -> None:
        """Hold one kind of job, or everything. Running jobs finish."""
        with self.tx():
            now = set(self.get_setting("queue.paused", []))
            self.set_setting("queue.paused", sorted(now | {kind} if paused else now - {kind}))

    # -------------------------------------------------------------- stage runs
    def begin_stage(self, stage: str, key: str, *, subject: str | None = None, lease_s: float | None = None, upgrade: bool = False) -> StageRun:
        """``run.mine``: do the work. ``status == 'done'``: use ``run.output``. Otherwise someone else is on it.

        ``upgrade=True`` also takes on a result that was finished ``degraded``. Its old output stays the answer if
        the new attempt fails or dies.
        """
        now = self.clock()
        with self.tx() as c:
            row = c.execute("SELECT * FROM stage_runs WHERE stage=? AND key=?", (stage, key)).fetchone()
            if row and row["status"] == "running" and row["lease_until"] < now and row["degraded"] and not upgrade:
                c.execute("UPDATE stage_runs SET status='done' WHERE stage=? AND key=?", (stage, key))
                row = c.execute("SELECT * FROM stage_runs WHERE stage=? AND key=?", (stage, key)).fetchone()
            if row and ((row["status"] == "done" and not (upgrade and row["degraded"])) or (row["status"] == "running" and row["lease_until"] >= now)):
                return _stage(row)
            c.execute("INSERT INTO stage_runs (stage, key, subject, status, token, attempt, lease_until, started_at) VALUES (?,?,?,'running',?,1,?,?) "
                      "ON CONFLICT DO UPDATE SET status='running', token=excluded.token, attempt=attempt+1, lease_until=excluded.lease_until, "
                      "started_at=excluded.started_at, finished_at=NULL, error=NULL",
                      (stage, key, subject, new_id("run"), now + (lease_s or self.lease_s), now))
            run = _stage(c.execute("SELECT * FROM stage_runs WHERE stage=? AND key=?", (stage, key)).fetchone())
        run.mine = True
        return run

    def _set_stage(self, run: StageRun, sql: str, *args: Any) -> None:
        with self.tx() as c:
            if not c.execute(f"UPDATE stage_runs SET {sql} WHERE stage=? AND key=? AND token=? AND status='running'",
                             (*args, run.stage, run.key, run.token)).rowcount:
                raise LeaseLost(f"stage {run.stage} is no longer held by this worker")

    def finish_stage(self, run: StageRun, output: Any, *, degraded: str | None = None) -> None:
        """``degraded`` says what was missing, e.g. a model that was down. Such a result is used, and can be upgraded."""
        text = _sound(output).model_dump_json() if isinstance(output, BaseModel) else json.dumps(output, allow_nan=False)
        self._set_stage(run, "status='done', output=?, degraded=?, finished_at=?", text, degraded, self.clock())

    def fail_stage(self, run: StageRun, error: str) -> None:
        self._set_stage(run, "status=CASE WHEN degraded IS NULL THEN 'failed' ELSE 'done' END, error=?, finished_at=?", error, self.clock())

    def renew_stage(self, run: StageRun, lease_s: float | None = None) -> None:
        self._set_stage(run, "lease_until=?", self.clock() + (lease_s or self.lease_s))

    def stage_runs(self, *, limit: int = 200, **where: Any) -> list[StageRun]:
        degraded = where.pop("degraded", None)
        _only(where, {"stage", "subject", "status"})
        sql, args = _where(where)
        if degraded is not None:
            sql += f"{' AND' if sql else ' WHERE'} degraded IS {'NOT ' if degraded else ''}NULL"
        return [_stage(r) for r in self.conn.execute(f"SELECT * FROM stage_runs{sql} ORDER BY started_at DESC LIMIT ?", (*args, limit))]

    # -------------------------------------------------------------- permits
    def acquire_permit(self, name: str, holder: str, *, ttl_s: float, capacity: int = 1, group: str | None = None,
                       max_group_s: float = 600.0, linger_s: float = 2.0) -> Permit | None:
        """Take one of ``capacity`` slots, or None. Dead holders time out.

        With ``group`` (say, a model id) all holders must share it. The current group keeps the resource between its
        calls (``linger_s``) so two callers do not swap an engine back and forth, but after ``max_group_s`` it must let
        a waiting group in.
        """
        now = self.clock()
        with self.tx() as c:
            c.execute("DELETE FROM permits WHERE name=? AND expires_at<?", (name, now))
            c.execute("DELETE FROM permit_waiters WHERE name=? AND seen_at<?", (name, now - 30))
            active = c.execute("SELECT slot, grp FROM permits WHERE name=?", (name,)).fetchall()
            free = len(active) < capacity
            state = c.execute("SELECT * FROM permit_groups WHERE name=?", (name,)).fetchone()
            if group is not None and free:
                rivals = c.execute("SELECT 1 FROM permit_waiters WHERE name=? AND grp IS NOT ? AND holder<>?", (name, group, holder)).fetchone()
                used_up = state is not None and now - state["since"] > max_group_s
                if any(a["grp"] != group for a in active):
                    free = False
                elif state is not None and state["grp"] == group:
                    free = not (used_up and rivals)
                elif state is not None and not used_up and now - state["last_used"] < linger_s:
                    free = False
            if not free:
                c.execute("INSERT INTO permit_waiters VALUES (?,?,?,?,?) ON CONFLICT DO UPDATE SET grp=excluded.grp, seen_at=excluded.seen_at",
                          (name, holder, group, now, now))
                return None
            slot = min(set(range(capacity)) - {a["slot"] for a in active})
            permit = Permit(name=name, slot=slot, group=group, holder=holder, token=new_id("permit"), acquired_at=now, expires_at=now + ttl_s)
            c.execute("INSERT INTO permits VALUES (?,?,?,?,?,?,?)", (name, slot, group, holder, permit.token, now, permit.expires_at))
            c.execute("DELETE FROM permit_waiters WHERE name=? AND holder=?", (name, holder))
            if group is not None:
                c.execute("INSERT INTO permit_groups VALUES (?,?,?,?) ON CONFLICT DO UPDATE SET "
                          "since=CASE WHEN grp=excluded.grp AND NOT ? THEN since ELSE excluded.since END, grp=excluded.grp, last_used=excluded.last_used",
                          (name, group, now, now, bool(state is not None and now - state["since"] > max_group_s)))
        return permit

    def renew_permit(self, permit: Permit, ttl_s: float) -> None:
        with self.tx() as c:
            if not c.execute("UPDATE permits SET expires_at=? WHERE token=?", (self.clock() + ttl_s, permit.token)).rowcount:
                raise LeaseLost(f"permit {permit.name} expired and was given away")

    def release_permit(self, permit: Permit) -> None:
        with self.tx() as c:
            if c.execute("DELETE FROM permits WHERE token=?", (permit.token,)).rowcount and permit.group is not None:
                c.execute("UPDATE permit_groups SET last_used=? WHERE name=? AND grp=?", (self.clock(), permit.name, permit.group))

    def permits(self, name: str | None = None) -> list[Permit]:
        rows = self.conn.execute("SELECT name, slot, grp AS 'group', holder, token, acquired_at, expires_at FROM permits "
                                 "WHERE expires_at>=? AND (? IS NULL OR name=?) ORDER BY name, slot", (self.clock(), name, name))
        return [Permit(**dict(r)) for r in rows]

    def permit_group(self, name: str) -> str | None:
        row = self.conn.execute("SELECT grp FROM permit_groups WHERE name=?", (name,)).fetchone()
        return row[0] if row else None

    # -------------------------------------------------------------- model spend
    def _day_start(self) -> float:
        return datetime.fromtimestamp(self.clock(), UTC).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

    def llm_spent_micros(self, task: str | None = None) -> int:
        """Paid API money since 00:00 UTC, including what is set aside for calls in flight."""
        a = self.conn.execute("SELECT coalesce(sum(cost_micros),0) FROM llm_usage WHERE billing='api' AND created_at>=? AND (? IS NULL OR task=?)",
                              (self._day_start(), task, task)).fetchone()[0]
        b = self.conn.execute("SELECT coalesce(sum(micros),0) FROM llm_holds WHERE expires_at>=? AND (? IS NULL OR task=?)",
                              (self.clock(), task, task)).fetchone()[0]
        return a + b

    def hold_budget(self, task: str, micros: int, *, daily_micros: int, task_micros: int | None, ttl_s: float) -> str | None:
        """Set aside the worst case for one call. None if it could break a limit."""
        with self.tx() as c:
            if self.llm_spent_micros() + micros > daily_micros:
                return None
            if task_micros is not None and self.llm_spent_micros(task) + micros > task_micros:
                return None
            hold = new_id("hold")
            c.execute("DELETE FROM llm_holds WHERE expires_at<?", (self.clock(),))
            c.execute("INSERT INTO llm_holds VALUES (?,?,?,?,?)", (hold, task, micros, self.clock(), self.clock() + ttl_s))
        return hold

    def add_usage(self, usage: m.Usage, *, hold: str | None = None) -> None:
        """One row per request actually sent. Clears the hold in the same transaction."""
        with self.tx() as c:
            c.execute("INSERT INTO llm_usage (call_id, task, route, fallback_index, provider, requested_model, reported_model, mismatch, billing, "
                      "prompt_tokens, completion_tokens, tokens_estimated, cost_micros, wall_s, ok, error, created_at) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (usage.call_id, usage.task, usage.route, usage.fallback_index, usage.provider, usage.requested_model, usage.reported_model,
                       int(usage.model_mismatch), usage.billing, usage.prompt_tokens, usage.completion_tokens, int(usage.tokens_estimated),
                       usage.cost_micros, usage.wall_s, int(usage.ok), usage.error, self.clock()))
            self.release_hold(hold)

    def release_hold(self, hold: str | None) -> None:
        if hold:
            with self.tx() as c:
                c.execute("DELETE FROM llm_holds WHERE id=?", (hold,))

    def usage(self, *, limit: int = 200, **where: Any) -> list[dict[str, Any]]:
        _only(where, {"task", "route", "provider", "requested_model", "reported_model", "mismatch", "billing", "ok", "call_id"})
        sql, args = _where(where)
        return [dict(r) for r in self.conn.execute(f"SELECT * FROM llm_usage{sql} ORDER BY id DESC LIMIT ?", (*args, limit))]


# ---------------------------------------------------------------------- helpers
def _table(model: type[BaseModel]) -> _Table:
    try:
        return _TABLES[model]
    except KeyError:
        raise TypeError(f"{model.__name__} has its own method or is not stored") from None


def _sound[S: BaseModel](obj: S) -> S:
    """Check again what assignment and ``model_copy`` let through. Rows from a newer program are read-only here."""
    version = getattr(obj, "schema_version", None)
    if version and m.newer_than_this(version):
        raise m.SchemaError(f"this {type(obj).__name__} was written by a newer program (schema {version}); saving it here would lose data")
    return type(obj).model_validate(obj.model_dump())


def _where(where: dict[str, Any]) -> tuple[str, list[Any]]:
    parts, args = [], []
    for k, v in where.items():
        if v is None:
            parts.append(f"{k} IS NULL")
        elif isinstance(v, (list, tuple, set, frozenset)):
            parts.append(f"{k} IN ({','.join('?' * len(v))})")
            args += [getattr(x, "value", x) for x in v]
        else:
            parts.append(f"{k}=?")
            args.append(getattr(v, "value", v))
    return (" WHERE " + " AND ".join(parts) if parts else ""), args


def _only(where: dict[str, Any], allowed: set[str]) -> None:
    if unknown := set(where) - allowed:
        raise ValueError(f"cannot filter by {', '.join(sorted(unknown))}")


def _approval(row: sqlite3.Row) -> Approval:
    d = dict(row)
    d["reasons"], d["text_hashes"] = json.loads(d["reasons"]), json.loads(d["text_hashes"])
    return Approval(actor=m.Actor(name=d.pop("approver"), kind=d.pop("actor_kind")), **d)


def _job(row: sqlite3.Row) -> Job:
    d = dict(row)
    d["payload"], d["paused"] = json.loads(d["payload"]), bool(d["paused"])
    d["result"] = json.loads(d["result"]) if d["result"] else None
    return Job(**d)


def _stage(row: sqlite3.Row) -> StageRun:
    d = dict(row)
    d["output"] = json.loads(d["output"]) if d["output"] else None
    return StageRun(**d)


def fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        host.fsync(fd)
    finally:
        os.close(fd)


def load_migrations() -> list[tuple[int, str, str]]:
    found = []
    for f in resources.files("clipfactory.core").joinpath("migrations").iterdir():
        if f.name.endswith(".sql"):
            found.append((int(f.name.split("_", 1)[0]), f.name, f.read_text(encoding="utf-8")))
    found.sort()
    if [v for v, _, _ in found] != list(range(1, len(found) + 1)):
        raise StoreError("migrations must be numbered 0001, 0002, ... without gaps or repeats")
    return found


def split_sql(text: str) -> Iterator[str]:
    """Statements one by one. ``executescript`` would commit behind our back."""
    buffer = ""
    for line in text.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            yield buffer
            buffer = ""
    if any(ln.strip() and not ln.strip().startswith("--") for ln in buffer.splitlines()):
        raise StoreError("a migration ends in the middle of a statement")
