import os
import stat
import subprocess
import threading
import time
from pathlib import Path

import pytest

from clipfactory.media import ffmpeg as ff


def alive(marker: str) -> bool:
    for p in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if marker in p.read_bytes().decode("utf-8", "replace"):
                return True
        except OSError:
            continue
    return False


def test_progress_parsing_reads_microseconds_and_speed():
    p = ff.parse_progress({"out_time_us": "2500000", "speed": "1.5x", "frame": "75"}, 10.0)
    assert (p.out_time_s, p.fraction, p.speed, p.frame) == (2.5, 0.25, 1.5, 75)


def test_progress_parsing_ignores_na_and_garbage():
    assert ff.parse_progress({"out_time_us": "N/A"}, 10) is None
    assert ff.parse_progress({"out_time_us": "abc"}, 10) is None
    assert ff.parse_progress({"out_time_us": "5", "speed": "N/A"}, None).fraction is None


@pytest.mark.parametrize("text,kind", [
    ("[mov] moov atom not found\nx: Invalid data found when processing input", ff.CorruptMedia),
    ("Stream map '0:a:0' matches no streams.", ff.NoStream),
    ("Unknown decoder 'zz'", ff.UnsupportedMedia),
    ("x: No such file or directory", ff.MediaNotFound),
    ("something odd", ff.FfmpegFailed),
])
def test_stderr_becomes_a_typed_error(text, kind):
    assert type(ff.classify(text, 1, "t")) is kind


def test_run_reports_progress_to_the_end(tmp_path):
    seen = []
    ff.run(["-f", "lavfi", "-i", "testsrc2=s=64x64:r=25:d=2", "-f", "null", "-"], duration_s=2,
           on_progress=seen.append)
    assert seen and seen[-1].fraction == pytest.approx(1.0, abs=0.05)


def test_deadline_kills_the_whole_group(tmp_path):
    marker = f"cf-marker-{os.getpid()}"
    child = tmp_path / "parent.sh"                        # a shell that starts its own child
    child.write_text(f"#!/bin/sh\nsh -c 'exec -a {marker} sleep 60' &\n"
                     f"python3 -c 'import time; time.sleep(60)' {marker} &\nwait\n")
    child.chmod(child.stat().st_mode | stat.S_IXUSR)
    t0 = time.monotonic()
    with pytest.raises(ff.MediaTimeout):
        ff.run_cmd([str(child)], timeout=0.6)
    assert time.monotonic() - t0 < 6
    time.sleep(0.2)
    assert not alive(marker)


def test_cancel_stops_a_running_encode():
    ev = threading.Event()
    threading.Timer(0.4, ev.set).start()
    with pytest.raises(ff.Cancelled):
        ff.run(["-re", "-f", "lavfi", "-i", "testsrc2=s=64x64:r=25", "-f", "null", "-"], cancel=ev)


def test_stream_is_lazy_and_closing_it_kills_ffmpeg():
    marker = "testsrc2=s=62x62:r=25:d=100000"
    g = ff.stream(["-f", "lavfi", "-i", marker, "-f", "rawvideo", "-pix_fmt", "gray", "-"], 62 * 62)
    assert len(next(g)) == 62 * 62
    assert alive(marker)
    g.close()
    time.sleep(0.2)
    assert not alive(marker)


def test_a_slow_consumer_is_not_a_stall():
    g = ff.stream(["-f", "lavfi", "-i", "testsrc2=s=64x64:r=25:d=20", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                  64 * 64, stall_timeout=0.3)
    next(g)
    time.sleep(0.9)
    assert sum(1 for _ in g) == 499


def test_stream_raises_when_the_input_is_bad(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video" * 100)
    with pytest.raises(ff.CorruptMedia):
        list(ff.stream([*ff.SAFE_INPUT, "-i", ff.input_url(bad), "-f", "rawvideo", "-"], 1000))


def test_paths_cannot_become_options_or_protocols(tmp_path):
    odd = tmp_path / "-i.mp4"
    odd.write_bytes(b"x")
    assert ff.input_url(odd).startswith("file:/")
    with pytest.raises(ff.MediaNotFound):
        ff.input_url("http://example.com/a.mp4")


def test_a_playlist_cannot_reach_the_network(tmp_path):
    m3u = tmp_path / "x.m3u8"
    m3u.write_text("#EXTM3U\n#EXT-X-TARGETDURATION:5\n#EXTINF:5,\nhttp://127.0.0.1:9/seg.ts\n#EXT-X-ENDLIST\n")
    with pytest.raises(ff.MediaError):
        ff.ffprobe_json(m3u, ["-show_streams", "-show_format"], timeout=10)


def test_missing_tool_is_named(monkeypatch):
    monkeypatch.setenv("CLIPFACTORY_FFMPEG", "/nonexistent/ffmpeg")
    with pytest.raises(ff.ToolMissing):
        ff.tool("ffmpeg")


def test_run_cmd_returns_stdout():
    assert ff.run_cmd([subprocess.list2cmdline(["echo"]), "hi"]).strip() == "hi"
