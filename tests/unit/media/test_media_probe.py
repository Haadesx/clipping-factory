import json
import subprocess
from fractions import Fraction

import pytest
from media_fixtures import make

from clipfactory.media import ffmpeg as ff
from clipfactory.media import probe as pr

X264 = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]


def test_plain_file(plain):
    i = pr.probe(plain)
    assert (i.video.width, i.video.height, i.video.fps, i.video.vfr, i.video.rotation) == (320, 180, 25, False, 0)
    assert i.duration_s == pytest.approx(4, abs=0.1)
    assert i.has_audio and i.mezzanine_reasons() == []


def test_plain_file_is_used_as_is(plain, tmp_path):
    out, why = pr.ensure_mezzanine(pr.probe(plain), tmp_path)
    assert out == plain and why == [] and list(tmp_path.iterdir()) == []


@pytest.fixture(scope="module")
def vfr(media_dir):
    """25 fps with most frames dropped from the second half, timestamps kept."""
    return make(media_dir / "vfr.mkv", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=8", "-f", "lavfi",
                "-i", "sine=440:d=8", "-vf", "select='lt(t,4)+not(mod(n,5))'", "-fps_mode", "vfr", *X264,
                "-c:a", "aac")


def test_vfr_is_found(vfr):
    i = pr.probe(vfr)
    assert i.video.vfr and "variable frame rate" in i.mezzanine_reasons()


@pytest.mark.parametrize("rate", ["30000/1001", "24000/1001", "60"])
def test_matroska_millisecond_rounding_is_not_vfr(media_dir, rate):
    f = make(media_dir / f"cfr{rate.replace('/', '_')}.mkv", "-f", "lavfi", "-i", f"testsrc2=s=64x64:r={rate}:d=4", *X264)
    i = pr.probe(f)
    facts = pr.source_facts(i)
    assert not i.video.vfr and Fraction(facts["fps_num"], facts["fps_den"]) == Fraction(rate) and facts["is_vfr"] is False


def test_mezzanine_is_cfr_same_length_cached_and_atomic(vfr, tmp_path):
    info = pr.probe(vfr)
    out, why = pr.ensure_mezzanine(info, tmp_path)
    m = pr.probe(out)
    assert why and not m.video.vfr and m.mezzanine_reasons() == []
    assert m.duration_s == pytest.approx(info.duration_s, abs=0.1)
    stamp = out.stat().st_mtime_ns
    assert pr.ensure_mezzanine(info, tmp_path)[0].stat().st_mtime_ns == stamp
    assert [p.name for p in tmp_path.iterdir()] == [out.name]


def test_rotation_swaps_the_display_size(plain, media_dir):
    f = make(media_dir / "rot.mp4", "-display_rotation", "90", "-i", str(plain), "-c", "copy")
    v = pr.probe(f).video
    assert (v.width, v.height, v.rotation) == (180, 320, 270)
    assert pr.source_facts(pr.probe(f))["rotation"] == 270


def test_late_audio_is_measured_and_fixed(media_dir, tmp_path):
    f = make(media_dir / "late.mkv", "-f", "lavfi", "-i", "testsrc2=s=128x72:r=25:d=4", "-itsoffset", "0.6",
             "-f", "lavfi", "-i", "sine=440:d=3", *X264, "-c:a", "pcm_s16le")
    i = pr.probe(f)
    assert i.av_offset_s == pytest.approx(0.6, abs=0.02)
    facts = pr.source_facts(i)
    assert facts["audio_start_s"] - facts["video_start_s"] == pytest.approx(0.6, abs=0.02)
    out, why = pr.ensure_mezzanine(i, tmp_path)
    assert why == ["audio and video start apart"]
    pcm = b"".join(ff.stream(["-i", ff.input_url(out), "-map", "0:a", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], 65536))
    import numpy as np
    x = np.abs(np.frombuffer(pcm, np.int16).astype(float))
    assert np.argmax(x > 1000) / 8000 == pytest.approx(0.6, abs=0.03)      # still 0.6 s in on the clock


def test_non_square_pixels(media_dir):
    f = make(media_dir / "sar.mp4", "-f", "lavfi", "-i", "testsrc2=s=720x576:r=25:d=1", "-vf", "setsar=64/45", *X264)
    i = pr.probe(f)
    assert i.video.width == 1024 and "non-square pixels" in i.mezzanine_reasons()


def test_hdr_is_flagged_and_tonemapped(media_dir, tmp_path):
    f = make(media_dir / "hdr.mp4", "-f", "lavfi", "-i", "testsrc2=s=128x72:r=25:d=1", "-c:v", "libx265", "-preset",
             "ultrafast", "-pix_fmt", "yuv420p10le", "-color_trc", "smpte2084", "-color_primaries", "bt2020",
             "-colorspace", "bt2020nc", "-x265-params", "log-level=error:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc")
    i = pr.probe(f)
    assert i.video.hdr
    assert not pr.probe(pr.ensure_mezzanine(i, tmp_path)[0]).video.hdr


@pytest.mark.parametrize("body,err", [(b"", ff.CorruptMedia), (b"garbage" * 999, ff.CorruptMedia)])
def test_rubbish_is_corrupt(tmp_path, body, err):
    f = tmp_path / "x.mp4"
    f.write_bytes(body)
    with pytest.raises(err):
        pr.probe(f)


def test_missing_and_streamless(tmp_path):
    with pytest.raises(ff.MediaNotFound):
        pr.probe(tmp_path / "none.mp4")
    srt = tmp_path / "a.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n")
    with pytest.raises((ff.NoStream, ff.UnsupportedMedia)):
        pr.probe(srt)


def test_playlists_are_refused(tmp_path, plain):
    f = tmp_path / "list.txt"
    f.write_text(f"ffconcat version 1.0\nfile '{plain}'\n")
    with pytest.raises(ff.MediaError):
        pr.probe(f)


def test_moov_at_end_truncation_is_corrupt(plain, tmp_path):
    f = tmp_path / "cut.mp4"
    f.write_bytes(plain.read_bytes()[: plain.stat().st_size // 2])
    with pytest.raises(ff.CorruptMedia):
        pr.probe(f)


def test_truncated_faststart_shows_where_it_ends(plain, tmp_path):
    whole = make(tmp_path / "fast.mp4", "-i", str(plain), "-c", "copy", "-movflags", "+faststart")
    f = tmp_path / "cut.mp4"
    f.write_bytes(whole.read_bytes()[: int(whole.stat().st_size * 0.6)])
    i = pr.probe(f)
    assert i.duration_s == pytest.approx(4, abs=0.1)              # the header still claims all of it
    assert 1.0 < pr.decodable_until(i) < 3.5
    assert pr.decodable_until(pr.probe(whole)) == pytest.approx(4, abs=0.15)


def test_audio_only(media_dir):
    f = make(media_dir / "a.wav", "-f", "lavfi", "-i", "sine=440:d=1")
    i = pr.probe(f)
    assert i.video is None and i.has_audio and i.mezzanine_reasons() == []


def test_cover_art_is_not_video(media_dir, tmp_path):
    pic = make(tmp_path / "c.png", "-f", "lavfi", "-i", "testsrc2=s=64x64:d=1", "-frames:v", "1")
    wav = make(tmp_path / "a.wav", "-f", "lavfi", "-i", "sine=440:d=1")
    f = make(tmp_path / "a.mp3", "-i", str(wav), "-i", str(pic), "-map", "0", "-map", "1", "-c:v", "png",
             "-disposition:v", "attached_pic")
    assert pr.probe(f).video is None


def test_probe_agrees_with_ffprobe_frames(plain):
    n = json.loads(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_entries", "stream=nb_read_frames",
                                   "-select_streams", "v", "-of", "json", str(plain)], capture_output=True, check=True).stdout)
    i = pr.probe(plain)
    assert int(n["streams"][0]["nb_read_frames"]) == round(i.video.fps * i.video.duration_s)
