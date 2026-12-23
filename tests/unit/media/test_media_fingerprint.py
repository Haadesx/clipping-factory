import cv2
import numpy as np
import pytest
from media_fixtures import make

from clipfactory.media import ffmpeg as ff
from clipfactory.media import fingerprint as fp
from clipfactory.media.audio import SR, Pcm, extract_pcm


def music(seconds, seed):
    """Notes and noise bursts: rich enough to be recognisable, different for each seed."""
    r = np.random.default_rng(seed)
    t = np.arange(int(0.25 * SR)) / SR
    parts = []
    for _ in range(int(seconds / 0.25)):
        f = r.uniform(200, 1500, 3)
        parts.append(sum(np.sin(2 * np.pi * v * t) for v in f) * r.uniform(0.02, 0.1) + r.normal(0, 0.01, len(t)))
    return np.concatenate(parts).astype(np.float32)


@pytest.fixture(scope="module")
def long(tmp_path_factory):
    d = tmp_path_factory.mktemp("fp")
    x = music(90, 1)
    return x, d, fp.audio_fingerprint(Pcm.from_array(x, d / "a.s16"))


def test_a_reencoded_clip_is_found_with_its_offset(long):
    x, d, whole = long
    clip = Pcm.from_array(x[int(31.37 * SR): int(43.37 * SR)] * 0.4, d / "clip.s16")
    mp3 = make(d / "clip.mp3", "-f", "s16le", "-ar", str(SR), "-ac", "1", "-i", str(clip.path), "-b:a", "48k")
    m = fp.compare_audio(whole, fp.audio_fingerprint(extract_pcm(mp3, d)))
    assert m and m.offset_s == pytest.approx(31.37, abs=0.2) and m.similarity > 0.72


def test_added_noise_still_matches(long):
    x, d, whole = long
    y = x + np.random.default_rng(9).normal(0, 0.02, len(x)).astype(np.float32)
    m = fp.compare_audio(whole, fp.audio_fingerprint(Pcm.from_array(y, d / "n.s16")))
    assert m and m.offset_s == 0


def test_other_audio_and_silence_do_not_match(long):
    _, d, whole = long
    assert all(fp.compare_audio(whole, fp.audio_fingerprint(Pcm.from_array(music(40, s), d / "o.s16"))) is None for s in range(2, 10))
    quiet = fp.audio_fingerprint(Pcm.from_array(np.zeros(20 * SR), d / "q.s16"))
    assert fp.compare_audio(whole, quiet) is None and fp.compare_audio(quiet, quiet) is None


def test_too_short_is_no_match_and_wrong_kind_is_an_error(long):
    _, d, whole = long
    assert fp.compare_audio(whole, fp.audio_fingerprint(Pcm.from_array(np.zeros(100), d / "s.s16"))) is None
    with pytest.raises(ValueError):
        fp.compare_audio(whole, "cfv1:AAAA")


def video_hash(path):
    h = fp.VideoHasher()
    for t, f in ff.video_frames(path, width=128, height=72, fps=5):
        h.push(t, f)
    return h.result()


def scenes_video(d, name, seed, seconds=12):
    r = np.random.default_rng(seed)
    raw = b"".join(cv2.resize(r.integers(0, 255, (4, 6, 3), np.uint8), (256, 144), interpolation=cv2.INTER_CUBIC).tobytes() * 5
                   for _ in range(seconds))
    (d / f"{name}.raw").write_bytes(raw)
    return make(d / f"{name}.mp4", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "256x144", "-r", "5", "-i", str(d / f"{name}.raw"),
                "-pix_fmt", "yuv420p")


def test_video_hash_survives_scaling_and_finds_the_offset(tmp_path):
    a = scenes_video(tmp_path, "a", 1)
    b = make(tmp_path / "b.mp4", "-ss", "4", "-i", str(a), "-vf", "scale=160:90,eq=brightness=0.05", "-crf", "35")
    m = fp.compare_video(video_hash(a), video_hash(b))
    assert m and m.offset_s == 4 and m.similarity > 0.9
    assert fp.compare_video(video_hash(a), video_hash(scenes_video(tmp_path, "c", 2))) is None
