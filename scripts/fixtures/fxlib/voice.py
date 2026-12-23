"""Turns one script line into audio: speed, effort (loud/quiet timbre), pitch, level."""
from __future__ import annotations

import numpy as np
from scipy.signal import butter, sosfilt

from .script import Item, Script
from .tts import SR, Kokoro

BASE_DB = -23.0


def _filt(x: np.ndarray, kind: str, f) -> np.ndarray:
    return sosfilt(butter(2, f, kind, fs=SR, output="sos"), x)


def render(k: Kokoro, s: Script, it: Item) -> tuple[np.ndarray, list[tuple[str, float, float]]]:
    sp = s.speakers[it.speaker]
    gain = it.num("gain", 0.0)
    pitch = it.num("pitch", 1.0 + 0.012 * max(0.0, gain - 2.0))      # raised voices go up a little
    speed = sp.speed * it.num("speed", 1.0)
    audio, words = k.say(it.text, sp.voice, speed / pitch)
    if pitch != 1.0:
        n = int(len(audio) / pitch)
        audio = np.interp(np.arange(n) * pitch, np.arange(len(audio)), audio)
        words = [(w, a / pitch, b / pitch) for w, a, b in words]
    x = np.asarray(audio, dtype=np.float64)
    act = np.abs(x) > 0.01
    rms = np.sqrt(np.mean(x[act] ** 2)) if act.any() else 1.0
    x = x / rms
    if gain >= 4:                                                    # pushed voice: presence and mild clipping
        x = np.tanh(0.9 * (x + 0.35 * _filt(x, "high", 2200)))
        x /= np.sqrt(np.mean(x[act] ** 2))
    elif gain <= -3 and not sp.offscreen:                            # soft voice: darker
        x = 0.6 * x + 0.4 * _filt(x, "low", 2600)
    if sp.offscreen:                                                 # call / room mic
        x = _filt(_filt(x, "high", 220), "low", 5200)
    x = x / np.sqrt(np.mean(x[act] ** 2)) * 10 ** ((BASE_DB + gain) / 20)
    return x.astype(np.float32), words
