"""Find the same recording again: an audio fingerprint and a perceptual video hash.

Audio follows Haitsma and Kalker (2002): one 32-bit code each 124 ms from the signs of band-energy
differences. It survives re-encoding, level changes and noise, and finds a clip inside a longer
file. It does not survive speed or pitch changes. The video hash is dHash at one frame a second.
Both are strings, so they fit ``Source.audio_fingerprint`` and a database column.
"""
from __future__ import annotations

import base64
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .audio import SR, Pcm, extract_pcm

AUDIO_TAG, VIDEO_TAG = "cfa1:", "cfv1:"
FRAME, STEP = 5952, 1984                                  # 372 ms window every 124 ms
STEP_S = STEP / SR


@dataclass(frozen=True)
class Match:
    offset_s: float                      # where b's start falls on a's clock
    overlap_s: float
    similarity: float                    # 1 is identical, about 0.5 is chance


def _pack(tag: str, codes: np.ndarray) -> str:
    return tag + base64.b64encode(codes.tobytes()).decode("ascii")


def _unpack(tag: str, text: str, dtype: str) -> np.ndarray:
    if not text.startswith(tag):
        raise ValueError(f"not a {tag[:-1]} fingerprint")
    return np.frombuffer(base64.b64decode(text[len(tag):]), dtype)


def audio_codes(pcm: Pcm) -> np.ndarray:
    window = np.hanning(FRAME).astype(np.float32)
    hz = np.fft.rfftfreq(FRAME, 1 / SR)
    edges = np.searchsorted(hz, np.geomspace(300, 3000, 34))
    n = max(0, (pcm.n - FRAME) // STEP + 1)
    out = np.zeros(n, "<u4")
    prev = None
    for a in range(0, n, 400):
        k = min(400, n - a)
        x = pcm.samples(a * STEP, (a + k - 1) * STEP + FRAME)
        spec = np.abs(np.fft.rfft(np.lib.stride_tricks.sliding_window_view(x, FRAME)[::STEP] * window, axis=1)) ** 2
        e = np.add.reduceat(spec, edges, axis=1)[:, :33]
        e = np.log(e + 1e-3)
        d = e[:, :-1] - e[:, 1:]
        before = np.vstack([d[:1] if prev is None else prev, d[:-1]])
        bits = (d - before) > 0
        codes = (bits * (1 << np.arange(32, dtype=np.uint64))).sum(axis=1).astype("<u4")
        codes[np.mean(x[: k * STEP].reshape(k, STEP) ** 2, axis=1) < 1e-7] = 0       # silence matches nothing
        out[a:a + k] = codes
        prev = d[-1:]
    return out


def audio_fingerprint(pcm: Pcm) -> str:
    return _pack(AUDIO_TAG, audio_codes(pcm))


def fingerprint_file(path: str | Path, work_dir: str | Path, *, threads: int = 2) -> str:
    """For ingest: decode the audio (the file is reused by later stages) and fingerprint it."""
    return audio_fingerprint(extract_pcm(path, work_dir, threads=threads))


def _popcount(x: np.ndarray) -> np.ndarray:
    return np.bitwise_count(x)


def compare_audio(a: str, b: str, *, min_overlap_s: float = 3.0, min_similarity: float = 0.68) -> Match | None:
    """Best alignment of ``b`` against ``a``, or None. Finds partial copies."""
    x, y = _unpack(AUDIO_TAG, a, "<u4"), _unpack(AUDIO_TAG, b, "<u4")
    need = max(8, int(min_overlap_s / STEP_S))
    if len(x) < need or len(y) < need:
        return None
    # Codes shared exactly vote for an offset; the few best offsets are then checked bit by bit.
    votes: Counter[int] = Counter()
    order = np.argsort(x, kind="stable")
    xs = x[order]
    flips = [0] + [1 << i for i in range(32)]             # one wrong bit is common after re-encoding
    query = y if len(y) <= 4000 else y[:: len(y) // 4000 + 1]
    at = np.arange(len(y)) if len(y) <= 4000 else np.arange(0, len(y), len(y) // 4000 + 1)
    for f in flips:
        q = query ^ np.uint32(f)
        lo, hi = np.searchsorted(xs, q, "left"), np.searchsorted(xs, q, "right")
        ok = (query != 0) & (hi > lo) & (hi - lo <= 40)
        for i in np.flatnonzero(ok):
            votes.update((order[lo[i]:hi[i]] - at[i]).tolist())
    best: Match | None = None
    for off, _ in votes.most_common(12):
        i0, i1 = max(0, off), min(len(x), off + len(y))
        if i1 - i0 < need:
            continue
        p, q = x[i0:i1], y[i0 - off:i1 - off]
        live = (p != 0) & (q != 0)
        if live.sum() < need:
            continue
        sim = 1 - float(_popcount(p[live] ^ q[live]).mean()) / 32
        if sim >= min_similarity and (best is None or sim > best.similarity):
            best = Match(round(off * STEP_S, 2), round((i1 - i0) * STEP_S, 2), round(sim, 3))
    return best


class VideoHasher:
    """Push frames; keeps one 64-bit dHash a second."""

    def __init__(self) -> None:
        self._codes: list[int] = []

    def push(self, t: float, i420: np.ndarray) -> None:
        if t + 1e-6 < len(self._codes):
            return
        g = cv2.resize(i420[: i420.shape[0] * 2 // 3], (9, 8), interpolation=cv2.INTER_AREA).astype(np.int16)
        bits = (g[:, 1:] - g[:, :-1]).ravel() > 1
        self._codes.append(int(sum(1 << i for i in np.flatnonzero(bits).tolist())))

    def result(self) -> str:
        return _pack(VIDEO_TAG, np.array(self._codes, "<u8"))


def compare_video(a: str, b: str, *, min_overlap_s: float = 4.0, min_similarity: float = 0.88) -> Match | None:
    """Best alignment of two video hashes.

    Two videos from one fixed camera look alike at any offset, so use this beside the audio match,
    not alone, to call something a duplicate.
    """
    x, y = _unpack(VIDEO_TAG, a, "<u8"), _unpack(VIDEO_TAG, b, "<u8")
    best: Match | None = None
    need = int(min_overlap_s)
    for off in range(need - len(y), len(x) - need + 1):
        i0, i1 = max(0, off), min(len(x), off + len(y))
        p, q = x[i0:i1], y[i0 - off:i1 - off]
        live = (p != 0) | (q != 0)                        # two blank frames prove nothing
        if live.sum() < need:
            continue
        sim = 1 - float(_popcount(p[live] ^ q[live]).mean()) / 64
        if sim >= min_similarity and (best is None or sim > best.similarity + 1e-9):
            best = Match(float(off), float(i1 - i0), round(sim, 3))
    return best
