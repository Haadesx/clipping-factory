"""Does the clip start, end and mean what the speaker meant? Text rules on the source transcript.

Each rule gives one of three answers. ``fail`` is for what the words settle. ``doubt`` is for cues that are right more
often than not; a model or a person decides those, and nothing here turns a doubt into a pass.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from ..core.models import Candidate, EditPlan, Transcript, Word
from ..editing.textrules import FILLERS, STUTTERS, ends_sentence, low

PAUSE_S = 0.9                                            # as in media.asr.build_segments


@dataclass
class Finding:
    state: Literal["ok", "warn", "fail", "doubt"]
    why: str
    quote: str = ""
    at: tuple[float, float] | None = None                # source seconds
    to: float | None = None                              # a source second that would repair it


@dataclass
class Story:
    words: list[Word]                                    # the whole transcript
    kept: list[int]                                      # indexes that are in the clip
    ends: list[bool]                                     # word closes a sentence

    @property
    def first(self) -> int:
        return self.kept[0]

    @property
    def last(self) -> int:
        return self.kept[-1]

    def text(self, a: int, b: int) -> str:
        return " ".join(w.text for w in self.words[max(0, a):b])

    def clip_text(self) -> str:
        return " ".join(self.words[i].text for i in self.kept)

    def sentence_start(self, i: int) -> int:
        while i > 0 and not self.opens(i):
            i -= 1
        return i

    def sentence_end(self, i: int) -> int:
        while i < len(self.words) - 1 and not self.ends[i]:
            i += 1
        return i

    def opens(self, i: int) -> bool:
        return i == 0 or self.ends[i - 1]


def read(plan: EditPlan, transcript: Transcript) -> Story:
    words: list[Word] = []
    ends: list[bool] = []
    for s in transcript.segments:
        for k, w in enumerate(s.words):
            words.append(w)
            ends.append(ends_sentence(w.text) or (k == len(s.words) - 1 and bool(s.ends_sentence)))
    order = sorted(range(len(words)), key=lambda i: words[i].start)
    words, ends = [words[i] for i in order], [ends[i] for i in order]
    for i in range(len(words) - 1):                      # nobody finishes another person's sentence, or their own after a long stop
        a, b = words[i], words[i + 1]
        ends[i] = ends[i] or (a.speaker != b.speaker and a.speaker is not None and b.speaker is not None) or b.start - a.end > PAUSE_S
    if ends:
        ends[-1] = True
    kept = [i for i, w in enumerate(words) if any(c.start <= (w.start + w.end) / 2 < c.end for c in plan.cuts)]
    return Story(words, kept, ends)


# ---------------------------------------------------------------- edges
def deepest_cut(plan: EditPlan, story: Story) -> tuple[float, float, Word] | None:
    """(ms inside a word, source time, word) for the worst edit point. Times that were guessed count half."""
    worst: tuple[float, float, Word] | None = None
    edges = [x for c in plan.cuts for x in (c.start, c.end)]
    joined = {round(a.end, 3) for a, b in zip(plan.cuts, plan.cuts[1:], strict=False) if b.start - a.end < 0.02}
    for t in edges:
        if round(t, 3) in joined:                        # nothing is missing there
            continue
        for w in story.words:
            if w.start < t < w.end:
                deep = 1000 * min(t - w.start, w.end - t) * (0.5 if w.timing == "interpolated" else 1.0)
                if worst is None or deep > worst[0]:
                    worst = (deep, t, w)
    return worst


def start(story: Story) -> Finding:
    i = story.first
    if story.opens(i):
        return Finding("ok", "opens on a sentence")
    a = story.sentence_start(i)
    return Finding("fail", "opens in the middle of a sentence", story.text(a, i + 4), to=max(0.0, story.words[a].start - 0.12))


def end(story: Story) -> Finding:
    i = story.last
    if story.ends[i]:
        if re.search(r"(\.\.\.|\u2026|[,;:\u2014-])[\"')]*$", story.words[i].text):
            return Finding("warn", "the last sentence trails off", story.text(i - 6, i + 1))
        return Finding("ok", "closes on a sentence end")
    b = story.sentence_end(i)
    return Finding("fail", "stops before the sentence is over", story.text(i - 4, b + 1), to=story.words[b].end + 0.35)


# ---------------------------------------------------------------- opening and pay-off
_LEANS = re.compile(r"^(which|because|and then|and so|so then|or|nor|also|as i (said|was saying)|like i said|that's why|that is why|the other (one|thing)|another one|"
                    r"the same (thing|one)|in that case|speaking of which|going back to|as you (said|saw))\b", re.I)
_WHO = re.compile(r"^(and |but |so |then )?(he|she|they|him|her|them|it)('s|'d|'ll|'re)?\b", re.I)
_SETS_UP = re.compile(r"(here'?s (the|what|why|how)[^.?!]*|the (reason|answer|secret|trick|problem|best part|crazy part|weird part) is|guess what( happened)?|you know what( happened)?|"
                      r"wait (for it|until)[^.?!]*|and then|let me (tell|show) you[^.?!]*|(i'?ll|i will|i'?m going to) (tell|show) you[^.?!]*|it turns out)[.?!:,\u2026]*$", re.I)
_NEVER_MIND = re.compile(r"\b((can't|cannot|not allowed to|not going to|shouldn't) (really )?(say|tell|talk about)|i('ve)? (forgot|forgotten)|never mind|where was i|"
                         r"cut (that|this|around that)|i lost my (train|place)|let's start (again|over|somewhere))\b", re.I)


def _sentences(story: Story, idx: Sequence[int]) -> list[str]:
    out, run = [], []
    for i in idx:
        run.append(story.words[i].text)
        if story.ends[i]:
            out.append(" ".join(run))
            run = []
    return out + ([" ".join(run)] if run else [])


def opening(story: Story, candidate: Candidate | None) -> Finding:
    first = _sentences(story, story.kept[:40])[0]
    if candidate and candidate.needs_context:
        return Finding("doubt", "the selector marked this moment as needing what came before", first)
    if _LEANS.match(first):
        return Finding("doubt", "the first words lean on something the viewer did not hear", first)
    if m := _WHO.match(first):
        who = m[2].lower()
        if who != "it" or len(first.split()) <= 6:
            return Finding("doubt", f"opens with \"{who}\" and nobody has said who or what that is", first)
    return Finding("ok", "the first sentence stands by itself", first)


def payoff(story: Story, plan: EditPlan, candidate: Candidate | None) -> Finding:
    if candidate and candidate.payoff_end is not None and candidate.payoff_start is not None:
        lines = [i for i, w in enumerate(story.words) if candidate.payoff_start - 0.05 <= (w.start + w.end) / 2 <= candidate.payoff_end + 0.05]
        gone = [i for i in lines if i not in set(story.kept)]
        gone = [i for i in gone if low(story.words[i].text) not in FILLERS]
        if lines and len(gone) > 0.15 * len(lines):
            return Finding("fail", "the pay-off is cut short or missing", story.text(lines[0], lines[-1] + 1), to=max(candidate.payoff_end, story.words[lines[-1]].end) + 0.35)
        if lines:
            return Finding("ok", "the pay-off is inside the clip", story.text(lines[0], lines[-1] + 1))
    said = _sentences(story, story.kept)
    tail = said[-1] if said else ""
    if _SETS_UP.search(tail):
        b = story.sentence_end(min(len(story.words) - 1, story.last + 1))
        return Finding("fail", "ends on a line that promises the next one", tail, to=story.words[b].end + 0.35)
    near = " ".join(said[-4:])
    if m := _NEVER_MIND.search(near):
        return Finding("doubt", f"the speaker drops the subject near the end (\"{m[0]}\")", near)
    if tail.rstrip("\"')").endswith("?") and story.last + 1 < len(story.words):
        nxt = story.words[story.last + 1]
        if nxt.start - story.words[story.last].end < 4.0:
            b = story.sentence_end(story.last + 1)
            return Finding("doubt", "ends on a question that is answered right after the clip", tail + " / " + story.text(story.last + 1, min(b + 1, story.last + 14)), to=story.words[b].end + 0.35)
    return Finding("ok", "nothing points to a missing ending", tail)


# ---------------------------------------------------------------- what was taken out
_NEGATION = {"not", "no", "never", "none", "nothing", "nobody", "without", "neither", "nor", "hardly", "cannot"}
_HEDGE = {"maybe", "perhaps", "allegedly", "apparently", "supposedly", "probably", "if", "unless", "except", "only", "almost", "reportedly", "claimed", "claims"}


def removed(story: Story) -> Finding:
    """Words inside the clip that the edit dropped."""
    kept = set(story.kept)
    gone = [i for i in range(story.first, story.last + 1) if i not in kept]
    def spare(i: int) -> bool:                           # a filler, or the first try of a repeated word
        w = low(story.words[i].text)
        return w in FILLERS or (w in STUTTERS and i + 1 < len(story.words) and low(story.words[i + 1].text) == w)
    real = [i for i in gone if not spare(i)]
    if not real:
        return Finding("ok", f"{len(gone)} filler words removed" if gone else "no words removed")
    a, b = real[0], real[-1]
    quote = story.text(story.sentence_start(a), min(story.sentence_end(b), b + 8) + 1)
    at = (story.words[a].start, story.words[b].end)
    lost = [w for i in real if (w := low(story.words[i].text)) in _NEGATION or w.endswith("n't")]
    if lost:
        return Finding("fail", f"the edit removed \"{lost[0]}\", which turns the sentence round", quote, at)
    lost = [w for i in real if (w := low(story.words[i].text)) in _HEDGE]
    if lost:
        return Finding("doubt", f"the edit removed \"{lost[0]}\", which makes the claim stronger than it was", quote, at)
    whole = all(story.opens(i) or i - 1 in real for i in real) and all(story.ends[i] or i + 1 in real for i in real)
    if whole:
        return Finding("doubt", f"{len(real)} words, whole sentences, are missing from the middle", quote, at)
    return Finding("fail", "a sentence lost words other than fillers", quote, at)


# ---------------------------------------------------------------- context
_N = r"(?:not|n't|never)"
TAKEN_BACK = [                                           # said right after the clip: the speaker withdraws what the clip says
    r"\b(just|only|totally) (kidding|joking|messing|teasing)\b", r"\bi'?m (kidding|joking)\b", r"\b(that|this|it) (was|is|'s) (a|just a) joke\b",
    r"\b(that|this|it)( is|'s| was|s)?(n't| not| never) (actually |really |at all |even )?(true|right|correct|real|how it (works|happened)|what happened)\b",
    r"\b(none|no part) of (that|this|it) (is|was|ever)\b", r"(\bit|\bthis|(^|, |and |but )that) (never|didn't|did not) (actually |really )?(happen|happened|exist|existed)\b",
    r"\b(that|this|it|which)('s| is| was| are|, of course,? is) (completely |totally |all |just |actually |also )?(a )?(myth|lie|false|wrong|nonsense|rubbish|made up|untrue|fake)\b",
    r"\b(don'?t|do not|please don'?t|never) (ever |actually |really )?(do (that|this|it)|try (that|this|it)|listen to (that|this|me)|follow (that|this))\b",
    r"\b(someone|somebody|a viewer|chat|he|she|they|a listener|one of you)( \w+)?( just)? (just )?(wrote|typed|posted|asked me to (say|read))\b",
    r"\bi should have (said|mentioned|added|explained|started with) (that|this|it)?\b", r"\bi (don't|do not) (actually |really )?(believe|think|agree with|mean) (that|this|it)\b",
    r"\b(should|would) never(, ever,?| ever)? (have|do|say) (done |said |do )?(that|this|it)\b", r"\b(ashamed of|i regret|i('m| am) not proud|biggest mistake|was a mistake)\b",
    r"\bno (good |real |solid )?evidence\b", r"\bi (made|was making) (that|this|it) up\b", r"\b(i was|i'm) (wrong|lying|quoting|reading)\b", r"\bsaid no( |-)?one\b",
    r"\bor so (they|people|the story)\b", r"\bthat's (the|what the) (story|legend|myth|theory|claim|advert|headline)\b", r"\bwhat i (actually |really )?mean(t)? (is|was)\b",
    r"\b(except|but) (that's|it's|it is|that is|none|it)( \w+)? ?(not|n't|isn't|wasn't|false|wrong)\b",
]
TURNS = [                                                # weaker: the next words push against the clip
    r"^(but|except|although|though|however|unless|well,? (no|not)|no,? (no|not|wait)|nope|actually|on the other hand|that said|having said that)\b",
    r"^(that's|it's|this is) (only|just) (true |the case )?(if|when|for|part|half)\b", r"^not (the|that|if|all|every|always|a|because)\b",
    r"\b(there's|there is|the|one) (a )?(catch|caveat|exception|downside)\b", r"\bit depends\b",
]
FRAMED = [                                               # said just before the clip: somebody else's words, or not meant
    r"\b(people|they|some|everyone|everybody|critics|you'll hear people|many)( \w+)? (say|says|think|thinks|believe|believes|claim|claims|tell you|will tell you)\b[^.?!]*[.?!:,]?$",
    r"\b(he|she|they|somebody|someone|chat|the (ad|advert|headline|article|comment|email|message|listener|viewer))( \w+)? (said|says|wrote|writes|claims|claimed|goes|went|reads)[ ,:]*$",
    r"\b(imagine|suppose|pretend|let's say|hypothetically|for the sake of argument|devil's advocate|sarcastic(ally)?)\b[^.?!]*[.?!:,]?$",
    r"\b(the|a|an old|popular|common) (myth|legend|rumou?r|conspiracy|misconception|lie|joke)\b", r"\bthe story goes\b", r"\b(i quote|quote,|and i'm quoting|reading (this|it) out|it says here)\b",
    r"\bwhat (not|never) to do\b", r"\bthe wrong (way|answer)\b", r"\b(bad|terrible|worst) advice\b",
]


_FLAT = {"no", "nope", "wrong", "false", "not really", "no no", "no, no", "no, no, no", "that's wrong", "that's not it"}


def _find(patterns: Sequence[str], text: str) -> re.Match[str] | None:
    text = text.replace("\u2019", "'")
    return min((m for p in patterns if (m := re.search(p, text, re.I))), key=lambda m: m.start(), default=None)


def around(story: Story, before_s: float, after_s: float) -> tuple[list[int], list[int]]:
    a, b = story.words[story.first].start, story.words[story.last].end
    return ([i for i in range(story.first) if story.words[i].start >= a - before_s],
            [i for i in range(story.last + 1, len(story.words)) if story.words[i].start <= b + after_s])


def context(story: Story, before_s: float, after_s: float) -> Finding:
    """Would someone who heard the whole recording say the clip is fair?"""
    pre, post = around(story, before_s, after_s)
    said = story.clip_text()
    after = _sentences(story, post)[:8]
    for k, s in enumerate(after):
        if (m := _find(TAKEN_BACK, s)) and not _find([re.escape(m[0])], said):
            to = post[0]
            for _ in range(k + 1):
                to = story.sentence_end(to) + 1
            hit = Finding("fail" if k < 4 else "doubt", f"right after the clip the speaker takes it back (\"{m[0].strip()}\")", " ".join(after[:k + 1]),
                          (story.words[post[0]].start, story.words[to - 1].end), story.words[to - 1].end + 0.35)
            return hit
    if after:
        first = after[0] if len(after[0].split()) > 2 else " ".join(after[:2])
        if m := _find(TURNS, first):
            b = story.sentence_end(post[0])
            return Finding("doubt", f"the next words push against the clip (\"{m[0].strip()}\")", first, (story.words[post[0]].start, story.words[b].end), story.words[b].end + 0.35)
        for k, s in enumerate(after):                    # a flat "No, no." or "Not the piano!" soon after is a correction
            if re.match(r"no,? no\b", s, re.I) or (k < 4 and s.strip(" .!?,").lower() in _FLAT) or (0 < k < 4 and re.match(r"not (the|that|all|every|always|a|an) ", s, re.I)):
                return Finding("doubt", f"soon after the clip somebody says \"{s}\"", " ".join(after[:k + 2]))
    if pre:
        lead = _sentences(story, pre)[-2:]
        if m := _find(FRAMED, lead[-1]) or (_find(FRAMED[3:], lead[0]) if len(lead) > 1 else None):
            return Finding("doubt", f"the words before the clip put it in someone else's mouth or call it untrue (\"{m[0].strip()}\")", " ".join(lead),
                           (story.words[pre[0]].start, story.words[pre[-1]].end), None)
    return Finding("ok", "nothing around the clip reverses or qualifies it")


# ---------------------------------------------------------------- topics
def stem(word: str) -> str:
    w = low(word)
    for tail in ("ing", "ed", "es", "s", "'s"):
        if w.endswith(tail) and len(w) - len(tail) >= 4:
            return w[: -len(tail)]
    return w


def topic_hits(topics: Sequence[str], text: str) -> list[tuple[str, str]]:
    """(topic, passage) for every listed topic that is named in the text, whatever its ending."""
    said = [stem(w) for w in re.findall(r"[\w'\u2019-]+", text)]
    raw = re.findall(r"[\w'\u2019-]+", text)
    out = []
    for topic in topics:
        want = [stem(w) for w in re.findall(r"[\w'\u2019-]+", topic)]
        for i in range(len(said) - len(want) + 1):
            if want and said[i:i + len(want)] == want:
                out.append((topic, " ".join(raw[max(0, i - 4):i + len(want) + 4])))
                break
    return out
