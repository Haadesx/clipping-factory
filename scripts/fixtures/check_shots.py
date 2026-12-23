#!/usr/bin/env python3
"""Are cuts, shot kinds and webcam windows right on the long fixtures? Needs clipfactory and the face model.

    python scripts/fixtures/check_shots.py [--split dev|holdout] [--seconds N] [--media DIR] [id ...]

Tune on dev only. Shot accuracy is the share of the video whose kind is right; a cut counts when one is found
within 0.05 s; the window score is the overlap (IoU) with the drawn window, borders included.
"""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from loader import MEDIA_DIR, Truth, load_all

from clipfactory.core.models import Analysis, Source
from clipfactory.media.analyse import analyse_detailed
from clipfactory.media.probe import probe, source_facts


def true_shots(t: Truth, end: float) -> list[tuple[float, float, str]]:
    kind = t.raw["layout"]["kind"]
    if kind.startswith("gameplay"):
        return [(0.0, end, "gameplay_facecam")]
    if kind == "screen_with_inset":
        return [(0.0, end, "screen_share")]
    name = {"wide": "two_shot", "speaker_full": "talking_head"}
    marks = [(0.0, "wide" if kind.startswith("two_shot") else "slide"), *((c["t"], c["to"]) for c in t.scene_cuts if c["kind"] == "camera" and c["t"] < end)]
    ends = [a for a, _ in marks[1:]] + [end]
    return [(a, b, name.get(to) or ("talking_head" if to.startswith("close") else "screen_share")) for (a, to), b in zip(marks, ends, strict=True)]


def overlap(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    both = max(0.0, w) * max(0.0, h)
    return both / (a[2] * a[3] + b[2] * b[3] - both)


def score(t: Truth, a: Analysis, end: float) -> dict[str, Any]:
    shots = true_shots(t, end)
    grid = [i * 0.1 for i in range(int(end * 10))]
    said = [next((s.kind for s in a.shots if s.start <= x < s.end), None) for x in grid]
    want = [next(k for s, e, k in shots if s <= x < e) for x in grid]
    each = []                                            # a shot is right when most of it is
    for s, e, _ in shots:
        mine = [p == q for x, p, q in zip(grid, said, want, strict=True) if s <= x < e]
        each.append(sum(mine) > len(mine) / 2)
    cuts = [c for c in t.scene_cuts if c["t"] < end]
    near = [(c, next((k for k in a.cuts if abs(k.t - c["t"]) < 0.05), None)) for c in cuts]
    found = [(c, k) for c, k in near if k]
    box = t.raw["layout"].get("speaker_box")
    cams = [r for r in a.regions if r.kind == "facecam"]
    ious = [overlap((r.box.x, r.box.y, r.box.w, r.box.h), tuple(box)) for r in cams] if box else []
    with_cam = [x for x, k in zip(grid, want, strict=True) if box and k in ("gameplay_facecam", "screen_share")]
    covered = sum(any(r.start <= x < r.end for r in cams) for x in with_cam)
    false_cam = sum(any(r.start <= x < r.end for r in cams) for x in grid) - covered
    return {"id": t.id, "seconds": round(end, 1), "shot_time": sum(p == q for p, q in zip(said, want, strict=True)) / len(grid), "shots": (sum(each), len(each)),
            "cuts_found": (len(found), len(cuts)), "cuts_false": len(a.cuts) - len(found), "cut_kinds": (sum(c["kind"] == k.kind for c, k in found), len(found)),
            "window_iou": min(ious) if ious else None, "window_time": covered / len(with_cam) if with_cam else None, "window_false_s": false_cam / 10}


def measure(t: Truth, media: Path, work: Path, seconds: float | None = None, models: Path | None = None) -> dict[str, Any]:
    path = t.media_path(media)
    if seconds:
        path = work / f"{t.id}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(t.media_path(media)), "-t", str(seconds), "-c", "copy", str(path)], check=True, timeout=120)
    info = probe(path)
    src = Source(id=t.id, path=str(path), title=t.title, creator_id="self", acquisition_method="self_made", sha256=hashlib.sha256(t.id.encode()).hexdigest(), **source_facts(info))
    cfg = {"threads": 2, "work_dir": work, "analyse": {"diarize": False}} | ({"models_dir": models} if models else {})
    began = time.monotonic()
    a, _ = analyse_detailed(src, cfg)
    return score(t, a, min(info.duration_s, t.duration_s)) | {"wall_s": round(time.monotonic() - began, 1)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--split", choices=["dev", "holdout"], default="dev")
    ap.add_argument("--seconds", type=float)
    ap.add_argument("--media", type=Path, default=MEDIA_DIR)
    a = ap.parse_args()
    for t in load_all():
        if t.id in a.ids or (not a.ids and t.split == a.split):
            with tempfile.TemporaryDirectory() as d:
                print(measure(t, a.media, Path(d), a.seconds), flush=True)


if __name__ == "__main__":
    main()
