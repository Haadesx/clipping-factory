"""Cuts, shot kinds and webcam windows on the first minutes of the long dev fixtures.
The whole videos, and the holdout ones: scripts/fixtures/check_shots.py."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "fixtures"))
from check_shots import measure  # noqa: E402
from loader import MEDIA_DIR, load  # noqa: E402

from clipfactory.media.faces import FaceConfig  # noqa: E402

pytestmark = pytest.mark.slow


@pytest.mark.parametrize("vid,seconds", [("pod_side_door", 60), ("talk_calendar", 90), ("game_lantern_run", 160)])
def test_dev_fixture(vid, seconds, tmp_path):
    t = load(vid)
    assert t.split == "dev"
    if not t.media_path(MEDIA_DIR).is_file() or not FaceConfig().path.is_file():
        pytest.skip("needs the long fixtures (CLIPFACTORY_MEDIA) and the face model")
    r = measure(t, MEDIA_DIR, tmp_path, seconds)
    print("measured:", r)
    assert r["shot_time"] > 0.97 and r["shots"][0] == r["shots"][1]
    assert r["cuts_found"][0] == r["cuts_found"][1] and r["cuts_false"] == 0 and r["cut_kinds"][0] == r["cut_kinds"][1]
    assert r["window_false_s"] == 0
    if t.raw["layout"].get("speaker_box"):
        assert r["window_iou"] > 0.9 and r["window_time"] > 0.99
