"""Audio on disk, not in memory: one decode to a 16 kHz work file, then features in blocks.

A four-hour source is 460 MB of PCM on disk and about 20 MB of features in memory.
"""
from __future__ import annotations

import hashlib
import os
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.ndimage import percentile_filter, uniform_filter1d
from scipy.signal import bilinear, sosfilt, tf2sos

from ..core.models import SignalSeries
from . import ffmpeg as ff

SR = 16_000
HOP = 320                                                # 20 ms analysis frames
HOP_S = HOP / SR
WIN = 512
FLOOR_DB = -90.0


class Pcm:
    """Read-only view of a mono 16-bit work file; reads only the span asked for."""

    def __init__(self, path: str | Path, sr: int = SR):
        self.path, self.sr = Path(path), sr
        self.n = self.path.stat().st_size // 2
        self._data = np.memmap(self.path, dtype="<i2", mode="r") if self.n else np.zeros(0, "<i2")

    @property
    def duration_s(self) -> float:
        return self.n / self.sr

    def samples(self, a: int, b: int) -> np.ndarray:
        a, b = max(0, a), min(self.n, b)
        return self._data[a:max(a, b)].astype(np.float32) / 32768.0

    def read(self, start_s: float, end_s: float) -> np.ndarray:
        return self.samples(round(start_s * self.sr), round(end_s * self.sr))

    def blocks(self, seconds: float = 60.0) -> Iterator[tuple[float, np.ndarray]]:
        step = int(seconds * self.sr)
        for a in range(0, self.n, step):
            yield a / self.sr, self.samples(a, a + step)

    @classmethod
    def from_array(cls, x: np.ndarray, path: str | Path, sr: int = SR) -> Pcm:
        """Write samples as a work file (tests, and engines that hand audio back)."""
        (np.clip(x, -1, 1) * 32767).round().astype("<i2").tofile(path)
        return cls(path, sr)


def extract_pcm(source: str | Path, work_dir: str | Path, *, threads: int = 2, duration_s: float | None = None,
                cancel: threading.Event | None = None,
                on_progress: Callable[[ff.Progress], None] | None = None) -> Pcm:
    """Decode the first audio stream to a cached mono work file aligned to the source clock.

    ``first_pts=0`` pads a late start and ``async=1`` fills holes, so sample n is time n / 16000.
    """
    src = Path(source)
    url = ff.input_url(src)
    st = src.stat()
    key = hashlib.sha256(f"{src.resolve()}|{st.st_size}|{st.st_mtime_ns}|{SR}|v1".encode()).hexdigest()[:16]
    out = Path(work_dir) / f"{key}.s16"
    if not out.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{key}.{os.getpid()}.part")
        try:
            ff.run(["-y", *ff.SAFE_INPUT, "-threads", str(threads), "-i", url, "-map", "0:a:0", "-vn", "-ac", "1",
                    "-af", f"aresample={SR}:async=1:first_pts=0", "-f", "s16le", "-c:a", "pcm_s16le", str(tmp)],
                   duration_s=duration_s, cancel=cancel, on_progress=on_progress, what=f"audio of {src.name}")
            os.replace(tmp, out)
        finally:
            tmp.unlink(missing_ok=True)
    return Pcm(out)


@dataclass
class Features:
    """Per 20 ms frame. Levels are dBFS of the mono mix."""
    rms_db: np.ndarray
    flatness: np.ndarray                                 # 300-6000 Hz; 1 is noise, 0 is tonal
    flux: np.ndarray                                     # rise in log-band energy, an onset cue
    band_db: np.ndarray                                  # level in 300-6000 Hz
    loudness: np.ndarray                                 # momentary LUFS (400 ms) of the mono mix, 16 kHz band
    integrated_lufs: float | None

    @property
    def duration_s(self) -> float:
        return len(self.rms_db) * HOP_S


def _k_weight(sr: int) -> np.ndarray:
    """BS.1770 K-weighting as second-order sections, designed for ``sr`` from the analogue prototypes."""
    def shelf() -> tuple[np.ndarray, np.ndarray]:
        w = 2 * np.pi * 1681.974450955533
        g, q = 10 ** (3.999843853973347 / 20), 0.7071752369554196
        vb = g ** 0.4996667741545416
        return bilinear([g, vb * w / q, w * w], [1, w / q, w * w], sr)

    def highpass() -> tuple[np.ndarray, np.ndarray]:
        w, q = 2 * np.pi * 38.13547087602444, 0.5003270373238773
        return bilinear([1, 0, 0], [1, w / q, w * w], sr)

    return np.vstack([tf2sos(*shelf()), tf2sos(*highpass())])


def _db(power: np.ndarray) -> np.ndarray:
    return np.maximum(10 * np.log10(np.maximum(power, 1e-12)), FLOOR_DB)


def _integrated(momentary: np.ndarray) -> float | None:
    """BS.1770 gating: absolute at -70, then relative at -10 LU."""
    m = momentary[momentary > -70]
    if not len(m):
        return None
    mean = lambda v: 10 * np.log10(np.mean(10 ** (v / 10)))  # noqa: E731
    m = m[m > mean(m) - 10]
    return float(mean(m)) if len(m) else None


def features(pcm: Pcm, *, block_s: float = 60.0) -> Features:
    frames = pcm.n // HOP
    rms, flat, flux, band = (np.zeros(frames, np.float32) for _ in range(4))
    k_pow = np.zeros(frames, np.float32)
    window = np.hanning(WIN).astype(np.float32)
    hz = np.fft.rfftfreq(WIN, 1 / pcm.sr)
    sel = (hz >= 300) & (hz <= 6000)
    edges = np.unique(np.searchsorted(hz, np.geomspace(100, 7500, 25)))
    sos = _k_weight(pcm.sr)
    zi, prev = np.zeros((len(sos), 2)), None
    per = max(1, int(block_s / HOP_S))
    for a in range(0, frames, per):
        b = min(frames, a + per)
        n = b - a
        x = pcm.samples(a * HOP, b * HOP + WIN)          # a little lookahead for the last windows
        x = np.pad(x, (0, n * HOP + WIN - len(x)))
        body = x[: n * HOP]
        rms[a:b] = _db(np.mean(body.reshape(n, HOP) ** 2, axis=1))
        kw, zi = sosfilt(sos, body, zi=zi)
        k_pow[a:b] = np.mean(kw.reshape(n, HOP) ** 2, axis=1)
        spec = np.abs(np.fft.rfft(np.lib.stride_tricks.sliding_window_view(x, WIN)[::HOP][:n] * window, axis=1)) ** 2
        p = spec[:, sel] + 1e-10
        flat[a:b] = np.exp(np.mean(np.log(p), axis=1)) / np.mean(p, axis=1)
        band[a:b] = _db(np.sum(p, axis=1) / (WIN * np.sum(window ** 2)) * 2)
        bands = np.log1p(1e3 * np.add.reduceat(spec, edges[:-1], axis=1))
        before = np.vstack([bands[:1] if prev is None else prev, bands[:-1]])
        flux[a:b] = np.mean(np.maximum(bands - before, 0), axis=1)
        prev = bands[-1:]
    # Centred 400 ms power, so a loud moment is reported where it is heard.
    momentary = -0.691 + _db(uniform_filter1d(k_pow, 20, mode="nearest")) if frames else k_pow
    return Features(rms, flat, flux, band, momentary.astype(np.float32),
                    _integrated(momentary[10::5]) if frames else None)


def to_hop(x: np.ndarray, hop_s: float, how: str = "mean") -> np.ndarray:
    """Pool 20 ms frames into ``hop_s`` buckets; the last bucket may be short."""
    k = max(1, round(hop_s / HOP_S))
    n = -(-len(x) // k)
    if n == 0:
        return np.zeros(0, np.float32)
    y = np.pad(x.astype(np.float32), (0, n * k - len(x)), mode="edge").reshape(n, k)
    return y.max(axis=1) if how == "max" else y.mean(axis=1)


def scale01(x: np.ndarray, low: float = 10, high: float = 95, min_span: float = 1e-6) -> np.ndarray:
    """Rank a signal inside its own file: the ``low`` percentile is 0 and the ``high`` one is 1."""
    if not len(x):
        return x
    lo, hi = np.percentile(x, [low, high])
    return np.clip((x - lo) / max(hi - lo, min_span), 0, 1)


def excitement(f: Features, hop_s: float) -> np.ndarray:
    """0..1: how far delivery rises above this speaker's own last minute or so. A heuristic."""
    loud = to_hop(f.loudness, hop_s)
    if not len(loud):
        return loud
    size = max(3, round(60 / hop_s))
    smooth = uniform_filter1d(loud, max(1, round(1.0 / hop_s)), mode="nearest")
    step = max(1, size // 60)                            # the baseline moves slowly: sample it coarsely
    base = percentile_filter(smooth[::step], 60, size=max(3, size // step), mode="nearest")
    base = np.interp(np.arange(len(smooth)), np.arange(len(base)) * step, base)
    rise = np.clip((smooth - base) / 9.0, 0, 1)          # 9 dB over the usual level is a shout
    active = scale01(uniform_filter1d(to_hop(f.flux, hop_s), max(1, round(1.0 / hop_s)), mode="nearest"), 20, 98, 0.05)
    audible = loud > -55
    return np.where(audible, np.clip(0.7 * rise + 0.3 * active, 0, 1), 0.0)


def series(name: str, hop_s: float, x: np.ndarray, digits: int = 3, method: str | None = None) -> SignalSeries:
    return SignalSeries(name=name, hop_s=hop_s, method=method, values=[round(float(v), digits) for v in x])
