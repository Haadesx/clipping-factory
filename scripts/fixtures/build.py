#!/usr/bin/env python3
"""Build the long-form fixtures: script -> speech -> mix -> picture -> mp4 + truth JSON.

    python scripts/fixtures/build.py --models DIR/kokoro-multi-lang-v1_0 --out build/media [id ...]
    --audio-only stops after the wav and truth; --still T,T writes PNG frames instead of a video.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import wave
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fxlib import games, scenes, script, timeline  # noqa: E402
from fxlib.tts import SR, Kokoro  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "tests" / "fixtures" / "longform"
SCENES = {"podcast_cuts": scenes.Podcast, "podcast_wide": scenes.Podcast, "talk_slides": scenes.TalkSlides,
          "talk_screen": scenes.TalkScreen, "game_runner": games.Runner, "game_orbit": games.Orbit}


def write_wav(path: Path, y: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(y, -1, 1) * 32767).astype("<i2").tobytes())


def encode(scene, n: int, wav: Path, out: Path, crf: int) -> None:
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "1920x1080", "-r", "30", "-i", "-",
           "-i", str(wav), "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", str(crf), "-g", "90", "-threads", "2", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
           "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-ar", "48000", "-movflags", "+faststart", str(out)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    cuts = {round(c["t"] * 30) for c in scene.cuts}
    try:
        buf = None
        for i in range(n):
            # heads are animated on twos (15 poses a second) where nothing else moves; cuts still land on any frame
            if buf is None or not getattr(scene, "on_twos", False) or i % 2 == 0 or i in cuts:
                buf = scene.frame(i).data
            p.stdin.write(buf)
    finally:
        p.stdin.close()
        if p.wait():
            raise RuntimeError("ffmpeg failed")


def build(vid: str, a: argparse.Namespace, tts: Kokoro) -> dict:
    t0 = time.time()
    s = script.load(SRC / f"{vid}.script")
    tl = timeline.assemble(s, tts)
    n = int(round(tl.duration * 30))
    a.out.mkdir(parents=True, exist_ok=True)
    scene = SCENES[s.scene](s, tl, n)
    y = timeline.mix(s, tl, scene.bed(tl) if hasattr(scene, "bed") else None)
    wav, mp4 = a.out / f"{vid}.wav", a.out / f"{vid}.mp4"
    tr = timeline.truth(s, tl, scene.cuts, scene.layout, mp4.name)
    if a.still:
        for t in a.still.split(","):
            cv2.imwrite(str(a.out / f"{vid}_{float(t):07.2f}.png"), scene.frame(min(n - 1, int(float(t) * 30))))
        return tr
    write_wav(wav, y)
    (SRC / f"{vid}.truth.json").write_text(dump(tr), encoding="utf-8")
    if not a.audio_only:
        encode(scene, n, wav, mp4, a.crf)
    print(f"{vid}: {tl.duration / 60:.2f} min, {len(tr['moments'])} moments, {len(tr['scene_cuts'])} cuts, {time.time() - t0:.0f} s wall", flush=True)
    return tr


def dump(tr: dict) -> str:
    """Readable JSON with one word, turn or moment per line."""
    parts = []
    for k, v in tr.items():
        if isinstance(v, list) and v:
            parts.append(f'"{k}": [\n' + ",\n".join(json.dumps(x, ensure_ascii=False) for x in v) + "\n]")
        else:
            parts.append(f'"{k}": ' + json.dumps(v, ensure_ascii=False))
    return "{\n" + ",\n".join(parts) + "\n}\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--models", type=Path, default=Path("build/media/models/kokoro-multi-lang-v1_0"))
    ap.add_argument("--out", type=Path, default=Path("build/media/longform"))
    ap.add_argument("--cache", type=Path, default=Path("build/media/work/tts"))
    ap.add_argument("--audio-only", action="store_true")
    ap.add_argument("--still")
    ap.add_argument("--crf", type=int, default=25)
    a = ap.parse_args()
    cv2.setNumThreads(1)
    tts = Kokoro(a.models, a.cache)
    for vid in a.ids or sorted(p.stem for p in SRC.glob("*.script")):
        build(vid, a, tts)


if __name__ == "__main__":
    main()
