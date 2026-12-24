#!/usr/bin/env python3
"""Cut clips from the finished videos of another factory. It drops a video and a small manifest into a folder; we look.

    clipfactory-inbox --rules /etc/clipfactory/inbox.yaml            # one look; the timer does this every two minutes
    python scripts/shared_inbox.py write talk.mp4 --title "..."      # for the other side: writes talk.clipjob.json, whole or not at all

The permission comes from OUR rules file, never from the manifest: the folder stands for one creator and one grant. The
other factory's files are only read. What became of a manifest is written into our own data directory. docs/SHARED_MEDIA.md
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator  # noqa: E402

from clipfactory.core.config import Config, ConfigError, explain, load_yaml  # noqa: E402
from clipfactory.sdk import Client, Reply  # noqa: E402

FORMAT, SUFFIX = "clipfactory.manifest/1", ".clipjob.json"
LATER = {"blocked", "busy", "error", "bad_config", "changed", "timeout"}     # may be different at the next look


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    format: Literal["clipfactory.manifest/1"]
    id: str = Field(pattern=r"^[A-Za-z0-9][\w.-]{0,99}$", description="the other factory's name for this video")
    video: str = Field(min_length=1, max_length=500, description="path of the video, relative to the manifest")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    title: str = Field(min_length=1, max_length=200)
    made_by: str = Field("", max_length=100)
    clips: int = Field(3, ge=1, le=30)
    style: str = Field("auto", pattern=r"^[a-z_]{1,40}$")
    niche: str | None = Field(None, pattern=r"^[a-z_ -]{1,40}$")
    third_party_content: Literal["none", "some", "unknown"] = Field(description="music, pictures or footage of others in the video")
    finished_at: datetime | None = None


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    folder: Path = Field(description="where manifests appear; videos must lie in it or below")
    creator: str
    grant: str
    niche: str | None = None
    run: bool = True
    most_clips: int = Field(10, ge=1, le=30, description="more than this per video is cut down")
    runs_per_day: int = Field(10, ge=0, description="the rest waits for tomorrow")

    @field_validator("folder")
    @classmethod
    def _whole(cls, v: Path) -> Path:
        if not v.is_absolute():
            raise ValueError("give the whole path")
        return v


class Refused(Exception):
    pass


def _digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def read(path: Path, folder: Path) -> tuple[Manifest, Path]:
    """The manifest and its video. Everything in it came from outside, so nothing in it is believed unchecked."""
    raw = path.read_bytes()
    if len(raw) > 64 * 1024:
        raise Refused("the manifest is larger than 64 KB")
    try:
        m = Manifest.model_validate(json.loads(raw))
    except ValidationError as e:
        raise Refused(explain(e, "the manifest")) from None
    except ValueError:
        raise Refused("the manifest is not JSON") from None
    if m.third_party_content != "none":
        raise Refused(f"the manifest says that the video holds content of others ({m.third_party_content}). Add it by hand under the permission that covers it")
    video = (path.parent / m.video).resolve()
    if folder.resolve() not in video.parents:
        raise Refused("the video lies outside the shared folder")
    if not video.is_file():
        raise Refused("there is no video at the given path; the video has to be complete before the manifest appears")
    if _digest(video) != m.sha256:
        raise Refused("the video is not the one the manifest describes (its checksum differs)")
    return m, video


class Inbox:
    def __init__(self, rules: Rules, home: Path, client: Client, *, now: Any = time.time) -> None:
        self.rules, self.home, self.cf, self.now = rules, home, client, now

    def _receipt(self, path: Path) -> Path:
        """One receipt for each content of a manifest: a corrected manifest is a new one."""
        return self.home / f"{path.name.removesuffix(SUFFIX)[:80]}-{hashlib.sha256(path.read_bytes()).hexdigest()[:12]}.json"

    def _runs_today(self) -> int:
        today = datetime.fromtimestamp(self.now(), UTC).date().isoformat()
        return sum(1 for f in self.home.glob("*.json") if (r := json.loads(f.read_text())).get("job_id") and r["at"][:10] == today)

    def look(self) -> list[dict[str, Any]]:
        """One look at the folder. A bad manifest never holds up a good one."""
        self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        done = []
        for path in sorted(self.rules.folder.glob(f"*{SUFFIX}")):
            if path.name.startswith(".") or not path.is_file():
                continue
            receipt = self._receipt(path)
            old = json.loads(receipt.read_text()) if receipt.is_file() else None
            if old and old["result"] != "waiting":
                continue
            try:
                new = self._take(path, old or {})
            except Refused as e:
                new = {"result": "refused", "why": str(e)}
            except OSError as e:
                new = {"result": "waiting", "why": f"cannot be read now: {e.strerror}"}
            row = {"manifest": path.name, "at": datetime.fromtimestamp(self.now(), UTC).isoformat(timespec="seconds")} | new
            tmp = receipt.with_name(f".{receipt.name}.tmp")
            tmp.write_text(json.dumps(row, indent=1, ensure_ascii=False))
            os.replace(tmp, receipt)
            if not old or old.get("why") != new.get("why"):
                done.append(row)
        return done

    def _take(self, path: Path, old: dict[str, Any]) -> dict[str, Any]:
        m, video = read(path, self.rules.folder)
        known = {"id": m.id, "made_by": m.made_by} | {k: old[k] for k in ("use_id",) if k in old}
        if "use_id" not in known:
            added = self.cf.add(video, creator=self.rules.creator, grant=self.rules.grant, title=m.title, niche=m.niche or self.rules.niche)
            if not added["ok"]:
                return known | self._no(added)
            known["use_id"] = added["data"]["use_id"]
        if not self.rules.run:
            return known | {"result": "added"}
        if self._runs_today() >= self.rules.runs_per_day:
            return known | {"result": "waiting", "why": f"{self.rules.runs_per_day} runs were started today; it goes on tomorrow"}
        clips = min(m.clips, self.rules.most_clips)
        started = self.cf.run(known["use_id"], clips=clips, style=m.style)
        if not started["ok"]:
            return known | self._no(started)
        return known | {"result": "started", "job_id": started["data"]["job_id"], "clips": clips}

    @staticmethod
    def _no(reply: Reply) -> dict[str, Any]:
        why = "; ".join(f"{b['why']}. {b['fix']}" for b in reply["blocked_by"])
        return {"result": "waiting" if reply["state"] in LATER else "refused", "why": why, "state": reply["state"]}


def write_manifest(video: Path, *, title: str, clips: int = 3, style: str = "auto", niche: str | None = None, made_by: str = "", third_party_content: str = "none", id: str | None = None) -> Path:  # noqa: A002
    """For the other factory, or as a pattern for its own code: the video first, then this, moved into place in one step."""
    video = video.resolve()
    m = Manifest(format=FORMAT, id=id or re.sub(r"[^\w.-]", "-", video.stem)[:100], video=video.name, sha256=_digest(video), title=title, clips=clips, style=style, niche=niche, made_by=made_by,
                 third_party_content=third_party_content, finished_at=datetime.now(UTC))  # type: ignore[arg-type]
    out = video.with_name(video.stem + SUFFIX)
    tmp = out.with_name(f".{out.name}.tmp")
    tmp.write_text(m.model_dump_json(indent=1, exclude_none=True))
    os.replace(tmp, out)
    return out


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["write"]:
        ap = argparse.ArgumentParser(prog="shared_inbox.py write")
        ap.add_argument("video", type=Path)
        ap.add_argument("--title", required=True)
        ap.add_argument("--clips", type=int, default=3)
        ap.add_argument("--style", default="auto")
        ap.add_argument("--niche")
        ap.add_argument("--made-by", default="")
        ap.add_argument("--third-party-content", choices=["none", "some", "unknown"], required=True, help="music, pictures or footage of others in the video")
        a = ap.parse_args(argv[1:])
        print(write_manifest(a.video, title=a.title, clips=a.clips, style=a.style, niche=a.niche, made_by=a.made_by, third_party_content=a.third_party_content))
        return 0
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rules", type=Path, required=True)
    ap.add_argument("--config")
    a = ap.parse_args(argv)
    try:
        cfg = Config.load(a.config)
        rules = Rules.model_validate(load_yaml(a.rules))
    except (ConfigError, ValidationError) as e:
        print(explain(e, str(a.rules)) if isinstance(e, ValidationError) else e, file=sys.stderr)
        return 2
    if any(rules.folder.resolve() == w.path.resolve() for w in cfg.pipeline.watch):
        print(f"{rules.folder} is also under pipeline.watch, which would add every video a second time. Take it out there.", file=sys.stderr)
        return 2
    if not rules.folder.is_dir():
        print(f"there is no folder {rules.folder} right now", file=sys.stderr)       # the other side may be away; that is not our failure
        return 0
    for row in Inbox(rules, cfg.paths.data_dir / "inbox", Client.local(a.config)).look():
        print(json.dumps(row, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
