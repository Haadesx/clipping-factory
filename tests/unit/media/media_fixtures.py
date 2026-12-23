"""Helpers that make test media. Everything is synthesised here; nothing is downloaded footage."""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
from collections.abc import Iterable
from pathlib import Path

import cv2
import numpy as np
from scipy.signal import resample_poly

from clipfactory.media.asr import default_models_dir


def make(out: Path, *args: str) -> Path:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-nostdin", *args, str(out)], check=True, timeout=120)
    return out


# ---------------------------------------------------------------- speech with known text and times
ROOT = Path(__file__).resolve().parents[3]
KOKORO = "kokoro-int8-multi-lang-v1_0"
FEMALE, MALE = 3, 16                                      # af_heart, am_michael
SR = 16_000

DIALOGUE = [
    (FEMALE, "Welcome back to the show. Today we are talking about how small teams build big things."),
    (MALE, "Thank you for having me. I have been looking forward to this conversation."),
    (FEMALE, "What was the hardest lesson from your first year?"),
    (MALE, "Honestly, the hardest lesson was learning to say no to good ideas."),
    (FEMALE, "So you almost ran out of money in October, is that right?"),
    (MALE, "Yes, we had eleven days of cash left when the first customer finally paid."),
    (FEMALE, "That is a wild story, and I think everybody will love it."),
    (MALE, "I remember checking the bank account every single morning before breakfast."),
]


def models_dir() -> Path:
    return default_models_dir() if (default_models_dir() / KOKORO).is_dir() else Path(
        os.environ.get("CLIPFACTORY_MODELS", "/home/user/clipping-factory/models"))


def speak(lines: list[tuple[int, str]]) -> list[np.ndarray]:
    """Synthesise lines at 16 kHz with silence trimmed. Cached under build/, because it runs near real time."""
    cache = ROOT / "build" / "test-speech"
    cache.mkdir(parents=True, exist_ok=True)
    tts, out = None, []
    for voice, text in lines:
        f = cache / f"{hashlib.sha256(f'{KOKORO}|{voice}|{text}'.encode()).hexdigest()[:16]}.npy"
        if not f.is_file():
            if tts is None:
                import sherpa_onnx as so
                k = models_dir() / KOKORO
                tts = so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(
                    kokoro=so.OfflineTtsKokoroModelConfig(model=str(k / "model.int8.onnx"), voices=str(k / "voices.bin"),
                                                          tokens=str(k / "tokens.txt"), lexicon=str(k / "lexicon-us-en.txt")),
                    num_threads=2)))
            a = tts.generate(text, sid=voice, speed=1.0)
            x = resample_poly(np.asarray(a.samples, np.float32), 2, 3).astype(np.float32)
            level = np.sqrt(np.convolve(x ** 2, np.ones(160) / 160, "same"))
            loud = np.flatnonzero(level > 0.02 * level.max())
            np.save(f, x[loud[0]:loud[-1] + 1])
        out.append(np.load(f))
    return out


def splice(lines: list[tuple[int, str]], gap_s: float = 0.35, noise_db: float = -62) -> tuple[np.ndarray, list[tuple[float, float, int, str]]]:
    """Lines one after another, with their true start and end times."""
    parts, truth, at = [np.zeros(SR // 2, np.float32)], [], SR // 2
    for (voice, text), x in zip(lines, speak(lines), strict=True):
        truth.append((at / SR, (at + len(x)) / SR, voice, text))
        gap = np.zeros(int(gap_s * SR), np.float32)
        parts += [x, gap]
        at += len(x) + len(gap)
    y = np.concatenate(parts)
    return (y + np.random.default_rng(0).normal(0, 10 ** (noise_db / 20), len(y))).astype(np.float32), truth


def wer(truth: str, got: str) -> float:
    """Word error rate after the usual normalising: case, punctuation, small numbers."""
    numbers = {"11": "eleven", "3": "three", "10": "ten", "40000": "forty thousand", "2": "two"}

    def norm(t: str) -> list[str]:
        t = re.sub(r"(?<=\d),(?=\d)", "", t.lower())
        t = re.sub(r"\$(\d+)", r"\1 dollars", t)
        for short, full in (("'re", " are"), ("'ve", " have"), ("'ll", " will"), ("n't", " not"), ("'m", " am")):
            t = t.replace("can't", "cannot").replace(short, full)
        return " ".join(numbers.get(w, w) for w in re.findall(r"[a-z0-9']+", t)).split()
    a, b = norm(truth), norm(got)
    row = np.arange(len(b) + 1)
    for i, w in enumerate(a, 1):
        prev, row = row, np.empty(len(b) + 1, int)
        row[0] = i
        for j, v in enumerate(b, 1):
            row[j] = min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + (w != v))
    return row[-1] / max(1, len(a))


# ---------------------------------------------------------------- pictures
def encode(out: Path, frames: Iterable[np.ndarray], fps: float, audio: np.ndarray | None = None, crf: int = 23) -> Path:
    """Write BGR frames, and samples at 16 kHz, as H.264 and AAC."""
    it = iter(frames)
    first = next(it)
    h, w = first.shape[:2]
    extra: list[str] = []
    if audio is not None:
        wav = out.with_suffix(".s16")
        (np.clip(audio, -1, 1) * 32767).astype("<i2").tofile(wav)
        extra = ["-f", "s16le", "-ar", str(SR), "-ac", "1", "-i", str(wav), "-c:a", "aac", "-b:a", "128k"]
    p = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", str(fps),
                          "-i", "-", *extra, "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p",
                          "-threads", "2", str(out)], stdin=subprocess.PIPE)
    assert p.stdin
    p.stdin.write(first.tobytes())
    for f in it:
        p.stdin.write(f.tobytes())
    p.stdin.close()
    if p.wait() != 0:
        raise RuntimeError("could not encode test video")
    return out


def backdrop(seed: int, w: int = 1280, h: int = 720) -> np.ndarray:
    r = np.random.default_rng(seed)
    return cv2.GaussianBlur(cv2.resize(r.integers(40, 170, (6, 10, 3), np.uint8), (w, h), interpolation=cv2.INTER_CUBIC), (0, 0), 3)


def mouth_track(x: np.ndarray, spans: list[tuple[float, float]], fps: float, n: int) -> np.ndarray:
    """Mouth opening per frame, 0..1, from the loudness of one voice's lines."""
    level = np.zeros(n)
    for a, b in spans:
        for i in range(int(a * fps), min(n, int(b * fps) + 1)):
            s = x[int(i / fps * SR): int((i + 1) / fps * SR)]
            level[i] = np.sqrt(np.mean(s ** 2)) if len(s) else 0
    return np.clip(level / (np.percentile(level[level > 0], 90) if (level > 0).any() else 1), 0, 1)
