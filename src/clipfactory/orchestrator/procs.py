"""Child processes that cannot be lost.

Every process a job starts inherits ``CLIPFACTORY_JOB=<data dir id>:<job id>``. That finds the whole family again,
also members that made a session of their own, and never touches a process that is not ours.
"""
from __future__ import annotations

import contextlib
import hashlib
import os
import signal
import time
from pathlib import Path

from clipfactory.core import host
from clipfactory.core.host import cpu_seconds, memory_mb

TAG = "CLIPFACTORY_JOB"
__all__ = ["TAG", "cpu_seconds", "die_with_parent", "family", "home_id", "kill_family", "memory_mb", "tag"]


def home_id(data_dir: Path) -> str:
    return hashlib.sha256(str(host.true_path(data_dir)).encode()).hexdigest()[:12]


def tag(data_dir: Path, job_id: str) -> str:
    return f"{home_id(data_dir)}:{job_id}"


def family(prefix: str) -> list[int]:
    """Pids whose environment carries a tag that starts with ``prefix``. This process is left out."""
    return host.tagged(f"{TAG}={prefix}")


def kill_family(prefix: str, grace_s: float = 0.0) -> int:
    """Stop everything of one job (or of this whole factory). Returns how many were found."""
    first = family(prefix)
    if first and grace_s > 0:
        _send(first, signal.SIGTERM)
        end = time.monotonic() + grace_s
        while time.monotonic() < end and family(prefix):
            time.sleep(0.05)
    for _ in range(40):                                  # again until nobody is left: one may have been starting
        left = [p for p in family(prefix) if not host.zombie(p)]
        if not left:
            break
        _send(left, signal.SIGKILL)
        time.sleep(0.05)
    return len(first)


def _send(pids: list[int], sig: signal.Signals) -> None:
    for pid in pids:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, sig)


def die_with_parent(parent: int) -> None:
    """This process ends when the worker dies, however it dies. Where that is not the kernel's work, its helpers go first."""
    mine = os.environ.get(TAG)
    host.die_with_parent(parent, lambda: kill_family(mine) if mine else None)
