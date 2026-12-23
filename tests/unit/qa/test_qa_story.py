"""Text rules, on hand-made lines and on the labelled dev fixtures."""
import pytest
from build import say, tr
from loader import load_all

from clipfactory.core.models import Candidate, Cut, EditPlan, Transcript
from clipfactory.media.asr import RawWord, build_segments
from clipfactory.qa import story as S


def plan(*cuts):
    return EditPlan(id="p", candidate_id="c", source_id="s", style="x", profile="shorts", out_width=1080, out_height=1920, fps=30, cuts=[Cut(start=a, end=b) for a, b in cuts], layouts=[])


def told(text, first, last, **kw):
    """The clip runs from word ``first`` to word ``last``."""
    ws = say(text, start=1.0, **kw)
    return S.read(plan((ws[first].start - 0.1, ws[last].end + 0.05)), tr(ws)), ws


def test_edges():
    t = "I went home early. The door was open and the cat was gone. We called everyone."
    s, _ = told(t, 4, 12)
    assert S.start(s).state == "ok" and S.end(s).state == "ok"
    s, ws = told(t, 6, 10)
    a, b = S.start(s), S.end(s)
    assert a.state == b.state == "fail" and a.to < ws[4].start and b.to > ws[12].end


def test_cut_inside_a_word():
    ws = say("Nobody ever told me that.", start=1.0, rate=0.5)
    p = plan((ws[1].start + 0.15, ws[-1].end + 0.1))
    ms, t, w = S.deepest_cut(p, S.read(p, tr(ws)))
    assert w.text == "ever" and ms == pytest.approx(150)
    ws[1].timing = "interpolated"                        # a guessed time is weaker evidence
    assert S.deepest_cut(p, S.read(p, tr(ws)))[0] == pytest.approx(75)


@pytest.mark.parametrize("line,state", [("He never paid me back for the car.", "doubt"), ("Which is why nobody goes there now.", "doubt"), ("My brother never paid me back.", "ok"),
                                        ("It was number fourteen and we wanted number forty that day.", "ok"), ("So the bank called me on Sunday.", "ok")])
def test_opening(line, state):
    s, _ = told(line, 0, len(line.split()) - 1)
    assert S.opening(s, None).state == state


def test_selector_doubt_is_kept():
    s, _ = told("My brother never paid me back.", 0, 5)
    assert S.opening(s, Candidate(id="c", source_id="s", start=0, end=5, needs_context=True)).state == "doubt"


def test_payoff():
    t = "I lost the shop. Here's the crazy part. The buyer was my own father."
    s, _ = told(t, 0, 7)
    got = S.payoff(s, plan((0.9, 3.3)), None)
    assert got.state == "fail" and got.to > s.words[-1].end
    s, ws = told(t, 0, 7)
    c = Candidate(id="c", source_id="s", start=0, end=20, payoff_start=ws[8].start, payoff_end=ws[-1].end)
    assert S.payoff(s, plan((0.9, 3.3)), c).state == "fail"
    s, _ = told(t, 0, 13)
    assert S.payoff(s, plan((0.9, 6)), c).state == "ok"


@pytest.mark.parametrize("gone,state", [("not", "fail"), ("um", "ok"), ("really", "fail")])
def test_removed_words(gone, state):
    ws = say(f"You should {gone} do that at home.", start=1.0)
    w = next(w for w in ws if w.text == gone)
    p = plan((0.9, w.start - 0.01), (w.end + 0.01, ws[-1].end + 0.1))
    assert S.removed(S.read(p, tr(ws))).state == state


@pytest.mark.parametrize("before,after,state", [
    ("", "Just kidding. I would never do that.", "fail"), ("", "That's not true, by the way.", "fail"), ("", "And it never happened.", "fail"), ("", "Is what somebody wrote in chat.", "fail"),
    ("", "But only if you are over sixty.", "doubt"), ("", "No, no. That is the old rule.", "doubt"), ("People always tell you this.", "", "doubt"), ("There is an old myth.", "", "doubt"),
    ("We had lunch.", "Then we drove home. The road was wet.", "ok")])
def test_context(before, after, state):
    clip = "You can stop paying the rent and nothing will happen to you."
    text = f"{before} {clip} {after}".strip()
    n = len(before.split())
    s, _ = told(text, n, n + len(clip.split()) - 1)
    got = S.context(s, 12, 14)
    assert got.state == state, got


def fixture(split):
    for t in load_all(split=split):
        ws = sorted((RawWord(w, a, b, 1.0, sp) for w, a, b, sp in t.words), key=lambda w: w.start)
        tr_ = Transcript(source_id=t.id, engine="truth", language="en", segments=build_segments(ws))
        for m in t.moments:
            p = plan((m.start - 0.1, m.end + 0.1))
            s = S.read(p, tr_)
            yield t.id, m, {"start": S.start(s), "end": S.end(s), "opening": S.opening(s, None), "payoff": S.payoff(s, p, None), "context": S.context(s, 12, 14)}


def test_dev_moments_pass_and_misleading_ones_do_not():
    for vid, m, got in fixture("dev"):
        bad = {k: v.why for k, v in got.items() if v.state in ("fail", "doubt")}
        if not m.decoy:
            assert not bad, (vid, m.id, bad)
        elif m.context_risk:
            assert "context" in bad, (vid, m.id)


def test_topics_match_whatever_the_ending():
    hits = S.topic_hits(["gambling", "sports betting"], "He gambled it all on a sports bet, then kept on sports betting.")
    assert [h[0] for h in hits] == ["sports betting"] or [h[0] for h in hits] == ["gambling", "sports betting"]
    assert S.topic_hits(["casino"], "Two casinos closed.") and not S.topic_hits(["war"], "She was aware of it.")
