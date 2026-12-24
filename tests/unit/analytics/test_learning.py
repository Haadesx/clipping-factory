from datetime import date

import numpy as np
import pytest
from distribution.conftest import AGENT, NOW, PERSON

from clipfactory.analytics import learning as ln
from clipfactory.core.db import ConflictError

from .conftest import lean_clip, post, snap

PLAN = dict(id="style-1", hypothesis="Big moving words raise views at seven days, because the sound is often off.", variable="style",
            arms=["podcast_clean", "kinetic_bold"], platform="youtube", min_per_arm=20, stop_on=date(2027, 1, 30), created_by="operator")


def run(w, *, effect=1.0, clips=40, lose=0, **plan):
    """Register, draw a version for each clip, post it, and measure it a week later."""
    exp = ln.register(w.store, **(PLAN | plan))
    rng = np.random.default_rng(5)
    for i in range(clips):
        cid = f"{exp.id}-{i}"
        lean_clip(w, cid)
        arm = ln.assign(w.store, exp.id, cid)
        post(w, cid, age_days=7)
        if i >= lose:
            snap(w, cid, views=int(np.expm1(rng.normal(7, 0.4)) * (effect if arm != exp.arms[0] else 1)))
    return exp


# ------------------------------------------------------------- the plan comes first
@pytest.mark.parametrize("change", [{"hypothesis": "try it"}, {"arms": ["a"]}, {"arms": ["a", " A"]}, {"variable": "style and length"}, {"min_per_arm": 5}, {"stop_on": date(2026, 12, 23)}])
def test_a_plan_that_could_not_teach_us_anything_is_refused(world, change):
    with pytest.raises(ValueError):
        ln.register(world.store, **(PLAN | change))


def test_a_plan_cannot_be_rewritten(world):
    ln.register(world.store, **PLAN)
    with pytest.raises(ConflictError, match="a new test with a new name"):
        ln.register(world.store, **(PLAN | {"hypothesis": "What I wanted to show all along is this other thing."}))


def test_versions_are_drawn_before_posting_in_balance_and_stay(world):
    exp = ln.register(world.store, **(PLAN | {"arms": ["podcast_clean", "kinetic_bold", "documentary_subtle"]}))
    drawn = []
    for i in range(30):
        lean_clip(world, f"c{i}")
        drawn.append(ln.assign(world.store, exp.id, f"c{i}"))
    assert {drawn.count(a) for a in exp.arms} == {10} and len({tuple(drawn[i:i + 3]) for i in range(0, 30, 3)}) > 2
    assert ln.assign(world.store, exp.id, "c0") == drawn[0]
    lean_clip(world, "late")
    post(world, "late")
    with pytest.raises(ln.LearningError, match="already out"):
        ln.assign(world.store, exp.id, "late")


def test_one_change_at_a_time(world):
    ln.register(world.store, **PLAN)
    ln.register(world.store, **(PLAN | {"id": "length-1", "variable": "length", "arms": ["30", "50"]}))
    lean_clip(world, "c")
    ln.assign(world.store, "style-1", "c")
    with pytest.raises(ln.LearningError, match="two changes at once"):
        ln.assign(world.store, "length-1", "c")
    ln.close(world.store, "style-1", actor=PERSON, reason="wrong style")
    lean_clip(world, "d")
    with pytest.raises(ln.LearningError, match="no more clips"):
        ln.assign(world.store, "style-1", "d")
    with pytest.raises(ln.LearningError):
        ln.close(world.store, "length-1", actor=AGENT, reason="bored")


# ------------------------------------------------------------- results
def test_no_numbers_while_it_runs(world):
    run(world, effect=50, clips=20)
    r = ln.result(world.store, "style-1")
    assert r.state == "running" and r.winner is None and all(a.ratio is None and a.median is None for a in r.arms) and "No numbers before the end" in r.message
    assert ln.advise(world.store, "style-1").do is None


def test_too_few_at_the_end_says_nothing_either_way(world):
    run(world, effect=50, clips=20)
    world.clock.t += 60 * 86400
    r = ln.result(world.store, "style-1")
    assert r.state == "too_few" and r.winner is None and "nothing either way" in r.message and ln.advise(world.store, "style-1").do is None


def test_a_real_difference_is_found(world):
    run(world, effect=3)
    r = ln.result(world.store, "style-1")
    assert r.winner == "kinetic_bold" and r.arms[1].low > 1 and 2 < r.arms[1].ratio < 4.5
    assert "kinetic_bold" in ln.advise(world.store, "style-1").do and ln.advise(world.store, "style-1").basis == "test"


def test_no_difference_is_reported_with_what_it_could_have_missed(world):
    run(world, effect=1)
    r = ln.result(world.store, "style-1")
    assert r.state == "finished" and r.winner is None and "usually misses anything smaller than" in r.message


def test_losing_one_group_is_pointed_out_and_private_posts_do_not_count(world):
    run(world, clips=60)
    exp = ln.experiment(world.store, "style-1")
    second = [c for c, a in exp.assigned.items() if a == exp.arms[1]]
    for c in second[:9]:
        post(world, c, age_days=7, privacy="private")
    r = ln.result(world.store, exp.id)
    assert r.arms[1].measured == 21 and any("lost before they could be measured" in w for w in r.warnings)


def test_clips_that_got_the_wrong_version_count_where_they_were_drawn(world):
    run(world)                                           # every clip was made with podcast_clean
    assert any("20 clips did not get the version drawn" in w for w in ln.result(world.store, "style-1").warnings)


def test_detectable_ratio_is_honest_about_small_tests():
    assert 2.5 < ln.detectable_ratio(30) < 2.7 and ln.detectable_ratio(400) < 1.35


# ------------------------------------------------------------- patterns are not proof
def rows(n_sources=8, per=4, **effects):
    rng, out = np.random.default_rng(1), []
    for style, e in effects.items():
        for s in range(n_sources):
            for i in range(per):
                out.append(ln.Observation(clip_id=f"{style}{s}{i}", source_id=f"{style}{s}", platform="youtube", posted_at=NOW, outcome=float(np.expm1(rng.normal(7, 0.3))) * e,
                                          factors={"style": style, "niche": "tech" if style == "a" else "sport"}))
    return out


def test_a_pattern_never_recommends_only_suggests_a_test():
    p = ln.pattern(rows(a=6, b=1, c=1), "style")
    a = ln.advise_from_pattern(p)
    assert next(x for x in p.levels if x.value == "a").low > 1 and a.do is None and a.basis == "none" and "not proof; it is worth a test" in a.why
    assert p.tangled_with == ["niche"]


def test_below_the_sample_nothing_is_estimated():
    for few in (rows(n_sources=4, per=10, a=6, b=1), rows(n_sources=9, per=2, a=6, b=1)):   # too few recordings; too few clips
        p = ln.pattern(few, "style")
        assert all(not x.enough and x.ratio is None for x in p.levels)
        assert "Too few posts" in ln.advise_from_pattern(p).why


def test_many_clips_of_one_recording_are_one_piece_of_luck():
    """One recording did well and gave 40 clips. That is one lucky recording, not forty votes."""
    data = rows(n_sources=6, per=5, a=1, b=1) + [r.model_copy(update={"clip_id": f"x{i}", "source_id": "hit", "outcome": 90_000.0}) for i, r in enumerate(rows(n_sources=8, per=5, a=1))]
    a = next(x for x in ln.pattern(data, "style").levels if x.value == "a")
    assert a.clips == 70 and a.sources == 7 and a.low < 1


def test_observations_use_public_posts_at_the_same_age(world):
    for cid, kw in {"ok": {}, "hidden": {"privacy": "private"}, "young": {"age_days": 2}}.items():
        lean_clip(world, cid, words="Why did it cost twice? Nobody knew.", seconds=45)
        post(world, cid, **({"age_days": 7} | kw))
        snap(world, cid, views=100)
    (o,) = ln.observations(world.store, platform="youtube")
    assert o.clip_id == "ok" and o.factors == {"style": "podcast_clean", "length": "40-60 s", "hook_type": "question"}


@pytest.mark.parametrize("text, kind", [("What happened next? Nothing.", "question"), ("We lost 40 people. It was bad.", "number"), ("I quit my job.", "personal"), ("The door was open.", "statement"),
                                        ("", "none")])
def test_hook_types(text, kind):
    assert ln.hook_type(text) == kind


# ------------------------------------------------------------- defaults
HALF = {"podcast_clean": 0.5, "kinetic_bold": 0.5}


def test_only_a_person_sets_the_defaults(world):
    with pytest.raises(ln.LearningError):
        ln.set_shares(world.store, "style", HALF, actor=AGENT)


def test_ten_good_tests_move_a_default_no_further_than_one(world):
    ln.set_shares(world.store, "style", HALF, actor=PERSON)
    run(world, effect=3)
    s, text = ln.nudge(world.store, "style-1")
    assert s.current["kinetic_bold"] == pytest.approx(0.55) and sum(s.current.values()) == pytest.approx(1) and "yours to make" in text
    assert ln.nudge(world.store, "style-1")[1].startswith("Nothing changed. This result was used before")
    run(world, effect=3, id="style-2")
    s, text = ln.nudge(world.store, "style-2")
    assert s.current["kinetic_bold"] == pytest.approx(0.55) and "limit of 5% is used up" in text and s.baseline == HALF


def test_the_limit_holds_for_every_value_not_only_the_winner(world):
    ln.set_shares(world.store, "style", {"podcast_clean": 0.02, "gaming_stack": 0.9, "kinetic_bold": 0.08}, actor=PERSON)
    run(world, effect=3)
    s, _ = ln.nudge(world.store, "style-1")
    assert all(abs(s.current[k] - s.baseline[k]) <= 0.05 + 1e-9 and s.current[k] >= 0 for k in s.baseline) and s.current["kinetic_bold"] == pytest.approx(0.13)


@pytest.mark.parametrize("effect, clips", [(1, 40), (50, 20)])
def test_nothing_moves_without_a_clear_finished_winner(world, effect, clips):
    ln.set_shares(world.store, "style", HALF, actor=PERSON)
    run(world, effect=effect, clips=clips)
    s, text = ln.nudge(world.store, "style-1")
    assert s.current == HALF and text.startswith("Nothing changed")


def test_when_todays_way_wins_it_gains_the_share(world):
    ln.set_shares(world.store, "style", HALF, actor=PERSON)
    run(world, effect=0.1)
    assert ln.nudge(world.store, "style-1")[0].current["podcast_clean"] == pytest.approx(0.55)


def test_shares_from_a_tampered_row_are_refused(world):
    world.store.set_setting("shares:style", {"variable": "style", "baseline": HALF, "current": {"podcast_clean": 0.1, "kinetic_bold": 0.9}, "set_by": "x"})
    with pytest.raises(ValueError, match="5% at most"):
        ln.get_shares(world.store, "style")


# ------------------------------------------------------------- the report
def test_the_report_keeps_tests_and_patterns_apart(world):
    empty = ln.report(world.store, platform="youtube")
    assert "No test has been written down" in empty
    run(world, effect=3)
    text = ln.report(world.store, platform="youtube")
    tests, patterns = text.split("## Patterns in past posts (not proof)")
    assert "'kinetic_bold' did better" in tests and "too few to say" in patterns and "did better" not in patterns
    assert "not what a payer counts" in text                 # plain words, no jargon
    for jargon in ("p-value", "posterior", "significan", "credible", "confidence interval"):
        assert jargon not in text.lower()
