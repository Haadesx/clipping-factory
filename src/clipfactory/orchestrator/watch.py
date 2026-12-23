"""Watch folders: a file that has stopped changing is added under the permission its folder stands for."""
from __future__ import annotations

import time
from pathlib import Path

from clipfactory.core.artifacts import Artifacts
from clipfactory.core.config import Config
from clipfactory.core.db import Store
from clipfactory.core.events import Events

from .gate import Blocked, Gate
from .ingest import SUFFIXES, Ingest

_SEEN = "watch.seen"


def scan(cfg: Config, store: Store, artifacts: Artifacts, events: Events) -> list[str]:
    """One look at every folder. Files become ``ingest`` jobs; the ids are returned. The originals stay where they are."""
    seen: dict[str, str] = store.get_setting(_SEEN, {})
    before, jobs, there = dict(seen), [], set()
    ingest = Ingest(cfg, store, artifacts, events, Gate(cfg, store))
    for folder in cfg.pipeline.watch:
        for path in sorted(folder.path.iterdir()) if folder.path.is_dir() else ():
            if path.suffix.lower() not in SUFFIXES or path.name.startswith(".") or not path.is_file():
                continue
            st = path.stat()
            key, mark = str(path.resolve()), f"{st.st_size}:{st.st_mtime_ns}"
            there.add(key)
            if seen.get(key) == mark or time.time() - st.st_mtime < cfg.pipeline.settle_s:
                continue
            try:
                ticket = ingest.ticket(path, creator_id=folder.creator_id, grant_id=folder.grant_id, campaign_id=folder.campaign_id, niche=folder.niche, method="watch_folder")
            except Blocked as e:                         # try again later; say it once
                if seen.get(key) != (why := f"blocked: {e}"):
                    seen[key] = why
                    events.emit("watch.blocked", Path(key).name, level="warning", blocked_by=e.blocked_by)
                continue
            ticket["then_run"] = {"clips": 3, "style": "auto", "profile": "shorts", "selector": "auto"} if folder.run else None
            jobs.append(store.enqueue("ingest", ticket, dedupe_key=f"ingest:{key}:{mark}:{folder.campaign_id or ''}"))
            seen[key] = mark
    folders = [str(f.path.resolve()) for f in cfg.pipeline.watch if f.path.is_dir()]
    seen = {k: v for k, v in seen.items() if k in there or str(Path(k).parent) not in folders}
    if seen != before:
        store.set_setting(_SEEN, seen)
    return jobs

