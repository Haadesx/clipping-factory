import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime

import pytest

from clipfactory.core import models as m
from clipfactory.core.db import ConflictError, LeaseLost, Store, StoreError, load_migrations
from clipfactory.core.models import Clip, MetricsSnapshot, Submission

from .conftest import seed

S = m.ClipState
HADES = m.Actor(name="hades", kind="human")


# ------------------------------------------------------------------ schema
def test_migrations_apply_once_and_go_forward_only(tmp_path):
    path = tmp_path / "s.db"
    one = [(1, "0001_a.sql", "CREATE TABLE a (x INTEGER);\n")]
    two = [*one, (2, "0002_b.sql", "CREATE TABLE b (y INTEGER);\nINSERT INTO b VALUES (7);\n")]
    with Store(path, migrations=one) as s:
        assert s.schema_version == 1 and s.migrate() == []
    with Store(path, migrations=two) as s:
        assert s.schema_version == 2 and s.conn.execute("SELECT y FROM b").fetchall()[0][0] == 7
    assert list(tmp_path.glob("s.db.pre-migration-v1-*"))   # a copy was kept
    with pytest.raises(StoreError, match="newer than this program"):
        Store(path, migrations=one)
    with pytest.raises(StoreError, match="was edited"):
        Store(path, migrations=[(1, "0001_a.sql", "CREATE TABLE a (z INTEGER);"), two[1]])


def test_a_failing_migration_leaves_nothing_behind(tmp_path):
    bad = [(1, "0001_a.sql", "CREATE TABLE a (x INTEGER);\nCREATE TABLE a (x INTEGER);\n")]
    with pytest.raises(sqlite3.OperationalError):
        Store(tmp_path / "s.db", migrations=bad)
    with Store(tmp_path / "s.db", migrations=[]) as s:
        assert s.schema_version == 0
        assert not s.conn.execute("SELECT 1 FROM sqlite_master WHERE name='a'").fetchone()


def test_shipped_migrations_load_and_pragmas_hold(store):
    assert store.schema_version == len(load_migrations())
    assert store.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert store.conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert store.integrity_check() == []


# ------------------------------------------------------------------ records
def test_round_trip_update_and_filters(store):
    seed(store)
    store.put(m.Candidate(id="c2", source_id="src", start=1, end=2, score=0.9))
    assert store.get(m.Source, "src").title == "t"
    assert store.get(m.Source, "nope") is None
    assert [c.id for c in store.list(m.Candidate, source_id="src", order="score", desc=True)] == ["c2", "cand"]
    assert [c.id for c in store.list(m.Candidate, id=["cand", "zz"])] == ["cand"]
    store.put(m.Candidate(id="c2", source_id="src", start=1, end=2, score=0.1))
    assert store.get(m.Candidate, "c2").score == 0.1
    with pytest.raises(ValueError, match="no column"):
        store.list(m.Candidate, **{"1=1; --": 1})
    qa = {"clip_id": "clip1", "render_sha256": "a" * 64, "scorer": "rules/1"}
    store.put(m.QAReport(**qa, checks=[], score=1, verdict="revise"))
    store.put(m.QAReport(**qa, checks=[m.Check(name="x", status="pass")], score=2, verdict="pass", revision=1))
    assert store.get(m.QAReport, "clip1", 1).verdict == "pass"
    store.put(m.PublishPackage(clip_id="clip1", platform="youtube", title="t", description="d"))
    store.put(Submission(id="s", clip_id="clip1", platform="youtube"))
    store.put(m.Campaign(id="k", name="n", marketplace="x", status="active"))
    store.put(m.RenderResult(plan_id="plan", path="/p", sha256="a" * 64, encoder="x264", duration_s=1, width=1, height=1, fps=30, size_bytes=1, wall_s=1))
    store.add_metrics(MetricsSnapshot(clip_id="clip1", platform="youtube", views=10))
    assert store.metrics("clip1")[0].views == 10
    assert store.integrity_check() == []


def test_orphans_are_refused(store):
    with pytest.raises(sqlite3.IntegrityError):
        store.put(m.RightsGrant(id="g", creator_id="ghost", permission=m.PermissionClass.OWNED))


def test_nested_transactions_and_after_commit(store):
    ran = []
    with store.tx():
        store.set_setting("a", 1)
        store.after_commit(lambda: ran.append("outer"))
        with pytest.raises(RuntimeError), store.tx():
            store.set_setting("b", 1)
            store.after_commit(lambda: ran.append("inner"))
            raise RuntimeError
        assert ran == []
    assert (store.get_setting("a"), store.get_setting("b"), ran) == (1, None, ["outer"])
    with pytest.raises(RuntimeError), store.tx():
        store.set_setting("a", 2)
        raise RuntimeError
    assert store.get_setting("a") == 1


# ------------------------------------------------------------------ clips and approval
def ready(store, sha="a" * 64):
    seed(store)
    store.set_clip_state("clip1", S.RENDERED, render_sha256=sha)
    return store.set_clip_state("clip1", S.AWAITING_APPROVAL, expected=S.RENDERED)


def test_only_a_human_approval_of_these_bytes_opens_the_way(store):
    ready(store)
    with pytest.raises(ConflictError, match="no human approval"):
        store.set_clip_state("clip1", S.APPROVED)
    with pytest.raises(ConflictError, match="render changed"):
        store.approve("clip1", actor=HADES, method="cli", render_sha256="b" * 64)
    with pytest.raises(ValueError, match="name of the person"):
        store.approve("clip1", actor=m.Actor(name=" ", kind="human"), method="cli", render_sha256="a" * 64)
    assert store.approval("clip1") is None
    assert store.approve("clip1", actor=HADES, method="cli", render_sha256="a" * 64).state is S.APPROVED
    clip = store.get(Clip, "clip1")
    clip.render_sha256 = "b" * 64
    with pytest.raises(ConflictError, match="cannot be replaced"):
        store.put(clip)
    assert store.approve("clip1", actor=HADES, method="cli", render_sha256="a" * 64, outcome="revoked").state is S.AWAITING_APPROVAL
    with pytest.raises(ConflictError, match="no human approval"):
        store.set_clip_state("clip1", S.APPROVED)


def test_an_old_approval_does_not_cover_a_new_render(store):
    ready(store)
    store.approve("clip1", actor=HADES, method="cli", render_sha256="a" * 64)
    store.set_clip_state("clip1", S.AWAITING_APPROVAL)
    store.set_clip_state("clip1", S.PLANNED)
    store.set_clip_state("clip1", S.RENDERED, render_sha256="b" * 64)
    store.set_clip_state("clip1", S.AWAITING_APPROVAL)
    with pytest.raises(ConflictError, match="no human approval"):
        store.set_clip_state("clip1", S.APPROVED)


def test_state_cannot_be_skipped_or_put(store):
    clip = seed(store)
    with pytest.raises(ConflictError, match="cannot go from"):
        store.set_clip_state("clip1", S.PUBLISHED)
    with pytest.raises(ConflictError, match="expected"):
        store.set_clip_state("clip1", S.RENDERED, expected=S.APPROVED)
    clip.state = S.APPROVED
    with pytest.raises(ConflictError, match="does not change"):
        store.put(clip)
    with pytest.raises(ConflictError, match="starts as"):
        store.put(Clip(id="new", candidate_id="cand", source_id="src", state=S.PUBLISHED))


# ------------------------------------------------------------------ money and audit
def entry(**kw):
    return m.LedgerEntry(**({"id": "l1", "kind": "estimated", "amount_micros": 5, "source": "ads"} | kw))


def test_ledger_is_append_only_even_for_raw_sql(store, tmp_path):
    e = entry()
    assert store.add_ledger(e) is True
    assert store.add_ledger(e) is False                  # a replayed job does not pay twice
    with pytest.raises(ConflictError):
        store.add_ledger(entry(amount_micros=6))
    for sql in ("UPDATE ledger SET amount_micros=1", "DELETE FROM ledger",
                "INSERT OR REPLACE INTO ledger SELECT * FROM ledger"):
        with pytest.raises(sqlite3.IntegrityError, match="append only"):
            store.conn.execute(sql)
    with sqlite3.connect(store.path) as raw, pytest.raises(sqlite3.IntegrityError, match="append only"):
        raw.execute("INSERT OR REPLACE INTO ledger SELECT * FROM ledger")


def test_received_money_needs_evidence_and_kinds_stay_apart(store):
    with pytest.raises(ValueError, match="evidence"):
        store.add_ledger(entry(kind="received", evidence="  "))
    store.add_ledger(entry(id="a", kind="received", amount_micros=7, evidence="statement 12"))
    store.add_ledger(entry(id="b", amount_micros=100))
    totals = store.ledger_totals()
    assert (totals["received"], totals["estimated"], totals["pending"]) == (7, 100, 0)
    assert [x.id for x in store.ledger(kind="received")] == ["a"]


def test_decisions_are_an_audit_trail(store):
    store.add_decision("clip1", m.Decision(outcome="block", action="publish", reasons=["no grant"]))
    assert store.decisions("clip1")[0].outcome == "block"
    with pytest.raises(sqlite3.IntegrityError):
        store.conn.execute("DELETE FROM decisions")


# ------------------------------------------------------------------ queue
def test_priority_then_age_then_dependency(store, clock):
    low = store.enqueue("a")
    clock.t += 1
    high = store.enqueue("b", priority=5)
    child = store.enqueue("c", priority=9, depends_on=[low])
    first = store.claim("w")
    assert first.id == high
    second = store.claim("w")
    assert second.id == low and store.claim("w") is None
    store.complete_job(second, {"n": 1})
    assert store.claim("w").id == child
    assert store.job(low).result == {"n": 1}


def test_backoff_then_dead_letter_then_revival(store, clock):
    parent = store.enqueue("a", max_attempts=2)
    child = store.enqueue("b", depends_on=[parent])
    grandchild = store.enqueue("c", depends_on=[child])
    assert store.fail_job(store.claim("w"), "boom") == "queued"
    assert store.claim("w") is None                      # waiting out the backoff
    clock.t += 13
    assert store.fail_job(store.claim("w"), "boom") == "dead"
    assert [store.job(j).dead_reason for j in (parent, child, grandchild)] == ["attempts", "dependency", "dependency"]
    late = store.enqueue("d", depends_on=[parent])
    assert store.job(late).state == "dead"
    assert store.retry_job(child) is False               # its parent is still dead
    assert store.retry_job(parent) is True
    assert {store.job(j).state for j in (parent, child, grandchild, late)} == {"queued"}


def test_fatal_and_deferred(store, clock):
    j = store.enqueue("a")
    job = store.claim("w")
    store.defer_job(job, 30, "gpu busy")
    assert store.job(j).attempts == 0 and store.claim("w") is None
    clock.t += 31
    assert store.fail_job(store.claim("w"), "bad input", retry=False) == "dead"
    assert store.job(j).dead_reason == "fatal"


def test_expired_lease_is_taken_over_and_the_old_worker_cannot_report(store, clock):
    store.enqueue("a", max_attempts=2)
    old = store.claim("w1")
    clock.t += 61
    assert store.claim("w2") is None                     # reaped, now in backoff
    clock.t += 20
    new = store.claim("w2")
    assert new.id == old.id and new.attempts == 2
    for act in (store.complete_job, store.renew_job, lambda j: store.fail_job(j, "x")):
        with pytest.raises(LeaseLost):
            act(old)
    clock.t += 61
    store.claim("w3")
    assert store.job(new.id).state == "dead" and "stopped answering" in store.job(new.id).error


def test_dedupe_pause_cancel(store):
    a = store.enqueue("a", dedupe_key="k")
    assert store.enqueue("a", dedupe_key="k") == a
    job = store.claim("w")
    assert store.enqueue("a", dedupe_key="k") == a
    store.complete_job(job)
    b = store.enqueue("a", dedupe_key="k")
    assert b != a
    store.pause_job(b)
    assert store.claim("w") is None
    store.pause_job(b, False)
    store.pause_queue("a")
    assert store.claim("w") is None and store.claim("w", ["a"]) is None
    store.pause_queue("a", False)
    store.pause_queue()
    assert store.claim("w") is None
    store.pause_queue(paused=False)
    assert store.claim("w", ["zzz"]) is None
    running = store.claim("w", ["a"])
    assert store.cancel_job(b) is True
    with pytest.raises(LeaseLost):
        store.complete_job(running)
    assert store.queue_counts() == {"a": {"done": 1, "cancelled": 1}}


def test_keep_job_renews_and_notices_a_loss(tmp_path):
    with Store(tmp_path / "s.db") as s:
        s.enqueue("a")
        job = s.claim("w", lease_s=0.3)
        with s.keep_job(job, 0.3) as lost:
            time.sleep(0.7)
            assert s.claim("w2") is None and not lost.is_set()
            s.cancel_job(job.id)
            assert lost.wait(2)


WORKER = """
import sys, time
from clipfactory.core.db import Store
s = Store(sys.argv[1])
idle = time.time()
while time.time() - idle < 1.0:
    job = s.claim(sys.argv[2])
    if job is None:
        time.sleep(0.005); continue
    idle = time.time()
    with open(sys.argv[3], "a") as f:
        f.write(f"{job.id}\\n")
    s.complete_job(job)
s.close()
"""


def test_concurrent_claimers_never_double_run_a_job(tmp_path):
    """Processes that also race to create the schema, plus threads sharing one Store."""
    db, log = tmp_path / "s.db", tmp_path / "ran.txt"
    procs = [subprocess.Popen([sys.executable, "-c", WORKER, str(db), f"p{i}", str(log)], env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)})
             for i in range(5)]
    s = Store(db)
    ids = [s.enqueue("k", {"n": n}, max_attempts=1) for n in range(200)]

    errors = []

    def thread(n):
        try:
            while (job := s.claim(f"t{n}")) is not None:
                with open(log, "a") as f:
                    f.write(f"{job.id}\n")
                s.complete_job(job)
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=thread, args=(n,)) for n in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert [p.wait(60) for p in procs] == [0] * 5 and errors == []
    ran = log.read_text().split()
    assert sorted(ran) == sorted(ids)                    # every job ran, none twice
    assert s.queue_counts() == {"k": {"done": 200}} and s.integrity_check() == []
    s.close()


WRITER = """
import sys
from clipfactory.core.db import Store
from clipfactory.core.models import LedgerEntry
s = Store(sys.argv[1])
n = 0
while True:
    with s.tx():
        for part in "ab":
            s.add_ledger(LedgerEntry(id=f"{sys.argv[2]}-{n}-{part}", kind="cost", amount_micros=1, source="x", memo="y" * 3000))
    n += 1
    if n == 5: print("go", flush=True)
"""


def test_kill_9_mid_write_leaves_a_readable_store(tmp_path):
    db = tmp_path / "s.db"
    Store(db).close()
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    for round_ in range(4):
        procs = [subprocess.Popen([sys.executable, "-c", WRITER, str(db), f"{round_}{i}"], env=env, stdout=subprocess.PIPE) for i in range(2)]
        for p in procs:
            assert p.stdout.readline() == b"go\n"
        time.sleep(0.03 * round_)
        for p in procs:
            p.send_signal(signal.SIGKILL)
        for p in procs:
            p.wait()
            p.stdout.close()
        with Store(db) as s:
            assert s.integrity_check() == []
            ids = {e.id for e in s.ledger(limit=1_000_000)}
            assert len(ids) >= 20
            assert all(i[:-1] + "b" in ids for i in ids) and len(ids) % 2 == 0   # transactions are whole or absent
            s.set_setting("alive", round_)               # and the lock was not left behind


def test_a_forked_child_gets_its_own_connection(store):
    store.set_setting("a", 1)
    pid = os.fork()
    if pid == 0:
        try:
            store.set_setting("b", 2)
            os._exit(0)
        except BaseException:
            os._exit(1)
    assert os.waitpid(pid, 0)[1] == 0
    assert store.get_setting("b") == 2 and store.integrity_check() == []


def test_backup_while_writing(store, tmp_path):
    stop = threading.Event()

    def write():
        n = 0
        while not stop.is_set():
            store.set_setting("n", n := n + 1)

    t = threading.Thread(target=write)
    t.start()
    try:
        out = store.backup(tmp_path / "b" / "copy.db")
    finally:
        stop.set()
        t.join()
    assert [p.name for p in out.parent.iterdir()] == ["copy.db"]
    with Store(out) as copy:
        assert copy.integrity_check() == [] and copy.schema_version == store.schema_version


def test_a_stuck_writer_gives_a_clear_error(tmp_path):
    a, b = Store(tmp_path / "s.db"), Store(tmp_path / "s.db", busy_timeout_s=0.2)
    b.get_setting("x")
    with a.tx(), pytest.raises(StoreError, match="busy"):
        b.set_setting("x", 1)
    b.set_setting("x", 1)
    a.close()
    b.close()


# ------------------------------------------------------------------ stages and permits
def test_stage_runs_once_and_survives_a_crash(store, clock):
    run = store.begin_stage("render", "k1", subject="clip1")
    assert run.mine and not store.begin_stage("render", "k1").mine
    clock.t += 61                                        # the first worker died
    second = store.begin_stage("render", "k1")
    assert second.mine and second.attempt == 2
    with pytest.raises(LeaseLost):
        store.finish_stage(run, {})
    store.finish_stage(second, {"path": "x"})
    again = store.begin_stage("render", "k1")
    assert (again.status, again.output, again.mine) == ("done", {"path": "x"}, False)
    failed = store.begin_stage("render", "k2")
    store.fail_stage(failed, "boom")
    assert store.begin_stage("render", "k2").mine


def test_permit_capacity_expiry_and_fencing(store, clock):
    a = store.acquire_permit("gpu", "clip", ttl_s=30)
    assert a and store.acquire_permit("gpu", "other", ttl_s=30) is None
    clock.t += 31
    b = store.acquire_permit("gpu", "other", ttl_s=30)
    assert b
    with pytest.raises(LeaseLost):
        store.renew_permit(a, 30)
    store.release_permit(a)                              # a late release does not free someone else's slot
    assert [p.holder for p in store.permits("gpu")] == ["other"]
    store.renew_permit(b, 99)
    store.release_permit(b)
    assert store.permits() == []


def test_grouped_permits_do_not_ping_pong_but_do_take_turns(store, clock):
    def get(model, who):
        return store.acquire_permit("rig", who, ttl_s=60, capacity=2, group=model, max_group_s=100, linger_s=2)

    a1, a2 = get("A", "w1"), get("A", "w2")
    assert a1 and a2 and get("A", "w3") is None and get("B", "w4") is None
    store.release_permit(a1)
    assert get("B", "w4") is None                        # A is still answering
    store.release_permit(a2)
    assert get("B", "w4") is None                        # A may be between two calls
    a = get("A", "w1")
    assert a
    clock.t += 50
    store.release_permit(a)
    clock.t += 3
    b = get("B", "w4")                                   # A went quiet
    assert b and store.permit_group("rig") == "B" and get("A", "w1") is None
    store.release_permit(b)
    clock.t += 101
    assert get("A", "w1") and get("B", "w4") is None     # B has had its time


def test_a_long_running_group_must_yield(store, clock):
    def get(model, who):
        return store.acquire_permit("rig", who, ttl_s=500, group=model, max_group_s=100, linger_s=2)

    a = get("A", "w1")
    for _ in range(10):
        clock.t += 11
        assert get("B", "w2") is None
        store.release_permit(a)
        a = get("A", "w1")
        if a is None:
            break
    assert a is None and get("B", "w2")


# ------------------------------------------------------------------ model spend
def test_budget_holds_stop_joint_overspending(store, clock):
    kw = {"daily_micros": 100, "task_micros": 80, "ttl_s": 60}
    h1 = store.hold_budget("t", 60, **kw)
    assert h1 and store.hold_budget("t", 60, **kw) is None and store.hold_budget("u", 60, **kw) is None
    usage = m.Usage(provider="p", task="t", cost_micros=10, call_id="c", route="r", requested_model="x", reported_model="y", model_mismatch=True)
    store.add_usage(usage, hold=h1)
    assert store.llm_spent_micros() == 10 and store.llm_spent_micros("u") == 0
    assert store.usage(mismatch=1)[0]["reported_model"] == "y"
    store.hold_budget("t", 60, **kw)
    clock.t += 61                                        # the caller died; its hold lapses
    assert store.llm_spent_micros() == 10
    clock.t += 86400
    assert store.llm_spent_micros() == 0


def test_time_is_stored_as_utc(store):
    e = entry(occurred_at=datetime(2026, 1, 1, tzinfo=UTC))
    store.add_ledger(e)
    assert store.conn.execute("SELECT occurred_at FROM ledger").fetchone()[0] == 1767225600.0


# ------------------------------------------------------------------ contracts v2
def test_one_file_serves_two_campaigns(store):
    seed(store)
    store.put(m.RightsGrant(id="g2", creator_id="cr", permission=m.PermissionClass.CAMPAIGN_CONDITIONAL, campaign_id="k2"))
    for use, clip, k in (("u1", "c1", "k1"), ("u2", "c2", "k2")):
        store.put(m.SourceUse(id=use, source_id="src", grant_id="g" if k == "k1" else "g2", campaign_id=k))
        store.put(Clip(id=clip, candidate_id="cand", source_id="src", use_id=use, campaign_id=k))
    assert {c.id: store.get(m.SourceUse, c.use_id).campaign_id for c in store.list(Clip, use_id=["u1", "u2"])} == {"c1": "k1", "c2": "k2"}
    with pytest.raises(sqlite3.IntegrityError):          # the same file for the same campaign is the same use
        store.put(m.SourceUse(id="u3", source_id="src", grant_id="g", campaign_id="k1"))
    with pytest.raises(sqlite3.IntegrityError):
        store.put(Clip(id="c3", candidate_id="cand", source_id="src", use_id="ghost"))


def test_a_v1_database_moves_its_permissions_to_uses(tmp_path):
    v1 = load_migrations()[:1]
    with Store(tmp_path / "s.db", migrations=v1) as old:
        c = old.conn
        c.execute("INSERT INTO creators VALUES ('cr','C',NULL,'{\"id\":\"cr\",\"name\":\"C\"}',1,1)")
        c.execute("INSERT INTO grants VALUES ('g','cr',NULL,'owned',NULL,0,'{\"id\":\"g\",\"creator_id\":\"cr\",\"permission\":\"owned\"}',1,1)")
        for sid, g, k in (("s1", "'g'", "'k'"), ("s2", "NULL", "NULL")):
            body = m.Source(id=sid, path="/x", title="t", creator_id="cr", acquisition_method="self_made", sha256=("1" if sid == "s1" else "2") * 64, duration_s=9,
                            width=1, height=1, fps=30).model_dump(mode="json", exclude_none=True, exclude={"schema_version"})
            body |= {"grant_id": "g", "campaign_id": "k"} if sid == "s1" else {"grant_id": None, "campaign_id": None}
            c.execute(f"INSERT INTO sources VALUES (?,'cr',{g},{k},?,?,1,1)", (sid, body["sha256"], json.dumps(body)))
        c.execute("INSERT INTO candidates VALUES ('cand','s1',1,2,0,'x','{\"id\":\"cand\",\"source_id\":\"s1\",\"start\":1,\"end\":2}',1,1)")
        c.execute("INSERT INTO clips VALUES ('clip','cand','s1',NULL,NULL,NULL,'planned','{\"id\":\"clip\",\"candidate_id\":\"cand\",\"source_id\":\"s1\"}',1,1)")
        c.execute("INSERT INTO approvals (clip_id, render_sha256, outcome, approver, created_at) VALUES ('clip', ?, 'rejected', 'op', 1)", ("a" * 64,))
    with Store(tmp_path / "s.db") as new:
        assert new.integrity_check() == [] and new.get(m.Source, "s1").sha256 == "1" * 64
        assert [(u.source_id, u.grant_id, u.campaign_id) for u in new.list(m.SourceUse)] == [("s1", "g", "k")]
        assert new.approval("clip").method == "unrecorded" and new.approval("clip").actor.name == "op"
        assert new.get(Clip, "clip").use_id is None


def test_rows_from_a_newer_program_are_read_only(store):
    seed(store)
    row = json.loads(store.conn.execute("SELECT json FROM clips").fetchone()[0]) | {"schema_version": "2.99", "future": 1}
    store.conn.execute("UPDATE clips SET json=?", (json.dumps(row),))
    clip = store.get(Clip, "clip1")
    for write in (lambda: store.put(clip), lambda: store.set_clip_state("clip1", S.RENDERED, render_sha256="a" * 64)):
        with pytest.raises(m.SchemaError, match="newer program"):
            write()
    assert "future" in store.conn.execute("SELECT json FROM clips").fetchone()[0]


def test_the_store_checks_what_a_copy_let_through(store):
    seed(store)
    bad = m.QAReport(clip_id="clip1", render_sha256="a" * 64, scorer="x", checks=[], score=0, verdict="revise").model_copy(update={"verdict": "pass"})
    with pytest.raises(ValueError, match="without checks"):
        store.put(bad)


def test_an_approval_records_who_and_how(store):
    ready(store)
    with pytest.raises(ValueError, match="only a person"):
        store.approve("clip1", actor=m.Actor(name="agent", kind="agent"), method="api_token", render_sha256="a" * 64)
    with pytest.raises(ValueError):
        store.approve("clip1", actor=HADES, method="unrecorded", render_sha256="a" * 64)
    store.approve("clip1", actor=HADES, method="web_session", render_sha256="a" * 64)
    got = store.approval("clip1")
    assert (got.actor, got.method, got.render_sha256) == (HADES, "web_session", "a" * 64)
    with pytest.raises(sqlite3.IntegrityError, match="only a person"):
        store.conn.execute("INSERT INTO approvals (clip_id, render_sha256, outcome, approver, actor_kind, method, created_at) VALUES ('clip1','x','approved','bot','agent','cli',1)")


def test_a_degraded_result_is_used_until_a_better_one_exists(store, clock):
    run = store.begin_stage("score", "k")
    store.finish_stage(run, {"v": 1}, degraded="the model was down")
    again = store.begin_stage("score", "k")
    assert (again.status, again.mine, again.output, again.degraded) == ("done", False, {"v": 1}, "the model was down")
    assert [r.key for r in store.stage_runs(degraded=True)] == ["k"] and store.stage_runs(degraded=False, stage="score") == []
    better = store.begin_stage("score", "k", upgrade=True)
    assert better.mine and store.begin_stage("score", "k").output == {"v": 1}
    store.fail_stage(better, "still down")
    assert (store.begin_stage("score", "k").status, store.begin_stage("score", "k").output) == ("done", {"v": 1})
    store.begin_stage("score", "k", upgrade=True)
    clock.t += 61                                        # the upgrading worker died
    assert store.begin_stage("score", "k").status == "done"
    store.finish_stage(store.begin_stage("score", "k", upgrade=True), {"v": 2})
    done = store.begin_stage("score", "k", upgrade=True)
    assert (done.mine, done.output, done.degraded) == (False, {"v": 2}, None)


def test_preferences_and_earning_links_are_queryable(store):
    seed(store)
    store.put(Clip(id="clip2", candidate_id="cand", source_id="src"))
    store.put(m.Preference(id="p", winner="clip2", loser="clip1", rater=HADES, reasons=["faster start"], blind=True))
    assert [p.reasons for p in store.list(m.Preference, winner="clip2")] == [["faster start"]]
    store.add_ledger(entry(id="e#1", earning_id="e"))
    store.add_ledger(entry(id="e#2", earning_id="e", kind="received", evidence="statement", external_ref="demo:p1"))
    assert [x.id for x in store.ledger(earning_id="e")] == ["e#1", "e#2"] and [x.id for x in store.ledger(external_ref="demo:p1")] == ["e#2"]
