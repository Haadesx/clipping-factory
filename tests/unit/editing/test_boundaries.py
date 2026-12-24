from fractions import Fraction

import pytest
from build import ana, cand, say

from clipfactory.core.models import SignalSeries, Word
from clipfactory.editing.boundaries import clean_words, cold_open, lead_voice, refine_window, tighten
from clipfactory.editing.styles import Tighten

CFG = Tighten()
F30 = Fraction(30)


def inside(cuts, w):
    return any(c.start <= w.start + 1e-6 and w.end <= c.end + 1e-6 for c in cuts)


def test_window_snaps_to_sentences_with_breath():
    ws = say("This came before. The clip really starts here and it ends right here. After that.", start=1.0)
    s, e, i, j, _ = refine_window(cand(ws[4].start, ws[10].end), ws, [], 60, CFG)
    assert ws[i].text == "The" and ws[j - 1].text == "here."
    assert ws[i - 1].end <= s < ws[i].start
    assert ws[j - 1].end < e <= ws[j].start


def test_window_never_reaches_into_a_neighbouring_word():
    ws = [Word(text="Before.", start=0, end=1.0), Word(text="Start", start=1.02, end=1.4), Word(text="end.", start=1.5, end=1.9), Word(text="Next", start=1.92, end=2.3)]
    s, e, *_ = refine_window(cand(1.0, 1.9), ws, [], 10, CFG)
    assert 1.0 <= s <= 1.02 and 1.9 <= e <= 1.92


def test_window_starts_on_a_picture_cut_inside_the_breath():
    ws = say("Hello there my friend.", start=2.0)
    s, *_ = refine_window(cand(2, 3.2), ws, [1.95], 10, CFG)
    assert s == 1.95


def test_long_pause_is_shortened_not_removed():
    ws = say("one thing led to another and then it all fell apart badly.", gaps={5: 1.5})
    ed = tighten(ws, 0.3, ws[-1].end + 0.3, ana(), CFG, F30)
    assert len(ed.cuts) == 2
    gap = (ed.cuts[0].end - ws[5].end) + (ws[6].start - ed.cuts[1].start)
    assert CFG.keep_gap_s * 0.7 <= gap <= CFG.keep_gap_s + 0.08


@pytest.mark.parametrize("text,after", [("So what did he say to them? Absolutely nothing at all my friend.", 6), ("He walked all the way over there. It was closed.", 6)])
def test_comic_pause_keeps_more(text, after):
    ws = say(text, gaps={after: 1.6})
    ed = tighten(ws, 0.3, ws[-1].end + 0.3, ana(), CFG.model_copy(update={"min_piece_s": 0.3}), F30)
    gap = (ed.cuts[0].end - ws[after].end) + (ws[after + 1].start - ed.cuts[1].start)
    assert gap >= CFG.dramatic_keep_s - 0.02


def test_laughter_and_noise_are_left_alone():
    ws = say("one thing led to another and then it all fell apart badly.", gaps={5: 1.5})
    laugh = ana(signals=[SignalSeries(name="laughter", hop_s=0.5, values=[0, 0, 0, 0, 0, 1, 1, 1, 0, 0, 0, 0])])
    assert len(tighten(ws, 0.3, 6, laugh, CFG, F30).cuts) == 1
    loud = ana(silences=[(0.0, 0.2)])                    # silence was measured, and this gap is not silent
    assert len(tighten(ws, 0.3, 6, loud, CFG, F30).cuts) == 1


def test_filler_comes_out_whole_and_leaves_the_captions():
    ws = say("we thought about it for um a very long time before we moved again.", gaps={4: 0.15, 5: 0.15, 3: 0.0})
    ed = tighten(ws, 0.3, ws[-1].end + 0.3, ana(), CFG, F30)
    assert [r[2] for r in ed.removed] == ["filler"] and [c.reason for c in ed.cuts] == [None, "filler"]
    assert all(w.text != "um" for w in ed.words)
    um = next(w for w in ws if w.text == "um")
    assert not any(c.start < um.end - 0.05 and um.start + 0.05 < c.end for c in ed.cuts)


def test_guessed_word_times_are_not_cut_by():
    ws = say("we thought about it for um a very long time before we moved again.", gaps={4: 0.15, 5: 0.15, 8: 1.5})
    guessed = [w.model_copy(update={"timing": "interpolated"}) for w in ws]
    assert len(tighten(ws, 0.3, ws[-1].end + 0.3, ana(), CFG, F30).cuts) == 3
    assert len(tighten(guessed, 0.3, ws[-1].end + 0.3, ana(), CFG, F30).cuts) == 1
    quiet = ana(silences=[(ws[8].end, ws[9].start)])     # a measured silence is still a silence
    assert [c.reason for c in tighten(guessed, 0.3, ws[-1].end + 0.3, quiet, CFG, F30).cuts] == [None, "pause"]


def test_filler_without_air_is_not_cut():
    ws = [Word(text="for", start=0, end=1), Word(text="um", start=1.0, end=1.3), Word(text="ages.", start=1.3, end=2.5)]
    assert len(tighten(ws, 0, 2.5, ana(), CFG.model_copy(update={"min_piece_s": 0.1}), F30).cuts) == 1


@pytest.mark.parametrize("fps", [Fraction(30), Fraction(24000, 1001), Fraction(60), Fraction(25)])
def test_no_kept_word_is_ever_cut_and_pieces_are_whole_frames(fps):
    text = "um so the thing is uh that we we never really knew what it was. Did we? No. Then um it came back to us and I I said fine."
    ws = say(text, gaps={0: 0.2, 4: 0.3, 5: 0.4, 13: 1.4, 15: 2.0, 16: 0.9, 18: 0.2, 25: 0.5})
    ed = tighten(ws, 0.3, ws[-1].end + 0.4, ana(), CFG.model_copy(update={"min_piece_s": 0.4}), fps)
    assert len(ed.cuts) > 2
    for w in ed.words:
        assert inside(ed.cuts, w), w
    for c in ed.cuts:
        n = (c.end - c.start) * float(fps)
        assert abs(n - round(n)) < 1e-6
    assert all(b.start > a.end for a, b in zip(ed.cuts, ed.cuts[1:], strict=False))


def test_removal_lands_on_a_nearby_scene_cut():
    ws = say("one thing led to another and then it all fell apart badly.", gaps={5: 1.5})
    a = ws[5].end + 0.22                                  # a cut a few frames after the pause would start being removed
    ed = tighten(ws, 0.3, ws[-1].end + 0.3, ana(cuts=[a]), CFG, F30)
    assert abs(ed.cuts[0].end - a) <= 0.5 / 30 + 1e-6


def test_clean_words_repairs_overlaps():
    ws = clean_words([Word(text="b", start=1.0, end=1.5), Word(text="a", start=0.5, end=1.2), Word(text=" ", start=2, end=3), Word(text="c", start=1.5, end=1.5)])
    assert [w.text for w in ws] == ["a", "b", "c"]
    assert all(a.end <= b.start + 1e-9 for a, b in zip(ws, ws[1:], strict=False)) and all(w.end > w.start for w in ws)


def test_the_end_holds_over_a_laugh_but_not_over_silence():
    ws = say("So I said that is not my piano at all.", start=1.0)
    last = ws[-1].end
    c = cand(1.0, last)
    laugh = ana(silences=[(last + 1.5, last + 4.0)])
    _, e, *_ = refine_window(c, ws, [], 60, CFG, laugh)
    assert last + 1.4 <= e <= last + 1.8
    _, e, *_ = refine_window(c, ws, [], 60, CFG, ana(silences=[(last + 0.1, last + 4.0)]))
    assert e <= last + CFG.tail_s + 1e-6
    _, e, *_ = refine_window(c, ws, [], 60, CFG, ana(silences=[(50.0, 51.0)]))
    assert e <= last + 2.2 + 1e-6                        # a crowd that goes on for a minute is not held for a minute


def test_two_people_at_once_give_one_line_of_captions():
    a = say("this is what the first of us is telling everybody now.", start=1.0, speaker="A")
    b = say("no it is not", start=2.0, speaker="B")
    words = clean_words(a + b)
    kept, under = lead_voice(words)
    assert [w.text for w in kept] == [w.text for w in a] and {w.speaker for w in under} == {"B"}
    calm = say("One after the other.", speaker="A") + say("Like this here.", start=3.0, speaker="B")
    assert lead_voice(calm) == (calm, [])


def test_words_under_another_voice_are_never_cut_through():
    ws = say("one thing led to another and then it all fell apart badly.", gaps={5: 1.5})
    under = [Word(text="right", start=ws[5].end + 0.5, end=ws[5].end + 0.9, speaker="B")]
    assert len(tighten(ws, 0.3, ws[-1].end + 0.3, ana(), CFG, F30, under).cuts) == 1


def test_the_pause_before_the_payoff_is_kept():
    ws = say("one thing led to another and then it all fell apart badly over there my friend.", gaps={5: 1.6})
    kept = []
    for payoff in (None, ws[6].start):
        ed = tighten(ws, 0.3, ws[-1].end + 0.3, ana(), CFG, F30, payoff=payoff)
        kept.append((ed.cuts[0].end - ws[5].end) + (ws[6].start - ed.cuts[1].start))
    assert kept[0] < CFG.keep_gap_s + 0.08 and kept[1] >= CFG.dramatic_keep_s - 0.02 and kept[1] > kept[0] + 0.1


STORY = "We looked for the engine fault for most of a week. Then late on Friday evening somebody opened the wrong door. The gearbox had no oil at all! And that was the end of the week."


def opener(text=STORY, **kw):
    cfg = CFG.model_copy(update={"cold_open_s": 3.0})
    ws = say(text, start=1.0, rate=0.5)
    k = next(i for i, w in enumerate(ws) if w.text == "The")
    end = next(w for w in ws[k:] if w.text.endswith(("!", ".")))
    c = cand(1.0, ws[-1].end, **{"payoff_start": ws[k].start, "payoff_end": end.end, "hook": "What was wrong with the gearbox", **kw})
    return cold_open(c, ws, 1.0, cfg, F30), ws, k


def test_cold_open_replays_a_whole_line_of_three_seconds_or_less():
    got, ws, k = opener(STORY.replace("no oil at all", "no oil"))
    assert got
    cut, said = got
    assert " ".join(w.text for w in said) == "The gearbox had no oil!" and cut.reason == "cold_open" and cut.end - cut.start <= 3.0
    assert cut.start <= ws[k].start and ws[k - 1].end <= cut.start + 1e-6


@pytest.mark.parametrize("text,kw", [
    (STORY.replace("no oil at all", "no oil"), {"category": "humor"}),               # the punchline first is no joke
    (STORY.replace("no oil at all", "no oil"), {"category": "emotional"}),
    (STORY.replace("no oil at all", "no oil"), {"payoff_start": None, "payoff_end": None}),
    (STORY.replace("The gearbox had no oil at all!", "The thing it had was not that!"), {}),   # means nothing yet
    (STORY.replace("The gearbox had no oil at all!", "The gearbox had no oil at all in any part of it!"), {}),   # too long
])
def test_cold_open_is_left_out_when_the_meaning_would_suffer(text, kw):
    assert opener(text, **kw)[0] is None


def test_no_style_opens_cold_without_asking_for_it():
    assert CFG.cold_open_s == 0
