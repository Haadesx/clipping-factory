"""Small deterministic language rules: what must stay together, what is weak, what matters."""
from __future__ import annotations

import re
from collections.abc import Sequence

from clipfactory.core.models import Word

FILLERS = {"um", "umm", "uh", "uhh", "uhm", "erm", "er", "hmm", "mm", "mhm"}
STUTTERS = {"i", "the", "a", "and", "we", "it", "to", "is", "so", "but"}
ARTICLES = {"a", "an", "the", "my", "your", "his", "her", "its", "our", "their", "this", "these", "every", "each"}
PREPOSITIONS = {"of", "in", "on", "at", "to", "for", "with", "from", "by", "as", "into", "about", "than", "over", "under", "through", "per"}
CONJUNCTIONS = {"and", "or", "but", "because", "if", "when", "while", "that", "which", "who", "so", "where"}
AUX = {"is", "are", "was", "were", "be", "been", "am", "has", "have", "had", "do", "does", "did", "will", "would", "can", "could",
       "should", "may", "might", "must", "not", "isn't", "don't", "can't", "won't", "it's", "that's", "i'm", "you're", "we're", "they're"}
PRONOUNS = {"i", "you", "he", "she", "it", "we", "they", "me", "him", "us", "them", "what", "there", "here"}
WEAK = ARTICLES | PREPOSITIONS | CONJUNCTIONS | AUX | PRONOUNS
VAGUE = {"part", "thing", "things", "way", "time", "stuff", "kind", "lot", "bit", "just", "really", "very", "like", "know", "mean", "going",
         "gonna", "somewhere", "something", "anything", "everything", "someone", "back", "then", "well", "also", "even", "still", "right"}
CONTRAST = {"never", "nothing", "nobody", "only", "zero", "none", "worst", "best", "biggest", "wrong", "impossible", "instead", "free",
            "opposite", "secret"}
NUMBER_WORDS = {"zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen",
                "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty", "forty", "fifty", "sixty",
                "seventy", "eighty", "ninety", "hundred", "thousand", "million", "billion", "trillion", "half", "double", "triple", "twice", "minus"}
SCALES = {"hundred", "thousand", "million", "billion", "trillion"}
UNITS = SCALES | {"percent", "dollars", "dollar", "cents", "degrees", "degree", "celsius", "fahrenheit", "years", "year", "days", "day", "hours",
                  "hour", "minutes", "minute", "seconds", "second", "weeks", "months", "times", "people", "users", "miles", "kilometers",
                  "kilometres", "meters", "metres", "feet", "inches", "pounds", "kilos", "grams", "k", "bucks", "euros", "am", "pm", "p.m", "a.m", "x"}
TITLES = {"mr", "mrs", "ms", "dr", "prof", "sir", "saint", "st"}

_DIGIT = re.compile(r"\d")
_STRIP = re.compile(r"^[^\w$€£#@+-]+|[^\w%$€£+°]+$")


def core(text: str) -> str:
    return _STRIP.sub("", text)


def low(text: str) -> str:
    return core(text).lower().replace("\u2019", "'")


def ends_sentence(text: str) -> bool:
    t = text.rstrip("\"')\u201d\u2019")
    return t.endswith((".", "?", "!", "\u2026")) and low(t) not in TITLES and not re.fullmatch(r"(?:[A-Za-z]\.)+", t)


def ends_clause(text: str) -> bool:
    return text.rstrip("\"')\u201d\u2019").endswith((",", ";", ":", "\u2014", "-"))


def is_filler(text: str) -> bool:
    return low(text) in FILLERS


def is_number(text: str) -> bool:
    w = low(text)
    if _DIGIT.search(w):
        return True
    parts = w.split("-")
    return bool(w) and all(p in NUMBER_WORDS for p in parts)


def is_strong_number(text: str) -> bool:
    """'one' and 'two' are mostly pronouns or glue in speech; digits and larger numbers are facts."""
    return is_number(text) and low(text) not in {"one", "two", "half", "zero", "ten"}


def sentence_starts(words: Sequence[Word]) -> list[bool]:
    out, start = [], True
    for w in words:
        out.append(start)
        start = ends_sentence(w.text)
    return out


def is_name(words: Sequence[Word], i: int, starts: Sequence[bool]) -> bool:
    c = core(words[i].text)
    if len(c) < 2 or not c[0].isupper() or low(c) in WEAK or c.lower().startswith(("i'", "i\u2019")):
        return False
    return not starts[i] or (i + 1 < len(words) and not starts[i + 1] and core(words[i + 1].text)[:1].isupper()
                             and low(words[i + 1].text) != "i" and not low(words[i + 1].text).startswith("i'"))


def bonds(words: Sequence[Word]) -> list[bool]:
    """bonds[i] is True when words i and i+1 must not be separated by a page or line break.

    Names and numbers per the Netflix English timed text guide, I.10 (do not split a first name from a
    last name); number + unit is a house rule for the same reason.
    """
    starts = sentence_starts(words)
    out = []
    for i in range(len(words) - 1):
        a, b = words[i], words[i + 1]
        if ends_sentence(a.text) or ends_clause(a.text) or a.speaker != b.speaker:
            out.append(False)
            continue
        la, lb = low(a.text), low(b.text)
        name = is_name(words, i, starts) and is_name(words, i + 1, starts)
        title = la in TITLES
        number = is_number(a.text) and (is_number(b.text) or lb in UNITS)
        out.append(name or title or number)
    return out + [False]
