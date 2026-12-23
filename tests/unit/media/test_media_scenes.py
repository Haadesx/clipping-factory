import subprocess

import cv2
import numpy as np
import pytest
from media_fixtures import make

from clipfactory.media import ffmpeg as ff
from clipfactory.media import probe as pr
from clipfactory.media.scenes import SceneDetector

FPS = 25


def picture(seed, w=640, h=360):
    """A busy still: smooth colour with shapes, different for each seed."""
    r = np.random.default_rng(seed)
    base = cv2.resize(r.integers(30, 220, (5, 8, 3), np.uint8), (w, h), interpolation=cv2.INTER_CUBIC)
    for _ in range(12):
        c = tuple(int(v) for v in r.integers(0, 255, 3))
        cv2.circle(base, (int(r.integers(0, w)), int(r.integers(0, h))), int(r.integers(10, 60)), c, -1)
    return base


def cuts(frames):
    d = SceneDetector(FPS)
    r = np.random.default_rng(0)
    for i, f in enumerate(frames):
        noisy = np.clip(f.astype(np.int16) + r.integers(-3, 4, f.shape), 0, 255).astype(np.uint8)
        d.push(i / FPS, cv2.cvtColor(noisy, cv2.COLOR_BGR2YUV_I420))
    return d.finish(), d


def still(seed, n):
    return [picture(seed)] * n


def pan(seed, n, speed):
    big = picture(seed, 640 + speed * n + 8, 360)
    return [big[:, i * speed: i * speed + 640] for i in range(n)]


def test_hard_cuts_are_frame_exact():
    got, _ = cuts(still(1, 40) + still(2, 30) + still(3, 40))
    assert got == [40 / FPS, 70 / FPS]


def test_no_cut_in_a_still_or_a_fast_pan():
    assert cuts(still(1, 80))[0] == []
    assert cuts(pan(4, 80, 14))[0] == []


def test_cut_between_two_pans():
    assert cuts(pan(5, 50, 10) + pan(6, 50, 10))[0] == [2.0]


@pytest.mark.parametrize("length", [1, 3])
def test_a_flash_is_not_a_cut(length):
    a = still(1, 40)
    assert cuts(a + [np.full_like(a[0], 250)] * length + a)[0] == []


@pytest.mark.parametrize("length", [12, 25])
def test_dissolve_is_one_cut_near_its_middle(length):
    a, b = picture(1).astype(float), picture(2).astype(float)
    mix = [(a + (b - a) * (i + 1) / (length + 1)).astype(np.uint8) for i in range(length)]
    got, _ = cuts(still(1, 40) + mix + still(2, 40))
    assert len(got) == 1 and got[0] == pytest.approx((40 + length / 2) / FPS, abs=0.25)


def test_fade_through_black_is_one_cut_where_the_picture_returns():
    a, b = picture(1), picture(2)
    down = [(a * (1 - i / 10)).astype(np.uint8) for i in range(11)]
    up = [(b * (i / 10)).astype(np.uint8) for i in range(1, 11)]
    got, _ = cuts(still(1, 40) + down + [a * 0] * 5 + up + still(2, 40))
    assert len(got) == 1 and 2.0 <= got[0] <= 2.5


def test_a_light_dimming_is_not_a_cut():
    a = picture(1).astype(float)
    ramp = [(a * (1 - 0.45 * min(1, i / 15))).astype(np.uint8) for i in range(60)]
    assert cuts(still(1, 40) + ramp)[0] == []


def test_motion_separates_still_from_moving_and_ignores_the_cut():
    c, d = cuts(still(1, 50) + pan(2, 50, 8))
    m = d.motion(0.5, c)
    assert len(m) == 8 and m[4:].min() > 5 * m[:4].max()


def test_very_short_input():
    assert cuts([])[0] == [] and cuts(still(1, 2))[0] == []


def test_real_file_cuts_on_the_source_clock(media_dir):
    parts = ["testsrc2=s=640x360:r=30000/1001:d=2", "mandelbrot=s=640x360:r=30000/1001:start_scale=0.3",
             "smptehdbars=s=640x360:r=30000/1001:d=1.5"]
    args = [a for p in parts for a in ("-f", "lavfi", "-t", "2" if "mandel" in p else "10", "-i", p)]
    f = make(media_dir / "cuts.mp4", *args, "-filter_complex", "[0][1][2]concat=n=3:v=1[v]", "-map", "[v]", "-c:v",
             "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p")
    fps = pr.probe(f).video.fps
    d = SceneDetector(fps)
    for t, frame in ff.video_frames(f, width=320, height=180, fps=fps):
        d.push(t, frame)
    truth = [60 * 1001 / 30000, 120 * 1001 / 30000]
    assert d.finish() == pytest.approx(truth, abs=0.5 / fps)


def test_late_video_start_keeps_the_clock(media_dir):
    f = media_dir / "latev.mkv"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=440:d=4", "-f",
                    "lavfi", "-i", "color=red:s=64x64:r=25:d=1", "-f", "lavfi", "-i",
                    "color=blue:s=64x64:r=25:d=1", "-filter_complex", "[1][2]concat=n=2:v=1,setpts=PTS+0.8/TB[v]", "-map", "0",
                    "-map", "[v]", "-c:a", "pcm_s16le", "-c:v", "libx264", str(f)], check=True)
    i = pr.probe(f)
    d = SceneDetector(25)
    for t, frame in ff.video_frames(f, width=64, height=64, fps=25):
        d.push(t, frame)
    assert d.finish() == pytest.approx([i.video.start_s + 1.0], abs=0.041)
