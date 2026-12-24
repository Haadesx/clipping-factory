"""``clipfactory demo``: one self-made long video in, finished vertical clips out, with nothing but this machine.

Without ``--video`` the video is made here, once, and kept in the output folder: slides about how the factory works, read
by a synthetic voice. The voice needs the Kokoro model (``python scripts/fetch_models.py --group test``, 132 MB, Apache-2.0)
and the core models to hear it again. Without the voice the demo still runs, with tones and a word list; then the quality
check, which listens for the words, holds every clip, and that is right.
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
from clipfactory.core.models import Creator, PermissionClass, RenderResult, RightsGrant

SCRIPT = [
    ("Why keep a list?", "Why does a clip factory start with a list of permissions? Because a good clip of the wrong video is worth nothing. The file may be perfect and the owner can still say no. "
     "So the first question is never how the video looks. The first question is who owns it, and what exactly they allowed."),
    ("One bad file", "Here is the problem nobody plans for. One broken file turns up on a Friday, and everything behind it waits until Monday. The fix is simple. Every file has a room of its own. "
     "If it is damaged, it stays in that room with a note on the door, and the next file walks straight past it."),
    ("Pull the plug", "What happens when the power goes out in the middle of a render? Most tools leave half a file and pretend it is finished. We never give a file its real name until it is complete. "
     "After a crash, the finished steps stay finished, and only the step that was running is done again."),
    ("Who may say yes", "Only one step in this whole machine can never be automatic. A person has to watch the clip and say yes. That yes is about one exact file. "
     "Change a single frame and the answer is gone, because nobody has seen the new one yet."),
    ("Three small numbers", "Three numbers tell you if the factory is healthy. How many clips reach a person, how many of those get a yes, and how many hours it took. "
     "If the first number is zero for two days, the machine is not careful. It is broken, and it should say so."),
    ("Boring on purpose", "The best compliment for a machine like this is that it is boring. It does the same thing every night and writes down what it did. "
     "When something is missing, it says what, and it tells you the one thing that would fix it."),
]
W, H, FPS, RATE = 1280, 720, 25, 0.34


VOICE, VOICE_MODEL = 16, "kokoro-int8-multi-lang-v1_0"   # am_michael
GAPS = {"sentence": 0.42, "section": 1.3}


def _speaker() -> Callable[[str], Any] | None:
    """Text to 48 kHz samples, or None when the voice model or its engine is missing."""
    from clipfactory.media.asr import default_models_dir
    k = default_models_dir() / VOICE_MODEL
    if not (k / "model.int8.onnx").is_file():
        return None
    try:
        import sherpa_onnx as so
    except ImportError:
        return None
    import numpy as np
    from scipy.signal import resample_poly
    tts = so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(num_threads=2, kokoro=so.OfflineTtsKokoroModelConfig(
        model=str(k / "model.int8.onnx"), voices=str(k / "voices.bin"), tokens=str(k / "tokens.txt"), lexicon=str(k / "lexicon-us-en.txt")))))

    def speak(text: str) -> Any:
        a = tts.generate(text, sid=VOICE, speed=1.0)
        x = resample_poly(np.asarray(a.samples, np.float32), 48000 // a.sample_rate, 1).astype(np.float32)
        level = np.sqrt(np.convolve(x ** 2, np.ones(480) / 480, "same"))
        loud = np.flatnonzero(level > 0.02 * level.max())
        return x[loud[0]:loud[-1] + 1] * (0.35 / max(1e-6, float(np.abs(x).max())))
    return speak


def _spoken(speak: Callable[[str], Any]) -> tuple[Any, list[tuple[float, float]], list[tuple[float, str]]]:
    """(samples, when somebody speaks, slides)"""
    import re

    import numpy as np
    parts, talk, slides, at = [np.zeros(48000, np.float32)], [], [], 48000
    for title, text in SCRIPT:
        slides.append((at / 48000 - 0.8, title))
        for sentence in re.split(r"(?<=[.?!])\s+", text):
            x = speak(sentence)
            talk.append((at / 48000, (at + len(x)) / 48000))
            gap = np.zeros(int(GAPS["sentence"] * 48000), np.float32)
            parts += [x, gap]
            at += len(x) + len(gap)
        rest = np.zeros(int((GAPS["section"] - GAPS["sentence"]) * 48000), np.float32)
        parts.append(rest)
        at += len(rest)
    sound = np.concatenate(parts)
    return (sound + np.random.default_rng(7).normal(0, 0.0004, len(sound))).astype(np.float32), talk, slides


def _words() -> tuple[list[dict[str, Any]], list[tuple[float, str]], float]:
    """Without a voice: when each word would be said."""
    words, slides, t = [], [], 1.0
    for title, text in SCRIPT:
        slides.append((t - 0.8, title))
        for w in text.split():
            length = min(0.16 + 0.035 * len(w), RATE + 0.1)
            words.append({"text": w, "start": round(t, 3), "end": round(t + length, 3), "speaker": "narrator"})
            t += length + (0.55 if w[-1] in ".?!" else 0.14 if w[-1] == "," else 0.03)
        t += 1.2
    return words, slides, t + 0.5


def _tones(words: list[dict[str, Any]], total: float) -> Any:
    import numpy as np
    sr = 48000
    sound = np.random.default_rng(7).normal(0, 0.0006, int(total * sr)).astype(np.float32)
    for i, w in enumerate(words):
        n = int((w["end"] - w["start"]) * sr)
        x = np.arange(n) / sr
        f = 150 + 25 * math.sin(i * 1.7)
        sound[int(w["start"] * sr):][:n] += (np.sin(np.pi * x / x[-1]) * sum(np.sin(2 * np.pi * f * k * x) / k for k in (1, 2, 3, 5)) * 0.12).astype(np.float32)
    return sound


def draw(dest: Path, *, voice: bool = True) -> tuple[Path, Path | None]:
    """The video, and the word list when there is no voice to recognise. Made once; a finished one is used again."""
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    from clipfactory.editing.styles import root

    dest.parent.mkdir(parents=True, exist_ok=True)
    sidecar, speak = dest.with_suffix(".words.json"), _speaker() if voice else None
    if speak:
        if dest.is_file() and not sidecar.exists():
            return dest, None
        sidecar.unlink(missing_ok=True)
        sound, talk, slides = _spoken(speak)
    else:
        words, slides, total = _words()
        sidecar.write_text(json.dumps({"language": "en", "words": words}))
        sound, talk = _tones(words, total), [(w["start"], w["end"]) for w in words]
    sr, total = 48000, len(sound) / 48000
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
        loud = next((1.0 for a, b in talk if a <= t < b), 0.0)
        cv2.circle(frame, (int(W / 2 + 180 * math.sin(t)), int(H * 0.8)), int(26 + 12 * loud), (120, 200, 250), -1, cv2.LINE_AA)
        p.stdin.write(frame.tobytes())
    p.stdin.close()
    if p.wait():
        raise RuntimeError("ffmpeg could not write the demo video")
    part.replace(dest)
    pcm.unlink()
    return dest, None if speak else sidecar


def demo(out: Path, *, video: Path | None = None, clips: int = 3, say: Callable[[str], None] = lambda s: None, stages: dict[str, Any] | None = None) -> dict[str, Any]:
    """Runs in ``out`` with its own database. Research mode: our own footage, local work, nothing can be packaged."""
    from clipfactory.rights import Actor
    from clipfactory.service import Factory

    from .worker import Worker

    t0, out = time.monotonic(), Path(out).resolve()
    settings: dict[str, Any] = dict(stages or {})
    if video is None:
        say("Making a video of our own, with a synthetic voice ...")
        video, sidecar = draw(out / "demo-talk.mp4")
        if sidecar:
            say("The voice model is missing, so the video has tones for a voice. For speech: python scripts/fetch_models.py --group test")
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
        queued = f.run(added["data"]["use_id"], clips=clips, selector="deterministic")
        if not queued["ok"]:
            return queued
        say("Making the clips; this takes a few minutes ...")
        Worker(cfg, store=f.store).run(until_idle=True)
        done = finish(f, queued["data"]["job_id"], out, clips)
        asked, data = {c["clip_id"]: c["open"] for c in done["data"]["clips"]}, done["data"]
        good = sum(bool(c["verdict"]) and asked[c["clip_id"]] in ([], ["integrity.rights"]) for c in data["clips"])
        return done | {"data": {"files": data["files"], "clips_with_nothing_wrong": good,
                                "still_open": "integrity.rights: a person has to confirm the permission before a clip may leave, and a demo cannot do that for you", "clips": data["clips"],
                                "seconds": round(time.monotonic() - t0), "stages": f.report("throughput")["data"]["stages"],
                                "note": "Research mode: these clips stay here. " + ("The voice is a row of tones, so the quality check, which listens for the words, holds these clips; that is right."
                                                                                     if "asr" in settings else "Watch them before you judge anything.")}}


def finish(f: Any, job_id: str, out: Path, clips: int) -> dict[str, Any]:
    """The clips of one run as ``clip-1.mp4`` and a contact sheet each, with what the quality check said."""
    done, files, rows = f.status(job_id), [], []
    for i, c in enumerate(done["data"].get("clips", []), 1):
        seen = f.review(c["clip_id"])["data"]
        q = seen.get("quality") or {}
        for kind, suffix in (("watch", ".mp4"), ("sheet", ".jpg")):
            if c.get(kind):
                target = out / f"clip-{i}{suffix}"
                target.unlink(missing_ok=True)
                shutil.copyfile(c[kind], target)
                files.append(str(target))
        made_with = f.store.list(RenderResult, sha256=seen["render_sha256"]) if seen.get("render_sha256") else []
        rows.append(c | {"encoder": made_with[0].encoder if made_with else None, "verdict": q.get("verdict"), "score": q.get("score"), "edits": len(seen.get("edits", [])),
                         "open": sorted(x["name"] for x in q.get("checks", []) if x["status"] in ("fail", "skip") and x["hard"])})
    made = sum(x.endswith(".mp4") for x in files)
    return done | {"ok": made == clips and done["ok"], "state": "finished" if made == clips else done["state"], "next": [f"Watch {x}" for x in files if x.endswith(".mp4")],
                   "blocked_by": [] if made == clips else done["blocked_by"], "data": {"files": files, "clips": rows}}
