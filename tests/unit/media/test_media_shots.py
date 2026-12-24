"""Cut kinds, webcam windows and shot kinds on drawn frames. The long videos are in integration/test_shots_longform.py."""
import cv2
import numpy as np
import pytest

from clipfactory.core.models import Box, Region, Shot
from clipfactory.media import faces as fa
from clipfactory.media.scenes import SceneDetector
from clipfactory.media.shots import LayoutScanner

FPS, SIZE = 10, (640, 360)
CAM = (20, 210, 180, 130)                                 # x, y, w, h
IN_CAM = (88, 245, 44, 60)
rng = np.random.default_rng(0)
LEVEL = cv2.resize(rng.integers(0, 255, (12, 200), np.uint8), (6400, 360), interpolation=cv2.INTER_CUBIC)
ROOMS = [cv2.GaussianBlur(LEVEL[:, k:k + 640], (0, 0), 9) for k in (0, 2000, 4000)]


def det(t, x, y, w, h):
    return fa.Detection(t, x, y, w, h, 0.9, (x + w / 2, y + h * 0.8), np.ones(4, np.float32) / 2)


def slide(n):
    f = np.full(SIZE[::-1], 235, np.uint8)
    for i in range(2 + n % 3):
        cv2.putText(f, f"point {n} {i * 7}", (240, 60 + 50 * i), cv2.FONT_HERSHEY_SIMPLEX, 1.2, 30, 5)
    f[250:330, 250 + 100 * (n % 3):400 + 100 * (n % 3)] = 60   # a picture that sits elsewhere on each slide
    return f


def with_cam(f):
    f = f.copy()
    x, y, w, h = CAM
    f[y:y + h, x:x + w] = 90
    return f


def run(seconds, picture, people):
    """``picture(t)`` is a grey frame and ``people(t)`` a list of face boxes."""
    scenes, layout = SceneDetector(FPS), LayoutScanner(*SIZE)
    scans, times = [], []
    for i in range(int(seconds * FPS)):
        t = i / FPS
        f = picture(t)
        frame = np.vstack([f, np.full((SIZE[1] // 2, SIZE[0]), 128, np.uint8)])
        scenes.push(t, frame)
        found = [det(t, *b) for b in people(t)] if i % 2 == 0 else None
        if found is not None:
            scans.append(found)
            times.append(t)
        layout.push(t, frame, found)
    return layout.finish(scenes.finish(), scenes.step, seconds, lambda cuts: fa.build_tracks(scans, times, cuts))


def game(t):
    k = int(t * FPS) * 6
    return LEVEL[:, k:k + 640]


def test_a_webcam_over_a_game():
    out = run(20, lambda t: with_cam(game(t)), lambda t: [IN_CAM])
    assert [s.kind for s in out.shots] == ["gameplay_facecam"] and out.shots[0].track_ids == [1]
    cam = next(r for r in out.regions if r.kind == "facecam")
    assert (cam.box.x, cam.box.y, cam.box.w, cam.box.h) == pytest.approx((20 / 640, 210 / 360, 180 / 640, 130 / 360), abs=0.012)
    assert next(r for r in out.regions if r.kind == "content").box.w > 0.95


def test_a_webcam_over_a_still_screen():
    out = run(20, lambda t: with_cam(slide(1)), lambda t: [IN_CAM])
    assert [s.kind for s in out.shots] == ["screen_share"] and {r.kind for r in out.regions} == {"facecam", "screen"}


def test_no_window_around_a_large_or_a_wandering_face_or_without_a_border():
    plain = np.full(SIZE[::-1], 90, np.uint8)
    for people in (lambda t: [(60, 215, 200, 140)], lambda t: [(40 + 30 * t, 245, 44, 60)]):
        assert not run(12, lambda t: with_cam(game(t)), people).regions
    out = run(12, lambda t: plain, lambda t: [IN_CAM])
    assert not out.regions and out.shots[0].kind == "talking_head"


def test_a_new_slide_beside_a_webcam_is_not_a_camera_cut():
    out = run(24, lambda t: with_cam(slide(int(t // 8))), lambda t: [IN_CAM])
    assert [(c.t, c.kind) for c in out.cuts] == [(8.0, "slide"), (16.0, "slide")]
    assert [(s.start, s.end, s.kind) for s in out.shots] == [(0, 24, "screen_share")]


def test_a_game_that_pauses_beside_a_webcam_is_a_content_cut():
    out = run(24, lambda t: with_cam(slide(1) if 8 <= t < 12 else game(t)), lambda t: [IN_CAM])
    assert [c.kind for c in out.cuts if c.t in (8.0, 12.0)] == ["content", "content"]
    assert [s.kind for s in out.shots] == ["gameplay_facecam"]


def test_a_cut_between_people_is_a_camera_cut():
    out = run(16, lambda t: ROOMS[t >= 8], lambda t: [(260, 90, 90, 120)] if t >= 8 else [(120, 100, 60, 80), (420, 100, 60, 80)])
    assert [(c.t, c.kind) for c in out.cuts] == [(8.0, "camera")]
    assert [s.kind for s in out.shots] == ["two_shot", "talking_head"] and [len(s.track_ids) for s in out.shots] == [2, 1]


def test_slides_without_a_speaker_and_a_moving_picture_without_one():
    out = run(16, lambda t: slide(int(t // 8)), lambda t: [])
    assert [c.kind for c in out.cuts] == ["slide"] and [s.kind for s in out.shots] == ["screen_share"]
    assert [s.kind for s in run(8, game, lambda t: []).shots] == ["other"]


def test_a_crowd_or_a_tiny_figure_is_a_wide_shot():
    assert run(8, lambda t: ROOMS[2], lambda t: [(x, 100, 40, 50) for x in (80, 280, 480)]).shots[0].kind == "wide"
    assert run(8, lambda t: ROOMS[2], lambda t: [(300, 100, 20, 25)]).shots[0].kind == "wide"


TERM = [f"$ step {n:02d} " + "abcdefghijklm nopqrstu vwxyz"[n % 7:n % 7 + 9 + n * 5 % 14] for n in range(60)]


def terminal(t):
    """Typed at about ten letters a second; a finished line pushes the page up when it is full."""
    f = np.full(SIZE[::-1], 22, np.uint8)
    typed = int(t * 10)
    lines, used = [], 0
    for line in TERM:
        if used >= typed:
            break
        lines.append(line[:typed - used])
        used += len(line)
    for i, line in enumerate(lines[-12:]):
        cv2.putText(f, line, (20, 30 + 27 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.7, 215, 2)
    return f


def burst(t):
    """A command that prints a block at once, again and again, until the page scrolls by several lines."""
    f = np.full(SIZE[::-1], 22, np.uint8)
    shown = TERM[:4 + 5 * int(t // 3)]
    for i, line in enumerate(shown[-12:]):
        cv2.putText(f, line, (20, 30 + 27 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.7, 215, 2)
    return f


def sparks(t):
    """A dark game with a few small ships: the mean of the picture hardly moves."""
    f = np.full(SIZE[::-1], 12, np.uint8)
    for k in range(5):
        x, y = int(60 + 110 * k + 50 * np.sin(1.3 * t + k)), int(90 + 40 * np.cos(1.1 * t + 2 * k))
        cv2.circle(f, (x, y), 6, 230, -1)
    return f


@pytest.mark.parametrize("picture", [terminal, burst])
def test_a_terminal_that_scrolls_is_one_screen_and_not_a_row_of_cuts(picture):
    out = run(36, lambda t: with_cam(picture(t)), lambda t: [IN_CAM])
    assert out.cuts == [] and [s.kind for s in out.shots] == ["screen_share"]
    screen = next(r for r in out.regions if r.kind == "screen")
    assert screen.is_game is False and screen.busy < 0.5


def test_a_dark_game_with_small_things_in_it_is_a_game():
    out = run(20, lambda t: with_cam(sparks(t)), lambda t: [IN_CAM])
    assert [s.kind for s in out.shots] == ["gameplay_facecam"]
    game = next(r for r in out.regions if r.kind == "content")
    assert game.is_game and game.busy > 0.9 and game.box.w > 0.7



@pytest.mark.parametrize("still,kind", [(20, "gameplay_facecam"), (80, "screen_share")])
def test_the_end_of_a_game_stands_still_and_is_still_the_game(still, kind):
    """The same webcam place and mostly a game: one capture. A talk that shows a short game stays a talk."""
    cam = Region(start=0, end=100, kind="facecam", box=Box(x=0.7, y=0.1, w=0.2, h=0.2))
    shots = [Shot(start=0, end=100 - still, kind="gameplay_facecam", confidence=0.9), Shot(start=100 - still, end=100, kind="screen_share", confidence=0.9)]
    LayoutScanner._one_game(shots, [cam])
    assert [s.kind for s in shots] == ["gameplay_facecam", kind]
    elsewhere = [cam.model_copy(update={"end": 80}), cam.model_copy(update={"start": 80, "box": Box(x=0.1, y=0.1, w=0.2, h=0.2)})]
    shots = [Shot(start=0, end=80, kind="gameplay_facecam", confidence=0.9), Shot(start=80, end=100, kind="screen_share", confidence=0.9)]
    LayoutScanner._one_game(shots, elsewhere)
    assert shots[1].kind == "screen_share"
