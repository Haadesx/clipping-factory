"""Load fixture truth files. Standard library only, no clipfactory import."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

TRUTH_DIR = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "longform"
MEDIA_DIR = Path(os.environ.get("CLIPFACTORY_MEDIA", "build/media/longform"))


@dataclass(frozen=True)
class Moment:
    id: str
    start: float
    end: float
    kind: str
    strength: int
    why: str
    hook_start: float
    payoff_end: float | None
    context_risk: bool
    decoy: bool
    context_from: float | None = None      # a fair clip has to start at or before this time
    clear_end: float | None = None         # a fair clip has to run at least to this time

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class Truth:
    id: str
    title: str
    niche: str
    split: str                             # dev = tune on it; holdout = only report on it
    duration_s: float
    media: str
    moments: list[Moment]
    raw: dict = field(repr=False)

    @property
    def wanted(self) -> list[Moment]:
        return [m for m in self.moments if not m.decoy]

    @property
    def decoys(self) -> list[Moment]:
        return [m for m in self.moments if m.decoy]

    @property
    def words(self) -> list[tuple[str, float, float, str]]:
        return [tuple(w) for w in self.raw["words"]]

    @property
    def turns(self) -> list[dict]:
        return self.raw["turns"]

    @property
    def scene_cuts(self) -> list[dict]:
        return self.raw["scene_cuts"]

    def media_path(self, media_dir: str | Path | None = None) -> Path:
        return Path(media_dir or MEDIA_DIR) / self.media

    def transcript(self) -> dict:
        """A dict shaped like ``clipfactory.core.models.Transcript`` (one segment per turn, true words)."""
        segs = []
        by_turn: dict[int, list] = {i: [] for i in range(len(self.turns))}
        i = 0
        for w, a, b, sp in self.words:                      # words are stored in turn order
            while not (self.turns[i]["speaker"] == sp and self.turns[i]["start"] - 0.002 <= a <= self.turns[i]["end"] + 0.002):
                i += 1
            by_turn[i].append({"text": w, "start": a, "end": b, "prob": 1.0, "speaker": sp})
        for i, t in enumerate(self.turns):
            segs.append({"id": i, "start": t["start"], "end": t["end"], "text": t["text"], "speaker": t["speaker"], "words": by_turn[i]})
        return {"source_id": self.id, "engine": "fixture-truth", "language": "en", "segments": segs,
                "speakers": [s["id"] for s in self.raw["speakers"]]}


def load(path_or_id: str | Path) -> Truth:
    p = Path(path_or_id)
    if p.suffix != ".json":
        p = TRUTH_DIR / f"{path_or_id}.truth.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    if d.get("schema") != "longform-truth/1":
        raise ValueError(f"{p}: unknown truth schema {d.get('schema')!r}")
    keys = Moment.__dataclass_fields__
    ms = [Moment(**{k: v for k, v in m.items() if k in keys}) for m in d["moments"]]
    return Truth(d["id"], d["title"], d["niche"], d["split"], d["duration_s"], d["media"], ms, d)


def load_all(directory: str | Path | None = None, split: str | None = None) -> list[Truth]:
    ts = [load(p) for p in sorted(Path(directory or TRUTH_DIR).glob("*.truth.json"))]
    return [t for t in ts if split in (None, t.split)]
