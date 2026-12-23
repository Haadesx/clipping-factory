import pytest
from recordings import analysis, transcript

from clipfactory.core.models import Segment, Transcript, Word
from clipfactory.intelligence.config import SelectConfig
from clipfactory.intelligence.edges import snap
from clipfactory.intelligence.sentences import Lexicon, numbered, split, windows

LINES = [f"A: This is sentence number {i} about nothing much." for i in range(200)]


def test_one_segment_per_turn_or_per_sentence_gives_the_same_sentences():
    t = transcript(["A: We lost the boat. It was my fault entirely. Nobody knew that.", "B: You never told me about it."])
    per_turn = split(t)
    pieces = [Segment(id=0, start=w.start, end=w.end, text=w.text, speaker=w.speaker, words=[w]) for s in t.segments for w in s.words]
    assert [s.text for s in per_turn] == ["We lost the boat.", "It was my fault entirely.", "Nobody knew that.", "You never told me about it."]
    assert [s.text for s in split(Transcript(source_id="s", engine="e", segments=pieces))] == [s.text for s in per_turn]
    assert [s.sid for s in per_turn] == [0, 1, 2, 3] and all(s.finished for s in per_turn)


def test_fragments_join_their_speaker_but_never_another():
    got = split(transcript(["A: Oh.", "A: That is the wrong boat.", "B: What?", "A: The wrong boat entirely."], gap=0.2))
    assert [s.text for s in got] == ["Oh. That is the wrong boat.", "What?", "The wrong boat entirely."]


def test_a_title_does_not_end_a_sentence_and_a_long_pause_does():
    words = [Word(text=x, start=a, end=a + 0.2) for x, a in (("Ask", 0.0), ("Dr.", 0.3), ("Lee", 0.6), ("about", 0.9), ("later", 5.0), ("today", 5.3), ("maybe.", 5.6))]
    got = split(Transcript(source_id="s", engine="e", segments=[Segment(id=0, start=0, end=6, text="", words=words)]))
    assert [(s.text, s.finished) for s in got] == [("Ask Dr. Lee about", False), ("later today maybe.", True)]


@pytest.mark.parametrize("most,length", [(60, 570.0), (60, 90.0), (20, 60.0)])
def test_windows_cover_everything_and_hold_every_short_moment_whole(most, length):
    ss = split(transcript(LINES))
    ws = windows(ss, max_sentences=most, max_s=length, overlap_s=30)
    assert all(len(w.sentences) <= most and w.sentences[-1].end - w.sentences[0].start <= length for w in ws)
    assert {s.sid for w in ws for s in w.sentences} == set(range(len(ss)))
    for i in range(len(ss) - 5):                         # any moment shorter than the overlap
        assert any({i, i + 5} <= {s.sid for s in w.sentences} for w in ws)
    assert windows([], max_sentences=5) == []


def test_the_prompt_text_shows_numbers_times_and_marked_guesses():
    t = transcript(["A: So I opened the door.", ("B: And it was a hole.", 3.0)])
    ss = split(t)
    text = numbered(ss, analysis(20, laughs=[(ss[1].end + 0.2, ss[1].end + 2)]))
    assert text.splitlines() == ["[0] 0:01 A: So I opened the door. {3 s without speech}", "[1] 0:05 B: And it was a hole. {laughter or crowd noise}"]


CFG = SelectConfig()


def test_edges_are_whole_sentences_with_air():
    ss = split(transcript(["A: This came before it all.", ("A: The clip starts right here.", 2.0), "A: And it ends with this.", ("A: Something else follows now.", 2.0)]))
    start, end = snap(ss, 1, 2, analysis(60), CFG, 60)
    assert start == pytest.approx(ss[1].start - 0.15, abs=0.01) and end == pytest.approx(ss[2].end + 0.5, abs=0.01)


def test_a_laugh_is_kept_and_gets_the_air_after_it():
    ss = split(transcript(["A: The clip starts right here.", "A: And this is the punchline.", ("A: Something else follows now.", 5.0)]))
    e = ss[1].end
    assert snap(ss, 0, 1, analysis(60, laughs=[(e + 0.3, e + 1.8)]), CFG, 60)[1] == pytest.approx(e + 1.8 + 0.5, abs=0.3)
    assert snap(ss, 0, 1, analysis(60, laughs=[(e + 3.0, e + 4.0)]), CFG, 60)[1] == pytest.approx(e + 0.5, abs=0.01)     # somebody else's laugh


def test_the_next_word_never_gets_in_and_the_recording_has_an_end():
    ss = split(transcript(["A: The clip starts right here.", "A: And this is the punchline.", ("B: Something else follows now.", 0.1)]))
    assert ss[1].end <= snap(ss, 0, 1, analysis(60), CFG, 60)[1] < ss[2].start
    assert snap(ss, 0, 2, None, CFG, ss[2].end + 0.1)[1] <= ss[2].end + 0.1
    assert snap(ss, 0, 1, None, CFG, 60)[0] >= 0


def test_lexicon_says_none_when_there_are_no_content_words():
    ss = split(transcript(["A: It was that and then so.", "A: Pirates buried golden treasure underneath the lighthouse."]))
    lex = Lexicon(ss)
    assert lex.similarity((0, 0), (1, 1)) is None and lex.similarity((1, 1), (1, 1)) == pytest.approx(1)
