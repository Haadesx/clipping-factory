"""Small deterministic language rules: what must stay together, what is weak, what matters."""
from __future__ import annotations

import re
from collections.abc import Sequence

from clipfactory.core.models import Word

FILLERS = {"um", "umm", "uh", "uhh", "uhm", "erm", "er", "hmm", "mm", "mhm"}
STUTTERS = {"i", "the", "a", "and", "we", "it", "to", "is", "so", "but"}
ARTICLES = {"a", "an", "the", "my", "your", "his", "her", "its", "our", "their", "this", "these", "every", "each"}
PREPOSITIONS = {"of", "in", "on", "at", "to", "for", "with", "from", "by", "as", "into", "about", "than", "over", "under", "through", "per", "except", "without", "behind", "until"}
CONJUNCTIONS = {"and", "or", "but", "because", "if", "when", "while", "that", "which", "who", "so", "where"}
AUX = {"is", "are", "was", "were", "be", "been", "am", "has", "have", "had", "do", "does", "did", "will", "would", "can", "could",
       "should", "may", "might", "must", "not", "isn't", "don't", "can't", "won't", "it's", "that's", "i'm", "you're", "we're", "they're"}
PRONOUNS = {"i", "you", "he", "she", "it", "we", "they", "me", "him", "us", "them", "what", "there", "here"}
WEAK = ARTICLES | PREPOSITIONS | CONJUNCTIONS | AUX | PRONOUNS
VAGUE = {"part", "thing", "things", "way", "time", "stuff", "kind", "lot", "bit", "just", "really", "very", "like", "know", "mean", "going",
         "gonna", "somewhere", "something", "anything", "everything", "someone", "back", "then", "well", "also", "even", "still", "right"}
CONTRAST = {"never", "nothing", "nobody", "zero", "none", "worst", "best", "biggest", "smallest", "wrong", "impossible", "free",
            "opposite", "secret"}
QUALITIES = {"worst", "best", "biggest", "smallest", "wrong", "impossible", "free", "opposite", "secret"}   # these take their noun with them
ASKING = {"why", "how", "when", "where", "which", "whose"}
NEGATIONS = {"not", "isn't", "aren't", "wasn't", "weren't", "don't", "doesn't", "didn't", "never"}
DETERMINERS = ARTICLES | {"some", "any", "no", "that", "those", "one", "two", "both", "all", "another", "more", "most"}
SUBJECTS = {"i", "you", "he", "she", "it", "we", "they", "who", "what", "there", "that's", "it's", "i'm", "he's", "she's", "you're", "we're", "they're",
            "i've", "you've", "we've", "they've", "i'd", "he'd", "she'd", "you'd", "we'd", "they'd", "i'll", "he'll", "she'll", "you'll", "we'll", "they'll", "it'll",
            "there's", "what's", "who's", "here's", "nobody", "everybody", "somebody"}
MODIFIERS = {"very", "really", "so", "too", "just", "only", "even", "quite", "almost", "nearly", "about", "around", "like", "say", "much", "every", "each", "nought",
             "last", "next", "first", "same", "other", "many", "few", "several", "whole", "single", "little", "never", "ever", "tiny", "also", "still", "always"}
NUMBER_WORDS = {"zero", "nought", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen",
                "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty", "forty", "fifty", "sixty",
                "seventy", "eighty", "ninety", "hundred", "thousand", "million", "billion", "trillion", "half", "double", "triple", "twice", "minus"}
ORDINALS = {"first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth", "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth",
            "sixteenth", "seventeenth", "eighteenth", "nineteenth", "twentieth", "thirtieth"}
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


# Two words that make one. House rule: a break between them reads as a mistake even where a comma-free line would allow it.
PAIRS = {("out", "of"), ("next", "to"), ("apart", "from"), ("because", "of"), ("instead", "of"), ("at", "all"), ("a", "lot"), ("lot", "of"), ("kind", "of"),
         ("sort", "of"), ("bit", "of"), ("such", "as"), ("as", "well"), ("going", "to"), ("used", "to"), ("have", "to"), ("had", "to"), ("has", "to"), ("want", "to"),
         ("need", "to"), ("able", "to"), ("got", "to"), ("supposed", "to"), ("look", "at"), ("looked", "at"), ("looks", "at"), ("each", "other"), ("more", "than"),
         ("less", "than"), ("back", "in"), ("back", "up"), ("back", "to"), ("so", "much"), ("too", "much"), ("not", "even"), ("right", "behind"), ("right", "at"),
         ("used", "for"), ("worked", "out"), ("work", "out"), ("find", "out"), ("found", "out"), ("pick", "up"), ("put", "in"), ("gave", "up"), ("give", "up"),
         ("stop", "doing"), ("further", "away"), ("away", "from"), ("in", "front"), ("front", "of"), ("side", "of"), ("most", "of"), ("one", "of"), ("part", "of"),
         ("end", "of"), ("rest", "of"), ("wait", "for"), ("wait", "until"), ("went", "to"), ("go", "to"), ("goes", "to"), ("came", "to"), ("come", "to"), ("up", "to"), ("down", "to"), ("on", "to"), ("sold", "out")}


def leans_on(words: Sequence[Word], k: int) -> bool:
    """Word k cannot be the last thing on a page: it promises a word that has not come yet.

    An object pronoun may close a phrase ("we tuned it"), a subject pronoun, an article or a preposition may not."""
    t = words[k].text
    if k + 1 >= len(words) or ends_sentence(t) or ends_clause(t):
        return False
    w, nxt = low(t), low(words[k + 1].text)
    if w in {"me", "him", "us", "them"}:
        return False
    if w in {"it", "you", "her", "there", "here", "that", "this", "what", "one"}:
        prev = low(words[k - 1].text) if k and not (ends_sentence(words[k - 1].text) or ends_clause(words[k - 1].text)) else ""
        opens = not prev or prev in CONJUNCTIONS or prev in AUX
        return opens or not (nxt in PREPOSITIONS or nxt in CONJUNCTIONS or nxt in ARTICLES or nxt in SUBJECTS)
    if w in {"in", "on", "up", "over", "through", "about"} and (nxt in CONJUNCTIONS or nxt in SUBJECTS - {"it", "you", "her", "what", "there", "nobody", "everybody", "somebody"} or nxt in {"and", "at", "from", "for", "by"}):
        return False                                     # a particle: "we carried it in | and tuned it"
    return w in WEAK or w in ASKING or w in MODIFIERS or w in DETERMINERS or w in SUBJECTS or w.endswith(("n't", "'ve", "'ll", "'d", "'re", "'m"))


def seam(words: Sequence[Word], k: int) -> float:
    """How bad it is to break after word k, 0 (a full stop) to about 6. House rule, after Netflix I.10: before a conjunction,
    a preposition or a new subject is good; between an article, adjective or verb and what it belongs to is not."""
    t = words[k].text
    if k + 1 >= len(words) or ends_sentence(t):
        return 0.0
    if ends_clause(t):
        return 0.4
    a, b = low(t), low(words[k + 1].text)
    c = words[k + 2].text if k + 2 < len(words) else ""
    if leans_on(words, k):
        return 6.0
    if (a, b) in PAIRS or b in {"me", "him", "us", "them"} or (b == "it" and a not in CONJUNCTIONS):
        return 5.0                                       # a verb and the little word it acts on
    if b == "and" and ((a in SCALES and is_number(c)) or (core(t)[:1].isupper() and core(c)[:1].isupper())):
        return 4.5                                       # two hundred and thirty; July and August
    if is_number(t):
        return 4.0
    if b == "of":
        return 3.2
    if b in CONJUNCTIONS or b in SUBJECTS:
        return 1.0
    if b in PREPOSITIONS:
        return 1.6
    if b in DETERMINERS:
        return 2.4                                       # verb | its object
    if b in AUX:
        return 1.9                                       # subject | its verb
    return 3.4                                           # two content words: most often an adjective and its noun


def same_figure(words: Sequence[Word], i: int) -> bool:
    """Word i and the next belong to one figure: "two hundred and thirty"."""
    if i + 1 >= len(words):
        return False
    a, b, before = low(words[i].text), low(words[i + 1].text), low(words[i - 1].text) if i else ""
    after = words[i + 2].text if i + 2 < len(words) else ""
    return (a in SCALES and b == "and" and is_number(after)) or (a == "and" and before in SCALES and is_number(b))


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
    return is_number(text) and low(text) not in {"one", "two", "half", "zero", "ten", "nought"}


def deserves_a_card(words: Sequence[str]) -> bool:
    """A card is for something worth remembering. A small bare number ("23", "10s", "twenty ninth") is not; a phrase, a year or a price is."""
    if len(words) > 2:
        return True
    small = [bool(re.fullmatch(r"\d{1,2}s?", low(w))) or (is_number(w) and not _DIGIT.search(w) and low(w) not in SCALES) or low(w) in ORDINALS for w in words]
    return not all(small)


def readable(text: str) -> str:
    """Caption text as a person would type it: "write\u00a319.99" is two words that the recogniser ran together."""
    return re.sub(r"(?<=[a-z])(?=[$\u20ac\u00a3]\d)", " ", text)


def sentence_starts(words: Sequence[Word]) -> list[bool]:
    out, start = [], True
    for w in words:
        out.append(start)
        start = ends_sentence(w.text)
    return out


def is_name(words: Sequence[Word], i: int, starts: Sequence[bool]) -> bool:
    c = core(words[i].text)
    if starts[i] and ends_clause(words[i].text):         # "Oh, Theo."
        return False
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
    out: list[bool] = []
    for i in range(len(words) - 1):
        a, b = words[i], words[i + 1]
        if ends_sentence(a.text) or ends_clause(a.text) or a.speaker != b.speaker:
            out.append(False)
            continue
        la, lb = low(a.text), low(b.text)
        name = is_name(words, i, starts) and is_name(words, i + 1, starts)
        title = la in TITLES
        number = is_number(a.text) and (is_number(b.text) or lb in UNITS or lb in ORDINALS)
        thing = la in QUALITIES and lb not in WEAK and lb not in VAGUE - {"thing", "things", "way", "time"}
        out.append(name or title or number or thing)
    return out + [False]
