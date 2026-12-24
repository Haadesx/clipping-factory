import re

import pytest
from build import ana, cand, face, say, src, tr

from clipfactory.core.models import CaptionWord
from clipfactory.editing import ass, build_plan, load_profile, load_style, names
from clipfactory.editing.captions import display, paginate, place, too_fast
from clipfactory.editing.emphasis import choose, score_words
from clipfactory.editing.textrules import WEAK, bonds, ends_sentence, leans_on, low

TEXT = ("Your fridge can't make cold. Nothing can. In many fridges, that liquid boils at minus twenty-six Celsius, colder than your freezer. "
        "Marie Curie won 2 Nobel prizes and spent $4.5 million dollars before Dr. Smith arrived in New York at 3 p.m. to complain about it. Why?")


def caps(text=TEXT, rate=0.3, style="podcast_clean", speaker=None):
    ws = say(text, rate=rate, speaker=speaker)
    st = load_style(style)
    flags = choose(ws, score_words(ws, ana()), st.emphasis)
    return [CaptionWord(text=w.text, out_start=w.start, out_end=w.end, emphasis=f, speaker=w.speaker) for w, f in zip(ws, flags, strict=True)]


def pages(style, profile="shorts", rate=0.3, text=TEXT):
    st, pr = load_style(style, load_profile(profile).aspect), load_profile(profile)
    c = caps(text, rate, style)
    return paginate(c, st, pr, 30, c[-1].out_end + 1), st, pr, c


ALL = [(s, p) for s in names("styles") for p in names("profiles")]


@pytest.mark.parametrize("style,profile", ALL)
def test_pages_keep_every_word_in_order_on_two_lines_inside_the_safe_area(style, profile):
    got, st, pr, words = pages(style, profile)
    assert [w.text for p in got for ln in p.lines for w in ln] == [w.text for w in words]
    for a, b in zip(got, got[1:], strict=False):
        assert b.out_start >= a.out_end - 1e-9
    for p in got:
        assert 1 <= len(p.lines) <= st.captions.max_lines
        for at in ((0.0, -1), (0.3, -1), (0.5, 0), (0.62, 1), (1.0, 1)):
            box = place(p, st, pr, at)
            assert box.x0 >= pr.safe.left - 1 and box.x1 <= pr.width - pr.safe.right + 1
            assert box.y0 >= pr.safe.top - 1 and box.y1 <= pr.height - pr.safe.bottom + 1


@pytest.mark.parametrize("style", names("styles"))
def test_names_and_numbers_are_never_split(style):
    got, *_ = pages(style)
    texts = [" ".join(w.text for ln in p.lines for w in ln) for p in got]
    lines = [" ".join(w.text for w in ln) for p in got for ln in p.lines]
    for keep in ("Marie Curie", "Dr. Smith", "New York", "3 p.m."):
        assert any(keep in t for t in lines), (keep, lines)
    for keep in ("Marie Curie", "minus twenty-six Celsius,", "$4.5 million dollars", "Dr. Smith", "New York", "3 p.m."):
        assert any(keep in t for t in texts), (keep, texts)


@pytest.mark.parametrize("style", names("styles"))
def test_pages_rarely_end_on_a_weak_word(style):
    got, *_ = pages(style)
    last = [p.lines[-1][-1].text for p in got]
    weak = [w for w in last if low(w) in WEAK and not ends_sentence(w)]
    assert not weak, last


def test_page_is_up_before_its_first_word_and_covers_its_last():
    got, *_ = pages("kinetic_bold")
    for p in got:
        w = [x for ln in p.lines for x in ln]
        assert p.out_start <= w[0].out_start + 1 / 30 and w[0].out_start - p.out_start <= 0.1
        assert p.out_end >= w[-1].out_end - 0.08


def test_speakers_never_share_a_page():
    st, pr = load_style("podcast_clean"), load_profile("shorts")
    c = caps("I think so", speaker="A") + [w.model_copy(update={"out_start": w.out_start + 0.9, "out_end": w.out_end + 0.9}) for w in caps("no you do not", speaker="B")]
    for p in paginate(c, st, pr, 30, 5):
        assert len({w.speaker for ln in p.lines for w in ln}) == 1


def test_a_page_ends_where_the_block_moves():
    st, pr = load_style("podcast_clean"), load_profile("shorts")
    c = caps("we went over there and then came back home")
    t = c[4].out_start - 0.01
    got = paginate(c, st, pr, 30, 5, [(t, True)])
    assert any(p.lines[0][0].text == "and" for p in got)


def test_one_huge_word_is_shrunk_to_fit():
    st, pr = load_style("kinetic_bold"), load_profile("shorts")
    c = [CaptionWord(text="Donaudampfschifffahrtsgesellschaft", out_start=0, out_end=1, emphasis=True)]
    box = place(paginate(c, st, pr, 30, 2)[0], st, pr, (0.6, 0))
    assert box.x0 >= pr.safe.left and box.x1 <= pr.width - pr.safe.right


def test_display_rules():
    k, p = load_style("kinetic_bold"), load_style("podcast_clean")
    assert display("cold.", k) == "COLD" and display("Why?", k) == "WHY?" and display("$4.5", k) == "$4.5" and display("can't", k) == "CAN'T"
    assert display("cold.", p) == "cold."


def test_bonds():
    ws = say("then Marie Curie paid 5 dollars. In May we left")
    b = bonds(ws)
    t = [w.text for w in ws]
    assert b[t.index("Marie")] and b[t.index("5")] and not b[t.index("dollars.")] and not b[t.index("then")]


def stressed(text: str, supplied=(), style="kinetic_bold", rate=0.5) -> list[str]:
    ws = say(text, rate=rate)
    return [w.text for w, x in zip(ws, choose(ws, score_words(ws, ana(), supplied), load_style(style).emphasis), strict=True) if x]


def test_emphasis_goes_to_the_number_the_name_or_the_word_the_line_turns_on():
    assert stressed("we sold about 40 percent of the boats before lunch") == ["40", "percent"]
    assert stressed("the last one was built by Marie Curie in a shed") == ["Marie", "Curie"]
    assert stressed("we count them in twos, not in tens") == ["twos,"]
    assert stressed("we sold the boat with the hole", ["hole"]) == ["hole"]
    assert stressed("We just kept going and it was really quite something") == []       # nothing to stress is an answer


@pytest.mark.parametrize("style", names("styles"))
def test_one_emphasis_in_a_sentence_and_no_word_twice(style):
    text = "We sold 40 boats to Marie Curie before May 5. Nobody noticed. Nobody at all. In 1912 there were 12 people from New York on the 3 boats."
    ws = say(text, rate=0.5)
    f = choose(ws, score_words(ws, ana()), load_style(style).emphasis)
    groups, sentence = [], []
    for w, x in zip(ws, f, strict=True):
        sentence.append(x)
        if ends_sentence(w.text):
            groups.append(sum(1 for i, v in enumerate(sentence) if v and not (i and sentence[i - 1])))
            sentence = []
    assert max(groups) <= 1 and sum(groups) >= 1
    on = [low(w.text) for w, x in zip(ws, f, strict=True) if x]
    assert on.count("nobody") <= 1 and not {"the", "of", "to", "we", "at", "all"} & set(on)


def test_somebody_being_called_is_not_news():
    assert "Theo." not in stressed("It was in the hall. Oh, Theo. You left it there again.")


PHRASES = ("He told me that the most dangerous thing in the house is not the oven. We tuned it for two hours, and then the woman who lived there "
           "made us sandwiches because she thought that we were from the council.")


@pytest.mark.parametrize("style", names("styles"))
def test_pages_break_between_clauses_and_never_hang_a_word(style):
    got, *_ = pages(style, text=PHRASES)
    ws = [w for p in got for ln in p.lines for w in ln]
    ends, k = [], 0
    for p in got:
        k += sum(map(len, p.lines))
        ends.append(k - 1)
    as_said = say(PHRASES)
    assert [w.text for w in ws] == [w.text for w in as_said]
    assert not [as_said[e].text for e in ends if leans_on(as_said, e)]
    for word in ("hours,", "oven."):
        assert [w.text for w in as_said].index(word) in ends, [as_said[e].text for e in ends]


@pytest.mark.parametrize("style,profile", ALL)
@pytest.mark.parametrize("rate", [0.11, 0.16, 0.22])
def test_fast_speech_never_makes_a_page_the_validator_refuses(style, profile, rate):
    for p in pages(style, profile, rate)[0]:
        n = sum(len(display(w.text, load_style(style))) for ln in p.lines for w in ln) + sum(map(len, p.lines)) - 1
        assert not too_fast(n, p.out_end - p.out_start) or sum(map(len, p.lines)) == 1, p


def test_a_glance_is_allowed_to_be_quick():
    assert not too_fast(14, 0.26) and too_fast(15, 0.26) and too_fast(14, 0.2) and not too_fast(29, 1.0) and too_fast(31, 1.0)


@pytest.mark.parametrize("style", names("styles"))
def test_every_word_stands_still_while_the_words_around_it_are_spoken(style):
    """The highlight and the emphasis may change colour or weight, never the place of a word: 0 px, for every word on every page."""
    s, src_ = load_style(style), say("Nothing gets colder than 26 degrees in here, and Marie Curie knew that before we did.", start=0.5)
    p = build_plan(cand(0.5, src_[-1].end), tr(src_), ana(tracks=[face(0, 0.45)]), src(), style, "shorts", use=None)
    seen: dict[tuple, set] = {}
    for ln in ass.build(p, s, load_profile("shorts")).render().splitlines():
        if not ln.startswith("Dialogue: 20,"):
            continue
        body = ln.split(",", 9)[9]
        at = re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", body)
        assert at and "\\move" not in body and "\\an5" in body, body    # a pop grows from the middle of its own word
        text = re.sub(r"\{[^}]*\}", "", body)
        page = next(i for i, g in enumerate(p.captions) if secs(ln.split(",")[1]) < g.out_end - 1e-3)
        seen.setdefault((page, text, round(float(at[1]) / 4), round(float(at[2]) / 4)), set()).add((at[1], at[2]))
    assert len(seen) >= len(src_) - 1 and all(len(v) == 1 for v in seen.values()), {k: v for k, v in seen.items() if len(v) > 1}


def secs(x: str) -> float:
    h, m, s = x.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def test_styles_say_the_spoken_word_and_the_key_word_differently():
    """Five ways to mark speech, and none shared."""
    assert len({load_style(n).captions.mode for n in names("styles")}) == len(names("styles"))
