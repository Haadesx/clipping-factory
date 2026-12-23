import random

import pytest

from clipfactory.core.models import Actor, Candidate, Preference, ScorePart
from clipfactory.intelligence.config import WEIGHTS
from clipfactory.intelligence.learning import (
    Pair,
    Review,
    edges_from_trims,
    from_preferences,
    from_reviews,
    learn,
    learned_signals,
)
from clipfactory.intelligence.rank import Vote, fuse, pairs, places, strengths


def test_every_item_is_compared_and_neighbours_come_first():
    p = pairs(8, 4)
    assert p[:7] == [(i, i + 1) for i in range(7)] and len(p) == 13 and {x for ab in p for x in ab} == set(range(8))
    assert len(pairs(4, 9)) == 6 and pairs(1, 4) == [] and pairs(3, 0) == [(0, 1), (1, 2)]


def test_strengths_follow_the_votes_and_stay_finite():
    x = strengths(3, [Vote(0, 1, 0.0), Vote(1, 2, 0.0)])
    assert x[2] > x[1] > x[0] and max(map(abs, x)) < 10
    assert strengths(2, [Vote(0, 1, 1.0), Vote(1, 0, 1.0)]) == pytest.approx([0, 0]) and strengths(2, []) == [0, 0]


def test_fusion_uses_places_only():
    assert places([0.9, 0.1, 0.9]) == [1, 3, 1]
    lists = {"judge": [1, 2, 3], "model": [1, 2, None], "signals": [3, 2, 1]}
    f = fuse(lists, {"judge": 1, "model": 1, "signals": 0.5}, 10)
    assert f[0] > f[1] > f[2] and all(0 < x <= 1 for x in f)
    assert fuse({"a": [1, 2]}, {"a": 1}, 10)[0] == 1 and fuse({"a": [None]}, {"a": 1}, 10) == [] and fuse(lists, {}, 10) == []


def cand(i, source, **values):
    return Candidate(id=f"c{i}", source_id=source, start=0, end=20, parts=[ScorePart(name=n, value=values.get(n), weight=1, source="deterministic") for n in WEIGHTS])


def taste(n, sources, likes, noise=0.05, seed=1):
    """Pairs from somebody who prefers more of the signals in ``likes``."""
    rng, out = random.Random(seed), []
    for i in range(n):
        a, b = (cand(f"{i}{s}", f"s{i % sources}", **{x: rng.random() for x in WEIGHTS}) for s in "ab")
        worth = lambda c: sum(w * next(p.value for p in c.parts if p.name == x) for x, w in likes.items())  # noqa: E731
        a, b = (a, b) if (worth(a) > worth(b)) != (rng.random() < noise) else (b, a)
        out.append(Pair(a, b))
    return out


def test_refuses_little_evidence():
    few = learn(taste(99, 9, {"rare_words": 1}))
    assert not few.accepted and "100 are needed" in few.why and few.weights == WEIGHTS
    assert "recordings" in learn(taste(300, 3, {"rare_words": 1})).why
    assert not learn([]).accepted


def test_learns_a_clear_taste_that_holds_on_other_recordings():
    u = learn(taste(400, 10, {"rare_words": 3, "laughter_after": 2}))
    assert u.accepted and u.held_out["accuracy_new"] > u.held_out["accuracy_defaults"] + 0.1
    assert u.weights["rare_words"] > 2 * WEIGHTS["rare_words"] and all(w >= 0 for w in u.weights.values())
    assert sum(u.weights.values()) == pytest.approx(sum(WEIGHTS.values()), abs=0.05)
    assert learned_signals(u)[0].split(":")[0] in WEIGHTS


@pytest.mark.parametrize("pairs_", [taste(400, 10, WEIGHTS, 0.1), taste(400, 10, {"rare_words": 1}, 0.5)], ids=["the defaults were right", "coin flips"])
def test_keeps_the_defaults_when_new_weights_do_not_predict_better(pairs_):
    u = learn(pairs_)
    assert not u.accepted and u.weights == WEIGHTS and u.held_out


def test_little_evidence_moves_little():
    likes = {"rare_words": 3, "laughter_after": 2}
    moved = [sum(abs(u.weights[n] - WEIGHTS[n]) for n in WEIGHTS) for u in (learn(taste(n, 10, likes)) for n in (150, 1500)) if u.accepted]
    assert len(moved) == 2 and moved[0] < moved[1]


def test_unknown_signals_say_nothing():
    pair = Pair(cand(1, "s", hook_words=1.0), cand(2, "s", rare_words=1.0))
    assert not learn([pair] * 50 + taste(150, 6, {"rare_words": 1}, 0.5)).accepted


def test_where_pairs_come_from():
    a, b, c, other = cand(1, "s1"), cand(2, "s1"), cand(3, "s1"), cand(4, "s2")
    got = from_reviews([Review(a, "approved"), Review(b, "approved"), Review(c, "rejected", ("no_payoff",)), Review(other, "rejected")])
    assert [(p.winner.id, p.loser.id) for p in got] == [("c1", "c3"), ("c2", "c3")] and sum(p.share for p in got) == 2 and got[0].reasons == ("no_payoff",)
    me = Actor(name="editor", kind="human")
    prefs = [Preference(id="1", winner="x", loser="y", rater=me, blind=True), Preference(id="2", winner="x", loser="y", rater=me, blind=False),
             Preference(id="3", winner="x", loser="gone", rater=me, blind=True)]
    assert len(from_preferences(prefs, {"x": a, "y": b})) == 1
    across = learn([Pair(a, other)] * 200)
    assert not across.accepted and across.pairs == 0


def test_trims_move_the_air_by_half_and_only_with_evidence():
    r = Review(cand(1, "s"), "approved", ("cut_off",), start_moved=0.0, end_moved=0.4)
    assert edges_from_trims([r] * 19).tail_s is None
    got = edges_from_trims([r] * 20 + [Review(cand(2, "s"), "approved", end_moved=9.0)] * 30)
    assert got.tail_s == 0.7 and got.lead_s == 0.15 and got.trims == 20
