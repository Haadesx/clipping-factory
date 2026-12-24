"""Do the captions say what is heard? The finished sound is transcribed again and compared word by word."""
from __future__ import annotations

import re
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from statistics import median
from typing import Any

from ..core.models import EditPlan
from ..editing.textrules import FILLERS
from ..media.asr import AsrConfig, Transcriber, make_transcriber, transcribe_words
from ..media.audio import extract_pcm

_ONES = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_ONES |= {"nought": 0, "naught": 0}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_BIG = {"hundred": 100, "thousand": 1000, "million": 10**6, "billion": 10**9}
_SAME = {"okay": "ok", "'cause": "because", "cause": "because", "cuz": "because", "gonna": "goingto", "wanna": "wantto", "mum": "mom", "colour": "color",
         "%": "percent", "alright": "allright", "til": "until", "till": "until", "yeah": "yes", "yep": "yes", "nope": "no", "ohh": "oh", "whoah": "whoa"}


_LAUGH = re.compile(r"(?:h[ae]h?){2,}|hah?|heh")        # no two engines write a laugh alike
_MONEY = {"$": "dollars", "\u20ac": "euros", "\u00a3": "pounds"}


@dataclass
class Token:
    text: str
    i: int                                               # index of its first word in the list it came from
    j: int                                               # one past its last word


@dataclass
class Heard:
    text: str
    start: float
    end: float
    prob: float | None


def tokens(words: Sequence[str]) -> list[Token]:
    """Words reduced to what is said: no case, no punctuation, numbers as digits, fillers gone."""
    flat: list[Token] = []
    for i, w in enumerate(words):
        w = w.lower().replace("\u2019", "'").replace("%", " percent").replace("&", " and ")
        w = re.sub(r"(?<=\d),(?=\d{3})", "", w)
        w = re.sub(r"([$\u20ac\u00a3])(\d[\d.]*)", lambda m: f" {m[2]} {_MONEY[m[1]]} ", w)
        for part in re.split(r"[\s\-\u2010-\u2015/]+", w):
            part = re.sub(r"^[^\w]+|[^\w]+$", "", re.sub(r"[^\w'.]", "", part))
            part = part.replace("'", "") if part not in ("'cause",) else part
            if part and part not in FILLERS and part not in ("ah", "mm", "mhm") and not _LAUGH.fullmatch(part):
                flat.append(Token(_SAME.get(part, part), i, i + 1))
    return _numbers(flat)


def _numbers(flat: list[Token]) -> list[Token]:
    """"seventeen fifty two", "1752" and "1,752" become the same token."""
    out: list[Token] = []
    k = 0
    while k < len(flat):
        if not _is_number(flat[k].text):
            out.append(flat[k])
            k += 1
            continue
        first, groups, total, now = k, [], 0, None       # total: finished thousands; now: the part being built
        while k < len(flat):
            t = flat[k].text
            if t == "and" and flat[k - 1].text in _BIG and k + 1 < len(flat) and _is_number(flat[k + 1].text):
                pass
            elif t == "point" and k > first and k + 1 < len(flat) and _is_number(flat[k + 1].text):
                if now is not None:
                    groups.append(str(total + now))
                total, now = 0, None
                groups.append(".")
            elif t == "hundred" and now is not None:
                now *= 100
            elif t in _BIG and now is not None:
                total, now = total + now * _BIG[t], 0
            elif t in _TENS or t in _ONES:
                v = _TENS.get(t, _ONES.get(t, 0))
                if now is not None and ((v < 10 and 20 <= now % 100 and now % 10 == 0) or (now % 100 == 0 and (now or total))):
                    now += v
                else:
                    if now is not None:
                        groups.append(str(total + now))
                    total, now = 0, v
            elif _is_number(t):
                if now is not None:
                    groups.append(str(total + now))
                total, now = 0, None
                groups.append(re.sub(r"(st|nd|rd|th|s)$", "", t))
            else:
                break
            k += 1
        if now is not None:
            groups.append(str(total + now))
        out.append(Token("".join(groups), flat[first].i, flat[k - 1].j))
    return out


def _is_number(t: str) -> bool:
    return t in _ONES or t in _TENS or bool(re.fullmatch(r"\d+(\.\d+)?(st|nd|rd|th|s)?", t))


def align(a: Sequence[Token], b: Sequence[Token]) -> list[tuple[int | None, int | None]]:
    """Least-edits alignment. A pair (i, None) is a word of ``a`` that ``b`` lacks."""
    n, m = len(a), len(b)
    cost = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        cost[i][0] = i * 2
    for j in range(m + 1):
        cost[0][j] = j * 2
    for i in range(1, n + 1):
        row, up, x = cost[i], cost[i - 1], a[i - 1].text
        for j in range(1, m + 1):
            row[j] = min(up[j - 1] + (0 if x == b[j - 1].text else 3), up[j] + 2, row[j - 1] + 2)
    out: list[tuple[int | None, int | None]] = []
    i, j = n, m
    while i or j:
        if i and j and cost[i][j] == cost[i - 1][j - 1] + (0 if a[i - 1].text == b[j - 1].text else 3):
            i, j = i - 1, j - 1
            out.append((i, j))
        elif i and cost[i][j] == cost[i - 1][j] + 2:
            i -= 1
            out.append((i, None))
        else:
            j -= 1
            out.append((None, j))
    return out[::-1]


def alike(a: str, b: str) -> bool:
    """A near miss of the recogniser ("Theo", "Teo"), or the same letters split differently ("every day")."""
    return a == b or (len(a) > 2 and SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.74)


@dataclass
class Difference:
    shown: str
    heard: str
    first: int                                           # caption word index where it starts
    count: int                                           # caption words involved
    prob: float | None                                   # the recogniser's own confidence in what it heard
    near: bool


@dataclass
class Compared:
    engine: str
    heard: list[Heard]
    shown: int                                           # tokens
    errors: int
    differences: list[Difference] = field(default_factory=list)
    offsets: list[tuple[float, float]] = field(default_factory=list)   # caption time, caption minus sound

    @property
    def rate(self) -> float:
        return self.errors / max(1, self.shown)

    def offset(self) -> float | None:
        return median(d for _, d in self.offsets) if len(self.offsets) >= 5 else None

    def drift(self) -> float | None:
        n = len(self.offsets) // 3
        if n < 5:
            return None
        ds = [d for _, d in self.offsets]
        return median(ds[-n:]) - median(ds[:n])


def compare(shown: Sequence[tuple[str, float]], heard: Sequence[Heard], engine: str = "") -> Compared:
    """``shown`` are the caption words with the time each is lit."""
    a, b = tokens([w for w, _ in shown]), tokens([h.text for h in heard])
    out = Compared(engine, list(heard), len(a), 0)
    path, k = align(a, b), 0
    while k < len(path):
        i, j = path[k]
        if i is not None and j is not None and a[i].text == b[j].text:
            out.offsets.append((shown[a[i].i][1], shown[a[i].i][1] - heard[b[j].i].start))
            k += 1
            continue
        e = k
        while e < len(path) and not (path[e][0] is not None and path[e][1] is not None and a[path[e][0]].text == b[path[e][1]].text):   # type: ignore[index]
            e += 1
        ta, tb = [a[i] for i, _ in path[k:e] if i is not None], [b[j] for _, j in path[k:e] if j is not None]
        sa, sb = "".join(t.text for t in ta), "".join(t.text for t in tb)
        near = alike(sa, sb)
        after = next((a[i].i for i, _ in path[e:] if i is not None), len(shown))
        probs = [p for t in tb for h in heard[t.i:t.j] if (p := h.prob) is not None]
        out.differences.append(Difference(" ".join(shown[x][0] for t in ta for x in range(t.i, t.j)), " ".join(heard[x].text for t in tb for x in range(t.i, t.j)),
                                          ta[0].i if ta else min(after, max(0, len(shown) - 1)), sum(t.j - t.i for t in ta),
                                          min(probs) if probs else None, near))
        out.errors += 0 if near else max(len(ta), len(tb))
        k = e
    return out


@lru_cache(maxsize=2)
def _engine(cfg: AsrConfig) -> Transcriber:
    return make_transcriber(cfg)


def listen(path: str | Path, cfg: AsrConfig, engine: Transcriber | None = None) -> tuple[list[Heard], str]:
    engine = engine or _engine(cfg)
    work = cfg.work_dir / "qa"
    pcm = extract_pcm(path, work, threads=cfg.threads)
    parts = work / f"asr-{pcm.path.stem}"
    try:
        words, _, report = transcribe_words(pcm, engine, cfg, parts)
    finally:                                             # a clip is heard once; what is left of it would stay for good
        shutil.rmtree(parts, ignore_errors=True)
        pcm.path.unlink(missing_ok=True)
    return [Heard(w.text, w.start, w.end, w.prob) for w in words], report.engine


def shown_words(plan: EditPlan) -> list[tuple[str, float, int]]:
    """Every caption word: text, when it is lit, and its page."""
    return [(w.text, w.out_start, i) for i, p in enumerate(plan.captions) for ln in p.lines for w in ln]


def page_errors(plan: EditPlan, got: Compared) -> list[tuple[int, int, int, float | None]]:
    """(page, wrong words, words, lowest confidence in what was heard) for pages with clear differences."""
    page = [i for _, _, i in shown_words(plan)]
    size = {i: page.count(i) for i in set(page)}
    bad: dict[int, list[Any]] = {}
    for d in got.differences:
        if d.near:
            continue
        for x in range(d.first, d.first + d.count):
            row = bad.setdefault(page[x], [0, d.prob])
            row[0] += 1
            if d.prob is not None:
                row[1] = d.prob if row[1] is None else min(row[1], d.prob)
    return [(i, n, size[i], p) for i, (n, p) in sorted(bad.items())]
