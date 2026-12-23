"""Tracking logic on hand-made detections: no model needed."""
import cv2
import numpy as np
import pytest

from clipfactory.media import faces as fa
from clipfactory.media import speaker as sp
from clipfactory.media.asr import RawWord
from clipfactory.media.diarize import assign_speakers, error_rate, link_voices, smooth_speakers


def look(seed):
    v = np.random.default_rng(seed).random(60) ** 4
    return (v / np.linalg.norm(v)).astype(np.float32)


A, B = look(1), look(2)


def det(t, x, y=100, w=60, conf=0.9, who=A, mouth=None):
    d = fa.Detection(t, x, y, w, w * 1.25, conf, (x + w / 2, y + w), who)
    if mouth is not None:
        d.mouth_t, d.mouth_v = [t, t + 0.07, t + 0.14], [mouth] * 3
    return d


def tracks(scans, cuts=(), step=0.2):
    return fa.build_tracks(scans, [i * step for i in range(len(scans))], cuts)


def test_one_moving_face_is_one_track():
    tr = tracks([[det(i * 0.2, 50 + 12 * i)] for i in range(40)])
    assert len(tr) == 1 and len(tr[0].points) == 40


def test_ids_survive_two_faces_crossing():
    scans = [[det(i * 0.2, 50 + 10 * i, who=A), det(i * 0.2, 450 - 10 * i, y=110, who=B)] for i in range(41)]
    tr = tracks(scans)
    assert len(tr) == 2
    for t in tr:
        assert len({id(d.look) for d in t.points}) == 1, "a track changed person"


@pytest.mark.parametrize("gap,count", [(1.2, 1), (2.4, 2)])
def test_a_short_gap_keeps_the_id_and_a_long_one_does_not(gap, count):
    hidden = range(10, 10 + int(gap / 0.2))
    tr = tracks([[] if i in hidden else [det(i * 0.2, 100)] for i in range(40)])
    assert len(tr) == count


def test_somebody_else_in_the_same_place_is_a_new_track():
    tr = tracks([[det(i * 0.2, 100, who=A if i < 15 else B)] for i in range(30)])
    assert len(tr) == 2


def test_tracks_break_at_cuts():
    tr = tracks([[det(i * 0.2, 100)] for i in range(30)], cuts=[3.0])
    assert [(t.start, round(t.end, 1)) for t in tr] == [(0.0, 2.8), (3.0, 5.8)]


def test_blips_and_weak_detections_do_not_become_tracks():
    scans = [[det(i * 0.2, 100)] + ([det(i * 0.2, 400)] if i == 7 else []) + [det(i * 0.2, 250, conf=0.6)] for i in range(20)]
    assert len(tracks(scans)) == 1


def test_weak_detections_do_continue_a_track():
    assert len(tracks([[det(i * 0.2, 100, conf=0.9 if i < 5 else 0.58)] for i in range(20)])[0].points) == 20


def test_analysis_size_is_even_and_never_upscales():
    assert fa.analysis_size(1920, 1080, 640) == (640, 360)
    assert fa.analysis_size(1080, 1920, 640) == (360, 640)
    assert fa.analysis_size(321, 181, 640)[0] % 2 == 0


# ------------------------------------------------------------ facecam
def cam_frame(i, r, cam=(20, 210, 180, 130), moving=True):
    f = cv2.resize(r.integers(0, 255, (12, 20, 3), np.uint8) if moving else np.full((12, 20, 3), 90, np.uint8), (640, 360),
                   interpolation=cv2.INTER_CUBIC)
    x, y, w, h = cam
    f[y:y + h, x:x + w] = (70, 90, 80)
    return cv2.cvtColor(f, cv2.COLOR_BGR2YUV_I420)


def run_cam(moving=True, face_w=44, wander=0.0):
    r, c = np.random.default_rng(0), fa.FacecamFinder(640, 360)
    for i in range(100):
        t = i * 0.25
        c.push(t, cam_frame(i, r, moving=moving), [det(t, 88 + wander * (i % 10), 245, face_w)])
    c.close(25)
    return c.spans()


def test_facecam_window_is_found():
    got = run_cam()
    assert len(got) == 1 and got[0].edges_found == 4
    assert (got[0].x, got[0].y, got[0].w, got[0].h) == pytest.approx((20 / 640, 210 / 360, 180 / 640, 130 / 360), abs=0.012)


def test_no_facecam_over_a_still_picture_or_with_a_big_or_moving_face():
    assert run_cam(moving=False) == [] and run_cam(face_w=200) == [] and run_cam(wander=12) == []


# ------------------------------------------------------------ who is speaking
def talk(who_moves, n=100, step=0.2, two=True):
    """Faces A (left) and B (right). ``who_moves(t)`` gives the face whose mouth moves."""
    r = np.random.default_rng(0)
    scans = []
    for i in range(n):
        t = i * step
        m = who_moves(t)
        scans.append([det(t, 100, who=A, mouth=(0.12 if m == "A" else 0.01) + r.uniform(0, 0.01))]
                     + ([det(t, 400, who=B, mouth=(0.12 if m == "B" else 0.01) + r.uniform(0, 0.01))] if two else []))
    return fa.build_tracks(scans, [i * step for i in range(n)], [])


TURNS = [(i * 4.0, i * 4.0 + 3.6, "S1" if i % 2 == 0 else "S2") for i in range(5)]


def voice_at(t):
    return next((s for a, b, s in TURNS if a <= t < b), None)


def test_each_voice_goes_to_the_face_that_moves_with_it():
    tr = talk(lambda t: {"S1": "B", "S2": "A"}.get(voice_at(t)))
    got, talking = sp.map_speakers(tr, TURNS, 20)
    assert {d.track_id: d.speaker for d in got} == {1: "S2", 2: "S1"} and min(d.confidence for d in got) > 0.7
    assert talking[2][10] > 0.8 and talking[1][10] < 0.3 and talking[2][50] < 0.3


def test_an_offscreen_voice_is_not_pinned_on_a_silent_face():
    tr = talk(lambda t: "A" if voice_at(t) == "S1" else None, two=False)
    got, _ = sp.map_speakers(tr, [(a, b, "S1" if s == "S1" else "S2") for a, b, s in TURNS], 20)
    assert got[0].speaker == "S1"
    got, _ = sp.map_speakers(talk(lambda t: None, two=False), TURNS, 20)
    assert got[0].speaker is None and got[0].reason


def test_random_mouths_are_unknown():
    r = np.random.default_rng(5)
    got, _ = sp.map_speakers(talk(lambda t: r.choice(["A", "B"])), TURNS, 20)
    assert [d.speaker for d in got] == [None, None]


def test_no_diarisation_means_unknown():
    got, talking = sp.map_speakers(talk(lambda t: "A"), [], 20)
    assert [d.speaker for d in got] == [None, None] and np.isnan(talking[1]).all()   # not 0: we do not know


def test_short_shots_of_one_framing_share_evidence():
    scans, times, cuts = [], [], []
    for shot in range(10):                                # 1 s on A, 1 s on B, ten times
        who, x = (A, 100) if shot % 2 == 0 else (B, 300)
        for k in range(5):
            t = shot + k * 0.2
            scans.append([det(t, x, who=who, mouth=0.12)])
            times.append(t)
        cuts.append(float(shot + 1))
    turns = [(float(s), s + 0.95, "S1" if s % 2 == 0 else "S2") for s in range(10)]
    got, _ = sp.map_speakers(fa.build_tracks(scans, times, cuts[:-1]), turns, 10)
    assert [d.speaker for d in got] == ["S1", "S2"] * 5


# ------------------------------------------------------------ diarisation helpers
def words(spec):
    return [RawWord(t, i * 0.3, i * 0.3 + 0.28, speaker=s) for i, (t, s) in enumerate(spec)]


def test_words_take_the_turn_they_overlap_most():
    ws = [RawWord("a", 0, 1), RawWord("b", 1.9, 2.5), RawWord("c", 4.3, 4.5), RawWord("d", 9, 9.5)]
    assign_speakers(ws, [(0, 2, "S1"), (2, 4, "S2")])
    assert [w.speaker for w in ws] == ["S1", "S2", "S2", None]


def test_an_island_inside_a_sentence_is_smoothed_but_a_short_answer_is_not():
    ws = words([("so", "A"), ("we", "A"), ("went", "B"), ("home", "A"), ("early.", "A"), ("Yes.", "B"), ("And", "A"), ("then", "A")])
    smooth_speakers(ws)
    assert "".join(w.speaker for w in ws) == "AAAAABAA"


def test_a_change_moves_to_the_sentence_end_next_to_it():
    ws = words([("that", "A"), ("is", "A"), ("it.", "A"), ("Why", "A"), ("would", "B"), ("you", "B"), ("stop?", "B")])
    smooth_speakers(ws)
    assert "".join(w.speaker for w in ws) == "AAABBBB"
    ws = words([("that", "A"), ("is", "A"), ("it.", "B"), ("Why", "B"), ("would", "B"), ("you", "B")])
    smooth_speakers(ws)
    assert "".join(w.speaker for w in ws) == "AAABBB"


def test_voices_link_across_windows_but_never_inside_one():
    r = np.random.default_rng(0)
    base = [v / np.linalg.norm(v) for v in r.normal(size=(2, 64))]

    def near(v):
        n = v + r.normal(size=64) * 0.03
        return n / np.linalg.norm(n)
    voices = [(0, near(base[0]), 9), (0, near(base[1]), 9), (1, near(base[1]), 9), (1, near(base[0]), 9), (1, near(base[0]), 9)]
    got = link_voices([*voices, (1, None, 0.3)], 0.5)
    assert got.pop() == -1, "a voice too short to recognise is not a new speaker"
    assert got[0] == got[3] or got[0] == got[4]
    assert got[1] == got[2] and got[3] != got[4]


def test_error_rate_known_values():
    truth = [(0, 10, "a"), (10, 20, "b")]
    assert error_rate(truth, [(0, 10, "x"), (10, 20, "y")])["der"] == 0
    assert error_rate(truth, [(0, 20, "x")], collar_s=0)["der"] == pytest.approx(0.5, abs=0.01)
    assert error_rate(truth, [(0, 10, "x")], collar_s=0)["miss"] == pytest.approx(0.5, abs=0.01)
