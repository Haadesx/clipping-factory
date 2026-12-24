"""``clipfactory demo``: one self-made long video in, finished vertical clips out, with nothing but this machine.

Without ``--video`` the video is drawn here: slides about how the factory works, tones where a voice would be, and the
words from a file, because there is no speech to recognise. It shows that every stage runs; it is no example of quality.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from clipfactory.core.config import Config
from clipfactory.core.models import Creator, PermissionClass, RightsGrant

SCRIPT = [
    ("Why keep a list?", "Why does a clip factory start with a list of permissions? Because a good clip of the wrong video is worth nothing. The file may be perfect and the owner can still say no. "
     "So the first question is never how the video looks. The first question is who owns it, and what exactly they allowed."),
    ("One bad file", "Here is the problem nobody plans for. One broken file arrives on a Friday, and everything behind it waits until Monday. The fix is simple. Every file gets a room of its own. "
     "If it is damaged, it stays in that room with a note on the door, and the next file walks straight past it."),
    ("Pull the plug", "What happens when the power goes out in the middle of a render? Most programs leave half a file and pretend it is finished. We never give a file its real name until it is complete. "
     "After a crash, the finished steps stay finished, and only the step that was running is done again."),
    ("Who may say yes", "Only one step in this whole machine can never be automatic. A person has to watch the clip and say yes. That yes belongs to one exact file. "
     "Change a single frame and the answer is gone, because nobody has seen the new one yet."),
    ("Three small numbers", "Three numbers tell you if the factory is healthy. How many clips reach a person, how many of those get a yes, and how many hours it took. "
     "If the first number is zero for two days, the machine is not careful. It is broken, and it should say so."),
    ("Boring on purpose", "The best compliment for a machine like this is that it is boring. It does the same thing every night and writes down what it did. "
     "When something is missing, it says what, and it tells you the one thing that would fix it."),
]
W, H, FPS, RATE = 1280, 720, 25, 0.34


def _words() -> tuple[list[dict[str, Any]], list[tuple[float, str]], float]:
    words, slides, t = [], [], 1.0
    for title, text in SCRIPT:
        slides.append((t - 0.8, title))
        for w in text.split():
            length = min(0.16 + 0.035 * len(w), RATE + 0.1)
            words.append({"text": w, "start": round(t, 3), "end": round(t + length, 3), "speaker": "narrator"})
            t += length + (0.55 if w[-1] in ".?!" else 0.14 if w[-1] == "," else 0.03)
        t += 1.2
    return words, slides, t + 0.5


def draw(dest: Path) -> tuple[Path, Path]:
    """Write the video and its words. The same every time."""
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    from clipfactory.editing.styles import root

    words, slides, total = _words()
    dest.parent.mkdir(parents=True, exist_ok=True)
    sidecar = dest.with_suffix(".words.json")
    sidecar.write_text(json.dumps({"language": "en", "words": words}))
    sr = 48000
    sound = np.random.default_rng(7).normal(0, 0.0006, int(total * sr)).astype(np.float32)
    for i, w in enumerate(words):
        n = int((w["end"] - w["start"]) * sr)
        x = np.arange(n) / sr
        f = 150 + 25 * math.sin(i * 1.7)
        sound[int(w["start"] * sr):][:n] += (np.sin(np.pi * x / x[-1]) * sum(np.sin(2 * np.pi * f * k * x) / k for k in (1, 2, 3, 5)) * 0.12).astype(np.float32)
    pcm = dest.with_suffix(".f32")
    sound.tofile(pcm)
    big = ImageFont.truetype(str(root() / "assets/fonts/barlowcondensed/BarlowCondensed-Bold.ttf"), 150)
    colours = [(24, 56, 92), (96, 44, 34), (30, 78, 60), (74, 40, 88), (88, 70, 20), (40, 48, 60)]
    pages = []
    for i, (_, title) in enumerate(slides):
        img = Image.new("RGB", (W, H), colours[i % len(colours)])
        d = ImageDraw.Draw(img)
        d.text((W / 2, H * 0.42), title, font=big, fill=(245, 243, 236), anchor="mm")
        d.line([(W * 0.3, H * 0.62), (W * 0.7, H * 0.62)], fill=(245, 243, 236), width=4)
        pages.append(cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR))
    part = dest.with_name(f".{dest.name}")
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-f", "f32le", "-ar", str(sr), "-ac", "1",
                          "-i", str(pcm), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-threads", "2", "-c:a", "aac", "-f", "mp4", str(part)],
                         stdin=subprocess.PIPE)
    assert p.stdin is not None
    at = 0
    for n in range(int(total * FPS)):
        t = n / FPS
        while at + 1 < len(slides) and slides[at + 1][0] <= t:
            at += 1
        frame = pages[at].copy()
        loud = next((1.0 for w in words if w["start"] <= t < w["end"]), 0.0)
        cv2.circle(frame, (int(W / 2 + 180 * math.sin(t)), int(H * 0.8)), int(26 + 12 * loud), (120, 200, 250), -1, cv2.LINE_AA)
        p.stdin.write(frame.tobytes())
    p.stdin.close()
    if p.wait():
        raise RuntimeError("ffmpeg could not write the demo video")
    part.replace(dest)
    pcm.unlink()
    return dest, sidecar


def demo(out: Path, *, video: Path | None = None, clips: int = 3, say: Callable[[str], None] = lambda s: None, stages: dict[str, Any] | None = None) -> dict[str, Any]:
    """Runs in ``out`` with its own database. Research mode: our own footage, local work, nothing can be packaged."""
    from clipfactory.rights import Actor
    from clipfactory.service import Factory

    from .worker import Worker

    t0, out = time.monotonic(), Path(out).resolve()
    settings: dict[str, Any] = dict(stages or {})
    if video is None:
        say("Drawing a self-made video ...")
        video, sidecar = draw(out / "demo-talk.mp4")
        settings["asr"] = {"engine": "sidecar", "sidecar": str(sidecar)}
    cfg = Config.model_validate({"paths": {"data_dir": out / "data"}, "artifacts": {"min_free_gb": 2}, "resources": {"gpu": "off", "cpu_max_busy": 100},
                                 "pipeline": {"mode": "research", "inline_ingest_mb": 4000}, "stages": settings})
    with Factory(cfg) as f:
        me = Actor(name="demo", kind="system")
        if f.gate.registry.repo.get_creator("demo") is None:
            f.gate.registry.add_creator(Creator(id="demo", name="Demo"), me)
            f.gate.registry.add_grant(RightsGrant(id="demo-own-footage", creator_id="demo", permission=PermissionClass.OWNED, third_party_content="none"), me)
        added = f.add(video, creator_id="demo", grant_id="demo-own-footage")
        if not added["ok"]:
            return added
        queued = f.run(added["data"]["use_id"], clips=clips, selector="code")
        if not queued["ok"]:
            return queued
        say("Making the clips; this takes a few minutes ...")
        Worker(cfg, store=f.store).run(until_idle=True)
        done = f.status(queued["data"]["job_id"])
        files = []
        for i, c in enumerate(done["data"]["clips"], 1):
            for kind, suffix in (("watch", ".mp4"), ("sheet", ".jpg")):
                if c.get(kind):
                    target = out / f"clip-{i}{suffix}"
                    target.unlink(missing_ok=True)
                    shutil.copyfile(c[kind], target)
                    files.append(str(target))
        speed = f.report("throughput")["data"]["stages"]
        made = sum(x.endswith(".mp4") for x in files)
        return done | {"ok": made == clips and done["ok"], "state": "finished" if made == clips else done["state"], "next": [f"Watch {x}" for x in files if x.endswith(".mp4")],
                       "blocked_by": [] if made == clips else done["blocked_by"],
                       "data": {"files": files, "clips": done["data"]["clips"], "seconds": round(time.monotonic() - t0), "stages": speed,
                                "note": "Research mode: these clips stay here. " + ("The voice is a row of tones, so a quality check that listens for the words will hold these clips; that is right."
                                                                                     if "asr" in settings else "Watch them before you judge anything.")}}
