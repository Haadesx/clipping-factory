import json
import re
import subprocess

import numpy as np
import pytest
from media_fixtures import make

from clipfactory.media import audio as au
from clipfactory.media import ffmpeg as ff
from clipfactory.media import laughter, silence

SR = au.SR


def pcm(tmp_path, x):
    return au.Pcm.from_array(np.asarray(x, np.float32), tmp_path / "x.s16")


def tone(seconds, db=-20.0, hz=440):
    return 10 ** (db / 20) * np.sqrt(2) * np.sin(2 * np.pi * hz * np.arange(int(seconds * SR)) / SR)


def noise(seconds, db=-20.0, seed=0):
    return 10 ** (db / 20) * np.random.default_rng(seed).normal(size=int(seconds * SR))


def test_extract_is_cached_and_the_right_length(plain, tmp_path):
    p = au.extract_pcm(plain, tmp_path)
    assert p.duration_s == pytest.approx(4, abs=0.05)
    stamp = p.path.stat().st_mtime_ns
    assert au.extract_pcm(plain, tmp_path).path.stat().st_mtime_ns == stamp


def test_late_audio_keeps_its_place_on_the_source_clock(media_dir, tmp_path):
    f = make(media_dir / "late2.mkv", "-f", "lavfi", "-i", "testsrc2=s=64x64:r=25:d=3", "-itsoffset", "0.7", "-f",
             "lavfi", "-i", "sine=440:d=2", "-c:v", "libx264", "-c:a", "pcm_s16le")
    x = np.abs(au.extract_pcm(f, tmp_path).read(0, 3))
    assert np.argmax(x > 0.05) / SR == pytest.approx(0.7, abs=0.01)


def test_a_hole_in_the_audio_is_filled_not_closed_up(media_dir, tmp_path):
    f = make(media_dir / "hole.mkv", "-f", "lavfi", "-i", "sine=440:d=6:r=16000", "-af",
             "aselect='not(between(t,2,3.5))'", "-c:a", "pcm_s16le")
    p = au.extract_pcm(f, tmp_path)
    assert p.duration_s == pytest.approx(6, abs=0.1)
    assert np.abs(p.read(2.2, 3.3)).max() < 0.01 < np.abs(p.read(4, 5)).max()


def test_no_audio_is_typed(media_dir, tmp_path):
    f = make(media_dir / "mute.mp4", "-f", "lavfi", "-i", "testsrc2=s=64x64:r=25:d=1")
    with pytest.raises(ff.NoStream):
        au.extract_pcm(f, tmp_path)


def test_block_size_does_not_change_the_features(tmp_path):
    x = np.concatenate([tone(3.3), noise(2.1), np.zeros(SR), tone(1.7, -35)])
    a, b = (au.features(pcm(tmp_path, x), block_s=s) for s in (60, 1.0))
    for name in ("rms_db", "flatness", "flux", "band_db", "loudness"):
        assert np.allclose(getattr(a, name), getattr(b, name), atol=0.02), name


def test_levels_and_flatness(tmp_path):
    f = au.features(pcm(tmp_path, np.concatenate([tone(2, -20), noise(2, -20)])))
    assert f.rms_db[20:80].mean() == pytest.approx(-20, abs=0.1)
    assert f.flatness[20:80].mean() < 0.05 < 0.4 < f.flatness[120:180].mean()


def test_integrated_loudness_matches_ffmpeg_ebur128(tmp_path):
    x = np.concatenate([tone(4, -18, 300), noise(4, -26), np.zeros(3 * SR), tone(4, -30, 1500)])
    p = pcm(tmp_path, x)
    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-f", "s16le", "-ar", str(SR), "-ac", "1", "-i",
                          str(p.path), "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True).stderr
    ref = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", err)[-1])
    assert au.features(p).integrated_lufs == pytest.approx(ref, abs=0.5)


def test_silences_have_accurate_edges(tmp_path):
    x = np.concatenate([tone(1.0), np.zeros(int(0.8 * SR)), tone(1.5), np.zeros(int(0.15 * SR)), tone(1.0)])
    got = silence.find_silences(au.features(pcm(tmp_path, x + noise(len(x) / SR, -70)[: len(x)])))
    assert len(got) == 1 and got[0] == pytest.approx((1.0, 1.8), abs=0.03)


def test_silence_threshold_follows_a_hissy_recording(tmp_path):
    x = noise(6, -38)                                     # hiss well above any fixed -50 dB threshold
    x[: 2 * SR] += tone(2, -12)
    x[4 * SR:] += tone(2, -12)
    got = silence.find_silences(au.features(pcm(tmp_path, x)))
    assert len(got) == 1 and got[0] == pytest.approx((2, 4), abs=0.05)


def test_a_click_does_not_split_a_silence(tmp_path):
    x = np.concatenate([tone(1), np.zeros(SR * 2), tone(1)])
    x[int(2.0 * SR): int(2.02 * SR)] = 0.5
    assert len(silence.find_silences(au.features(pcm(tmp_path, x)))) == 1


@pytest.mark.parametrize("x,expected", [(np.zeros(SR * 3), 1), (None, 0)])
def test_all_quiet_and_never_quiet(tmp_path, x, expected):
    f = au.features(pcm(tmp_path, tone(3) if x is None else x))
    assert len(silence.find_silences(f)) == expected


def test_empty_audio_is_harmless(tmp_path):
    f = au.features(pcm(tmp_path, np.zeros(0)))
    assert f.integrated_lufs is None and silence.find_silences(f) == [] and len(au.excitement(f, 0.25)) == 0


def test_excitement_rises_with_a_shout(tmp_path):
    x = np.concatenate([tone(20, -30, 200), tone(3, -14, 300), tone(20, -30, 200)])
    e = au.excitement(au.features(pcm(tmp_path, x)), 0.25)
    assert e[82:90].mean() > e[20:70].mean() + 0.4


def applause(seconds, seed=1):
    r = np.random.default_rng(seed)
    x = np.zeros(int(seconds * SR))
    for at in r.integers(0, len(x) - 400, int(seconds * 90)):
        x[at:at + 400] += r.normal(size=400) * np.exp(-np.arange(400) / 80) * r.uniform(0.3, 1)
    return x / np.abs(x).max() * 0.5


def test_applause_scores_above_tones_and_room_hiss(tmp_path):
    x = np.concatenate([tone(5, -20, 200), applause(5), np.zeros(5 * SR)]) + noise(15, -62)
    s = laughter.laughter_score(au.features(pcm(tmp_path, x)), 0.25)
    assert s[24:36].mean() > 0.5 and s[2:17].max() < 0.2 and s[44:58].max() < 0.2


def test_series_is_plain_json():
    s = au.series("x", 0.25, np.array([0.12345, 1], np.float32))
    assert json.loads(s.model_dump_json())["values"] == [0.123, 1.0]
