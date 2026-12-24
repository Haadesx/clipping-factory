"""Is a worker at work? Read from the note it writes every second.

Looking never touches the worker's lock: a page that asks all the time would otherwise hold it for an instant now and
then, and a worker that starts in that instant would think another one is there.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from clipfactory.core.config import Config

TOO_OLD_S = 600.0                                        # after this long the pid may belong to somebody else


def run_dir(cfg: Config) -> Path:
    return cfg.paths.data_dir / "run"


def pid_alive(pid: Any) -> bool:
    """Works on Linux and macOS, also for a process of another account."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def note_of(cfg: Config) -> dict[str, Any] | None:
    """The worker's last note with its age, or None when no worker is alive."""
    try:
        seen = json.loads((run_dir(cfg) / "worker.json").read_text())
        age = max(0.0, time.time() - float(seen["at"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return seen | {"age_s": age} if age < TOO_OLD_S and pid_alive(seen.get("pid")) else None


def is_running(cfg: Config) -> bool:
    return note_of(cfg) is not None
