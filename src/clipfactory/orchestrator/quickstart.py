"""``clipfactory quickstart``: the bundled sample video in, three finished clips out, with whatever this machine has.

It needs no passphrase and no language model, takes no file name, and works in a folder of its own (``<data_dir>/quickstart``)
that the real factory never looks into. The permission it uses covers one exact file (``sample``).

A person at a terminal watches it work. An agent, whose shell would give up waiting, gets an answer at once: the work goes on
by itself, and the same command asks how far it is and, at the end, where the clips are.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from clipfactory.core.config import Config

from . import sample

CLIPS = 3
Say = Callable[[str], None]
STAGES = {"prepare": "looking at the video", "transcribe": "listening to every word", "analyse": "watching faces, cuts and sound", "select": "choosing the best moments",
          "plan": "planning the cut", "render": "drawing the clip", "qa": "checking the finished clip", "package": "writing it up"}


def home(cfg: Config) -> Path:
    return cfg.paths.data_dir.resolve() / "quickstart"


def config(cfg: Config) -> Config:
    """This machine's settings for threads and encoder, but no language model, no waiting for a quiet hour and little disk."""
    r = cfg.resources.model_copy(update={"windows": [], "cpu_max_busy": 100, "ram_free_mb": min(cfg.resources.ram_free_mb, 500)})
    asr = {k: v for k, v in (cfg.stages.get("asr") or {}).items() if k != "sidecar"}
    return Config.model_validate({"paths": {"data_dir": home(cfg) / "data"}, "artifacts": {"min_free_gb": min(cfg.artifacts.min_free_gb, 2)}, "resources": r.model_dump(mode="json"),
                                  "pipeline": {"mode": "research", "inline_ingest_mb": 4000}, "stages": {"asr": asr} if asr else {}})


@contextlib.contextmanager
def _only_one(folder: Path, patience_s: float = 0.0) -> Iterator[bool]:
    """Whoever only looks holds the lock for a blink, so whoever wants to work asks for a little longer."""
    folder.mkdir(parents=True, exist_ok=True)
    end = time.monotonic() + patience_s
    with open(folder / ".lock", "w") as f:
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= end:
                    yield False
                    return
                time.sleep(0.03)
        yield True


def _finished(folder: Path) -> dict[str, Any] | None:
    try:
        reply = json.loads((folder / "result.json").read_text())
    except (OSError, ValueError):
        return None
    return reply if all(Path(f).is_file() for f in reply["data"].get("files", [])) else None


def _progress(cfg: Config) -> dict[str, Any]:
    """How far the work is, read from its own database."""
    from clipfactory.service import Factory
    if not cfg.paths.resolved("db").is_file():
        return {"stage": "starting", "percent": None, "clips_done": 0}
    with Factory(cfg) as f:
        doing = f._worker_state().get("doing") or []
        done = f.store.conn.execute("SELECT count(*) FROM jobs WHERE kind='clip' AND state='done'").fetchone()[0]
    now = doing[0] if doing else {}
    return {"stage": STAGES.get(now.get("stage") or "", "between two steps" if done else "starting"), "percent": now.get("percent"), "clips_done": done}


def _line(p: dict[str, Any]) -> str:
    return f"{p['stage']}{'' if p['percent'] is None else f" {p['percent']}%"}" + (f", {p['clips_done']} of {CLIPS} clips finished" if p["clips_done"] else "")


@contextlib.contextmanager
def _telling(cfg: Config, say: Say) -> Iterator[None]:
    stop = threading.Event()

    def tell() -> None:
        last, at = "", 0.0
        while not stop.wait(2.0):
            with contextlib.suppress(Exception):         # a progress line is never worth the work
                p = _progress(cfg)
                if p["stage"] != last or time.monotonic() - at > 30:
                    last, at = p["stage"], time.monotonic()
                    say(_line(p))
    t = threading.Thread(target=tell, daemon=True, name="quickstart-progress")
    t.start()
    try:
        yield
    finally:
        stop.set()
        t.join(10)


def _work(cfg: Config, folder: Path, say: Say) -> dict[str, Any]:
    from clipfactory.service import Factory, refuse

    from .demo import finish
    from .worker import Worker
    t0 = time.monotonic()
    try:
        video = sample.path()
    except sample.WrongSample as e:
        return refuse("sample", str(e), "Get it back: git checkout -- examples/bakery-podcast.mp4, then install again.", state="blocked")
    mine = config(cfg)
    with Factory(mine) as f:
        # A person's confirmation is what the permission needs, and it ships with the video. It counts in this folder only.
        sample.register(f.gate.registry)
        if not sample.intact(f.gate.registry):
            return refuse("sample", "the sample's permission in this folder was changed", f"Remove {folder} and start again.", state="blocked")
        if not f.gate.registry.repo.get_grant(sample.GRANT.id).human_confirmed:
            f.gate.registry.confirm_grant(sample.GRANT.id, sample.MAKERS, sample.NOTE)
        ears = next(c for c in f.doctor()["data"]["checks"] if c["what"] == "speech recognition")
        if ears["status"] == "bad":
            return refuse("speech", ears["why"], ears["fix"])
        say("Bringing in the sample video (8 and a half minutes, made for this) ...")
        added = f.add(video, creator_id=sample.CREATOR.id, grant_id=sample.GRANT.id, title="The late checkout", niche="podcast")
        if not added["ok"]:
            return added
        queued = f.run(added["data"]["use_id"], clips=CLIPS, selector="deterministic")
        if not queued["ok"]:
            return queued
        say("Making three clips. On a laptop this takes 5 to 15 minutes. You can stop it with Ctrl-C and start it again; finished steps are kept.")
        for old in folder.glob("clip-*.*"):
            old.unlink()
        with _telling(mine, say):
            Worker(mine, store=f.store).run(until_idle=True)
        reply = finish(f, queued["data"]["job_id"], folder, CLIPS)
    if reply["ok"]:
        reply["state"] = "finished"
        d = reply["data"]
        encoders = sorted({str(c.get("encoder")) for c in d["clips"] if c.get("encoder")})
        reply["data"] = {"folder": str(folder), "files": d["files"], "clips": [{k: c.get(k) for k in ("title", "seconds", "verdict", "score")} | {"watch": str(folder / f"clip-{i}.mp4"), "sheet": str(folder / f"clip-{i}.jpg")}
                                                                             for i, c in enumerate(d["clips"], 1)],
                         "passed_the_check": sum(c.get("verdict") == "pass" for c in d["clips"]), "encoder": encoders, "minutes": round((time.monotonic() - t0) / 60, 1),
                         "note": "Made without a language model, so the choice of moments is the simple one. These clips are a test: they stay in this folder and wait for nobody."}
        reply["next"] = [f"Watch {x}" for x in d["files"] if x.endswith(".mp4")]
    return reply


def quickstart(cfg: Config, *, say: Say = lambda s: None, again: bool = False) -> dict[str, Any]:
    """Do the work here and now. The answer is kept, so that whoever asks next gets it at once."""
    from .child import write_json
    folder = home(cfg)
    if not again and (done := _finished(folder)) and done["ok"]:
        return done
    with _only_one(folder, 2.0) as mine:
        if not mine:
            return follow(cfg, say)
        (folder / "result.json").unlink(missing_ok=True)
        if again:
            shutil.rmtree(folder / "data", ignore_errors=True)
        reply = _work(cfg, folder, say)
        write_json(folder / "result.json", reply)
        return reply


def follow(cfg: Config, say: Say) -> dict[str, Any]:
    """Another process is on it: watch that one."""
    last, mine = "", config(cfg)
    while True:
        with _only_one(home(cfg)) as free:
            if free:
                break
        line = _line(_progress(mine))
        if line != last:
            say(last := line)
        time.sleep(2.0)
    from clipfactory.service import refuse
    return _finished(home(cfg)) or refuse("quickstart", "it was stopped before it was finished", "Start it again; finished steps are kept.", state="stopped", next=["clipfactory quickstart"])


def ask(cfg: Config, *, config_file: str | None = None, again: bool = False) -> dict[str, Any]:
    """For an agent: start it if nobody has, and say at once how far it is."""
    from clipfactory.service import answer, refuse
    folder, why = home(cfg), None
    with _only_one(folder) as free:
        if free:
            done = _finished(folder)
            if done and not again:
                if done["ok"] or not (folder / "told").exists():
                    (folder / "told").touch()            # a failure is reported once; asking after that tries again
                    return done if done["ok"] else done | {"next": ["clipfactory quickstart"]}
            with contextlib.suppress(FileNotFoundError):
                (folder / "told").unlink()
    if free:
        with open(folder / "log.txt", "ab") as out:
            args = [sys.executable, "-m", "clipfactory.cli", "quickstart", "--wait", "--json", *(["--again"] if again else []), *(["--config", config_file] if config_file else [])]
            p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True, env=os.environ | {"PYTHONUNBUFFERED": "1"})
        for _ in range(100):                             # until it has its lock, or has given up
            time.sleep(0.1)
            with _only_one(folder) as still_free:
                if not still_free:
                    break
            if p.poll() is not None:
                break
        if p.poll() is not None and (done := _finished(folder)):
            return done
        if p.poll() not in (None, 0):
            why = f"it ended with code {p.returncode}; see {folder / 'log.txt'}"
    if why:
        return refuse("quickstart", why, "Run: clipfactory doctor", state="failed")
    now = _progress(config(cfg))
    return answer(True, "running", now | {"folder": str(folder), "why": f"{_line(now)}. It takes 5 to 15 minutes on a laptop and goes on by itself"}, next=["clipfactory quickstart"])
