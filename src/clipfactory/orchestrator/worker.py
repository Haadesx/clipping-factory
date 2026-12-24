"""The one process that does work.

It takes jobs from the queue and runs each in a child process: one heavy job at a time, a few small ones beside it. It
holds the leases, kills what stands still, starts nothing while the machine is needed elsewhere, and on the way in cleans
up after a predecessor that was killed. It never touches a process that is not its own.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from clipfactory.core import host
from clipfactory.core.artifacts import Artifacts
from clipfactory.core.config import Config
from clipfactory.core.db import LeaseLost, Store, StoreError
from clipfactory.core.events import Events
from clipfactory.core.models import Job

from . import procs, resources
from .alive import run_dir as run_dir
from .child import write_json
from .pipeline import HEAVY, LIGHT

log = logging.getLogger(__name__)
CHILD = (sys.executable, "-m", "clipfactory.orchestrator.child")
SLOW_STAGES = ("select", "qa", "package")                # may wait for a language model


class AlreadyRunning(RuntimeError):
    pass


def lock(cfg: Config) -> int | None:
    """The worker's lock, or None when another worker has it. The kernel frees it when the holder dies."""
    d = run_dir(cfg)
    d.mkdir(parents=True, exist_ok=True)
    fd = os.open(d / "worker.lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except BlockingIOError:
        os.close(fd)
        return None


def is_running(cfg: Config) -> bool:
    """Certain, because it tries the lock. For one question before something is changed, such as an upgrade; whoever looks
    again and again asks ``alive.is_running``, which cannot get in a starting worker's way."""
    if not (run_dir(cfg) / "worker.lock").exists():
        return False
    fd = lock(cfg)
    if fd is None:
        return True
    os.close(fd)
    return False


@dataclass
class Running:
    job: Job
    proc: subprocess.Popen[bytes]
    started: float
    log_path: Path
    renewed: float
    beat: int = -1                                       # progress reports seen
    cpu: float = 0.0
    moved: float = 0.0                                   # when it last showed life
    looked: float = 0.0
    progress: dict[str, Any] = field(default_factory=dict)

    @property
    def heavy(self) -> bool:
        return self.job.kind in HEAVY


class Worker:
    def __init__(self, cfg: Config, *, store: Store | None = None, child: Sequence[str] = CHILD, poll_s: float = 0.2, policy: resources.Policy | None = None,
                 grace_s: float = 8.0) -> None:
        self.cfg, self.child, self.poll_s, self.grace_s = cfg, tuple(child), poll_s, grace_s
        self.store = store or Store.open(cfg)
        self.artifacts = Artifacts.open(cfg, self.store)
        self.events = Events(self.store, cfg.paths.resolved("events"))
        self.policy = policy or resources.Policy(cfg)
        self.dir = run_dir(cfg)
        self.name = f"worker-{os.getpid()}"
        self.stop = threading.Event()
        self.running: dict[str, Running] = {}
        self.waiting: resources.Verdict | None = None
        self._ask_again = self._scan_at = self._status_at = self._backup_at = 0.0
        self._alarm: str | None = None

    # -------------------------------------------------------------- life of the worker
    def run(self, *, until_idle: bool = False) -> None:
        fd = lock(self.cfg)
        if fd is None:
            raise AlreadyRunning("a worker is already running for this data directory")
        old = {}
        if threading.current_thread() is threading.main_thread():
            old = {s: signal.signal(s, lambda *_: self.stop.set()) for s in (signal.SIGTERM, signal.SIGINT)}
        try:
            self._say()                                  # others learn from this note that we are here; cleaning up can take a while
            self.sweep()
            self.config_file = self.dir / "config.json"
            write_json(self.config_file, json.loads(self.cfg.model_dump_json()))
            os.chmod(self.config_file, 0o600)
            self.events.emit("worker.started", pid=os.getpid())
            while not self.stop.is_set():
                self.tick()
                if until_idle and not self.running and not self._more_to_come():
                    break
                self.stop.wait(self.poll_s)
            self._shut_down()
            self.events.emit("worker.stopped", pid=os.getpid())
        finally:
            for r in list(self.running.values()):        # only after an error in this loop itself
                procs.kill_family(procs.tag(self.cfg.paths.data_dir, r.job.id))
            (self.dir / "worker.json").unlink(missing_ok=True)
            for s, h in old.items():
                signal.signal(s, h)
            os.close(fd)

    def tick(self) -> None:
        for r in list(self.running.values()):
            self._look(r)
        self._watch_folders()
        self._back_up()
        self._start_jobs()
        self._notice_idle()
        self._say()

    def _shut_down(self) -> None:
        """Ask nicely, then insist. The jobs go back into the queue without losing an attempt."""
        for r in self.running.values():
            with contextlib.suppress(ProcessLookupError):
                r.proc.terminate()
        end = time.monotonic() + self.grace_s
        for r in list(self.running.values()):
            with contextlib.suppress(subprocess.TimeoutExpired):
                r.proc.wait(max(0.0, end - time.monotonic()))
            ended = self._read(self.dir / f"result-{r.job.id}.json")
            procs.kill_family(procs.tag(self.cfg.paths.data_dir, r.job.id))
            r.proc.wait()
            if ended and ended["outcome"] != "stopped":
                self._ended(r, ended)
            else:
                self._free_stage(r)
                with contextlib.suppress(LeaseLost):
                    self.store.defer_job(r.job, 0.0, "the worker was stopped; it goes on when the worker starts")
            self._forget(r)

    # -------------------------------------------------------------- after a crash
    def sweep(self) -> dict[str, int]:
        """We hold the lock, so whatever still says 'running' belongs to a dead worker."""
        data = self.cfg.paths.data_dir
        found = {"processes": procs.kill_family(procs.home_id(data) + ":")}
        with self.store.tx() as c:
            found["stages"] = c.execute("UPDATE stage_runs SET lease_until=0 WHERE status='running'").rowcount
            dead = [r["id"] for r in c.execute("SELECT id FROM jobs WHERE state='running'")]
        for job_id in dead:
            job = self.store.job(job_id)
            if job is not None and job.state == "running":
                self._died(job, "the worker was killed while this job ran")
        found["jobs"] = len(dead)
        files = [f for pattern in ("progress-*.json", "result-*.json", ".*.json.*") for f in self.dir.glob(pattern)]
        files += [f for f in self.artifacts.tmp.iterdir() if not _alive(f.name.split("-", 1)[0])]
        busy = {j.payload.get("use_id") for j in self.store.jobs(kind="ingest", state="queued", limit=10_000)}
        for d in (data / "quarantine").glob("*"):        # a copy that was being checked; an `add` in another process may be one
            if d.name not in busy and not (d / "why.json").exists() and time.time() - d.stat().st_mtime > 3600:
                files.append(d)
        files += [*(data / "work").glob("render-*"), *(data / "work").glob("*.jpg")]
        for f in files:
            shutil.rmtree(f, ignore_errors=True) if f.is_dir() else f.unlink(missing_ok=True)
        found["files"] = len(files) + self.artifacts.sweep()
        old = time.time() - max(self.cfg.artifacts.gc_grace_hours, 1) * 3600
        for d in (data / "work").glob("*"):
            if d.stat().st_mtime < old:
                shutil.rmtree(d, ignore_errors=True)
        for f in (self.dir / "logs").glob("*.log"):
            if f.stat().st_mtime < time.time() - 14 * 86400:
                f.unlink(missing_ok=True)
        if any(found.values()):
            self.events.emit("worker.swept", **found)
        return found

    def _died(self, job: Job, why: str) -> None:
        """An attempt only counts when it got nowhere: a long job on a machine that restarts often still finishes."""
        since = job.updated_at                           # set when the job was claimed; renewing a lease leaves it alone
        moved = self.store.conn.execute("SELECT count(*) FROM events WHERE kind='stage.done' AND at>=? AND json_extract(json, '$.job')=?", (since, job.id)).fetchone()[0]
        with contextlib.suppress(LeaseLost):
            if moved:
                self.store.defer_job(job, 1.0, f"{why}; {moved} finished stages are kept")
            else:
                self.store.fail_job(job, why)
        now = self.store.job(job.id)
        self.events.emit("job.died", job.id, level="warning", why=why, stages_kept=moved, state=now.state if now else None)

    # -------------------------------------------------------------- starting jobs
    def _ready(self, kinds: Sequence[str]) -> bool:
        paused = set(self.store.get_setting("queue.paused", []))
        left = [k for k in kinds if k not in paused]
        if "*" in paused or not left:
            return False
        return self.store.conn.execute(
            f"SELECT 1 FROM jobs j WHERE state='queued' AND paused=0 AND run_after<=? AND kind IN ({','.join('?' * len(left))}) AND NOT EXISTS "
            "(SELECT 1 FROM job_deps d JOIN jobs p ON p.id=d.depends_on WHERE d.job_id=j.id AND p.state<>'done') LIMIT 1", (self.store.clock(), *left)).fetchone() is not None

    def _start_jobs(self) -> None:
        while sum(not r.heavy for r in self.running.values()) < self.cfg.resources.light_jobs and self._ready(LIGHT):
            if not self._claim(LIGHT):
                break
        if any(r.heavy for r in self.running.values()):
            return
        if not self._ready(HEAVY):
            self.waiting = None
            return
        if time.monotonic() < self._ask_again:
            return
        verdict = self.policy.heavy()
        if not verdict.ok:
            if self.waiting is None or self.waiting.why != verdict.why:
                self.events.emit("worker.waiting", why=verdict.why, fix=verdict.fix)
            self.waiting, self._ask_again = verdict, time.monotonic() + min(verdict.retry_s, 60.0)
            return
        self.waiting = None
        self._claim(HEAVY)

    def _claim(self, kinds: Sequence[str]) -> bool:
        job = self.store.claim(self.name, kinds)
        if job is None:
            return False
        n = str(resources.threads(self.cfg.resources))
        env = os.environ | {procs.TAG: procs.tag(self.cfg.paths.data_dir, job.id), "CLIPFACTORY_PARENT": str(os.getpid()),
                            "OMP_NUM_THREADS": n, "OPENBLAS_NUM_THREADS": n, "MKL_NUM_THREADS": n}
        for f in ("progress", "result"):
            (self.dir / f"{f}-{job.id}.json").unlink(missing_ok=True)
        logs = self.dir / "logs"
        logs.mkdir(exist_ok=True)
        path = logs / f"{job.id}.log"
        with open(path, "ab") as out:
            proc = subprocess.Popen([*self.child, job.id, str(self.config_file)], env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
        now = time.monotonic()
        self.running[job.id] = Running(job, proc, now, path, renewed=now, moved=now)
        return True

    # -------------------------------------------------------------- watching jobs
    @staticmethod
    def _read(path: Path) -> dict[str, Any] | None:
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            return None

    def _look(self, r: Running) -> None:
        now = time.monotonic()
        if (code := r.proc.poll()) is not None:
            ended = self._read(self.dir / f"result-{r.job.id}.json")
            procs.kill_family(procs.tag(self.cfg.paths.data_dir, r.job.id))   # helpers that outlived it
            if ended:
                self._ended(r, ended)
            else:
                self._free_stage(r)
                how = f"was killed by signal {-code}" if code < 0 else f"ended with code {code}"
                self._died(r.job, f"the job process {how}{self._tail(r)}")
            self._forget(r)
            return
        if now - r.renewed > self.store.lease_s / 3:
            r.renewed = now
            try:
                self.store.renew_job(r.job)
            except LeaseLost:                            # cancelled, or taken over
                self._kill(r)
                return
            except StoreError:
                pass
        elif now - r.looked > 1.0 and not self._still_ours(r.job):
            self._kill(r)
            return
        if now - r.looked > 1.0:
            r.looked = now
            self._life(r, now)

    def _still_ours(self, job: Job) -> bool:
        row = self.store.job(job.id)
        return row is not None and row.state == "running" and row.lease_token == job.lease_token

    def _life(self, r: Running, now: float) -> None:
        p = self.cfg.pipeline
        r.progress = self._read(self.dir / f"progress-{r.job.id}.json") or r.progress
        cpu = procs.cpu_seconds(procs.family(procs.tag(self.cfg.paths.data_dir, r.job.id)))
        if r.progress.get("beat", -1) != r.beat or cpu > r.cpu + 0.02 * max(now - r.moved, 1.0):
            r.beat, r.moved = r.progress.get("beat", -1), now
            r.cpu = cpu
        r.cpu = min(r.cpu, cpu)                          # a helper that ended takes its time with it
        limit = p.model_wait_s if r.progress.get("stage") in SLOW_STAGES else p.stall_s
        why = None
        if now - r.moved > limit:
            why = f"it stood still for {limit:.0f} seconds"
        elif now - r.started > p.job_timeout_s:
            why = f"it ran longer than {p.job_timeout_s / 3600:g} hours"
        if why:
            where = f" in stage {r.progress['stage']}" if r.progress.get("stage") else ""
            self._kill(r)
            self._died(r.job, f"stopped by the watchdog{where}: {why}")

    def _kill(self, r: Running) -> None:
        procs.kill_family(procs.tag(self.cfg.paths.data_dir, r.job.id))
        with contextlib.suppress(ProcessLookupError):
            r.proc.kill()
        r.proc.wait()
        self._free_stage(r)
        self._forget(r)

    def _free_stage(self, r: Running) -> None:
        """The dead process cannot give its stage back, so we do."""
        p = self._read(self.dir / f"progress-{r.job.id}.json") or r.progress
        if p.get("token"):
            with self.store.tx() as c:
                c.execute("UPDATE stage_runs SET lease_until=0 WHERE token=? AND status='running'", (p["token"],))

    def _forget(self, r: Running) -> None:
        self.running.pop(r.job.id, None)
        for f in ("progress", "result"):
            (self.dir / f"{f}-{r.job.id}.json").unlink(missing_ok=True)

    @staticmethod
    def _tail(r: Running) -> str:
        from clipfactory.core.secretscan import redact
        try:
            lines = [x for x in r.log_path.read_text(errors="replace").splitlines() if x.strip()]
        except OSError:
            return ""
        return f": {redact(lines[-1])[:300]}" if lines else ""

    def _ended(self, r: Running, ended: dict[str, Any]) -> None:
        job, how = r.job, ended["outcome"]
        try:
            if how == "done":
                self.store.complete_job(job, ended.get("result"))
                self.events.emit("job.done", job.id, job_kind=job.kind, state=(ended.get("result") or {}).get("state"), seconds=round(time.monotonic() - r.started, 1))
            elif how == "blocked":
                why = "; ".join(b["why"] for b in ended["blocked_by"])
                if (job.error or "") != f"blocked: {why}"[:1000]:
                    self.events.emit("job.blocked", job.id, level="warning", state=ended["state"], blocked_by=ended["blocked_by"])
                self.store.defer_job(job, self.cfg.pipeline.recheck_s, f"blocked: {why}"[:1000])
            elif how == "busy":
                self.store.defer_job(job, 3.0, ended["why"])
            elif how == "stopped":
                self.store.defer_job(job, 0.0, "stopped; it goes on by itself")
            else:
                state = self.store.fail_job(job, ended["error"], retry=ended["retry"])
                self.events.emit("job.failed", job.id, level="error", job_kind=job.kind, error=ended["error"], state=state)
        except LeaseLost:
            log.info("job %s was cancelled or taken over while it ran", job.id)

    # -------------------------------------------------------------- everything else
    def _more_to_come(self) -> bool:
        """Queued work that will run without anybody's help. Blocked work waits for a person."""
        return self.store.conn.execute("SELECT 1 FROM jobs WHERE state='running' OR (state='queued' AND paused=0 AND coalesce(error, '') NOT LIKE 'blocked:%') LIMIT 1").fetchone() is not None

    def _watch_folders(self) -> None:
        if not self.cfg.pipeline.watch or time.monotonic() < self._scan_at:
            return
        self._scan_at = time.monotonic() + max(1.0, min(self.cfg.pipeline.settle_s, 30.0))
        from .watch import scan
        try:
            scan(self.cfg, self.store, self.artifacts, self.events)
        except Exception:  # noqa: BLE001 - a folder that went away must not stop the worker
            log.exception("looking through the watch folders failed")

    def _back_up(self) -> None:
        """A dated copy of the database once a day. Jobs go on meanwhile; a failed copy is an alarm, not the end."""
        every = self.cfg.pipeline.backup_hours * 3600
        if not every or time.monotonic() < self._backup_at:
            return
        folder, now = self.cfg.paths.resolved("backups"), self.store.clock()
        old = sorted(folder.glob("clipfactory-*.db"))
        last = datetime.strptime(old[-1].stem.split("-", 1)[1], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC).timestamp() if old else 0.0
        if now - last < every:
            self._backup_at = time.monotonic() + min(every - (now - last), 3600.0)
            return
        self._backup_at = time.monotonic() + 3600.0      # after a failure, try again in an hour
        try:
            path = self.store.backup(folder / f"clipfactory-{datetime.fromtimestamp(now, UTC):%Y%m%dT%H%M%SZ}.db")
        except (OSError, StoreError, sqlite3.Error) as e:
            log.exception("the daily backup failed")
            self.events.emit("alarm.backup_failed", level="error", why=str(e)[:300])
            return
        for f in sorted(folder.glob("clipfactory-*.db"))[:-self.cfg.pipeline.backups_kept]:
            f.unlink(missing_ok=True)
        self.events.emit("worker.backed_up", path.name, mb=round(path.stat().st_size / 1e6, 1))

    def _notice_idle(self) -> None:
        """Nothing to do while work is blocked: say so once, and name what is in the way."""
        if self.running or self._more_to_come():
            self._alarm = None if self.running else self._alarm
            return
        rows = self.store.conn.execute("SELECT error, count(*) n FROM jobs WHERE state='queued' AND error LIKE 'blocked:%' GROUP BY error ORDER BY n DESC").fetchall()
        if not rows:
            self._alarm = None
        elif rows[0]["error"] != self._alarm:
            self._alarm = rows[0]["error"]
            self.events.emit("alarm.idle_blocked", level="warning", jobs=sum(r["n"] for r in rows), why=rows[0]["error"].removeprefix("blocked: "))

    def _say(self) -> None:
        if time.monotonic() - self._status_at < 1.0:
            return
        self._status_at = time.monotonic()
        write_json(self.dir / "worker.json", {
            "pid": os.getpid(), "at": time.time(), "waiting": self.waiting.why if self.waiting else None, "fix": self.waiting.fix if self.waiting else None,
            "doing": [{"job": r.job.id, "kind": r.job.kind, "clip": r.job.payload.get("clip_id"), "source_use": r.job.payload.get("use_id"),
                       "stage": r.progress.get("stage"), "percent": None if r.progress.get("fraction") is None else round(100 * r.progress["fraction"]),
                       "seconds": round(time.monotonic() - r.started)} for r in self.running.values()]})


def _alive(pid: str) -> bool:
    return host.alive(pid)
