"""The finished sound: level, faults, and where it sits against the source."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

from ..core.models import EditPlan, Source
from ..editing.timeline import Timeline
from ..media import ffmpeg as ff
from ..media.render import RenderConfig, measure_loudness

SR = 48_000
LOW = 16_000
HOP = LOW // 100                                         # 10 ms


@dataclass
class SoundFacts:
    seconds: float
    lufs: float | None
    true_peak: float | None
    pile: float                                          # see pile_up
    db: np.ndarray                                       # level every 10 ms, louder channel
    quiet: tuple[float, float] | None                    # longest stretch below the silence level
    mono: np.ndarray = field(repr=False)                 # 16 kHz


@dataclass
class SoundMatch:
    """The finished sound against the kept pieces of the source."""
    offset_ms: float | None                              # + means the sound comes late
    spread_ms: float
    pieces: int
    found: int
    drop: tuple[float, float] | None                     # longest hole where the source has sound
    dropped_s: float
    source_pile: float                                   # the source's own crowding at the top


def decode(path: str | Path, rate: int, channels: int, start: float = 0.0, seconds: float | None = None, threads: int = 2) -> np.ndarray:
    args = [*ff.SAFE_INPUT, "-threads", str(threads)]
    if start > 0:
        args += ["-ss", f"{start:.6f}"]
    if seconds is not None:
        args += ["-t", f"{seconds:.6f}"]
    args += ["-i", ff.input_url(path), "-map", "0:a:0", "-vn", "-ac", str(channels), "-af", f"aresample={rate}:async=1:first_pts=0", "-f", "f32le", "-"]
    raw = b"".join(ff.stream(args, 1 << 20, what=f"sound of {Path(path).name}"))
    return np.frombuffer(raw[:len(raw) // (4 * channels) * 4 * channels], np.float32).reshape(-1, channels)


def level(mono: np.ndarray, hop: int = HOP) -> np.ndarray:
    n = len(mono) // hop
    return 10 * np.log10(np.mean(mono[:n * hop].reshape(n, hop) ** 2, axis=1) + 1e-10) if n else np.zeros(0)


def runs(mask: np.ndarray) -> list[tuple[int, int]]:
    d = np.flatnonzero(np.diff(np.concatenate([[0], mask.astype(np.int8), [0]])))
    return list(zip(d[::2].tolist(), d[1::2].tolist(), strict=True))


def longest(mask: np.ndarray, step: float) -> tuple[float, float] | None:
    r = max(runs(mask), key=lambda x: x[1] - x[0], default=None)
    return (r[0] * step, r[1] * step) if r else None


def pile_up(x: np.ndarray) -> float:
    """How samples crowd at one high level: the largest step up in their count from one tenth of full level to the next.

    Loud samples get rarer towards the peak, so in sound music and speech each step holds about half as many as the one
    below (0.45 to 0.7 measured, after limiting too). Flattened peaks all sit at one level and turn that round. Lossy
    coding rounds the flat tops but leaves the crowd, which is why peaks alone do not show clipping in a finished file."""
    v = np.abs(x).ravel()
    top = float(np.percentile(v, 99.95)) if len(v) else 0.0
    if top < 0.01:
        return 0.0
    n = np.histogram(v / top, bins=np.arange(0.5, 1.15, 0.1))[0].astype(float)
    return float(np.max(n[1:] / np.maximum(n[:-1], len(v) * 1e-4)))


def measure(path: str | Path, silence_db: float, threads: int = 2) -> SoundFacts:
    x = decode(path, SR, 2, threads=threads)
    if not len(x):
        raise ff.NoStream(f"no sound in {Path(path).name}")
    mono = resample_poly(x.mean(axis=1), 1, SR // LOW).astype(np.float32)
    side = resample_poly(x[:, 0] - x[:, 1], 1, SR // LOW)
    db = np.maximum(level(mono), level(side) - 6)
    loud, peak = measure_loudness(str(path), RenderConfig(threads=threads))
    ok = np.isfinite(loud) and loud > -69
    return SoundFacts(len(x) / SR, loud if ok else None, peak if np.isfinite(peak) else None, pile_up(x), db, longest(db < silence_db, 0.01), mono)


def lag(a: np.ndarray, b: np.ndarray, most: int) -> tuple[int, float]:
    """Samples by which ``b`` comes later than ``a``, and how clearly that shift wins (phase correlation)."""
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    fa, fb = np.fft.rfft(a, n), np.fft.rfft(b, n)
    hz = np.fft.rfftfreq(n, 1 / LOW)
    cross = np.conj(fa) * fb
    cross = np.where((hz > 120) & (hz < 5000), cross / (np.abs(cross) + 1e-9), 0)
    c = np.fft.irfft(cross, n)
    near = np.concatenate([c[-most:], c[:most + 1]])
    k = int(np.argmax(near))
    return k - most, float(near[k] / (np.std(near) + 1e-12))


def against_source(facts: SoundFacts, plan: EditPlan, source: Source, threads: int = 2) -> SoundMatch:
    tl = Timeline(plan.cuts, plan.fps)
    a = max(0.0, min(p.src0 for p in tl.pieces) - 0.2)
    b = max(p.src1 for p in tl.pieces) + 0.2
    src = decode(source.path, LOW, 1, a, b - a, threads)[:, 0]
    want = np.zeros(round(tl.duration * LOW), np.float32)
    lags: list[tuple[float, float, float]] = []          # ms, clearness, seconds
    pieces = 0
    for p in tl.pieces:
        o0, o1 = round(tl.t(p.f0) * LOW), round(tl.t(p.f1) * LOW)
        s0 = round((p.src0 - a) * LOW)
        if p.speed != 1.0:
            want[o0:o1] = np.nan                         # stretched sound is not compared
            continue
        seg = src[s0:s0 + o1 - o0]
        want[o0:o0 + len(seg)] = seg[:len(want) - o0]
        if o1 - o0 < 0.8 * LOW or level(seg).max(initial=-99) < -60:
            continue
        pieces += 1
        got = facts.mono[o0:o1]
        if len(got) < 0.5 * len(seg) or level(got).max(initial=-99) < -65:
            continue
        k, clear = lag(seg, got, round(0.6 * LOW))
        if clear > 12:
            lags.append((1000 * k / LOW, clear, (o1 - o0) / LOW))
    offset = float(np.median(np.repeat([x[0] for x in lags], [max(1, round(x[2])) for x in lags]))) if lags else None
    # Holes: the source is clearly audible and the clip is not.
    here, there = facts.db, level(np.nan_to_num(want))
    n = min(len(here), len(there))
    shift = round((offset or 0) / 10)
    there = np.roll(there, shift)[:n]
    audible = there > max(np.percentile(there, 90) - 22, -50) if n else np.zeros(0, bool)
    gone = audible & (here[:n] < -62)
    hole = max(runs(gone), key=lambda r: r[1] - r[0], default=None)
    return SoundMatch(offset, float(np.ptp([x[0] for x in lags])) if lags else 0.0, pieces, len(lags),
                      (hole[0] / 100, hole[1] / 100) if hole else None, float(gone.sum()) / 100, pile_up(np.nan_to_num(want)))
