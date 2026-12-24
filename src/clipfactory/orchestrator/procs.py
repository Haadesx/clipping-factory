"""Child processes that cannot be lost.

Every process a job starts inherits ``CLIPFACTORY_JOB=<data dir id>:<job id>``. That finds the whole family again,
also members that made a session of their own, and never touches a process that is not ours.
"""
from __future__ import annotations

import contextlib
import ctypes
import hashlib
import os
import signal
import time
from pathlib import Path

TAG = "CLIPFACTORY_JOB"
_TICK = os.sysconf("SC_CLK_TCK")


def home_id(data_dir: Path) -> str:
    return hashlib.sha256(str(data_dir.resolve()).encode()).hexdigest()[:12]


def tag(data_dir: Path, job_id: str) -> str:
    return f"{home_id(data_dir)}:{job_id}"


def family(prefix: str) -> list[int]:
    """Pids whose environment carries a tag that starts with ``prefix``. This process is left out."""
    want, found = f"{TAG}={prefix}".encode(), []
    for p in Path("/proc").glob("[0-9]*/environ"):
        pid = int(p.parent.name)
        if pid == os.getpid():
            continue
        try:
            if any(v.startswith(want) for v in p.read_bytes().split(b"\0")):
                found.append(pid)
        except OSError:
            continue
    return found


def cpu_seconds(pids: list[int]) -> float:
    total = 0
    for pid in pids:
        with contextlib.suppress(OSError, ValueError, IndexError):
            f = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
            total += sum(int(x) for x in f[11:15])       # own time and that of children it has waited for
    return total / _TICK


def memory_mb(pids: list[int]) -> int:
    """Memory in use, with pages that several of them share counted once (PSS)."""
    total = 0
    for pid in pids:
        with contextlib.suppress(OSError, ValueError, IndexError):
            total += next(int(x.split()[1]) for x in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines() if x.startswith("Pss:"))
    return round(total / 1024)


def kill_family(prefix: str, grace_s: float = 0.0) -> int:
    """Stop everything of one job (or of this whole factory). Returns how many were found."""
    first = family(prefix)
    if first and grace_s > 0:
        _send(first, signal.SIGTERM)
        end = time.monotonic() + grace_s
        while time.monotonic() < end and family(prefix):
            time.sleep(0.05)
    for _ in range(40):                                  # again until nobody is left: one may have been starting
        left = [p for p in family(prefix) if not _zombie(p)]
        if not left:
            break
        _send(left, signal.SIGKILL)
        time.sleep(0.05)
    return len(first)


def _send(pids: list[int], sig: signal.Signals) -> None:
    for pid in pids:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, sig)


def _zombie(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
    except (OSError, IndexError):
        return True


def die_with_parent(parent: int) -> None:
    """Ask Linux to kill this process when the worker dies, however it dies."""
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL)   # PR_SET_PDEATHSIG
    if os.getppid() != parent:                           # it died before we asked
        os._exit(1)
