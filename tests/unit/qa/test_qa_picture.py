import cv2
import numpy as np
import pytest

from clipfactory.core.models import Box, CropKey, Cut, EditPlan, LayoutSpan, Panel, Source
from clipfactory.qa import picture as P


def plan(keys=None, cuts=((0, 6),), fit="cover"):
    k = keys or [CropKey(out_t=0, box=Box(x=0.3, y=0, w=0.316, h=1), ease="hold")]
    dur = sum(b - a for a, b in cuts)
    return EditPlan(id="p", candidate_id="c", source_id="s", style="x", profile="shorts", out_width=1080, out_height=1920, fps=30, cuts=[Cut(start=a, end=b) for a, b in cuts],
                    layouts=[LayoutSpan(out_start=0, out_end=dur, layout="single", panels=[Panel(dest=Box(x=0, y=0, w=1, h=1), keys=k, fit=fit, role="speaker")])])


SRC = Source(id="s", path="x", title="", creator_id="c", acquisition_method="self_made", sha256="0" * 64, duration_s=60, width=1920, height=1080, fps=30)


def test_crop_lands_where_it_should():
    img = np.zeros((1080, 1920), np.uint8)
    img[500:520, 900:920] = 255                          # x 0.469..0.479, y 0.463..0.481
    crop = Box(x=0.4, y=0.3, w=0.2, h=0.4)
    out = P.take_crop(img, crop, 768, 864)
    ys, xs = np.nonzero(out > 128)
    area = (0, 0, 768, 864)
    x0, y0, x1, y1 = P.project(Box(x=900 / 1920, y=500 / 1080, w=20 / 1920, h=20 / 1080), crop, area)
    assert abs(xs.min() - x0) < 1.5 and abs(xs.max() + 1 - x1) < 1.5 and abs(ys.min() - y0) < 1.5 and abs(ys.max() + 1 - y1) < 1.5


def test_share_of_a_face_inside_its_panel():
    assert P.inside((-50, 0, 50, 100), (0, 0, 1080, 1920)) == pytest.approx(0.5)
    assert P.inside((10, 10, 50, 100), (0, 0, 1080, 1920)) == 1


def test_letterbox_picture_is_smaller_than_its_panel():
    p = plan(fit="contain_blur").layouts[0].panels[0]
    x, y, w, h = P.picture_px(p, Box(x=0, y=0, w=1, h=1), SRC, 1080, 1920, 0.5)
    assert (x, w, h) == (0, 1080, 608) and 640 < y < 670


def test_compared_moments_keep_away_from_jumps():
    keys = [CropKey(out_t=0, box=Box(x=0.1, y=0, w=0.316, h=1), ease="hold"), CropKey(out_t=2, box=Box(x=0.5, y=0, w=0.316, h=1), ease="hold")]
    p = plan(keys, ((0, 4), (10, 14)))
    got = P.choose_frames(p, 8)
    assert len(got) >= 6 and all(min(abs(f - e) for e in (0, 60, 120, 240)) >= 10 for f in got)


def test_still_runs_and_longest():
    c = [255, 9, 9, 0, 0, 0, 0, 9, 0, 9]
    assert P.still_runs(c, 1, 3) == [(2, 7)]
    assert P.longest_true([False, True, True, False, True]) == (1, 3)


def steps(dx):
    return [(i + 1, float(v), 0.0, 100, 100, 0) for i, v in enumerate(dx)]


def test_a_smooth_pan_is_not_shake_and_a_stepping_one_is():
    n = np.arange(90)
    smooth = 0.5 + 0.3 * np.sin(n / 15)
    stepping = np.where(n % 2, 0.0, 1.6)                 # whole-pixel steps on a slow move
    assert P.shaky_seconds(steps(smooth), 30, 0.35) == []
    v, a, b = P.shaky_seconds(steps(stepping), 30, 0.35)[0]
    assert v > 0.7 and b - a == 30


def test_a_window_never_crosses_an_edit_join():
    d = [(*x[:5], int(i > 15)) for i, x in enumerate(steps(np.where(np.arange(32) % 2, 0.0, 1.6)))]
    assert P.shaky_seconds(d, 30, 0.35) == []


def test_one_jump_is_not_shake():
    d = np.zeros(60)
    d[30] = 14
    assert P.shaky_seconds(steps(d), 30, 0.35) == []


def test_the_best_frame_wins_clearly_or_not_at_all():
    miss = np.array([50, 40, 30, 20, 4, 18, 30, 40, 50.0])
    late, clear = P._best(miss, 2)
    assert late == pytest.approx(2, abs=0.1) and clear > 3
    assert P._best(np.zeros(9), 4) == (None, 0.0)


def test_contrast_is_wcag():
    y = np.full((40, 40), 235, np.uint8)
    y[:, 20:] = 16
    grey = np.full((20, 20), 128, np.uint8)
    ys, xs = np.array([5] * 20), np.arange(20)
    white, black = P._luminance((y, grey, grey), ys, xs), P._luminance((y, grey, grey), ys, xs + 20)
    assert (np.median(white) + 0.05) / (np.median(black) + 0.05) == pytest.approx(21, abs=0.3)


def test_unsharp_and_shifted_are_different_things(monkeypatch):
    """A picture moved by two pixels keeps its detail; a blurred one does not."""
    rng = np.random.default_rng(3)
    src = cv2.GaussianBlur(rng.integers(0, 255, (1080, 1920), np.uint8), (0, 0), 1.2)
    src = cv2.normalize(src, None, 20, 230, cv2.NORM_MINMAX)
    monkeypatch.setattr(P.ff, "video_frames", lambda *a, **k: iter([(0.0, np.vstack([src, src[:540]]))]))
    p = plan().layouts[0].panels[0]
    crop = p.keys[0].box
    good = P.take_crop(src, crop, 1080, 1920)
    say = lambda y: P._detail(y, SRC, plan(), p, crop, 1.0, 30, [], 1.0, 0.5, 1)  # noqa: E731
    assert say(good) > 0.95 and say(np.roll(good, 2, axis=1)) > 0.9 and say(cv2.GaussianBlur(good, (0, 0), 3)) < 0.6
