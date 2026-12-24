"""One job in one process: ``python -m clipfactory.orchestrator.child JOB_ID CONFIG_FILE``.

A crash, a leak or a killed model library ends this process and nothing else. The parent holds the job's lease, watches
the progress file and decides what an ending means; this process only does the work and writes down how it went.
"""
from __future__ import annotations

import json
import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any

from clipfactory.core import host
from clipfactory.core.artifacts import Artifacts
from clipfactory.core.config import Config
from clipfactory.core.db import LeaseLost, Store, StoreError
from clipfactory.core.events import Events
from clipfactory.core.models import SchemaError
from clipfactory.core.secretscan import redact

from . import resources
from .gate import Blocked
from .ingest import Quarantined, StillChanging
from .pipeline import HEAVY, Fatal, Pipeline
from .procs import die_with_parent
from .stages import Busy, Stopped
from .tools import Tools


def write_json(path: Path, data: Any) -> None:
    """Readers see the old text or the new text, never half of it. Not synced: it only matters while we run."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, path)


class ProgressFile:
    def __init__(self, path: Path) -> None:
        self.path, self.state, self._last = path, {"stage": None, "fraction": None, "token": None, "pid": os.getpid(), "beat": 0}, 0.0

    def __call__(self, stage: str, fraction: float | None = None, token: str | None = None) -> None:
        s = self.state
        fresh = stage != s["stage"] or token is not None
        value = None if fraction is None else round(min(max(fraction, 0.0), 1.0), 3)
        if not fresh and value == s["fraction"]:
            return
        s |= {"stage": stage, "fraction": value, "beat": s["beat"] + 1, "at": time.time()}
        if fresh:
            s["token"] = token
        if fresh or value == 1.0 or time.monotonic() - self._last > 0.5:
            self._last = time.monotonic()
            write_json(self.path, s)


def outcome(work: Any) -> dict[str, Any]:
    """Run ``work`` and say how it ended, in the words the parent acts on."""
    from clipfactory.media.ffmpeg import Cancelled, MediaError
    from clipfactory.media.render import RenderCancelled
    try:
        return {"outcome": "done", "result": work()}
    except Blocked as e:
        return {"outcome": "blocked", "state": e.state, "blocked_by": e.blocked_by}
    except (Busy, StillChanging) as e:
        return {"outcome": "busy", "why": str(e)}
    except Quarantined as e:
        return {"outcome": "failed", "retry": False, "error": f"quarantined: {e.why}. {e.fix}"}
    except (Stopped, Cancelled, RenderCancelled, LeaseLost):
        return {"outcome": "stopped"}
    except (Fatal, SchemaError) as e:
        return {"outcome": "failed", "retry": False, "error": str(e)}
    except MediaError as e:
        return {"outcome": "failed", "retry": e.retryable, "error": f"{type(e).__name__}: {e}"}
    except StoreError as e:
        return {"outcome": "failed", "retry": True, "error": str(e)}
    except Exception as e:  # noqa: BLE001 - the parent retries a few times, then sets the job aside
        logging.exception("the job failed")
        return {"outcome": "failed", "retry": True, "error": f"{type(e).__name__}: {e}"}


def main(argv: list[str] | None = None, tools: type[Tools] = Tools) -> int:
    job_id, config_file = argv or sys.argv[1:3]
    run_dir = Path(config_file).parent
    cfg = Config.model_validate_json(Path(config_file).read_text())
    die_with_parent(int(os.environ["CLIPFACTORY_PARENT"]))
    cancel = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: cancel.set())
    signal.signal(signal.SIGINT, signal.SIG_IGN)          # Ctrl-C reaches the whole terminal; the parent decides
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s", stream=sys.stderr)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    with Store.open(cfg) as store:
        job = store.job(job_id)
        if job is None or job.state != "running":
            return 0                                      # cancelled before we started
        if job.kind in HEAVY:
            os.nice(cfg.resources.nice)
            host.stay_awake()
            import cv2
            cv2.setNumThreads(resources.threads(cfg.resources))
        events = Events(store, cfg.paths.resolved("events"))
        llm = language_models(cfg, store, events)
        try:
            pipeline = Pipeline(cfg, store, Artifacts.open(cfg, store), events, tools=tools(cfg, cancel=cancel, llm=llm, store=store),
                                progress=ProgressFile(run_dir / f"progress-{job_id}.json"), cancel=cancel)
            result = outcome(lambda: pipeline.execute(job))
        finally:
            if llm is not None:
                llm.close()
    if "error" in result:
        result["error"] = redact(result["error"])[:2000]
    write_json(run_dir / f"result-{job_id}.json", result)
    return 0


def language_models(cfg: Config, store: Store, events: Events) -> Any:
    """The model client, or None when no route leads to a model."""
    if not cfg.llm.models:
        return None
    from clipfactory.intelligence.evals import with_measured
    from clipfactory.providers import LLM
    return LLM(with_measured(cfg), store, events=events)


if __name__ == "__main__":
    raise SystemExit(main())
