"""The stage with stand-in models: who decides what, and what happens when a model is wrong, silent or gone."""
import json

import pytest
from pydantic import ValidationError
from recordings import Model, analysis, down, pick, source, transcript

from clipfactory.core.config import Config
from clipfactory.core.models import Analysis
from clipfactory.intelligence import SelectConfig, select, select_detailed
from clipfactory.intelligence.config import WEIGHTS
from clipfactory.intelligence.selection import quality
from clipfactory.intelligence.sentences import split
from clipfactory.intelligence.signals import NAMES, Signals, Span, text_risks

TOPICS = ["harbour ferry captain", "sourdough oven bakery", "violin orchestra rehearsal", "glacier rope climbing", "chess tournament clock", "beehive honey smoke",
          "telescope comet night", "pottery kiln glaze"]
LINES = [f"A: The {t} {verb} number {i} during winter." for t in TOPICS for i, verb in enumerate(["story", "question", "problem", "answer", "result", "lesson", "ending", "reply"])]
T, S = transcript(LINES), source()
SS = split(T)
AN = analysis(300)


def sids(c):
    return c.sentence_ids[0], c.sentence_ids[-1]


def run(model, selector="hybrid", k=3, **cfg):
    return select_detailed(T, AN, S, {"selector": selector, **cfg}, model, k)


def test_code_owns_the_times_and_the_words():
    r = run(Model(lambda ids: [pick(8, 13, 14)] if 8 in ids else []), "single_llm")
    c = r.chosen[0]
    assert sids(c) == (8, 14) and c.hook == SS[8].text
    assert c.start <= SS[8].start < SS[14].end <= c.end and c.payoff_end == SS[13].end
    assert c.transcript_text == " ".join(s.text for s in SS[8:15])
    assert c.method == "single_llm" and c.model == "stub" and c.degraded == [] and c.needs_context is False
    assert 0 < c.score <= 1 and c.ranks["final"] == 1 and "because" in c.summary


def test_no_moment_is_an_answer():
    r = run(Model(), "single_llm")
    assert r.chosen == [] and r.degraded == [] and r.empty_windows == r.windows and "0 of 3" in r.notes[0]


@pytest.mark.parametrize("selector", ["single_llm", "hybrid"])
@pytest.mark.parametrize("model", [None, Model(down, down)])
def test_without_an_answer_the_deterministic_path_runs_and_says_so(selector, model):
    r = run(model, selector)
    plain = run(None, "deterministic")
    assert [(c.start, c.end) for c in r.chosen] == [(c.start, c.end) for c in plain.chosen] and len(r.chosen) == 3
    assert r.selector == "deterministic" and all("model selection" in c.degraded[0] and c.method == "deterministic" for c in r.chosen)
    assert plain.degraded == []


def test_a_window_nobody_read_is_covered_by_code():
    def half(ids):
        return down() if 0 in ids else [pick(50, 55)] if 50 in ids else []
    r = run(Model(half), "single_llm", window_sentences=30, overlap_s=20)
    assert "1 of" in r.degraded[0]
    assert any(c.method == "single_llm" and sids(c) == (50, 55) for c in r.chosen)
    filled = [c for c in r.chosen if c.method == "single_llm: found by code"]
    assert filled and all(c.sentence_ids[-1] < 30 for c in filled)


def test_the_judge_reorders_and_both_orders_are_asked():
    m = Model(lambda ids: [p for p in (pick(0, 5, strength=5), pick(16, 21, strength=4), pick(40, 45, strength=3)) if p["hook_sid"] in ids],
              lambda v: "A" if "chess" in v["clip_a"] or "beehive" in v["clip_a"] else "B" if "beehive" in v["clip_b"] or "chess" in v["clip_b"] else "tie")
    r = run(m, extra_candidates=0, list_weights={"judge": 3, "model": 1})
    assert sids(r.chosen[0]) == (40, 45) and r.chosen[0].ranks["judge"] == 1 and r.chosen[0].ranks["model"] == 3
    pairs = [(c.variables["clip_a"], c.variables["clip_b"]) for c in m.asked if c.task == "compare_moments"]
    assert pairs and {(b, a) for a, b in pairs} == set(pairs)
    assert r.comparisons == len(pairs) == 6 and r.order_flips == 0


def test_a_judge_that_likes_the_first_answer_changes_nothing():
    picks = lambda ids: [p for p in (pick(0, 5, strength=5), pick(16, 21, strength=4), pick(40, 45, strength=3)) if p["hook_sid"] in ids]  # noqa: E731
    r = run(Model(picks, lambda v: "A"), extra_candidates=0)
    assert [sids(c)[0] for c in r.chosen] == [0, 16, 40] and r.order_flips == 3
    assert {c.ranks["judge"] for c in r.chosen} == {1}


def test_a_silent_judge_is_left_out_and_said():
    r = run(Model(lambda ids: [pick(0, 5)] if 0 in ids else [], down))
    assert r.chosen and "pairwise judge: 0 of" in r.degraded[0] and all("judge" not in c.ranks for c in r.chosen)


@pytest.mark.parametrize("change,veto", [
    ({"needs_context": "earlier"}, "needs_context"), ({"needs_context": "later"}, "context_risk"), ({"flags": ["advert"]}, "advert"),
    ({"flags": ["accuses_private_person"]}, "accuses_private_person"), ({"end_sid": 9, "payoff_sid": 9}, "too_short"),
])
def test_a_veto_beats_any_score(change, veto):
    r = run(Model(lambda ids: [pick(8, 13, strength=5) | change, pick(40, 45, strength=1)] if {8, 45} <= set(ids) else []), "single_llm")
    assert [sids(c)[0] for c in r.chosen] == [40]
    assert r.vetoed[0].vetoes[0].startswith(veto) and r.vetoed[0].score > r.chosen[0].score


def test_the_judge_can_veto_only_when_it_insists():
    picks = lambda ids: [p for p in (pick(0, 5), pick(16, 21), pick(40, 45)) if p["hook_sid"] in ids]  # noqa: E731
    says = lambda word, side: {"winner": "tie", "problem_a": "none", "problem_b": "none"} | ({side: "needs_earlier"} if word else {})  # noqa: E731
    always = Model(picks, lambda v: says("ferry" in v["clip_a"], "problem_a") if "ferry" in v["clip_a"] else says("ferry" in v["clip_b"], "problem_b"))
    r = run(always, extra_candidates=0)
    assert [c.sentence_ids[0] for c in r.vetoed] == [0] and "comparisons" in r.vetoed[0].vetoes[0]
    once = Model(picks, lambda v: says("ferry" in v["clip_a"] and "violin" in v["clip_b"], "problem_a"))
    assert run(once, extra_candidates=0).vetoed == []


def test_a_pick_that_runs_on_is_cut_back_to_its_payoff():
    r = run(Model(lambda ids: [pick(0, 6, 40)] if 0 in ids else []), "single_llm", max_s=30)
    assert sids(r.chosen[0]) == (0, 6)


def test_the_same_moment_from_two_windows_and_overlaps_count_once():
    m = Model(lambda ids: [p for p in (pick(20, 26), pick(21, 26)) if {20, 26} <= set(ids)])
    r = run(m, "single_llm", window_sentences=30, overlap_s=25)
    assert r.windows > 1 and len(r.chosen) == 1
    both = run(Model(lambda ids: [p for p in (pick(20, 27, strength=5), pick(24, 31)) if 20 in ids and 31 in ids]), "single_llm")
    assert len(both.chosen) == 1 and both.vetoed[0].vetoes == ["duplicate: overlaps a better candidate"]


def test_missing_signals_are_none_and_carry_no_weight():
    bare = select(T, None, S, {"selector": "deterministic"}, None, 1)[0]
    parts = {p.name: p.value for p in bare.parts}
    assert set(parts) == set(NAMES) == set(WEIGHTS)
    for name in ("energy_change", "laughter_after", "rate_contrast", "loudness_contrast", "little_dead_air", "picture_change", "game_reaction", "teaching_shape"):
        assert parts[name] is None, name
    assert "analysis" in bare.degraded[0]
    only_sound = select(T, AN, S, {"selector": "deterministic"}, None, 1)[0]
    parts = {p.name: p.value for p in only_sound.parts}
    assert parts["laughter_after"] == 0 and parts["picture_change"] is None and parts["rate_contrast"] is None      # measured silence is 0, unknown is None


def test_quality_ignores_unknowns_and_all_unknown_is_unknown():
    r = Signals(SS, None).read(Span(0, 5))
    r.values = dict.fromkeys(r.values) | {"hook_words": 0.5}
    assert quality(r, SelectConfig()) == 0.5
    r.values["hook_words"] = None
    assert quality(r, SelectConfig()) is None


def test_openings_and_endings():
    ss = split(transcript(["A: Why does the harbour freeze first?", "B: And then he said that again today.", "A: The captain explained everything slowly.",
                           ("A: Anyway, dinner is ready now.", 2.0)]))
    s = Signals(ss, None)
    question, leaning = s.opening(0), s.opening(1)
    assert question[0] > leaning[0] - 0.2 and question[2] == 1.0 and leaning[2] < 0.3
    assert "begins with 'and'" in leaning[3] and "question asked before" in leaning[3]
    assert s.closing(2)[0] == 1.0 and s.closing(0)[0] < s.closing(2)[0] and "open question" in s.closing(0)[1]


def test_risky_words_need_both_halves():
    assert text_risks("My neighbour stole the ladder") == ["accuses_private_person"]
    assert text_risks("Somebody stole second base") == [] and text_risks("My neighbour has a ladder") == []
    assert text_risks("Use code HARBOUR for ten percent off") == ["advert"] and text_risks("Ten percent of people") == []


def test_empty_and_short_recordings():
    empty = select_detailed(transcript([]), Analysis(source_id="src"), S, None, Model(), 3)
    assert empty.chosen == [] and empty.notes
    assert select(transcript(["A: Hello there everybody."]), AN, S, {"selector": "deterministic"}, None) == []


def test_results_do_not_depend_on_anything_but_the_inputs():
    a, b = (run(Model(lambda ids: [pick(8, 13)] if 8 in ids else [], lambda v: "A")) for _ in range(2))
    assert [c.model_dump() for c in a.chosen] == [c.model_dump() for c in b.chosen]
    json.dumps([c.model_dump(mode="json") for c in a.chosen])


def test_settings_are_checked():
    cfg = Config.model_validate({"stages": {"select": {"selector": "single_llm", "weights": {"hook_words": 2}}}})
    c = SelectConfig.of(cfg)
    assert c.selector == "single_llm" and c.weight("hook_words") == 2 and SelectConfig.of(Config()) == SelectConfig()
    for bad in ({"selektor": 1}, {"weights": {"virality": 1}}, {"weights": {"hook_words": -1}}, {"min_s": 50, "max_s": 40}, {"overlap_s": 900}):
        with pytest.raises(ValidationError):
            SelectConfig.of(bad)
