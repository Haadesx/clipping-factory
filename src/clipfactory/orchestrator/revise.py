"""Another edit of the same moment, asked for by the quality check or by a person.

A quality report that says "revise" names what to change (``Check.action``). ``repairs`` turns that into the same kind of
change a person gives to ``Factory.revise``. The factory tries at most ``MOST`` changed edits per round, never the same edit
twice, keeps every attempt on record, and ends on the best one. A person's revision opens a new round.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from clipfactory.core.db import Store
from clipfactory.core.ids import content_hash
from clipfactory.core.models import Candidate, Clip, QAReport, Transcript
from clipfactory.editing.tweaks import Tweaks

MOST = 2                                                 # changed edits by itself, after the first
FARTHEST_S = 12.0                                        # an edge that has to move farther makes another clip, and a person chooses clips
LOOK = ("style", "profile", "seed")                      # what a clip wants besides its moment
RANK = {"pass": 3, "human_review": 2, "revise": 1, "reject": 0}


def wants_of(store: Store, clip_id: str) -> dict[str, Any]:
    return {"style": "auto", "profile": "shorts", "seed": 0, "words": {}, "tweaks": {}, "round": 0} | (store.get_setting(f"clip:{clip_id}") or {})


def history(store: Store, clip_id: str) -> list[dict[str, Any]]:
    """Every edit of this clip that was judged, oldest first."""
    return store.get_setting(f"history:{clip_id}", [])


# ---------------------------------------------------------------- from a report to changes
def _step(now: Tweaks, a: Mapping[str, Any]) -> dict[str, Any] | None:
    """What one requested action changes in the tweaks; None when code cannot do it, or has already gone as far as it may."""
    do = a["do"]
    if do == "shift_captions" and "by_ms" in a:
        return {"caption_shift_ms": round(min(max(now.caption_shift_ms + a["by_ms"], -1500), 1500))}
    if do == "restyle" and now.caption_bed < 3:
        return {"caption_bed": now.caption_bed + 1}
    if do == "recaption" and "max_cps" in a and not now.calm:
        return {"calm": True}
    if do == "move_text" and a.get("group") == "caption" and "out_t" in a and now.caption_y < 0.15:   # off a face or a screen's lettering
        return {"caption_y": round(now.caption_y + 0.05, 3)}
    if do == "reframe" and not now.loose:
        return {"loose": True}
    if do == "rerender" and a.get("quality") == "higher" and now.quality < 6:
        return {"quality": min(now.quality + 3, 6)}
    span = (a.get("src_start"), a.get("src_end")) if do == "keep_words" else (a["cut_at_s"] - 0.2, a["cut_at_s"] + 0.2) if do == "rebound" and "cut_at_s" in a else (None, None)
    if None not in span and span[0] < span[1]:           # type: ignore[operator]
        return {"keep": [*now.keep, (round(max(0.0, span[0]), 3), round(span[1], 3))]}     # type: ignore[arg-type,type-var]
    return None


def repairs(report: QAReport, candidate: Candidate, wants: Mapping[str, Any]) -> tuple[dict[str, Any], str | None]:
    """(changes, why not). Only failed checks count, and a blocking one that code cannot repair makes the rest pointless."""
    from clipfactory.qa.limits import fix_action
    changes: dict[str, Any] = {}
    tweaks = Tweaks.model_validate(wants.get("tweaks") or {})
    for c in sorted((c for c in report.checks if c.status == "fail"), key=lambda c: not c.hard):
        a = fix_action(c) or {"do": "nothing"}
        edge = {k: a[f"{k}_s"] for k in ("start", "end") if a["do"] == "rebound" and a.get(f"{k}_s") is not None}
        if edge and all(abs(v - getattr(candidate, k)) <= FARTHEST_S for k, v in edge.items()):
            for k, v in edge.items():                    # two checks may want the same edge: the wider clip satisfies both
                changes[k] = v if k not in changes else (min if k == "start" else max)(v, changes[k])
        elif not edge and (new := _step(tweaks, a)) is not None:
            tweaks = Tweaks.model_validate(tweaks.model_dump() | new)
        elif c.hard:
            return {}, f"{c.name}: no automatic repair for this"
    if (plain := tweaks.plain()) != (wants.get("tweaks") or {}):
        changes["tweaks"] = plain
    changes = {k: round(v, 3) if isinstance(v, float) else v for k, v in changes.items()}
    return changes, None if changes else "nothing that can be repaired automatically"


# ---------------------------------------------------------------- applying changes
def moved(old: Candidate, changes: Mapping[str, Any], duration_s: float | None, transcript: Transcript | None = None) -> Candidate:
    """The candidate with new edges, opening line or title. Raises ``ValueError`` for edges outside the video."""
    new = old
    if {"start", "end"} & set(changes):
        a, b = float(changes.get("start", old.start)), float(changes.get("end", old.end))
        if not 0 <= a < b <= (duration_s or b):
            raise ValueError(f"{a:g} to {b:g} seconds is not a part of this video")
        data = old.model_dump() | {"start": a, "end": b}
        for part in ("hook", "payoff"):                  # a mark that no longer fits is dropped, not bent
            if data[f"{part}_start"] is not None and not a <= data[f"{part}_start"] < data[f"{part}_end"] <= b:
                data[f"{part}_start"] = data[f"{part}_end"] = None
        new = Candidate.model_validate(data)
        if transcript is not None:
            new = new.with_bounds(a, b, transcript)
    new = new.model_copy(update={k: str(changes[k]) for k in ("hook", "title") if k in changes})
    return old if new == old else new.model_copy(update={"id": "cand_" + content_hash([old.id, new.start, new.end, new.hook, new.title])[:16]})


def apply(store: Store, clip: Clip, changes: Mapping[str, Any], new: Candidate) -> tuple[Clip, dict[str, Any]]:
    """Put changes on record; the next edit follows them. The caller holds the transaction and checked who asks."""
    from .records import Provenance
    if new.id != clip.candidate_id:
        store.put(new)
        Provenance(store).add("candidate", f"{clip.use_id}/{new.id}", {"revised_from": clip.candidate_id, "start": new.start, "end": new.end}, clip.use_id)
        clip.candidate_id = new.id
        store.put(clip)
    wants = wants_of(store, clip.id)
    wants |= {k: changes[k] for k in LOOK if k in changes}
    wants["words"] = {**wants["words"], **changes.get("words", {})}
    if "tweaks" in changes:
        wants["tweaks"] = Tweaks.model_validate(changes["tweaks"]).plain()
    if "crop_side" in changes:
        wants["tweaks"] = Tweaks.model_validate(wants["tweaks"] | {"crop_side": changes["crop_side"]}).plain()
    store.set_setting(f"clip:{clip.id}", wants)
    return clip, wants


# ---------------------------------------------------------------- attempts of one round
def edit_key(wants: Mapping[str, Any], candidate_id: str) -> str:
    return content_hash([candidate_id, {k: wants.get(k) for k in (*LOOK, "words", "tweaks")}])[:16]


def note(store: Store, clip_id: str, wants: Mapping[str, Any], candidate_id: str, **facts: Any) -> list[dict[str, Any]]:
    """Keep one judged edit, and give back this round's. Judging the same edit again replaces its line."""
    rows, key = history(store, clip_id), edit_key(wants, candidate_id)
    row = {"key": key, "round": wants.get("round", 0), "candidate_id": candidate_id, "wants": dict(wants), "at": round(store.clock(), 1), **facts}
    old = next((i for i, r in enumerate(rows) if r["key"] == key and r["round"] == row["round"]), None)
    if old is None:
        rows.append(row)
    else:
        rows[old] = {k: rows[old][k] for k in ("changes", "by") if k in rows[old]} | row
    store.set_setting(f"history:{clip_id}", rows)
    return [r for r in rows if r["round"] == row["round"]]


def best(rows: Sequence[Mapping[str, Any]]) -> Mapping[str, Any]:
    """The better verdict, then the higher score, then the earlier and so less changed edit."""
    return max(enumerate(rows), key=lambda r: (RANK.get(r[1]["verdict"], -1), r[1]["score"], -r[0]))[1]
