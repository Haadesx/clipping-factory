"""What waits for a person, and what the person said about it.

An answer is about exact bytes and exact words. The approval row holds the reasons, the seconds it took and the hash of
the words that were on the screen. One ``review.decision`` event holds the same for every answer, with trims, because a
request for a revision has no approval row.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field, model_validator

from ..core.db import ConflictError, Store
from ..core.events import Events
from ..core.models import (
    Actor,
    Approval,
    Candidate,
    Clip,
    ClipState,
    EditPlan,
    M,
    PublishPackage,
    QAReport,
    RenderResult,
)
from .publications import package_hash

DECISION, TEXT = "review.decision", "review.text"
MAX_LONGER_S = 10.0


class ReviewError(ValueError):
    pass


class Reason(StrEnum):
    SELECTION = "selection"                              # not a moment worth watching
    FRAMING = "framing"
    CAPTIONS = "captions"
    CONTEXT = "context"                                  # misleading or unclear without what came before
    AUDIO = "audio"
    RIGHTS = "rights"
    TASTE = "taste"
    OTHER = "other"                                      # said in the note


class Trim(M):
    """Seconds of the finished clip to take off each end. Negative makes the clip longer."""
    head_s: float = Field(default=0.0, ge=-MAX_LONGER_S)
    tail_s: float = Field(default=0.0, ge=-MAX_LONGER_S)

    @model_validator(mode="after")
    def _something(self) -> Trim:
        if not self.head_s and not self.tail_s:
            raise ValueError("a trim of nothing")
        return self


class Answer(M):
    """One line of a batch. The hash is what the person was looking at."""
    clip_id: str
    render_sha256: str
    outcome: Literal["approve", "reject", "revise"]
    reasons: list[Reason] = Field(default_factory=list)
    note: str | None = None
    trim: Trim | None = None
    seconds: float | None = Field(default=None, ge=0)    # how long the person spent on this clip


@dataclass(frozen=True)
class Waiting:
    clip_id: str
    render_sha256: str
    path: str | None
    thumbnail: str | None
    seconds: float | None
    title: str | None
    text: str
    campaign_id: str | None
    qa: str | None
    qa_score: float | None
    qa_notes: list[str]
    risks: list[str]
    platforms: list[str]                                 # those with post text


@dataclass(frozen=True)
class Decided:
    ok: bool
    clip_id: str
    outcome: str
    state: str | None = None
    warnings: list[str] = field(default_factory=list)
    changes: dict[str, Any] | None = None                # for ``Factory.revise``
    error: str | None = None


def report_for(store: Store, clip: Clip) -> QAReport | None:
    """The newest quality report about the clip's present bytes. One about older bytes says nothing."""
    rows = store.list(QAReport, clip_id=clip.id, order="revision", desc=True)
    return next((r for r in rows if r.render_sha256 == clip.render_sha256), None)


def render_of(store: Store, clip: Clip) -> RenderResult | None:
    rows = store.list(RenderResult, sha256=clip.render_sha256, order="updated_at", desc=True) if clip.render_sha256 else []
    return rows[0] if rows else None


def queue(store: Store, *, limit: int = 50) -> list[Waiting]:
    """Oldest first, so nothing rots at the bottom."""
    out = []
    for clip in store.list(Clip, state=ClipState.AWAITING_APPROVAL, limit=limit):
        qa, render, cand = report_for(store, clip), render_of(store, clip), store.get(Candidate, clip.candidate_id)
        packages = store.list(PublishPackage, clip_id=clip.id)
        out.append(Waiting(
            clip_id=clip.id, render_sha256=clip.render_sha256 or "", path=render.path if render else None, thumbnail=render.thumbnail_path if render else None,
            seconds=render.duration_s if render else None, title=packages[0].title if packages else cand.title if cand else None,
            text=cand.transcript_text if cand else "", campaign_id=clip.campaign_id, qa=qa.verdict if qa else None, qa_score=qa.score if qa else None,
            qa_notes=[c.detail or c.name for c in qa.checks if c.status in ("fail", "warn")] if qa else ["not checked"],
            risks=list(cand.risk_flags) if cand else [], platforms=[p.platform for p in packages]))
    return out


def decide(store: Store, clip_id: str, outcome: str, *, actor: Actor, method: str, render_sha256: str, reasons: Sequence[str] = (),
           note: str | None = None, trim: Trim | None = None, seconds: float | None = None) -> Decided:
    """Record one answer. ``method`` is how the caller established who this is; an agent cannot answer at all."""
    answer = Answer(clip_id=clip_id, render_sha256=render_sha256, outcome=outcome, reasons=list(reasons), note=note, trim=trim, seconds=seconds)
    return _record(store, answer, actor, method)


def decide_many(store: Store, answers: Iterable[Answer], *, actor: Actor, method: str) -> list[Decided]:
    """Many answers in one go. Each clip is named with its own hash and gets its own rows; one bad line does not
    stop or undo the others. There is no "approve everything"."""
    rows, out = list(answers), []
    twice = {c for c, n in Counter(a.clip_id for a in rows).items() if n > 1}
    for a in rows:
        try:
            if a.clip_id in twice:
                raise ReviewError("this clip is in the list more than once")
            out.append(_record(store, a, actor, method))
        except (ReviewError, ConflictError, ValueError) as e:
            out.append(Decided(False, a.clip_id, a.outcome, error=str(e)))
    return out


def _record(store: Store, a: Answer, actor: Actor, method: str) -> Decided:
    if actor.kind != "human":
        raise ReviewError("only a person can answer for a clip")
    if a.outcome != "approve" and not a.reasons:
        raise ReviewError(f"say why: {', '.join(Reason)}")
    if a.outcome == "approve" and (a.trim or a.reasons):
        raise ReviewError("an approval is for the clip as it is; ask for a revision to change it")
    if a.trim and a.outcome != "revise":
        raise ReviewError("a trim belongs to a revision")
    warnings: list[str] = []
    changes: dict[str, Any] | None = None
    with store.tx():
        clip = store.get(Clip, a.clip_id)
        if clip is None:
            raise ReviewError(f"no clip {a.clip_id}")
        if clip.render_sha256 != a.render_sha256:
            raise ConflictError("the render changed after it was reviewed; look at the current one")
        packages = store.list(PublishPackage, clip_id=clip.id)
        approval: Approval | None = None
        seen = {p.platform: package_hash(p) for p in packages} if a.outcome == "approve" else {}
        if a.outcome == "revise":
            if clip.state not in (ClipState.AWAITING_APPROVAL, ClipState.RENDERED, ClipState.QA_FAILED):
                raise ConflictError(f"clip {clip.id} is {clip.state}; only a clip that is not approved yet can be sent back")
            if a.trim:
                changes = {"bounds": list(trimmed(store, clip, a.trim))}
            state = store.set_clip_state(clip.id, ClipState.PLANNED).state
        else:
            state = store.approve(clip.id, actor=actor, method=method, render_sha256=a.render_sha256, note=a.note, reasons=[r.value for r in a.reasons], seconds=a.seconds, text_hashes=seen,
                                  outcome="approved" if a.outcome == "approve" else "rejected").state
            approval = store.approval(clip.id)
        if a.outcome == "approve":
            qa = report_for(store, clip)
            if qa is None or qa.verdict != "pass":
                warnings.append(f"The quality check says {qa.verdict if qa else 'nothing yet'}, so the clip stays here until it passes.")
            if not packages:
                warnings.append("There is no post text yet. It needs its own approval later.")
        Events(store).emit(DECISION, clip.id, actor=actor.name, method=method, outcome=a.outcome, render_sha256=a.render_sha256,
                           approval_id=approval.id if approval else None, reasons=[r.value for r in a.reasons], note=a.note,
                           trim=a.trim.model_dump() if a.trim else None, seconds=a.seconds,
                           texts=seen, moved=_moved(store, clip, changes) if changes else None, candidate_id=clip.candidate_id)
    return Decided(True, clip.id, a.outcome, state.value, warnings, changes)


def codes(reasons: Sequence[str], text: str | None = None) -> tuple[list[Reason], str | None]:
    """Reasons in anybody's words as the codes we count, with the words themselves kept in the note."""
    known = {r.value for r in Reason}
    said = [r.strip() for r in reasons if r.strip()]
    free = [r for r in said if r.casefold() not in known]
    out = [Reason(r.casefold()) for r in said if r.casefold() in known] + ([Reason.OTHER] if free else [])
    return list(dict.fromkeys(out)), "; ".join([*free, *([text] if text else [])]) or None


def revised(store: Store, clip: Clip, old: Candidate, new: Candidate, *, actor: Actor, method: str, reasons: Sequence[Reason], note: str | None, seconds: float | None) -> None:
    """A person asked for another edit and said how, so there is nothing to choose any more. How far the edges moved is what trims teach."""
    if actor.kind != "human":
        raise ReviewError("only a person can answer for a clip")
    moves = [round(new.start - old.start, 3), round(new.end - old.end, 3)]
    Events(store).emit(DECISION, clip.id, actor=actor.name, method=method, outcome="revise", render_sha256=clip.render_sha256, approval_id=None, reasons=[r.value for r in reasons],
                       note=note, trim=None, seconds=seconds, texts={}, moved=moves if any(moves) else None, candidate_id=old.id)


def approve_text(store: Store, clip_id: str, platform: str, *, text_hash: str, actor: Actor, method: str, seconds: float | None = None) -> None:
    """For words written or changed after the clip itself was approved. ``text_hash`` is ``package_hash`` of what was shown."""
    if actor.kind != "human":
        raise ReviewError("only a person can approve the text")
    if not method.strip() or method == "unrecorded":
        raise ReviewError("say how the person was authenticated")
    with store.tx():
        package, approval = store.get(PublishPackage, clip_id, platform), store.approval(clip_id)
        if package is None:
            raise ReviewError(f"clip {clip_id} has no text for {platform}")
        if package_hash(package) != text_hash:
            raise ConflictError("the text changed after it was shown; read the current one")
        if approval is None or approval.outcome != "approved":
            raise ReviewError("approve the clip first")
        Events(store).emit(TEXT, clip_id, actor=actor.name, method=method, approval_id=approval.id, seconds=seconds, texts={platform: text_hash})


def text_approved(store: Store, package: PublishPackage, approval: Approval) -> bool:
    """Did a person see exactly these words, under the approval that counts now? The latest answer wins."""
    shown = approval.text_hashes.get(package.platform)
    for e in decisions(store, package.clip_id, texts=True):   # words approved on their own, after the clip; answers from before v2.1
        if e.get("approval_id") == approval.id and package.platform in e.get("texts", {}):
            shown = e["texts"][package.platform]
    return shown == package_hash(package)


def decisions(store: Store, clip_id: str | None = None, *, texts: bool = False) -> list[dict[str, Any]]:
    """Every answer in order, with ``clip_id`` and ``at``."""
    out, last, log = [], 0, Events(store)
    kinds = [DECISION, TEXT] if texts else [DECISION]
    while rows := log.tail(last, kinds=kinds, subject=clip_id):
        out += [{**e.data, "clip_id": e.subject, "at": e.at, "kind": e.kind} for e in rows]
        last = rows[-1].id
    return out


def summary(store: Store) -> dict[str, Any]:
    """What people say about our clips. The reasons are the to-do list for the editing and selection code."""
    rows = decisions(store)
    outcomes = Counter(r["outcome"] for r in rows)
    timed = [r["seconds"] for r in rows if r.get("seconds") is not None]
    return {"answers": len(rows), "outcomes": dict(outcomes), "approved_share": outcomes["approve"] / len(rows) if rows else None,
            "reasons": dict(Counter(x for r in rows for x in r.get("reasons", [])).most_common()), "review_minutes": sum(timed) / 60, "timed_answers": len(timed)}


# ---------------------------------------------------------------- trims
def source_time(plan: EditPlan, out_t: float) -> float:
    """The moment of the original that is on screen at ``out_t`` seconds into the clip."""
    at = 0.0
    for cut in plan.cuts:
        length = (cut.end - cut.start) / cut.speed
        if out_t <= at + length:
            return cut.start + max(0.0, out_t - at) * cut.speed
        at += length
    return plan.cuts[-1].end


def trimmed(store: Store, clip: Clip, trim: Trim) -> tuple[float, float]:
    """New bounds on the source clock. The hook and the pay-off cannot be cut into; that would be another clip."""
    plan, cand = store.get(EditPlan, clip.plan_id) if clip.plan_id else None, store.get(Candidate, clip.candidate_id)
    if plan is None or cand is None:
        raise ReviewError("the edit plan of this clip is not on record, so it cannot be trimmed")
    if trim.head_s + trim.tail_s >= plan.out_duration - 1:
        raise ReviewError("that trim leaves less than a second")
    start = source_time(plan, trim.head_s) if trim.head_s > 0 else max(0.0, plan.cuts[0].start + trim.head_s)
    end = source_time(plan, plan.out_duration - trim.tail_s) if trim.tail_s > 0 else plan.cuts[-1].end - trim.tail_s
    for name in ("hook", "payoff"):
        a, b = getattr(cand, f"{name}_start"), getattr(cand, f"{name}_end")
        if a is not None and (start > a + 0.05 or end < b - 0.05):
            raise ReviewError(f"that trim cuts into the {'opening line' if name == 'hook' else 'pay-off'}; reject the clip for selection instead")
    return round(start, 3), round(end, 3)


def _moved(store: Store, clip: Clip, changes: dict[str, Any]) -> list[float]:
    """How far a person moved the two edges of the moment, in seconds; plus is later."""
    cand = store.get(Candidate, clip.candidate_id)
    assert cand is not None
    return [round(changes["bounds"][0] - cand.start, 3), round(changes["bounds"][1] - cand.end, 3)]


def as_dicts(rows: Sequence[Any]) -> list[dict[str, Any]]:
    return [asdict(r) for r in rows]
