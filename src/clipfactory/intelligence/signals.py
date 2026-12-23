"""What code alone can say about a stretch of a recording. Each value is 0..1, higher is better; None: not measurable here.

These are word lists, pauses and loudness. They do not understand anything, and their names say what they count:
``hook_words`` is not "a good hook". Lists and scales are house rules. Weights: ``config.SelectConfig.weights``.
"""
from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass, field

from ..core.models import Analysis
from .sentences import Lexicon, Sentence, mean, peak, values

NAMES: dict[str, str] = {
    "hook_words": "the opening holds a question, a number, a contrast, a surprise word, or starts a story",
    "stands_alone": "the opening does not lean on something said before",
    "ends_complete": "the last sentence is finished and is followed by a pause or another subject",
    "payoff_words": "the end sounds like a result: a conclusion phrase or a short closing line",
    "topic_edges": "the words change at both edges, so the stretch is one subject",
    "energy_change": "delivery rises between the first third and the rest",
    "laughter_after": "laughter or crowd noise near the end (heuristic detector)",
    "rate_contrast": "speech speeds up or slows down inside the stretch",
    "loudness_contrast": "loudness varies inside the stretch",
    "little_dead_air": "few long silences",
    "rare_words": "its words are rare in the rest of the recording",
    "picture_change": "movement and cuts",
    "game_reaction": "a jump in excitement with someone reacting in words (gaming)",
    "teaching_shape": "question or problem, then explanation, then conclusion (education)",
    "length_fit": "close to the preferred length",
}
RELATIVE = {"energy_change", "rate_contrast", "loudness_contrast", "rare_words", "picture_change", "topic_edges"}   # ranked inside this recording

_WORD = re.compile(r"[a-z']+")
CONNECTIVE = {"and", "but", "so", "because", "which", "then", "also", "or", "plus", "though", "although", "anyway", "yeah", "yes", "no", "right",
              "exactly", "well", "okay", "ok"}
POINTING = {"he", "she", "they", "it", "that", "this", "those", "these", "him", "her", "them", "it's", "that's", "he's", "she's", "they're", "there"}
REFERS_BACK = re.compile(r"\b(like i said|as i said|i mentioned|we talked about|from (?:before|earlier)|remember (?:that|when|the)|that (?:guy|one|thing) again|"
                         r"(?:same|other) one|back to that)\b", re.I)
CONTRAST = re.compile(r"\b(but|never|nothing|nobody|instead|except|actually|not|wrong|opposite|despite|even though|only)\b", re.I)
SURPRISE = re.compile(r"\b(turns? out|surpris\w+|weird\w*|strange\w*|crazy|insane|unbelievabl\w+|secret\w*|mistake\w*|worst|best|biggest|first time|"
                      r"no idea|believe|imagine|guess|shock\w*|wild|lied?|lying|stole|fired|died?|lost|broke)\b", re.I)
STORY = re.compile(r"\b(once|one (?:day|night|time|morning)|when i was|the first time|years? ago|last (?:week|year|month|night)|there(?:'s| is| was) (?:a|this)|"
                   r"let me (?:tell|show)|here(?:'s| is) (?:a|the|what|how|why|something)|(?:the|my) problem|how (?:do|to|does|did))\b", re.I)
NUMBER = re.compile(r"\d|\b(two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|hundred|thousand|million|billion|percent|half|double)\b", re.I)
RESULT = re.compile(r"\b(turns? out|that'?s (?:why|how|what|it|when|the)|which means|it (?:worked|works)|(?:we|i|you) did it|the (?:answer|reason|trick|point|rule|lesson|moral)|"
                    r"so (?:now|the|if|that|always|never|every)|from then on|ever since|in the end|finally|it was (?:me|him|her|them|the|my|just)|let'?s go|yes+|no way)\b", re.I)
SHIFT = re.compile(r"^(?:\W*)(anyway|anyways|okay|ok|alright|all right|right|now|next|so|moving on|speaking of|let's|one more|another|quick|before)\b", re.I)
EXPLAIN = re.compile(r"\b(because|so that|this means|which means|for example|the reason|in other words|that is|if you|when you|instead of)\b", re.I)
CONCLUDE = re.compile(r"\b(so|therefore|that'?s (?:why|how|it|what)|which (?:means|is why)|the (?:rule|lesson|trick|point|answer|fix)|remember|always|never)\b", re.I)
REACTION = re.compile(r"!|\b(no way|oh my|what|yes+|let'?s go|come on|whoa|wow|holy|got (?:it|him|them)|we did|dead|run|go go)\b", re.I)
ADVERT = re.compile(r"\b(sponsor\w*|promo code|use (?:my |the |our )?code|discount code|percent off|link (?:is )?in the (?:description|bio)|"
                    r"brought to you by|free trial|sign up (?:at|today)|our partners? at|today's episode is)\b", re.I)
ACCUSE = re.compile(r"\b(stole|stealing|thief|cheat(?:ed|ing)? on|fraud\w*|scam(?:med|mer|ming)|abus(?:e|ed|er|ive)|assault\w*|drug dealer|criminal|"
                    r"embezzl\w+|harass\w*)\b", re.I)
PRIVATE_PERSON = re.compile(r"\b(my|our|her|his|their) (?:\w+ )?(neighbou?r|boss|ex|landlord|co-?worker|colleague|roommate|teacher|cousin|uncle|aunt|manager|"
                            r"friend|sister|brother|doctor)\b", re.I)


@dataclass(frozen=True)
class Span:
    first: int
    last: int


@dataclass
class Reading:
    """The values of one stretch, with the words that explain them."""
    values: dict[str, float | None] = field(default_factory=dict)
    notes: dict[str, str] = field(default_factory=dict)


def _clip(x: float) -> float:
    return max(0.0, min(1.0, x))


class Signals:
    def __init__(self, sentences: Sequence[Sentence], analysis: Analysis | None, niche: str | None = None, *, preferred_s: float = 35.0) -> None:
        self.ss, self.an, self.niche, self.preferred_s = sentences, analysis, (niche or "").lower(), preferred_s
        self.lex = Lexicon(sentences)
        self.long_silences = [(a, b) for a, b in (analysis.silences if analysis else []) if b - a >= 0.8]
        self.cuts = analysis.scene_cuts if analysis else []
        self._edge: dict[int, float | None] = {}
        self._starts: dict[int, tuple[float, str, float, str]] = {}
        self.series = {n: analysis.signal(n) if analysis else None for n in ("excitement", "laughter", "motion")}
        rate, loud = (analysis.signal(n) if analysis else None for n in ("speech_rate", "loudness"))
        self.rate, self.loud = ([values(x, s.start, s.end) for s in sentences] for x in (rate, loud))
        self.reactions = [self._reaction(s) for s in sentences] if self.niche == "gaming" else []
        spoken = [v for part in self.loud for v in part]
        self.loud_mid = sorted(spoken)[len(spoken) // 2] if spoken else None

    # ------------------------------------------------ parts of the reading
    def opening(self, i: int) -> tuple[float, str, float, str]:
        """hook_words with its reason, stands_alone with its reason."""
        if i in self._starts:
            return self._starts[i]
        s = self.ss[i]
        text, k = s.text, i + 1
        while k < len(self.ss) and self.ss[k - 1].end - s.start < 4.0:
            text += " " + self.ss[k].text
            k += 1
        found = [(w, name) for name, w, hit in (
            ("a question", 0.35, "?" in text), ("a number", 0.2, NUMBER.search(text)), ("a contrast", 0.15, CONTRAST.search(text)),
            ("a surprise word", 0.3, SURPRISE.search(text)), ("the start of a story or a how-to", 0.25, STORY.search(text)),
            ("talks to the viewer", 0.1, re.search(r"\byou(?:r|'re)?\b", text, re.I))) if hit]
        hook, why = _clip(0.1 + sum(w for w, _ in found)), "opens with " + ", ".join(n for _, n in found) if found else "a flat opening"
        words, alone, lean = _WORD.findall(s.text.lower()), 1.0, []
        if words and words[0] in CONNECTIVE:
            alone -= 0.3
            lean.append(f"begins with '{words[0]}'")
        if set(words[:3]) & POINTING and not NUMBER.search(" ".join(words[:3])):
            alone -= 0.3
            lean.append("points at something not named yet")
        if REFERS_BACK.search(text):
            alone -= 0.5
            lean.append("refers to something earlier")
        if i:
            before = self.ss[i - 1]
            if not before.finished:
                alone -= 0.3
                lean.append("starts mid-sentence")
            elif before.text.rstrip().endswith("?") and before.speaker != s.speaker and s.start - before.end < 1.5:
                alone -= 0.4
                lean.append("answers a question asked before the clip")
        self._starts[i] = hook, why, _clip(alone), "; ".join(lean) or "the opening names what it talks about"
        return self._starts[i]

    def edge(self, i: int) -> float | None:
        """How much the words change between the sentences before and from ``i``: 1 is a new subject."""
        if i not in self._edge:
            sim = self.lex.similarity((i - 6, i - 1), (i, i + 5)) if 0 < i < len(self.ss) else 0.0
            self._edge[i] = None if sim is None else 1 - sim
        return self._edge[i]

    def closing(self, j: int) -> tuple[float, str]:
        s, after = self.ss[j], self.ss[j + 1] if j + 1 < len(self.ss) else None
        score, why = 0.0, []
        if s.finished:
            score += 0.35
        else:
            why.append("stops mid-sentence")
        if after is None or after.start - s.end >= 0.7:
            score += 0.25
            why.append("a pause follows")
        if after and SHIFT.search(after.text):
            score += 0.25
            why.append("the talk moves on after it")
        if not s.text.rstrip().endswith("?"):
            score += 0.15
        else:
            why.append("ends on an open question")
        return _clip(score), "; ".join(why) or "ends on a full sentence"

    def read(self, span: Span) -> Reading:
        i, j = span.first, span.last
        ss, a, b = self.ss[i:j + 1], self.ss[i].start, self.ss[j].end
        r = Reading()
        v, n = r.values, r.notes
        v["hook_words"], n["hook_words"], v["stands_alone"], n["stands_alone"] = self.opening(i)
        v["ends_complete"], n["ends_complete"] = self.closing(j)
        tail = " ".join(s.text for s in ss if s.end > b - 7.0)
        short = len(ss) > 1 and len(ss[-1].words) <= 7
        v["payoff_words"] = _clip(0.6 * bool(RESULT.search(tail)) + 0.3 * short + 0.1 * bool(SURPRISE.search(tail)))
        n["payoff_words"] = "the end sounds like a result" if RESULT.search(tail) else "ends on a short line" if short else "no sign of a payoff in the last words"
        e1, e2 = self.edge(i), self.edge(j + 1)
        v["topic_edges"] = None if e1 is None or e2 is None else (e1 + e2) / 2
        n["topic_edges"] = "one subject from edge to edge"
        third = a + (b - a) / 3
        ex = self.series["excitement"]
        calm, hot = mean(ex, a, third), peak(ex, third, b + 1)
        v["energy_change"] = None if calm is None or hot is None else hot - calm
        n["energy_change"] = "the delivery rises"
        v["laughter_after"] = peak(self.series["laughter"], max(a, b - 4), b + 2.5)
        n["laughter_after"] = "laughter or crowd noise at the end"
        v["rate_contrast"] = _spread([x for part in self.rate[i:j + 1] for x in part])
        n["rate_contrast"] = "the pace changes"
        v["loudness_contrast"] = _spread([x for part in self.loud[i:j + 1] for x in part], floor=(self.loud_mid or 0) - 25)
        n["loudness_contrast"] = "quiet and loud parts"
        silent = sum(max(0.0, min(b, y) - max(a, x)) for x, y in self.long_silences) / (b - a)
        v["little_dead_air"] = None if self.an is None else _clip(1 - 2.5 * silent)
        n["little_dead_air"] = f"{silent:.0%} long silence"
        rare = sorted((self.lex.idf[w] for w in self.lex.vector(i, j)), reverse=True)
        v["rare_words"] = sum(rare[:15]) / len(rare[:15]) if rare else None
        n["rare_words"] = "words heard nowhere else in the recording"
        motion = mean(self.series["motion"], a, b)
        v["picture_change"] = None if motion is None else motion + 0.02 * (bisect_right(self.cuts, b) - bisect_left(self.cuts, a))
        n["picture_change"] = "the picture moves"
        v["game_reaction"] = max((x for x in self.reactions[i + len(ss) // 3:j + 1] if x is not None), default=None)
        n["game_reaction"] = "excitement jumps and somebody reacts"
        v["teaching_shape"] = self._teaching(ss) if self.niche == "education" else None
        n["teaching_shape"] = "asks, explains and concludes"
        d = b - a
        v["length_fit"] = _clip(1 - abs(d - self.preferred_s) / (self.preferred_s if d < self.preferred_s else 1.3 * self.preferred_s))
        n["length_fit"] = f"{d:.0f} s"
        return r

    def _reaction(self, s: Sentence) -> float | None:
        jump_to, base = peak(self.series["excitement"], s.start - 1, s.end), mean(self.series["excitement"], s.start - 9, s.start - 2)
        return None if jump_to is None or base is None else _clip(jump_to - base) * (1.0 if REACTION.search(s.text) else 0.4)

    @staticmethod
    def _teaching(ss: Sequence[Sentence]) -> float:
        k = max(1, len(ss) // 3)
        head, middle, tail = (" ".join(s.text for s in part) for part in (ss[:k], ss[k:-k] or ss[k:], ss[-k:]))
        return 0.4 * bool("?" in head or STORY.search(head) or CONTRAST.search(head)) + 0.25 * bool(EXPLAIN.search(middle)) + 0.35 * bool(CONCLUDE.search(tail))


def _spread(x: list[float], floor: float | None = None) -> float | None:
    """Distance between the 10th and 90th percentile."""
    x = sorted(v for v in x if floor is None or v > floor)
    return x[int(0.9 * (len(x) - 1))] - x[int(0.1 * (len(x) - 1))] if len(x) >= 8 else None


def as_ranks(readings: Sequence[Reading]) -> None:
    """Turn the values that only mean something inside one recording into 0..1 by rank. Ties share a rank."""
    for name in RELATIVE:
        known = sorted(r.values[name] for r in readings if r.values.get(name) is not None)      # type: ignore[type-var]
        for r in readings:
            x = r.values.get(name)
            if x is not None:
                r.values[name] = (bisect_left(known, x) + bisect_right(known, x) - 1) / 2 / (len(known) - 1) if len(known) > 1 else None


def text_risks(text: str) -> list[str]:
    """Words that a person or the rules engine should look at. Hints, not findings."""
    out = []
    if ADVERT.search(text):
        out.append("advert")
    if ACCUSE.search(text) and PRIVATE_PERSON.search(text):
        out.append("accuses_private_person")
    return out
