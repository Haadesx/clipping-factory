"""Which encoder is picked, and whether this ffmpeg can draw captions, with pretend programs where the real one is not here."""
import json
import os
import sys
from pathlib import Path

import pytest

from clipfactory.media import encoders

ANTON = Path(__file__).resolve().parents[3] / "assets/fonts/anton/Anton-Regular.ttf"


@pytest.fixture
def pretend(tmp_path):
    """An ffmpeg that writes down what it was asked and answers as told."""
    def make(name="ffmpeg", filters="", code=0, err="", out=b""):
        f = tmp_path / name
        f.write_text(f"#!{sys.executable}\nimport json, sys\nopen({str(tmp_path / 'asked')!r}, 'a').write(json.dumps(sys.argv[1:]) + chr(10))\n"
                     f"if '-filters' in sys.argv: print({filters!r}); sys.exit(0)\nsys.stdout.buffer.write({out!r}); sys.stderr.write({err!r}); sys.exit({code})\n")
        f.chmod(0o755)
        encoders.works.cache_clear()
        encoders.filters.cache_clear()
        return str(f)
    make.asked = lambda: [json.loads(x) for x in (tmp_path / "asked").read_text().splitlines()]
    yield make
    encoders.works.cache_clear()
    encoders.filters.cache_clear()


@pytest.mark.parametrize("name", encoders.APPLE)
def test_videotoolbox_is_tried_with_the_settings_a_clip_gets(pretend, name):
    exe = pretend()
    assert encoders.works(name, exe)
    asked = pretend.asked()[0]
    wanted = encoders.args(name, fps=30, max_kbps=8000)
    at = asked.index("-c:v")
    assert asked[at:at + len(wanted)] == wanted and "-q:v" in wanted
    assert not encoders.works(name, pretend("no", code=1, err="cannot create compression session: -12908"))


def test_quality_goes_the_same_way_for_everybody():
    q = lambda n: int((a := encoders.args("h264_videotoolbox", fps=30, max_kbps=8000, quality=n))[a.index("-q:v") + 1])  # noqa: E731
    assert q(16) > q(18) > q(23) and 1 <= q(51) <= q(1) <= 100


def test_a_mac_whose_hardware_fails_gets_x264(monkeypatch):
    monkeypatch.setattr(encoders, "HARDWARE", "h264_videotoolbox")
    monkeypatch.setattr(encoders, "works", lambda n, f="ffmpeg": n == "libx264")
    assert encoders.choose("auto").name == "libx264"
    monkeypatch.setattr(encoders, "works", lambda n, f="ffmpeg": True)
    assert encoders.choose("auto").name == "h264_videotoolbox"


def test_captions(pretend):
    assert encoders.captions_problem(ANTON, "Anton") is None
    assert "instead of our own font" in encoders.captions_problem(ANTON, "No Such Family")
    plain = pretend("plain", filters=" .. scale V->V  Scale\n T. bass A->A  Boost")
    assert "without libass" in encoders.captions_problem(ANTON, "Anton", plain)
    assert "could not draw" in encoders.captions_problem(ANTON, "Anton", pretend("blank", filters=" .. ass V->V  x", out=b"\0" * 100))


def test_the_doctor_names_the_right_ffmpeg(tmp_path, pretend, monkeypatch):
    from clipfactory.core.config import Config
    from clipfactory.orchestrator import reports
    from clipfactory.service import Factory
    pretend("ffmpeg", filters=" .. scale V->V  Scale")
    pretend("ffprobe")
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    with Factory(Config.model_validate({"paths": {"data_dir": tmp_path / "d"}})) as f:
        seen = {c["what"]: c for c in f.doctor()["data"]["checks"]}
    assert seen["captions"]["status"] == "bad" and seen["captions"]["fix"] == reports.INSTALL_FFMPEG and seen["HDR video"]["status"] == "note"
