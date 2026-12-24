"""Runs one stage exactly once per key.

A finished stage is not repeated. A crash loses the stage that was running and nothing before it. A result that was made
without something it wanted (``degraded``) is used, and made again when someone asks for an upgrade.
"""
from __future__ import annotations

import contextlib
import logging
import os
import resource
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from clipfactory.core.config import Config
from clipfactory.core.db import LeaseLost, Store, StoreError
from clipfactory.core.events import Events
from clipfactory.core.ids import Stage, content_hash
from clipfactory.core.models import LedgerEntry, LedgerKind, StageRun

from . import procs

log = logging.getLogger(__name__)
Progress = Callable[..., None]                           # progress(stage, fraction, token=...)


class Busy(Exception):
    """Another worker is on this very stage. Come back in a moment."""


class Stopped(Exception):
    """We were asked to stop."""


@dataclass(frozen=True)
class Result:
    output: Any
    degraded: str | None = None
    reused: bool = False


def _nothing(*_: Any, **__: Any) -> None:
    pass


def boundary(when: str, stage: str) -> None:
    """Called just before and just after each stage's result is on record. Tests replace it to kill the process here."""


def _cpu() -> float:
    """Processor seconds of this process and of the helpers it has waited for."""
    return sum(u.ru_utime + u.ru_stime for u in (resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)))


class _Peak:
    """The most memory this process and its helpers held at once, looked at twice a second."""

    def __init__(self) -> None:
        self.mb, self._stop, self._tag = 0, threading.Event(), os.environ.get(procs.TAG)

    def _look(self) -> None:
        self.mb = max(self.mb, procs.memory_mb([os.getpid(), *(procs.family(self._tag) if self._tag else [])]))

    def _watch(self) -> None:
        while not self._stop.wait(0.5):
            self._look()

    def __enter__(self) -> _Peak:
        self._look()
        self._thread = threading.Thread(target=self._watch, daemon=True, name="peak-memory")
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()
        self._look()


@dataclass
class Runner:
    cfg: Config
    store: Store
    events: Events
    job_id: str = ""
    clip_id: str | None = None
    upgrade: bool = False
    progress: Progress = _nothing
    cancel: threading.Event = field(default_factory=threading.Event)

    def run(self, stage: Stage, key: str, subject: str, work: Callable[[], tuple[Any, str | None]], *, usable: Callable[[Any], bool] = lambda _: True) -> Result:
        """``work`` returns (JSON-able output, what was missing or None). ``usable`` says whether a stored output still
        stands, e.g. whether its files exist; if not, the work is done again."""
        for _ in range(5):
            if self.cancel.is_set():
                raise Stopped
            run = self.store.begin_stage(stage.name, key, subject=subject, upgrade=self.upgrade)
            if run.mine:
                return self._work(run, work, usable)
            if run.status != "done":
                raise Busy(f"{stage.name} of {subject} is being done elsewhere")
            if usable(run.output):
                self.progress(stage.name, 1.0)
                return Result(run.output, run.degraded, True)
            log.warning("the stored result of %s for %s is gone; doing it again", stage.name, subject)
            key = content_hash([key, "lost"])
        raise StoreError(f"results of stage {stage.name} keep disappearing; check the disk")

    def _work(self, run: StageRun, work: Callable[[], tuple[Any, str | None]], usable: Callable[[Any], bool]) -> Result:
        self.progress(run.stage, 0.0, token=run.token)
        t0, cpu0 = time.monotonic(), _cpu()
        peak = _Peak()
        try:
            with self._keep(run), peak:
                output, degraded = work()
            boundary("before", run.stage)
            self.store.finish_stage(run, output, degraded=degraded)
        except (Stopped, LeaseLost):
            raise
        except Exception as e:
            with contextlib.suppress(StoreError):
                self.store.fail_stage(run, f"{type(e).__name__}: {e}"[:2000])
            if run.degraded and run.output is not None and usable(run.output) and not self.cancel.is_set():
                log.warning("upgrading %s failed (%s); the earlier result stays", run.stage, e)
                return Result(run.output, run.degraded, True)
            raise
        seconds = round(time.monotonic() - t0, 3)
        self._record(run, seconds, degraded, round(_cpu() - cpu0, 2), peak.mb)
        boundary("after", run.stage)
        return Result(output, degraded)

    @contextlib.contextmanager
    def _keep(self, run: StageRun) -> Any:
        stop = threading.Event()

        def beat() -> None:
            while not stop.wait(self.store.lease_s / 3):
                try:
                    self.store.renew_stage(run)
                except LeaseLost:
                    self.cancel.set()
                    return
                except Exception:  # noqa: BLE001 - busy now; two more tries before the lease ends
                    continue

        t = threading.Thread(target=beat, daemon=True, name=f"stage-{run.stage}")
        t.start()
        try:
            yield
        finally:
            stop.set()
            t.join()

    def _record(self, run: StageRun, seconds: float, degraded: str | None, cpu_s: float, peak_mb: int) -> None:
        self.events.emit("stage.done", run.subject, stage=run.stage, seconds=seconds, cpu_s=cpu_s, peak_mb=peak_mb, job=self.job_id, clip=self.clip_id, degraded=degraded)
        watts = self.cfg.pipeline.watts
        if watts:
            micros = round(watts / 1000 * seconds / 3600 * float(self.cfg.llm.electricity_usd_per_kwh) * 1_000_000)
            if micros:
                self.store.add_ledger(LedgerEntry(id=f"cost_{run.token}", kind=LedgerKind.COST, amount_micros=micros, clip_id=self.clip_id, source="electricity",
                                                  memo=f"{run.stage}, {seconds:.1f} s at {watts:g} W"))
