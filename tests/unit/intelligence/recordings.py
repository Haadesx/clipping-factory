"""Small recordings and models made of plain data."""
from __future__ import annotations

import math

from clipfactory.core.models import Analysis, Segment, SignalSeries, Source, Transcript, Usage, Word
from clipfactory.providers.base import Attempt, NoProvider
from clipfactory.providers.schemas import Comparison, Picks


def transcript(lines, gap=0.4, per_word=0.3, start=1.0):
    """lines: 'A: text', or ('A: text', seconds of silence before it)."""
    segs, t = [], start
    for i, line in enumerate(lines):
        line, before = line if isinstance(line, tuple) else (line, gap)
        who, _, text = line.partition(": ")
        t += before
        words = []
        for w in text.split():
            words.append(Word(text=w, start=round(t, 3), end=round(t + per_word * 0.9, 3), speaker=who))
            t += per_word
        segs.append(Segment(id=i, start=words[0].start, end=words[-1].end, text=text, speaker=who, words=words, sentence_id=i, ends_sentence=True))
    return Transcript(source_id="src", engine="test", language="en", segments=segs, speakers=[])


def source(duration=600.0, niche="podcast"):
    return Source(id="src", path="x.mp4", title="A talk", creator_id="c", acquisition_method="self_made", sha256="0" * 64, duration_s=duration,
                  width=1920, height=1080, fps=25, niche=niche)


def analysis(duration=600.0, laughs=(), silences=(), hop=0.25, loud=()):
    n = math.ceil(duration / hop)
    mark = lambda spans, on, off: [on if any(a <= i * hop < b for a, b in spans) else off for i in range(n)]  # noqa: E731
    return Analysis(source_id="src", silences=list(silences), signals=[
        SignalSeries(name="laughter", hop_s=hop, values=mark(laughs, 0.9, 0.0)), SignalSeries(name="loudness", hop_s=hop, values=mark(loud, -12.0, -24.0)),
        SignalSeries(name="excitement", hop_s=hop, values=mark(loud, 0.9, 0.1))])


def pick(hook, payoff, end=None, **kw):
    return {"hook_sid": hook, "payoff_sid": payoff, "end_sid": payoff if end is None else end, "needs_context": "no", "kind": "surprise", "strength": 4,
            "title": f"moment {hook}", "why": "because", **kw}


def usage(task):
    return Usage(task=task, provider="p", requested_model="stub", reported_model="stub")


class Model:
    """Stands in for ``LLM``: ``picks(sentence ids) -> [pick]`` or an exception, ``judge(variables) -> winner or dict or exception``."""

    def __init__(self, picks=lambda ids: [], judge=lambda v: "tie"):
        self.picks, self.judge, self.asked = picks, judge, []

    def complete_many(self, calls):
        out = []
        for c in calls:
            self.asked.append(c)
            try:
                if c.task == "select_moments":
                    out.append((Picks.model_validate({"picks": self.picks(c.variables["sentence_ids"])}), usage(c.task)))
                else:
                    r = self.judge(c.variables)
                    r = r if isinstance(r, dict) else {"winner": r}
                    out.append((Comparison.model_validate({"problem_a": "none", "problem_b": "none", "why": "", **r}), usage(c.task)))
            except NoProvider as e:
                out.append(e)
        return out


def down(*_):
    raise NoProvider("task", [Attempt("stub", "unavailable", "it is off")])
