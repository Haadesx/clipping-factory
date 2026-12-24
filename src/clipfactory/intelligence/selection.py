"""``select(transcript, analysis, source, cfg, llm, k)``: the moments of one recording worth cutting, best first.

Three selectors, one shape (``stages.select.selector``):

deterministic  word lists, pauses and loudness (signals.py). Needs no model.
single_llm     a model reads numbered sentences and points at moments; its own strength and order rank them.
hybrid         the same picks plus a few found by code; a model compares pairs in both orders; places are fused.

A model never gives a time and never the last word: numbers become seconds in edges.py, and the vetoes sit outside the
score. Without a usable model answer the deterministic path runs and ``Candidate.degraded`` says what was missing.
A score is a place in this recording's list. It says nothing about views.
"""
from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..core.ids import content_hash
from ..core.models import Analysis, Candidate, ScorePart, Source, Transcript, Usage
from ..providers.base import NoProvider, TaskInputError
from ..providers.schemas import Comparison, Pick, Picks
from . import signals as sg
from .config import STAGE, SelectConfig
from .edges import snap
from .rank import Vote, fuse, pairs, places, strengths
from .sentences import Sentence, Window, cosine, numbered, split, windows

if TYPE_CHECKING:
    from ..providers.llm import LLM

log = logging.getLogger(__name__)
BEFORE, AFTER = 3, 5                                     # sentences around a clip that the judge may read


@dataclass
class Draft:
    """A candidate while it still consists of sentence numbers."""
    first: int
    last: int
    payoff: int
    pick: Pick | None = None
    place: tuple[int, int] = (0, 0)                      # window, place in that window's answer
    seen: int = 1                                        # windows that found it
    reading: sg.Reading = field(default_factory=sg.Reading)
    quality: float | None = None                         # weighted mean of the signals
    problems: list[str] = field(default_factory=list)    # one entry for each comparison that named one
    asked: int = 0
    ranks: dict[str, int] = field(default_factory=dict)
    score: float = 0.0
    vetoes: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    model: str | None = None

    @property
    def span(self) -> tuple[int, int]:
        return self.first, self.last


@dataclass
class Selection:
    """Everything the stage found out. ``chosen`` is what ``select`` returns."""
    chosen: list[Candidate]
    others: list[Candidate]                              # good enough to look at, not chosen
    vetoed: list[Candidate]
    selector: str
    degraded: list[str]
    usage: list[Usage]
    windows: int = 0
    empty_windows: int = 0
    failed_windows: int = 0
    comparisons_asked: int = 0
    comparisons: int = 0                                 # answered
    judged: list[tuple[tuple[float, float], tuple[float, float], float]] = field(default_factory=list)   # clip, clip, share of the win for the first
    order_flips: int = 0                                 # pairs whose winner changed with the order
    notes: list[str] = field(default_factory=list)


def select(transcript: Transcript, analysis: Analysis | None, source: Source, cfg: Any = None, llm: LLM | None = None, k: int = 3) -> list[Candidate]:
    return select_detailed(transcript, analysis, source, cfg, llm, k).chosen


def fingerprints(cfg: Any, llm: LLM | None) -> str | None:
    """The ``model`` part of this stage's key."""
    c = SelectConfig.of(cfg)
    if llm is None or c.selector == "deterministic":
        return None
    return content_hash([llm.fingerprint(t) for t in (("select_moments",) if c.selector == "single_llm" else ("select_moments", "compare_moments"))])


# ---------------------------------------------------------------------- reading by code
def quality(reading: sg.Reading, c: SelectConfig) -> float | None:
    """Weighted mean over what could be measured. A missing signal takes its weight out instead of counting as zero."""
    known = [(v, c.weight(n)) for n, v in reading.values.items() if v is not None and c.weight(n) > 0]
    total = sum(w for _, w in known)
    return sum(v * w for v, w in known) / total if total else None


class Pool:
    """Every stretch of whole sentences with an allowed length, read once so that relative signals have a scale."""

    def __init__(self, ss: Sequence[Sentence], analysis: Analysis | None, niche: str | None, c: SelectConfig, also: Sequence[tuple[int, int]] = ()) -> None:
        self.ss, self.c = ss, c
        s = sg.Signals(ss, analysis, niche, preferred_s=c.preferred_s)
        spans = [(i, j) for i in range(len(ss)) for j in range(i, len(ss)) if c.min_s <= ss[j].end - ss[i].start <= c.max_s]
        self.readings = {span: s.read(sg.Span(*span)) for span in dict.fromkeys([*spans, *also])}
        self.allowed = set(spans)
        sg.as_ranks(list(self.readings.values()))

    def best(self, n: int, taken: Sequence[Draft] = (), inside: Sequence[tuple[int, int]] | None = None) -> list[Draft]:
        """The ``n`` best stretches that share no more than a little with each other or with ``taken``."""
        scored = sorted(((q, span) for span in self.allowed if (q := quality(self.readings[span], self.c)) is not None),
                        key=lambda x: (-x[0], x[1]))
        out: list[Draft] = []
        for q, span in scored:
            if len(out) == n:
                break
            if inside is not None and not any(a <= span[0] and span[1] <= b for a, b in inside):
                continue
            if all(shared(self.ss, span, d.span) <= 0.2 for d in [*taken, *out]):
                out.append(Draft(*span, payoff=span[1], reading=self.readings[span], quality=q))
        return out


def shared(ss: Sequence[Sentence], a: tuple[int, int], b: tuple[int, int]) -> float:
    """Seconds in common, as a share of the shorter stretch."""
    x, y = (ss[a[0]].start, ss[a[1]].end), (ss[b[0]].start, ss[b[1]].end)
    return max(0.0, min(x[1], y[1]) - max(x[0], y[0])) / min(x[1] - x[0], y[1] - y[0])


# ---------------------------------------------------------------------- asking a model
def window_calls(ss: Sequence[Sentence], analysis: Analysis | None, source: Source, c: SelectConfig) -> tuple[list[Window], list[dict[str, Any]]]:
    ws = windows(ss, max_sentences=c.window_sentences, max_s=c.window_s, overlap_s=c.overlap_s)
    out = []
    for w in ws:
        last = w.sentences[-1].sid
        out.append({"source_title": source.title, "niche": source.niche, "sentence_ids": [s.sid for s in w.sentences],
                    "lines": numbered(w.sentences, analysis, ss[last + 1] if last + 1 < len(ss) else None),
                    "min_s": c.min_s, "max_s": c.max_s, "max_items": c.picks_per_window})
    return ws, out


def _ask(llm: LLM, task: str, variables: Sequence[dict[str, Any]]) -> list[tuple[Any, Usage] | Exception]:
    from ..providers.llm import Call
    answers = llm.complete_many([Call(task, v) for v in variables])
    for a in answers:
        if isinstance(a, Exception) and not isinstance(a, (NoProvider, TaskInputError)):
            raise a
    return answers


def _drafts(ws: Sequence[Window], answers: Sequence[tuple[Picks, Usage] | Exception], ss: Sequence[Sentence], c: SelectConfig) -> list[Draft]:
    """Picks of all windows, with a moment that two windows found kept once."""
    raw: list[Draft] = []
    for w, a in zip(ws, answers, strict=True):
        if isinstance(a, Exception):
            continue
        for n, p in enumerate(a[0].picks, 1):
            d = Draft(p.hook_sid, p.end_sid, p.payoff_sid, pick=p, place=(w.index, n), flags=list(p.flags), model=a[1].model)
            if ss[d.last].end - ss[d.first].start > c.max_s and ss[d.payoff].end - ss[d.first].start <= c.max_s:
                d.last = d.payoff                        # too long, but not up to the payoff: drop what follows it
            raw.append(d)
    out: list[Draft] = []
    for d in sorted(raw, key=_order):
        twin = next((o for o in out if shared(ss, o.span, d.span) >= 0.5), None)
        if twin is None:
            out.append(d)
        elif twin.place[0] != d.place[0]:
            twin.seen += 1
            for f in d.flags:
                if f not in twin.flags:
                    twin.flags.append(f)
    return out


def _order(d: Draft) -> tuple[int, int, int]:
    assert d.pick
    return -d.pick.strength, d.place[1], d.first


def _text(ss: Sequence[Sentence], a: int, b: int) -> str:
    return "\n".join((f"{s.speaker}: " if s.speaker else "") + s.text for s in ss[max(0, a):b + 1])


def compare_calls(ss: Sequence[Sentence], drafts: Sequence[Draft], niche: str | None, each: int) -> tuple[list[tuple[int, int]], list[dict[str, Any]]]:
    """Each pair twice, the second time with the order swapped, so a taste for the first answer cancels out."""
    asked, out = [], []
    for i, j in pairs(len(drafts), each):
        for a, b in ((i, j), (j, i)):
            v: dict[str, Any] = {"niche": niche}
            for name, d in (("a", drafts[a]), ("b", drafts[b])):
                v |= {f"before_{name}": _text(ss, d.first - BEFORE, d.first - 1), f"clip_{name}": _text(ss, *d.span),
                      f"after_{name}": _text(ss, d.last + 1, d.last + AFTER)}
            asked.append((a, b))
            out.append(v)
    return asked, out


def _judge(sel: Selection, llm: LLM, ss: Sequence[Sentence], drafts: list[Draft], niche: str | None, c: SelectConfig) -> list[int] | None:
    """Places by pairwise judgement, or None when too few answers came back to order anything."""
    asked, calls = compare_calls(ss, drafts, niche, c.pairs_each)
    votes: list[Vote] = []
    for (a, b), answer in zip(asked, _ask(llm, "compare_moments", calls), strict=True):
        if isinstance(answer, Exception):
            continue
        r: Comparison = answer[0]
        sel.usage.append(answer[1])
        votes.append(Vote(a, b, {"A": 1.0, "B": 0.0, "tie": 0.5}[r.winner]))
        for d, problem in ((drafts[a], r.problem_a), (drafts[b], r.problem_b)):
            d.asked += 1
            if problem != "none":
                d.problems.append(problem)
    sel.comparisons_asked, sel.comparisons = len(calls), len(votes)
    seconds = [(ss[d.first].start, ss[d.last].end) for d in drafts]
    sel.judged = [(seconds[v.a], seconds[v.b], v.share) for v in votes]
    by_pair = {(v.a, v.b): v.share for v in votes}
    sel.order_flips = sum(1 for (a, b), x in by_pair.items() if a < b and (y := by_pair.get((b, a))) is not None and x == y != 0.5)
    if len(votes) < max(2, len(calls) // 2):
        sel.degraded.append(f"pairwise judge: {len(votes)} of {len(calls)} comparisons answered, so its order is not used")
        return None
    return places(strengths(len(drafts), votes))


# ---------------------------------------------------------------------- vetoes and spread
def _veto(d: Draft, ss: Sequence[Sentence], c: SelectConfig) -> None:
    length = ss[d.last].end - ss[d.first].start
    if length < c.min_s:
        d.vetoes.append(f"too_short: {length:.0f} s, the least is {c.min_s:g}")
    if length > c.max_s:
        d.vetoes.append(f"too_long: {length:.0f} s, the most is {c.max_s:g}")
    if d.pick and d.pick.needs_context == "earlier":
        d.vetoes.append("needs_context: the model says it rests on something said before it")
    if d.pick and d.pick.needs_context == "later":
        d.vetoes.append("context_risk: the model says a later line corrects it or changes its meaning")
    for name in dict.fromkeys(d.problems):
        if name != "no_payoff" and d.problems.count(name) >= max(2, 0.6 * d.asked):
            d.vetoes.append(f"{ {'needs_earlier': 'needs_context', 'misleading_alone': 'context_risk'}.get(name, name)}: "
                            f"named in {d.problems.count(name)} of {d.asked} comparisons")
    for name in sg.text_risks(" ".join(s.text for s in ss[d.first:d.last + 1])):
        if name not in d.flags:
            d.flags.append(name)
    for name in ("advert", "accuses_private_person"):
        if name in d.flags and not any(v.startswith(name) for v in d.vetoes):
            d.vetoes.append(f"{name}: flagged by the model or by words in the text")


def spread(ss: Sequence[Sentence], drafts: Sequence[Draft], pool: Pool, k: int, c: SelectConfig) -> tuple[list[Draft], list[Draft]]:
    """Best first, each choice lowered by how much it repeats one already taken. Overlaps and repeats are vetoed."""
    lex = sg.Lexicon(ss)
    vectors = {d.span: lex.vector(*d.span) for d in drafts}
    left, out = list(drafts), []
    while left:
        def worth(d: Draft) -> tuple[float, float]:
            alike = max((cosine(vectors[d.span], vectors[o.span]) or 0.0 for o in out[:k]), default=0.0)
            return d.score * (1 - c.diversity * alike), -d.first
        d = max(left, key=worth) if len(out) < k else max(left, key=lambda d: (d.score, -d.first))
        left.remove(d)
        over = next((o for o in out if shared(ss, d.span, o.span) > c.duplicate_overlap), None)
        same = next((o for o in out if (cosine(vectors[d.span], vectors[o.span]) or 0) > c.same_words), None)
        if over or same:
            d.vetoes.append("duplicate: overlaps a better candidate" if over else "duplicate: says the same as a better candidate")
        else:
            out.append(d)
    return out, [d for d in drafts if d not in out]


# ---------------------------------------------------------------------- drafts -> candidates
_PLAIN = {"judge": "place {0} in direct comparisons by a model", "model": "place {0} in the model's own list", "signals": "place {0} by words, pauses and loudness"}


def _candidate(d: Draft, ss: Sequence[Sentence], transcript: Transcript, analysis: Analysis | None, source: Source, c: SelectConfig,
               selector: str, degraded: Sequence[str]) -> Candidate:
    start, end = snap(ss, d.first, d.last, analysis, c, source.duration_s)
    hook, pay = ss[d.first], ss[d.payoff]
    parts = [ScorePart(name=n, value=None if v is None else round(v, 4), weight=c.weight(n), source="deterministic", reason=d.reading.notes.get(n))
             for n, v in d.reading.values.items()]
    listed = {n: r for n, r in d.ranks.items() if n in _PLAIN}
    total = max(listed.values(), default=1)
    if selector != "deterministic":
        parts += [ScorePart(name=f"rank_{n}", value=round(1 - (r - 1) / max(total, 1), 4), weight=c.list_weights.get(n, 0.0) if selector == "hybrid" else 1.0,
                            source="deterministic" if n == "signals" else "model", reason=_PLAIN[n].format(r)) for n, r in listed.items()]
    said = [d.pick.why] if d.pick else []
    base = Candidate(
        id="cand_" + content_hash([source.id, ss[d.first].start, ss[d.last].end, selector])[:16], source_id=source.id, start=start, end=end,
        title=(d.pick.title if d.pick else _short(hook.text, 80)), hook=_short(hook.text, 160),
        summary="; ".join([*said, *_why(d, c)])[:600], category=d.pick.kind if d.pick else None,
        hook_start=hook.start, hook_end=min(hook.end, end), payoff_start=max(pay.start, start), payoff_end=min(pay.end, end),
        needs_context=(d.pick.needs_context != "no") if d.pick else None, parts=parts, score=round(d.score, 4), ranks=d.ranks,
        risk_flags=list(d.flags), vetoes=list(d.vetoes), degraded=list(degraded), method=selector if d.pick or selector == "deterministic" else f"{selector}: found by code",
        model=d.model)
    return base.with_bounds(start, end, transcript)


def _why(d: Draft, c: SelectConfig) -> list[str]:
    """The strongest signals in words, and the weakest one."""
    known = [(v, n) for n, v in d.reading.values.items() if v is not None and c.weight(n) > 0 and n != "length_fit"]
    good = [d.reading.notes[n] for v, n in sorted(known, key=lambda x: -x[0] * c.weight(x[1]))[:3] if v >= 0.6]
    alone = d.reading.values.get("stands_alone")
    return good + ([f"check the opening: {d.reading.notes['stands_alone']}"] if alone is not None and alone < 0.6 else [])


def _short(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n - 1].rsplit(" ", 1)[0] + "\u2026"


# ---------------------------------------------------------------------- the stage
def select_detailed(transcript: Transcript, analysis: Analysis | None, source: Source, cfg: Any = None, llm: LLM | None = None, k: int = 3) -> Selection:
    c = SelectConfig.of(cfg)
    ss = split(transcript)
    sel = Selection([], [], [], c.selector, [], [])
    if not ss:
        sel.notes.append("the transcript holds no words")
        return sel
    if analysis is None:
        sel.degraded.append("analysis: missing, so nothing is known about sound or picture")

    drafts: list[Draft] = []
    ws: list[Window] = []
    failed: list[Window] = []
    if c.selector != "deterministic":
        ws, calls = window_calls(ss, analysis, source, c)
        answers = _ask(llm, "select_moments", calls) if llm else [NoProvider("select_moments", [])] * len(ws)
        sel.windows, sel.failed_windows = len(ws), sum(isinstance(a, Exception) for a in answers)
        sel.empty_windows = sum(not isinstance(a, Exception) and not a[0].picks for a in answers)
        sel.usage += [a[1] for a in answers if not isinstance(a, Exception)]
        failed = [w for w, a in zip(ws, answers, strict=True) if isinstance(a, Exception)]
        if failed:
            why = "no language model was given" if llm is None else str(next(a for a in answers if isinstance(a, Exception)))
            sel.degraded.append(f"model selection: {len(failed)} of {len(ws)} windows unanswered ({why[:200]})")
        drafts = _drafts(ws, answers, ss, c)
    model_failed = c.selector != "deterministic" and len(failed) == len(ws)
    path = "deterministic" if model_failed else c.selector

    pool = Pool(ss, analysis, source.niche, c, also=[d.span for d in drafts])
    for d in drafts:
        d.reading, d.quality = pool.readings[d.span], quality(pool.readings[d.span], c)
    if path == "deterministic":
        drafts = pool.best(max(3 * k, 10))
    else:
        if failed:                                       # the stretches nobody read are covered by code
            heard = {s.sid for w in ws if w not in failed for s in w.sentences}
            gaps = _runs([s.sid for w in failed for s in w.sentences if s.sid not in heard])
            drafts += pool.best(max(1, round(k * sum(b - a + 1 for a, b in gaps) / len(ss))), drafts, inside=gaps) if gaps else []
        if c.selector == "hybrid" and (drafts or failed):    # a model that read everything and found nothing is believed
            drafts += pool.best(c.extra_candidates, drafts)

    _score(sel, drafts, ss, source, path, c, llm)
    for d in drafts:
        _veto(d, ss, c)
    good = [d for d in drafts if not d.vetoes]
    kept, _ = spread(ss, good, pool, k, c)
    for n, d in enumerate(kept, 1):
        d.ranks = d.ranks | {"final": n}
    make = lambda d: _candidate(d, ss, transcript, analysis, source, c, path, sel.degraded)  # noqa: E731
    sel.selector = path
    sel.chosen, sel.others = [make(d) for d in kept[:k]], [make(d) for d in kept[k:]]
    sel.vetoed = [make(d) for d in sorted((d for d in drafts if d.vetoes), key=lambda d: -d.score)]
    if len(sel.chosen) < k:
        sel.notes.append(f"{len(sel.chosen)} of {k} wanted: {len(drafts)} found, {len(sel.vetoed)} vetoed")
    return sel


def _score(sel: Selection, drafts: list[Draft], ss: Sequence[Sentence], source: Source, path: str, c: SelectConfig, llm: LLM | None) -> None:
    if not drafts:
        return
    for d, p in zip(drafts, places([d.quality or 0.0 for d in drafts]), strict=True):
        d.ranks = {"signals": p}
    if path == "deterministic":
        for d in drafts:
            d.score = d.quality or 0.0
        return
    own = sorted((d for d in drafts if d.pick), key=lambda d: (*_order(d)[:2], -d.seen, d.first))
    for n, d in enumerate(own, 1):
        d.ranks["model"] = n
    if path == "hybrid":
        first = fuse({n: [d.ranks.get(n) for d in drafts] for n in ("model", "signals")}, dict(c.list_weights), c.rrf_k) or [0.0] * len(drafts)
        for d, x in zip(drafts, first, strict=True):
            d.score = x
        finalists = sorted(drafts, key=lambda d: (-d.score, -(d.quality or 0.0), d.first))[:c.most_compared]
        if llm and len(finalists) > 1 and c.pairs_each and (order := _judge(sel, llm, ss, finalists, source.niche, c)):
            for d, p in zip(finalists, order, strict=True):
                d.ranks["judge"] = p
        for d, x in zip(drafts, fuse({n: [d.ranks.get(n) for d in drafts] for n in c.list_weights}, dict(c.list_weights), c.rrf_k) or first, strict=True):
            d.score = x
        return
    behind = len(own) + 1                                # single_llm: the model's order alone; code fills only unread stretches
    for d in drafts:
        d.score = round((c.rrf_k + 1) / (c.rrf_k + d.ranks.get("model", behind)), 6)


def _runs(ids: Sequence[int]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for i in sorted(set(ids)):
        if out and i == out[-1][1] + 1:
            out[-1] = (out[-1][0], i)
        else:
            out.append((i, i))
    return out


__all__ = ["STAGE", "Draft", "Selection", "fingerprints", "select", "select_detailed"]
