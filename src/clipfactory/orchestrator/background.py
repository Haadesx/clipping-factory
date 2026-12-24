"""Start the worker so that it goes on when the terminal closes.

An installed factory has ``bin/clipfactory-service``, which knows systemd and launchd; the installed commands name it in
``CLIPFACTORY_SERVICE``. From a checkout the worker becomes a process of its own with a log file.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from clipfactory.core.config import Config

from .worker import is_running, run_dir


def script() -> Path | None:
    found = os.environ.get("CLIPFACTORY_SERVICE")
    return Path(found) if found and os.access(found, os.X_OK) else None


def service(*args: str) -> tuple[bool, str]:
    done = subprocess.run([str(script()), *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=90, check=False)
    return done.returncode == 0, (done.stdout + done.stderr).strip()[-500:]


def start(cfg: Config, config_file: str | None = None, *, again: bool = False, wait_s: float = 15.0) -> tuple[bool, str]:
    """(running, how it went). ``again``: a worker that runs is started anew, because the keys it reads have changed."""
    if is_running(cfg) and not again:
        return True, "a worker is running already"
    log = run_dir(cfg) / "worker.log"
    if script():
        ok, said = service("restart" if again else "start")
        if not ok:
            return False, said or "the service did not start"
        where = f"see {script()} status"
    elif is_running(cfg):
        return True, "a worker is running already; stop it and start it again, so that it reads what has changed"
    else:
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "ab") as out:
            subprocess.Popen([sys.executable, "-m", "clipfactory.cli", "worker", "--json", *(["--config", config_file] if config_file else [])], stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                             start_new_session=True)
        where = f"see {log}"
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        if is_running(cfg):
            return True, "the worker is running"
        time.sleep(0.3)
    return False, f"the worker did not come up; {where}"
