"""Which face is speaking: diarised turns matched against mouth movement.

A voice is given to a face only when that face's mouth moves with that voice more than with the
others. When the evidence is thin the answer is None, and the confidence is reported either way.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.ndimage import uniform_filter1d

from .faces import FaceTrack, look_distance

STEP = 0.1
STILL_MOUTH = 0.02                       # movement over contrast; a resting mouth stays under this
Turn = tuple[float, float, str]


@dataclass(frozen=True)
class SpeakerConfig:
    min_conf: float = 0.55
    min_evidence_s: float = 1.5           # of that voice, while the face is on screen
    smooth_s: float = 0.5


@dataclass(frozen=True)
class FaceSpeaker:
    """The decision for one face track, with its confidence even when the speaker is unknown."""
    track_id: int
    speaker: str | None
    confidence: float
    evidence_s: float
    reason: str


def same_framing(tracks: Sequence[FaceTrack]) -> list[list[int]]:
    """Group tracks that show one person in one camera set-up, so short shots share evidence.

    Needs near-identical place, size and colours, and no overlap in time. Cautious on purpose.
    """
    groups: list[list[int]] = []
    shape = [np.median([(d.cx, d.cy, d.w, d.h) for d in t.points], axis=0) for t in tracks]
    looks = [t.look() for t in tracks]
    for i, t in enumerate(tracks):
        for g in groups:
            j = g[0]
            size = (shape[i][2] + shape[j][2]) / 2
            if (np.hypot(*(shape[i][:2] - shape[j][:2])) < 0.35 * size and 0.8 < shape[i][2] / shape[j][2] < 1.25
                    and look_distance(looks[i], looks[j]) < 0.22
                    and all(t.start > tracks[k].end or t.end < tracks[k].start for k in g)):
                g.append(i)
                break
        else:
            groups.append([i])
    return groups


def _grid(turns: Sequence[Turn], n: int) -> dict[str, np.ndarray]:
    out: dict[str, np.ndarray] = {}
    for a, b, s in turns:
        out.setdefault(s, np.zeros(n, bool))[max(0, round(a / STEP)):round(b / STEP)] = True
    return out


def _mouth_grid(track: FaceTrack, n: int, smooth_s: float) -> np.ndarray:
    """Mouth movement on the 0.1 s grid; NaN where the face was not read."""
    t, v = track.mouth()
    out = np.full(n, np.nan)
    if len(t) < 5:
        return out
    a, b = int(t[0] / STEP), min(n, int(t[-1] / STEP) + 1)
    if b - a < 3:
        return out
    y = np.interp(np.arange(a, b) * STEP, t, v)
    gaps = np.flatnonzero(np.diff(t) > 0.6)
    out[a:b] = uniform_filter1d(y, max(1, round(smooth_s / STEP)), mode="nearest")
    for g in gaps:
        out[int(t[g] / STEP) + 1:int(t[g + 1] / STEP)] = np.nan
    return out


def map_speakers(tracks: Sequence[FaceTrack], turns: Sequence[Turn], duration_s: float,
                 cfg: SpeakerConfig | None = None) -> tuple[list[FaceSpeaker], dict[int, np.ndarray]]:
    """Decide a speaker for each track. Also returns each track's 0..1 talking score on a 0.1 s grid."""
    cfg = cfg or SpeakerConfig()
    n = int(duration_s / STEP) + 2
    voices = _grid(turns, n)
    anyone = np.any(list(voices.values()), axis=0) if voices else np.zeros(n, bool)
    mouths = [_mouth_grid(t, n, cfg.smooth_s) for t in tracks]

    # What a still and a talking mouth look like in this file.
    quiet = np.concatenate([m[~anyone & ~np.isnan(m)] for m in mouths]) if mouths else np.zeros(0)
    during = np.concatenate([m[anyone & ~np.isnan(m)] for m in mouths]) if mouths else np.zeros(0)
    readable = len(during) >= 10
    if readable:
        rest = float(np.median(quiet)) if len(quiet) >= 20 else float(np.percentile(during, 10))
        # In an edit that only ever shows the talker there is no still mouth to compare with.
        rest = min(rest, float(np.percentile(during, 25)), STILL_MOUTH)
        talk = float(np.percentile(during, 85))
        readable = talk > max(1.6 * rest, rest + 0.012)
    moving = [np.clip((m - rest) / (0.6 * (talk - rest)), 0, 1) if readable else np.full(n, np.nan) for m in mouths]

    groups = same_framing(tracks)
    scores: list[tuple[float, float, int, str]] = []      # score, evidence, group, voice
    for gi, g in enumerate(groups):
        for s, on in voices.items():
            other = anyone & ~on
            solo = on & ~np.any([v for k, v in voices.items() if k != s] or [np.zeros(n, bool)], axis=0)
            with_s = np.concatenate([moving[i][solo & ~np.isnan(moving[i])] for i in g])
            without = np.concatenate([moving[i][other & ~np.isnan(moving[i])] for i in g])
            if len(with_s) * STEP < cfg.min_evidence_s:
                continue
            if len(without) * STEP >= 1.0:
                sync = float(with_s.mean() - without.mean())
            else:                                         # never seen while another voice talks, so judge
                sync = 1.5 * (float(with_s.mean()) - 0.25)    # the level: a listener stays near 0, a talker near 0.6
            scores.append((sync, len(with_s) * STEP, gi, s))

    chosen: dict[int, tuple[str, float, float]] = {}
    for sync, seen, gi, s in sorted(scores, reverse=True):
        if gi in chosen or sync <= 0:
            continue
        clash = any(v == s and _together(tracks, groups[gi], groups[gj]) for gj, (v, *_) in chosen.items())
        if clash:
            continue
        rivals = [x for x, _, g2, s2 in scores if (g2 == gi and s2 != s)
                  or (s2 == s and g2 != gi and _together(tracks, groups[gi], groups[g2]))]
        margin = sync - max([0.0, *rivals])
        conf = float(np.clip(1.6 * margin, 0, 1) * (1 - np.exp(-seen / 2.5)))
        chosen[gi] = (s, round(conf, 3), seen)

    decisions: list[FaceSpeaker] = []
    talking: dict[int, np.ndarray] = {}
    for gi, g in enumerate(groups):
        s, conf, seen = chosen.get(gi, (None, 0.0, 0.0))
        sure = s is not None and conf >= cfg.min_conf
        for i in g:
            t = tracks[i]
            if sure:
                why = "mouth moves with this voice"
            elif not voices:
                why = "no speech or no diarisation"
            elif np.all(np.isnan(moving[i])):
                why = "mouth too small or too still to read"
            else:
                why = "mouth movement does not single out a voice"
            decisions.append(FaceSpeaker(t.id, s if sure else None, conf, round(seen, 1), why))
            m = moving[i]
            if sure:
                on = uniform_filter1d(voices[s].astype(float), 3, mode="nearest")     # type: ignore[index]
                talking[t.id] = np.where(np.isnan(m), 0.8 * on, 0.75 * on + 0.25 * np.nan_to_num(m) * anyone)
            else:
                talking[t.id] = np.where(anyone, m, np.where(np.isnan(m), np.nan, 0.0))
    decisions.sort(key=lambda d: d.track_id)
    return decisions, talking


def _together(tracks: Sequence[FaceTrack], a: Sequence[int], b: Sequence[int]) -> bool:
    return any(min(tracks[i].end, tracks[j].end) - max(tracks[i].start, tracks[j].start) > 0.3 for i in a for j in b)


def turns_from_words(words: Sequence[object], gap_s: float = 0.5) -> list[Turn]:
    """Turns from labelled words, for a transcript that came with speakers."""
    out: list[Turn] = []
    for w in words:
        s, a, b = w.speaker, w.start, w.end               # type: ignore[attr-defined]
        if s is None:
            continue
        if out and out[-1][2] == s and a - out[-1][1] < gap_s:
            out[-1] = (out[-1][0], b, s)
        else:
            out.append((a, b, s))
    return out
