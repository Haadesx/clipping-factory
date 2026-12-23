"""Places every script item on one clock, mixes the audio, and writes the ground truth."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import sounds
from .script import Script
from .tts import SR, Kokoro
from .voice import render

VOICE_F0 = {"f": 235.0, "m": 150.0}
ROOM_DB = {"podcast_cuts": -62, "podcast_wide": -56, "talk_slides": -54, "talk_screen": -58, "game_runner": -55, "game_orbit": -55}


@dataclass
class Timeline:
    duration: float = 0.0
    utterances: list[dict] = field(default_factory=list)      # speaker, start, end, text, words, gain
    events: list[dict] = field(default_factory=list)          # visual events: {t, kind, ...}
    sounds: list[dict] = field(default_factory=list)          # laughter, crowd, sfx with times
    moments: list[dict] = field(default_factory=list)
    marks: dict[str, float] = field(default_factory=dict)
    stems: dict[str, np.ndarray] = field(default_factory=dict)  # per speaker, for lip-sync
    fx: np.ndarray | None = None


def _add(buf: np.ndarray, x: np.ndarray, t: float) -> None:
    i = int(round(t * SR))
    x = x[: max(0, len(buf) - i)]
    buf[i:i + len(x)] += x


def assemble(s: Script, k: Kokoro, seed: int = 7) -> Timeline:
    rng = np.random.default_rng([seed, *s.id.encode()])
    tl = Timeline()
    placed: list[tuple[str, np.ndarray, float]] = []           # (stem, audio, t)
    cur, last = 0.8, None
    open_m: dict[str, dict] = {}
    by_id: dict[str, dict] = {}
    pend_start: list[str] = []
    pend_hook = pend_pay = None
    pend_clear: list[str] = []
    pend_mark: list[str] = []
    spoke: dict[str, float] = {}                                # when each voice last stopped: nobody talks over themself
    top = None                                                  # innermost open moment

    def touch(t0: float, t1: float) -> None:
        for mid in pend_start:
            by_id[mid]["start"] = t0
        pend_start.clear()
        for m in open_m.values():
            m["end"] = max(m.get("end", 0.0), t1)

    for it in s.items:
        if it.type == "marker":
            if it.action == "start":
                mid = it.args[0]
                m = {"id": mid, "kind": it.opts["kind"], "strength": int(it.opts["strength"]), "why": it.text,
                     "decoy": "decoy" in it.args, "context_risk": "context_risk" in it.args,
                     "context_from": it.opts.get("context_from")}
                by_id[mid] = open_m[mid] = m
                tl.moments.append(m)
                pend_start.append(mid)
                top = mid
            elif it.action == "end":
                open_m.pop(it.args[0])
            elif it.action == "hook":
                pend_hook = top
            elif it.action == "payoff":
                pend_pay = top
            elif it.action == "clear":
                pend_clear.append(it.args[0])
            else:
                pend_mark.append(it.args[0])
            continue
        if it.type == "say":
            audio, words = render(k, s, it)
            gap = it.num("gap", 0.45 if it.speaker == last else 0.42)
            if "gap" not in it.opts:
                gap += float(rng.uniform(-0.07, 0.12))
            t0 = max(0.0, cur + gap, spoke.get(it.speaker, 0.0) + 0.12)
            t1 = t0 + words[-1][2]
            spoke[it.speaker] = t1
            for mk in pend_mark:
                tl.marks[mk] = t0
            pend_mark.clear()
            touch(t0, t1)
            if pend_hook:
                by_id[pend_hook]["hook_start"] = t0
                pend_hook = None
            if pend_pay:
                by_id[pend_pay]["payoff_end"] = t1
                pend_pay = None
            for mid in pend_clear:
                by_id[mid]["clear_end"] = t1
            pend_clear.clear()
            tl.utterances.append({"speaker": it.speaker, "start": t0, "end": t1, "text": it.text, "gain_db": it.num("gain", 0),
                                  "words": [[w, a + t0, b + t0] for w, a, b in words]})
            placed.append((it.speaker, audio, t0))
            cur, last = max(cur, t1), it.speaker
            continue
        # actions
        a = it.action
        if a == "pause":
            cur += float(it.args[0])
        elif a in ("laugh", "crowd", "sfx"):
            dur, t0 = it.num("dur", 1.0), max(0.0, cur + it.num("gap", 0.0))
            if a == "laugh":
                sp = s.speakers[it.opts["who"]]
                t0 = max(t0, spoke.get(sp.id, 0.0))
                spoke[sp.id] = t0 + dur
                x, stem, label = sounds.laugh(dur, rng, VOICE_F0[sp.voice[1]] * rng.uniform(0.93, 1.07)), sp.id, "laugh"
                if sp.offscreen:
                    x = sounds.bp(x, 220, 5200).astype(np.float32)
            elif a == "crowd":
                label = it.opts.get("kind", "murmur")
                x, stem = sounds.crowd(dur, rng, label), "_fx"
                label = "crowd_" + label
            else:
                label = it.opts["kind"]
                x, stem = sounds.sfx(label, dur, rng), "_fx"
            placed.append((stem, x * sounds.db(it.num("gain", 0)), t0))
            tl.sounds.append({"label": label, "speaker": it.opts.get("who"), "start": t0, "end": t0 + dur})
            touch(t0, t0 + dur)
            cur = max(cur, t0 + dur)
        elif a == "term":
            mode = it.args[0]
            d = 0.35 + len(it.text) / 24 if mode == "type" else 0.25
            tl.events.append({"t": cur, "kind": "term", "mode": mode, "text": it.text, "dur": d})
            cur += d
        else:
            tl.events.append({"t": cur, "kind": a, "args": it.args, "opts": it.opts})

    tl.duration = np.ceil((cur + 1.2) * 30) / 30
    n = int(tl.duration * SR)
    for sp in s.speakers:
        tl.stems[sp] = np.zeros(n, np.float32)
    tl.fx = np.zeros(n, np.float32)
    for stem, x, t in placed:
        _add(tl.fx if stem == "_fx" else tl.stems[stem], x, t)
    for m in tl.moments:
        m.setdefault("hook_start", m["start"])
        m.setdefault("payoff_end", None if m["decoy"] else m["end"])
        cf = m["context_from"]
        if cf is not None:
            m["context_from"] = tl.marks[cf] if cf in tl.marks else by_id[cf]["start"]
    return tl


def mix(s: Script, tl: Timeline, extra: np.ndarray | None = None, seed: int = 7) -> np.ndarray:
    """Final mono mix: stems, effects, optional game bed, room tone, gentle room reverb, limiter."""
    rng = np.random.default_rng([seed + 1, *s.id.encode()])
    y = sum(tl.stems.values()) + tl.fx
    if s.scene in ("talk_slides", "podcast_wide"):
        y = sounds.reverb(y, rng, 0.45, 0.16)
    if extra is not None:
        y = y + extra[: len(y)]
    n = len(y)
    room = np.tile(sounds.norm(sounds.pink(SR * 20, rng), ROOM_DB[s.scene]), n // (SR * 20) + 1)[:n]
    hum = np.sin(2 * np.pi * 100 * np.arange(n) / SR) * sounds.db(ROOM_DB[s.scene] - 8)
    y = y + room + hum
    lim = 0.89
    a = np.abs(y)
    over = a > 0.6                                            # soft knee above -4.4 dBFS
    y = np.where(over, np.sign(y) * (0.6 + (lim - 0.6) * np.tanh((a - 0.6) / (lim - 0.6))), y)
    return y.astype(np.float32)


def truth(s: Script, tl: Timeline, cuts: list[dict], layout: dict, media: str) -> dict:
    r = lambda v: None if v is None else round(float(v), 3)  # noqa: E731
    return {
        "schema": "longform-truth/1",
        "id": s.id, "title": s.title, "niche": s.niche, "split": s.split, "media": media,
        "duration_s": r(tl.duration), "fps": 30, "width": 1920, "height": 1080, "language": "en",
        "timing_precision": {
            "word_s": 0.03,
            "method": "phoneme durations output by the speech model itself (25 ms grid, 50 ms lead removed); word edges next to a "
                      "pause are snapped to the audible edge (5 ms)",
            "note": "Placement on the timeline is sample exact. Edges between words spoken without a pause are a convention: "
                    "speech runs together there, so allow about 30 ms, and up to 60 ms at worst.",
        },
        "speakers": [{"id": p.id, "name": p.name, "voice": p.voice, "on_camera": not p.offscreen} for p in s.speakers.values()],
        "turns": [{"speaker": u["speaker"], "start": r(u["start"]), "end": r(u["end"]), "text": u["text"]} for u in tl.utterances],
        "words": [[w, r(a), r(b), u["speaker"]] for u in tl.utterances for w, a, b in u["words"]],
        "sounds": [{**x, "start": r(x["start"]), "end": r(x["end"])} for x in tl.sounds],
        "scene_cuts": cuts, "layout": layout,
        "moments": [{**{k: v for k, v in m.items()}, "start": r(m["start"]), "end": r(m["end"]),
                     "hook_start": r(m["hook_start"]), "payoff_end": r(m["payoff_end"]),
                     "context_from": r(m["context_from"]), "clear_end": r(m.get("clear_end"))} for m in tl.moments],
    }
