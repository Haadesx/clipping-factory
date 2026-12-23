#!/usr/bin/env python3
"""Score ranked clip candidates against fixture truth. Standard library only.

    python scripts/fixtures/evaluate.py predictions.json        # {"video_id": [{"start":..,"end":..}, ...best first]}
    python scripts/fixtures/evaluate.py --baselines [--media DIR]

Definitions (k is per video):
  match            best unused wanted moment with temporal IoU >= 0.5, taken greedily in rank order
  precision@k      matches in the top k / k                (missing candidates count as misses)
  recall@k         matched wanted moments / wanted moments
  ndcg@k           gain 2^strength - 1 for a match, 0 otherwise, against the ideal order
  start_err/end_err  median absolute seconds between a matched clip and hook_start / payoff_end
  payoff_kept      share of matches that run to payoff_end (0.25 s tolerance)
  decoy_rate@k     share of returned top-k clips whose best overlap is a decoy: IoU >= 0.5 with it, or the clip
                   covers >= 50% of the decoy, and it matched no wanted moment
  context_rate@k   share of returned top-k clips that would mislead or confuse: they contain >= 50% of a moment that
                   needs context and leave that context out (start after ``context_from`` or stop before ``clear_end``)
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from loader import Moment, Truth, load_all  # noqa: E402

IOU = 0.5


def span(c) -> tuple[float, float]:
    """Accepts dicts, (start, end) pairs, or any object with start/end (such as a Candidate)."""
    if isinstance(c, Mapping):
        a, b = c["start"], c["end"]
    elif isinstance(c, Sequence):
        a, b = c[0], c[1]
    else:
        a, b = c.start, c.end
    if not b > a:
        raise ValueError(f"clip end must be after start: {a}, {b}")
    return float(a), float(b)


def overlap(a: tuple[float, float], b: tuple[float, float]) -> float:
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0]))


def iou(a: tuple[float, float], b: tuple[float, float]) -> float:
    o = overlap(a, b)
    return o / ((a[1] - a[0]) + (b[1] - b[0]) - o)


def _ms(m: Moment) -> tuple[float, float]:
    return m.start, m.end


def match(clips: list[tuple[float, float]], wanted: list[Moment], thr: float = IOU) -> list[Moment | None]:
    left, out = list(wanted), []
    for c in clips:
        best = max(left, key=lambda m: iou(c, _ms(m)), default=None)
        if best is not None and iou(c, _ms(best)) >= thr:
            left.remove(best)
            out.append(best)
        else:
            out.append(None)
    return out


def is_decoy(c, t: Truth) -> bool:
    return any(iou(c, _ms(m)) >= IOU or overlap(c, _ms(m)) >= 0.5 * m.duration for m in t.decoys)


def lacks_context(c, t: Truth) -> bool:
    for m in t.moments:
        if overlap(c, _ms(m)) < 0.5 * m.duration:
            continue
        if m.context_from is not None and c[0] > m.context_from + 0.5:
            return True
        if m.context_risk and m.clear_end is not None and c[1] < m.clear_end - 0.5:
            return True
    return False


def score_video(t: Truth, candidates: Iterable, k: int = 5) -> dict:
    clips = [span(c) for c in candidates][:k]
    got = match(clips, t.wanted)
    hits = [(c, m) for c, m in zip(clips, got, strict=True) if m]
    gain = [(2 ** m.strength - 1) if m else 0 for m in got]
    ideal = sorted(((2 ** m.strength - 1) for m in t.wanted), reverse=True)[:k]
    dcg = sum(g / math.log2(i + 2) for i, g in enumerate(gain))
    idcg = sum(g / math.log2(i + 2) for i, g in enumerate(ideal))
    n = len(clips)
    return {
        "video": t.id, "niche": t.niche, "k": k, "returned": n, "wanted": len(t.wanted), "matched": len(hits),
        "precision": len(hits) / k, "recall": len(hits) / len(t.wanted) if t.wanted else 0.0, "ndcg": dcg / idcg if idcg else 0.0,
        "decoy_rate": sum(m is None and is_decoy(c, t) for c, m in zip(clips, got, strict=True)) / n if n else 0.0,
        "context_rate": sum(lacks_context(c, t) for c in clips) / n if n else 0.0,
        "start_errs": [abs(c[0] - m.hook_start) for c, m in hits],
        "end_errs": [abs(c[1] - m.payoff_end) for c, m in hits],
        "payoff_kept": [c[1] >= m.payoff_end - 0.25 for c, m in hits],
        "matched_ids": [m.id if m else None for m in got],
    }


def summarise(rows: list[dict]) -> dict:
    """Macro average over videos; boundary errors are pooled over matches (None when nothing matched)."""
    if not rows:
        raise ValueError("nothing to summarise")
    out = {m: sum(r[m] for r in rows) / len(rows) for m in ("precision", "recall", "ndcg", "decoy_rate", "context_rate")}
    pool = lambda key: [x for r in rows for x in r[key]]  # noqa: E731
    s, e, p = pool("start_errs"), pool("end_errs"), pool("payoff_kept")
    out |= {"start_err_s": statistics.median(s) if s else None, "end_err_s": statistics.median(e) if e else None,
            "payoff_kept": sum(p) / len(p) if p else None, "matched": len(s), "wanted": sum(r["wanted"] for r in rows), "k": rows[0]["k"]}
    return out


def evaluate(predictions: Mapping[str, Iterable], truths: list[Truth] | None = None, k: int = 5) -> dict:
    """Videos missing from ``predictions`` score zero; unknown ids are an error."""
    truths = truths if truths is not None else load_all()
    unknown = set(predictions) - {t.id for t in truths}
    if unknown:
        raise KeyError(f"no truth for {sorted(unknown)}")
    rows = [score_video(t, predictions.get(t.id, []), k) for t in truths]
    return {"summary": summarise(rows), "videos": rows}


def table(results: Mapping[str, dict]) -> str:
    cols = ["precision", "recall", "ndcg", "decoy_rate", "context_rate", "start_err_s", "end_err_s", "payoff_kept"]
    f = lambda v: "   -  " if v is None else f"{v:6.2f}"  # noqa: E731
    lines = [f"{'selector':<18}" + "".join(f"{c:>14}" for c in cols)]
    for name, r in results.items():
        lines.append(f"{name:<18}" + "".join(f"{f(r[c]):>14}" for c in cols))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("predictions", nargs="?", type=Path)
    ap.add_argument("--baselines", action="store_true")
    ap.add_argument("--media", type=Path)
    ap.add_argument("-k", type=int, default=5)
    ap.add_argument("--split", choices=["dev", "holdout"])
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.baselines:
        import baselines
        res = baselines.run(load_all(split=a.split), k=a.k, media_dir=a.media)
        print(json.dumps(res, indent=1) if a.json else table(res))
        return 0
    if not a.predictions:
        ap.error("give a predictions file or --baselines")
    truths = load_all(split=a.split)
    preds = json.loads(a.predictions.read_text(encoding="utf-8"))
    if a.split:                                                 # a full predictions file may be scored on one split
        preds = {k: v for k, v in preds.items() if k in {t.id for t in truths} or k not in {t.id for t in load_all()}}
    r = evaluate(preds, truths, k=a.k)
    print(json.dumps(r, indent=1) if a.json else table({"summary": r["summary"], **{v["video"]: summarise([v]) for v in r["videos"]}}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
