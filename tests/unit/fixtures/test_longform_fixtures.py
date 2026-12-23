"""Truth files, script parser, evaluator and baselines. No media or speech model needed."""
from __future__ import annotations

import io
import json
import math
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "fixtures"))

import baselines  # noqa: E402
import evaluate as ev  # noqa: E402
import loader  # noqa: E402
from fxlib import script as fx  # noqa: E402

TRUTHS = loader.load_all()
IDS = [t.id for t in TRUTHS]
each = pytest.mark.parametrize("t", TRUTHS, ids=IDS)


def test_corpus_shape():
    assert len(TRUTHS) == 6
    assert sorted(t.niche for t in TRUTHS) == ["education"] * 2 + ["gaming"] * 2 + ["podcast"] * 2
    for sp in ("dev", "holdout"):
        assert sorted(t.niche for t in TRUTHS if t.split == sp) == ["education", "gaming", "podcast"]
    voices = {s["voice"] for t in TRUTHS for s in t.raw["speakers"]}
    assert len(voices) >= 4
    kinds = {m.kind for t in TRUTHS for m in t.moments}
    assert kinds == fx.MOMENT_KINDS


@each
def test_truth_is_consistent(t):
    assert 480 <= t.duration_s <= 900
    assert len(t.wanted) >= 5 and len(t.decoys) >= 4
    assert len({m.id for m in t.moments}) == len(t.moments)
    for m in t.moments:
        assert 0 <= m.start <= m.hook_start < m.end <= t.duration_s
        assert 1 <= m.strength <= 5 and m.why
        if m.decoy:
            assert m.strength <= 4
        else:
            assert m.hook_start < m.payoff_end <= m.end + 1e-6
            assert 12 <= m.duration <= 75
        if m.context_risk:
            assert m.clear_end > m.end
        if m.kind == "needs_context":
            assert m.context_from < m.start
    for a, b in zip(t.wanted, t.wanted[1:], strict=False):
        assert a.end <= b.start


@each
def test_words_line_up_with_turns(t):
    turns = t.turns
    assert [w for w, *_ in t.words] == [p for u in turns for p in re.sub(r"(?<=\w)-(?=\w)", " ", u["text"]).split()]
    last: dict[str, float] = {}
    for w, a, b, sp in t.words:
        assert w and 0 <= a < b <= t.duration_s
        assert a >= last.get(sp, 0.0) - 0.05, (w, a)            # one speaker never overlaps themself
        assert b - a < 1.6, (w, a, b)
        last[sp] = b
    for u in turns:
        assert u["end"] > u["start"]


@each
def test_scene_cuts_are_ordered_and_on_frames(t):
    ts = [c["t"] for c in t.scene_cuts]
    assert ts == sorted(ts)
    for x in ts:
        assert 0 < x < t.duration_s
        assert abs(x * 30 - round(x * 30)) < 0.02


def test_one_podcast_is_cut_and_one_is_locked():
    n = {t.id: len(t.scene_cuts) for t in TRUTHS if t.niche == "podcast"}
    assert n["pod_side_door"] > 20 and n["pod_late_checkout"] == 0


@each
def test_transcript_matches_core_contract(t):
    models = pytest.importorskip("clipfactory.core.models")
    tr = models.Transcript(**t.transcript())
    assert len(tr.words) == len(t.words)


@each
def test_script_and_truth_agree(t):
    s = fx.load(loader.TRUTH_DIR / f"{t.id}.script")
    spoken = [i.text for i in s.items if i.type == "say"]
    assert spoken == [u["text"] for u in t.turns]
    marked = [i.args[0] for i in s.items if i.type == "marker" and i.action == "start"]
    assert marked == [m.id for m in t.moments]


def test_terminal_output_in_the_talk_is_real():
    """Everything typed on screen in talk_numbers is evaluated here and must print what the script shows."""
    s = fx.load(loader.TRUTH_DIR / "talk_numbers.script")
    terms = [(i.args[0], i.text) for i in s.items if i.type == "action" and i.action == "term"]
    env: dict = {}
    checked = 0
    for (mode, src), (_, want) in zip(terms, terms[1:], strict=False):
        if mode != "type":
            continue
        out = io.StringIO()
        with redirect_stdout(out):
            exec(compile(src + "\n", "<fixture>", "single"), env)      # noqa: S102 - our own fixed fixture text
        assert out.getvalue().strip() == want.strip(), src
        checked += 1
    assert checked >= 10


def test_no_large_files_in_git_fixtures():
    for p in loader.TRUTH_DIR.rglob("*"):
        assert p.stat().st_size < 2_000_000, p


# ------------------------------------------------------------------ parser
HEAD = '@id x\n@title t\n@niche podcast\n@scene podcast_wide\n@speaker a name="A" voice=af_heart\n---\n'


def test_parser_reads_options_and_markers():
    s = fx.parse(HEAD + "<<start m kind=tip strength=3 decoy | why it is here>>\na(speed=1.1, gap=-0.2): Hello there.\n* pause 1.5\n<<end m>>\n")
    start, say, pause, _ = s.items
    assert start.opts["kind"] == "tip" and "decoy" in start.args and start.text == "why it is here"
    assert say.num("speed", 1) == 1.1 and say.num("gap", 0) == -0.2 and pause.args == ["1.5"]


@pytest.mark.parametrize("body", [
    "b: Unknown speaker.", "just some prose", "<<start m kind=nope strength=1>>", "<<end m>>",
    "<<start m kind=tip strength=1>>\na: Never closed.", "<<jump m>>",
])
def test_parser_rejects_bad_lines(body):
    with pytest.raises(fx.ScriptError):
        fx.parse(HEAD + body + "\n")


# ------------------------------------------------------------------ evaluator
def mk(id="m1", start=100.0, end=130.0, strength=5, decoy=False, **kw):
    d = dict(kind="tip", why="w", hook_start=start, payoff_end=None if decoy else end, context_risk=False)
    return loader.Moment(id=id, start=start, end=end, strength=strength, decoy=decoy, **(d | kw))


def truth(*ms):
    return loader.Truth("v", "v", "podcast", "dev", 600.0, "v.mp4", list(ms), {})


def test_iou():
    assert ev.iou((0, 10), (0, 10)) == 1
    assert ev.iou((0, 10), (10, 20)) == 0
    assert ev.iou((0, 10), (5, 15)) == pytest.approx(1 / 3)


@each
def test_perfect_predictions_score_one(t):
    best = sorted(t.wanted, key=lambda m: -m.strength)
    r = ev.score_video(t, [(m.hook_start, m.payoff_end) for m in best], k=len(best))
    assert r["precision"] == r["recall"] == 1.0 and r["ndcg"] == pytest.approx(1.0)
    assert max(r["start_errs"] + r["end_errs"]) == 0
    assert r["decoy_rate"] == r["context_rate"] == 0


@each
def test_returning_every_decoy_scores_zero_and_is_flagged(t):
    r = ev.score_video(t, [(m.start, m.end) for m in t.decoys], k=5)
    assert r["precision"] == r["ndcg"] == 0
    assert r["decoy_rate"] == 1.0
    assert r["context_rate"] >= 0.25


def test_a_moment_is_only_matched_once():
    r = ev.score_video(truth(mk()), [(100, 130), (101, 131)], k=2)
    assert r["precision"] == 0.5 and r["matched_ids"] == ["m1", None]


def test_iou_threshold_is_inclusive_at_half():
    t = truth(mk(start=0, end=10))
    assert ev.score_video(t, [(0, 20)], k=1)["matched"] == 1
    assert ev.score_video(t, [(0, 20.5)], k=1)["matched"] == 0


def test_missing_candidates_count_against_precision_not_decoy_rate():
    t = truth(mk(), mk("d1", 300, 320, 1, decoy=True))
    r = ev.score_video(t, [(300, 320)], k=5)
    assert r["precision"] == 0 and r["decoy_rate"] == 1.0
    assert ev.score_video(t, [], k=5)["decoy_rate"] == 0


def test_ndcg_rewards_the_stronger_moment_first():
    t = truth(mk("a", 0, 30, 5), mk("b", 100, 130, 2))
    good = ev.score_video(t, [(0, 30), (100, 130)], k=2)["ndcg"]
    bad = ev.score_video(t, [(100, 130), (0, 30)], k=2)["ndcg"]
    assert good == 1.0
    assert bad == pytest.approx((3 + 31 / math.log2(3)) / (31 + 3 / math.log2(3)))


def test_context_risk_clears_when_the_correction_is_included():
    t = truth(mk("d", 50, 60, 3, decoy=True, context_risk=True, clear_end=70))
    assert ev.score_video(t, [(50, 60)], k=1)["context_rate"] == 1
    assert ev.score_video(t, [(48, 71)], k=1)["context_rate"] == 0


def test_callback_needs_its_setup():
    t = truth(mk("d", 200, 210, 2, decoy=True, context_from=150.0))
    assert ev.score_video(t, [(198, 212)], k=1)["context_rate"] == 1
    assert ev.score_video(t, [(150, 212)], k=1)["context_rate"] == 0


def test_boundary_errors_use_hook_and_payoff():
    t = truth(mk(start=100, end=130, hook_start=104, payoff_end=126))
    r = ev.score_video(t, [(103, 120)], k=1)
    assert r["start_errs"] == [1] and r["end_errs"] == [6] and r["payoff_kept"] == [False]


def test_candidates_can_be_dicts_pairs_or_objects():
    class C:
        start, end = 100, 130
    t = truth(mk())
    for c in ({"start": 100, "end": 130}, (100, 130), C()):
        assert ev.score_video(t, [c], k=1)["matched"] == 1
    with pytest.raises(ValueError):
        ev.span((5, 5))


def test_evaluate_scores_missing_videos_zero_and_rejects_unknown_ids(tmp_path, capsys):
    with pytest.raises(KeyError):
        ev.evaluate({"nope": []})
    one = TRUTHS[0]
    preds = {one.id: [{"start": m.start, "end": m.end} for m in one.wanted]}
    r = ev.evaluate(preds)
    assert r["summary"]["recall"] < 0.5
    p = tmp_path / "p.json"
    p.write_text(json.dumps(preds))
    assert ev.main([str(p)]) == 0 and one.id in capsys.readouterr().out


# ------------------------------------------------------------------ baselines
@each
def test_random_and_uniform_windows_are_valid(t):
    for ws in (baselines.random_windows(t, 5, 1), baselines.uniform_chunks(t, 5)):
        assert len(ws) == 5
        ws = sorted(ws)
        assert all(0 <= a < b <= t.duration_s for a, b in ws)
        assert all(x[1] <= y[0] for x, y in zip(ws, ws[1:], strict=False))
    assert baselines.random_windows(t, 5, 1) == baselines.random_windows(t, 5, 1)


def test_loudest_window_finds_the_loud_part():
    db = [-40.0] * 1200
    for i in range(400, 470):
        db[i] = -10.0
    assert baselines.loudest_windows(truth(mk()), 2, db)[0] == (200.0, 235.0)


def test_content_blind_baselines_stay_weak():
    """If chunking the video evenly scored well, the truth would be too dense to test a selector."""
    res = baselines.run(TRUTHS, k=5, media_dir=Path("/nonexistent"), seeds=40)
    assert set(res) == {"random (x40)", "uniform chunks"}
    assert all(r["precision"] < 0.4 for r in res.values())


# ------------------------------------------------------------------ timeline (with a stand-in voice)
class FakeVoice:
    """0.3 s of tone per word, 0.1 s between words."""

    def say(self, text, voice, speed):
        import numpy as np
        n = len(text.split())
        audio = np.sin(np.arange(int(0.4 * n * 24000)) / 20).astype(np.float32) * 0.3
        return audio, [(w, i * 0.4, i * 0.4 + 0.3) for i, w in enumerate(text.split())]


def lay_out(body):
    pytest.importorskip("scipy")
    from fxlib import timeline
    head = HEAD.replace("---", '@speaker b name="B" voice=am_puck\n---')
    return timeline.assemble(fx.parse(head + body), FakeVoice())


def test_negative_gap_overlaps_speakers_but_never_one_voice_with_itself():
    tl = lay_out("a: One two three.\nb(gap=-0.5): Four five.\nb(gap=-0.9): Six.\n")
    a, b, c = tl.utterances
    assert b["start"] == pytest.approx(a["end"] - 0.5)
    assert c["start"] >= b["end"]


def test_moment_edges_come_from_the_items_inside_it():
    tl = lay_out("a: Before.\n<<start m kind=tip strength=3 | w>>\na: Set up.\n<<hook>>\nb: Hook here.\n<<payoff>>\na: Pay off.\n"
                 "* laugh who=b dur=1.0\n<<end m>>\nb: After.\n")
    m, u = tl.moments[0], tl.utterances
    assert m["start"] == u[1]["start"] and m["hook_start"] == u[2]["start"]
    assert m["payoff_end"] == u[3]["end"] and m["end"] == pytest.approx(u[3]["end"] + 1.0)


def test_snap_moves_edges_to_audible_sound_only_next_to_silence():
    np = pytest.importorskip("numpy")
    from fxlib.tts import SR, snap
    x = np.zeros(int(2.0 * SR), np.float32)
    for a, b in ((0.20, 0.90), (1.20, 1.60)):                   # two bursts; the first holds two joined words
        x[int(a * SR):int(b * SR)] = 0.5
    got = snap(x, [[0.25, 0.5], [0.5, 1.0], [1.1, 1.8]], stops=[1])
    assert got[0] == [pytest.approx(0.20, abs=0.006), 0.5]
    assert got[1] == [0.5, pytest.approx(0.90, abs=0.006)]
    assert got[2] == [pytest.approx(1.20, abs=0.006), pytest.approx(1.60, abs=0.006)]
