"""Self-made media only: ffmpeg synthesis, drawn pictures, sherpa-onnx TTS, and one NASA photo."""
from __future__ import annotations

from pathlib import Path

import pytest
from media_fixtures import make


@pytest.fixture(scope="session")
def media_dir(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("media")


@pytest.fixture(scope="session")
def plain(media_dir) -> Path:
    """4 s, 25 fps, 320x180, with tone."""
    return make(media_dir / "plain.mp4", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=4", "-f", "lavfi",
                "-i", "sine=440:d=4:r=48000", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-shortest")
