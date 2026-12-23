"""Three selectors with no understanding of the content. A real selector has to beat all of them."""
from __future__ import annotations

import random
import statistics
import wave
from pathlib import Path

from evaluate import iou, score_video, summarise
from loader import Truth

LENGTH = 35.0                          # seconds; close to the mean wanted moment


def random_windows(t: Truth, n: int, seed: int, lo: float = 20.0, hi: float = 60.0) -> list[tuple[float, float]]:
    rng, out = random.Random(f"{seed}:{t.id}"), []
    for _ in range(2000):
        if len(out) == n:
            break
        d = rng.uniform(lo, hi)
        a = rng.uniform(0, t.duration_s - d)
        if all(iou((a, a + d), w) == 0 for w in out):
            out.append((a, a + d))
    return out


def uniform_chunks(t: Truth, n: int, length: float = LENGTH) -> list[tuple[float, float]]:
    """Back-to-back chunks; the n returned are spread evenly over the video."""
    m = int(t.duration_s // length)
    picks = [int((i + 0.5) * m / n) for i in range(min(n, m))]
    return [(p * length, (p + 1) * length) for p in picks]


def loudness(wav: Path, hop: float = 0.5) -> list[float]:
    """RMS in dB per hop, from a mono 16-bit wav."""
    import numpy as np
    with wave.open(str(wav), "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError("expected mono 16-bit wav")
        sr = w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float64) / 32768
    h = int(sr * hop)
    x = x[: len(x) // h * h].reshape(-1, h)
    return (10 * np.log10((x ** 2).mean(1) + 1e-10)).tolist()


def loudest_windows(t: Truth, n: int, db: list[float], hop: float = 0.5, length: float = LENGTH) -> list[tuple[float, float]]:
    """Highest mean energy first, without overlap."""
    w = int(length / hop)
    p = [10 ** (v / 10) for v in db]
    acc = [0.0]
    for v in p:
        acc.append(acc[-1] + v)
    order = sorted(range(len(p) - w + 1), key=lambda i: acc[i] - acc[i + w])
    out: list[tuple[float, float]] = []
    for i in order:
        c = (i * hop, i * hop + length)
        if all(iou(c, o) == 0 for o in out):
            out.append(c)
        if len(out) == n:
            break
    return out


def run(truths: list[Truth], k: int = 5, media_dir: Path | None = None, seeds: int = 200) -> dict[str, dict]:
    res = {}
    runs = [summarise([score_video(t, random_windows(t, k, s), k) for t in truths]) for s in range(seeds)]
    avg = {}
    for key in runs[0]:
        v = [r[key] for r in runs if r[key] is not None]
        avg[key] = statistics.fmean(v) if v else None
    res[f"random (x{seeds})"] = avg
    res["uniform chunks"] = summarise([score_video(t, uniform_chunks(t, k), k) for t in truths])
    wavs = {t.id: t.media_path(media_dir).with_suffix(".wav") for t in truths}
    if all(p.exists() for p in wavs.values()):
        res["loudest windows"] = summarise([score_video(t, loudest_windows(t, k, loudness(wavs[t.id])), k) for t in truths])
    return res
