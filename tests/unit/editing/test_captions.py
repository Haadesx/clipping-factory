import pytest
from build import ana, say

from clipfactory.core.models import CaptionWord
from clipfactory.editing import load_profile, load_style, names
from clipfactory.editing.captions import display, paginate, place
from clipfactory.editing.emphasis import choose, score_words
from clipfactory.editing.textrules import WEAK, bonds, ends_sentence, low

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
    assert len(weak) <= 0.2 * len(last), last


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


def test_emphasis_prefers_numbers_names_and_supplied_words():
    ws = say("we sold about 40 percent of the boats to Marie Curie before lunch and nobody noticed the hole", rate=0.5)
    st = load_style("kinetic_bold")
    f = choose(ws, score_words(ws, ana()), st.emphasis)
    on = {w.text for w, x in zip(ws, f, strict=True) if x}
    assert {"40", "percent", "Marie", "Curie", "nobody"} <= on and not on & {"the", "of", "to", "we"}
    f2 = choose(ws, score_words(ws, ana(), ["hole"]), st.emphasis)
    assert f2[-1]
