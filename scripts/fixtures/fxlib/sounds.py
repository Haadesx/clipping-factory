"""Every non-speech sound, synthesised in code. Seeded, 24 kHz mono float32."""
from __future__ import annotations

import numpy as np
from scipy.signal import butter, fftconvolve, sosfilt

SR = 24000


def bp(x, lo, hi, order=2):
    return sosfilt(butter(order, [lo, hi], "band", fs=SR, output="sos"), x)


def db(g: float) -> float:
    return 10 ** (g / 20)


def norm(x, rms_db):
    r = np.sqrt(np.mean(x ** 2)) + 1e-9
    return (x / r * db(rms_db)).astype(np.float32)


def pink(n, rng):
    f = np.fft.rfft(rng.standard_normal(n))
    f /= np.sqrt(np.maximum(np.arange(f.size), 1))
    return np.fft.irfft(f, n)


def reverb(x, rng, t60=0.6, wet=0.3):
    n = int(t60 * SR)
    ir = rng.standard_normal(n) * np.exp(-6.9 * np.arange(n) / n)
    ir = bp(ir, 200, 5000)
    y = fftconvolve(x, ir)[: len(x)]
    return x + wet * y / (np.sqrt(np.mean(y ** 2)) + 1e-9) * np.sqrt(np.mean(x ** 2))


def laugh(dur: float, rng, f0=230.0) -> np.ndarray:
    """A run of 'ha' bursts: aspirated onset, voiced vowel with falling pitch, formants, breath in at the end."""
    n = int(dur * SR)
    y = np.zeros(n)
    t = 0.0
    k = 0
    rate = rng.uniform(4.6, 5.6)
    formants = [(760, 130, 1.0), (1250, 160, 0.6), (2700, 260, 0.25)]
    while t < dur - 0.22:
        per = 1 / rate * rng.uniform(0.92, 1.1)
        m = int(per * 0.92 * SR)
        tt = np.arange(m) / SR
        h = int(m * 0.3)
        asp = rng.standard_normal(m) * np.exp(-((tt - 0.03) / 0.035) ** 2) * 0.35
        f = f0 * (1.35 - 0.35 * t / dur) * (1 + 0.12 * np.exp(-tt * 18)) * (1 - 0.6 * tt) * rng.uniform(0.96, 1.05)
        ph = 2 * np.pi * np.cumsum(f) / SR
        src = sum(np.sin(j * ph + rng.uniform(0, 6)) / j ** 1.1 for j in range(1, 16)) + 0.12 * rng.standard_normal(m)
        env = np.zeros(m)
        env[h // 2:] = np.sin(np.pi * np.linspace(0, 1, m - h // 2) ** 0.7)
        voiced = sum(a * bp(src, fc - bw, fc + bw) for fc, bw, a in formants)
        burst = (voiced * env + bp(asp, 600, 5000)) * (1.0 - 0.55 * t / dur) * (0.7 if k == 0 else 1)
        i = int(t * SR)
        y[i:i + m] += burst[: n - i]
        t += per
        k += 1
    i = int(max(0, dur - 0.24) * SR)
    m = n - i
    y[i:] += bp(rng.standard_normal(m), 1200, 6000) * np.sin(np.pi * np.linspace(0, 1, m)) * 0.08
    return norm(y, -23)


def crowd(dur: float, rng, kind="murmur") -> np.ndarray:
    n = int(dur * SR)
    y = np.zeros(n)
    if kind == "laugh":
        for _ in range(16):
            d = dur * rng.uniform(0.5, 0.95)
            off = int(rng.uniform(0, dur - d) * 0.6 * SR)
            v = laugh(d, rng, f0=rng.choice([130, 160, 210, 250, 300]) * rng.uniform(0.9, 1.1))
            y[off:off + len(v)] += v[: n - off] * rng.uniform(0.3, 1)
    elif kind == "applause":
        for _ in range(int(dur * 260)):
            i = int(rng.uniform(0, n - 400))
            m = 360
            y[i:i + m] += rng.standard_normal(m) * np.exp(-np.arange(m) / 60) * rng.uniform(0.2, 1)
        y = bp(y, 500, 5000)
    else:
        for _ in range(14):                                   # babble: noise with speech-rate envelopes
            c = rng.uniform(250, 1400)
            e = np.interp(np.arange(n), np.linspace(0, n, int(dur * 9) + 2), rng.uniform(0, 1, int(dur * 9) + 2) ** 2)
            y += bp(rng.standard_normal(n), c * 0.8, c * 1.25) * e
    env = np.minimum(1, np.minimum(np.linspace(0, dur / 0.25, n), np.linspace(dur / 0.7, 0, n)))
    return norm(reverb(y * env, rng), -23)


def sfx(kind: str, dur: float, rng) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    if kind == "explosion":                                   # low thump plus crunchy crackle
        y = np.sin(2 * np.pi * np.cumsum(90 * np.exp(-t * 4) + 32) / SR) * np.exp(-t * 4)
        y += sosfilt(butter(2, 1800, "low", fs=SR, output="sos"), rng.standard_normal(n)) * np.exp(-t * 3.2)
        y += (rng.random(n) > 0.992) * rng.standard_normal(n) * 2.5 * np.exp(-t * 2.5)
    elif kind == "win":
        y = np.zeros(n)
        for i, f in enumerate([523, 659, 784, 1047, 1319, 1568]):
            i0 = int(i * 0.13 * SR)
            tt = t[: n - i0]
            y[i0:] += np.sign(np.sin(2 * np.pi * f * tt)) * np.exp(-tt * 2.6) * 0.4 + np.sin(2 * np.pi * f * tt) * np.exp(-tt * 2)
    elif kind == "fall":
        y = np.sign(np.sin(2 * np.pi * np.cumsum(900 * np.exp(-t * 2.4) + 80) / SR)) * np.exp(-t * 0.8) * 0.5
    elif kind == "hit":
        y = np.sign(np.sin(2 * np.pi * np.cumsum(420 * np.exp(-t * 9) + 60) / SR)) * np.exp(-t * 7) + rng.standard_normal(n) * np.exp(-t * 22)
    elif kind == "whoosh":
        y = bp(rng.standard_normal(n), 300, 3500) * np.sin(np.pi * t / dur) ** 2
    elif kind == "feedback":
        y = np.sin(2 * np.pi * 2350 * t + 0.6 * np.sin(2 * np.pi * 5 * t)) * np.minimum(1, t * 3) * np.minimum(1, (dur - t) * 8)
    elif kind == "alarm":
        y = np.sign(np.sin(2 * np.pi * np.where((t * 6).astype(int) % 2, 1760, 1397) * t)) * ((t * 6) % 1 < 0.7)
        y = sosfilt(butter(2, 5000, "low", fs=SR, output="sos"), y)
    elif kind == "blip":
        y = np.sin(2 * np.pi * np.cumsum(420 + 900 * t / dur) / SR) * (1 - t / dur)
    else:
        raise ValueError(kind)
    return norm(y, -23)


def music(dur: float, rng, mood="run") -> np.ndarray:
    """Plain square-wave arpeggio written here; no sampled or copied material."""
    bpm = {"menu": 84, "calm": 100, "run": 124, "tense": 150}[mood]
    step = 60 / bpm / 2
    chords = {"menu": [[0, 4, 7, 11], [5, 9, 12, 16]], "calm": [[0, 3, 7, 10], [5, 8, 12, 15], [3, 7, 10, 14]],
              "run": [[0, 3, 7, 12], [-2, 2, 5, 10], [-4, 0, 3, 8], [-5, -1, 2, 7]],
              "tense": [[0, 1, 7, 8], [0, 3, 6, 9]]}[mood]
    n = int(dur * SR)
    y = np.zeros(n)
    m = int(step * SR)
    tt = np.arange(m) / SR
    for i in range(n // m):
        ch = chords[(i // 8) % len(chords)]
        f = 220 * 2 ** (ch[[0, 2, 1, 3, 2, 1, 3, 2][i % 8]] / 12)
        y[i * m:(i + 1) * m] += np.sign(np.sin(2 * np.pi * f * tt)) * np.exp(-tt * 7) * 0.5
        if i % 4 == 0:
            y[i * m:(i + 1) * m] += np.sin(2 * np.pi * 110 * 2 ** (ch[0] / 12) * tt) * np.exp(-tt * 3)
        if mood in ("run", "tense") and i % 2 == 1:
            y[i * m:(i + 1) * m] += rng.standard_normal(m) * np.exp(-tt * 60) * 0.25
    y = sosfilt(butter(2, 3800, "low", fs=SR, output="sos"), y)
    return norm(y, -23)
