"""A file comes in: quarantine, probe, hash, permission, and only then a ``Source``.

Everything is read from our own copy, so a file that changes while we look cannot slip past the checks. The person's
original is never moved or changed.
"""
from __future__ import annotations

import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from clipfactory.core.artifacts import Artifacts, atomic_write
from clipfactory.core.config import Config
from clipfactory.core.db import Store
from clipfactory.core.events import Events
from clipfactory.core.ids import new_id, sha256_file
from clipfactory.core.models import Campaign, PermissionClass, Source, SourceUse

from .gate import Blocked, Gate, blocker
from .records import Provenance
from .resources import MB, disk_room

SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi", ".ts", ".mts", ".m2ts", ".flv", ".mpg", ".mpeg"}


class Quarantined(Exception):
    """The file itself is the problem."""

    def __init__(self, why: str, fix: str) -> None:
        self.why, self.fix = why, fix
        super().__init__(why)


class StillChanging(Exception):
    """Someone is still writing the file."""


class Ingest:
    def __init__(self, cfg: Config, store: Store, artifacts: Artifacts, events: Events, gate: Gate) -> None:
        self.cfg, self.store, self.artifacts, self.events, self.gate = cfg, store, artifacts, events, gate
        self.provenance = Provenance(store)
        self.quarantine = cfg.paths.data_dir / "quarantine"

    # -------------------------------------------------------------- first look: cheap, copies nothing
    def ticket(self, path: str | Path, *, creator_id: str, grant_id: str, campaign_id: str | None = None, title: str | None = None,
               niche: str | None = None, url: str | None = None, method: str = "local_file") -> dict[str, Any]:
        """What to bring in and under which permission. Raises ``Blocked`` before a byte is copied when that is not allowed."""
        p = Path(path).expanduser().resolve()
        if not p.is_file():
            raise Blocked([blocker("file", f"there is no file at {p}", "Check the path.")], "not_found")
        registry, missing = self.gate.registry, []
        grant = registry.repo.get_grant(grant_id)
        if registry.repo.get_creator(creator_id) is None:
            missing.append(blocker(f"creator {creator_id}", f"creator {creator_id} is not registered", "Import it: clipfactory operator import FILE.json"))
        if grant is None:
            missing.append(blocker(f"permission {grant_id}", f"there is no permission called {grant_id} on file, and without one nothing may be used",
                                   "Record who gave permission and for what: clipfactory operator import FILE.json"))
        elif grant.creator_id != creator_id:
            missing.append(blocker(f"permission {grant_id}", f"permission {grant_id} was given by {grant.creator_id}, not by {creator_id}", "Use the permission that covers this creator."))
        if campaign_id and self.store.get(Campaign, campaign_id) is None:
            missing.append(blocker(f"campaign {campaign_id}", f"campaign {campaign_id} is not on file", "Import it: clipfactory operator import FILE.json"))
        if missing:
            raise Blocked(missing)
        ctx = self.gate.context(source=None, use=None, grant=grant)
        if campaign_id:
            ctx.campaign = self.store.get(Campaign, campaign_id)
        answer = self.gate.ask("ingest", ctx)
        if not answer.ok:
            raise Blocked(answer.blocked_by)
        st = p.stat()
        assert grant is not None
        if grant.permission is PermissionClass.OWNED:
            method = "self_made"
        return {"use_id": new_id("use"), "path": str(p), "size": st.st_size, "mtime_ns": st.st_mtime_ns, "creator_id": creator_id, "grant_id": grant_id,
                "campaign_id": campaign_id, "title": title or p.stem.replace("_", " "), "niche": niche, "url": url, "method": method}

    def inline(self, ticket: dict[str, Any]) -> bool:
        return ticket["size"] <= self.cfg.pipeline.inline_ingest_mb * MB

    # -------------------------------------------------------------- the real thing; safe to repeat
    def finish(self, t: dict[str, Any]) -> dict[str, Any]:
        home = self.quarantine / t["use_id"]
        if done := self.store.get(SourceUse, t["use_id"]):   # a crash came after the last write
            shutil.rmtree(home, ignore_errors=True)
            return {"state": "added", "use_id": done.id, "source_id": done.source_id}
        try:
            return self._finish(t, home)
        except Quarantined as e:
            shutil.rmtree(home, ignore_errors=True)      # the person still has the original; the record is enough
            record = t | {"why": e.why, "fix": e.fix, "at": datetime.fromtimestamp(self.store.clock(), UTC).isoformat()}
            atomic_write(home / "why.json", json.dumps(record, indent=1))
            self.events.emit("ingest.quarantined", t["use_id"], level="warning", file=Path(t["path"]).name, why=e.why)
            raise
        except BaseException:
            shutil.rmtree(home, ignore_errors=True)
            raise

    def _finish(self, t: dict[str, Any], home: Path) -> dict[str, Any]:
        from clipfactory.media import ffmpeg as ff
        from clipfactory.media.probe import decodable_until, probe, source_facts

        original = Path(t["path"])
        if not original.is_file():
            raise Quarantined("the file is gone", "Put it back and add it again.")
        st = original.stat()
        if st.st_size == 0:
            raise Quarantined("the file is empty (0 bytes)", "Copy or download it again.")
        if not (room := disk_room(self.cfg, st.st_size)).ok:
            raise Blocked([blocker("disk", room.why or "", room.fix or "")])
        shutil.rmtree(home, ignore_errors=True)
        home.mkdir(parents=True)
        suffix = original.suffix.lower() if original.suffix.lower() in SUFFIXES else ""
        copy = home / f"file{suffix}"
        shutil.copyfile(original, copy)
        now = original.stat()
        if (now.st_size, now.st_mtime_ns) != (st.st_size, st.st_mtime_ns) or copy.stat().st_size != st.st_size:
            raise StillChanging(f"{original.name} is still being written")
        try:
            info = probe(copy)
            facts = source_facts(info)
            end = decodable_until(info)
            if end < info.duration_s - 1.0:              # it can stop looking early in files with rare key frames
                index = info.video.index if info.video else 0
                rest = ff.ffprobe_json(copy, ["-select_streams", str(index), "-show_entries", "packet=pts_time", "-read_intervals", f"{info.start_s + end:.3f}%"], timeout=300)
                end = max([end, *(float(p["pts_time"]) - info.start_s for p in rest.get("packets", []) if p.get("pts_time") not in (None, "N/A"))])
        except ff.ToolMissing:
            raise
        except ff.NoStream:
            raise Quarantined("the file has no picture, and clips need one", "Add the video version.") from None
        except ff.UnsupportedMedia:
            raise Quarantined("this kind of file is not accepted", "Convert it to MP4 (H.264 and AAC) and add it again.") from None
        except ff.MediaError:
            raise Quarantined("the file is damaged or not a video", "Copy or download it again and check that it plays.") from None
        if end < info.duration_s - max(2.0, 0.02 * info.duration_s):
            raise Quarantined(f"the file stops after {end:.0f} of {info.duration_s:.0f} seconds; it was probably cut off while copying", "Copy or download it again.")

        sha = sha256_file(copy)
        source = next(iter(self.store.list(Source, sha256=sha)), None)
        if source and source.creator_id != t["creator_id"]:
            raise Blocked([blocker("file", f"this exact file is already registered for creator {source.creator_id}", f"Add it with that creator, or correct the record of {source.id}.")])
        known = source is not None
        source = source or Source(id=sha[:16], path=str(copy), title=t["title"], creator_id=t["creator_id"], url=t["url"], acquisition_method=t["method"],
                                  sha256=sha, niche=t["niche"], **facts)
        use = next(iter(self.store.list(SourceUse, source_id=source.id, campaign_id=t["campaign_id"])), None)
        again = use is not None and use.grant_id == t["grant_id"]
        use = use.model_copy(update={"grant_id": t["grant_id"]}) if use else SourceUse(id=t["use_id"], source_id=source.id, grant_id=t["grant_id"], campaign_id=t["campaign_id"])
        self.gate.require("ingest", use.id, source=source, use=use)
        ref = self.artifacts.put(copy, kind="source", ext=suffix, move=True)
        source.path = str(self.artifacts.get(ref))
        grant = self.gate.registry.repo.get_grant(t["grant_id"])
        with self.store.tx():
            self.store.put(source)
            self.store.put(use)
            self.artifacts.ref(sha, f"source:{source.id}", "original")
            self.provenance.add("source", use.id, {"source": source.id, "sha256": sha, "creator": source.creator_id, "grant": use.grant_id,
                                                   "permission": grant.permission.value if grant else None, "campaign": use.campaign_id, "method": source.acquisition_method})
            if use.id != t["use_id"]:                    # someone may already hold the id we gave out
                self.store.set_setting(f"use:{t['use_id']}", use.id)
            if not again:
                self.events.emit("ingest.added", use.id, source=source.id, title=source.title, seconds=source.duration_s, same_file_known=known)
        shutil.rmtree(home, ignore_errors=True)
        return {"state": "already_added" if again else "added", "use_id": use.id, "source_id": source.id}

    # -------------------------------------------------------------- the quarantine
    def quarantined(self) -> list[dict[str, Any]]:
        out = []
        for f in sorted(self.quarantine.glob("*/why.json")):
            try:
                d = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            out.append({"id": d["use_id"], "file": d["path"], "why": d["why"], "fix": d["fix"], "at": d["at"]})
        return out

    def ticket_of(self, use_id: str) -> dict[str, Any] | None:
        f = self.quarantine / os.path.basename(use_id) / "why.json"
        return json.loads(f.read_text()) if f.is_file() else None

    def forget(self, use_id: str) -> None:
        shutil.rmtree(self.quarantine / os.path.basename(use_id), ignore_errors=True)
