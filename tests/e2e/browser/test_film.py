"""The stand-in itself, which needs no browser: six clips through the service, each a file that a browser can play."""
import json
import subprocess

import pytest
from api.conftest import PHRASE


@pytest.mark.slow
def test_the_clips_are_real_videos(factory, clips):
    for c in clips:
        path = factory.artifacts.get(c.render_sha256)
        seen = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height:format=duration", "-of", "json", str(path)], capture_output=True, check=True).stdout)
        assert [s["codec_name"] for s in seen["streams"]] == ["h264", "aac"] and (seen["streams"][0]["width"], seen["streams"][0]["height"]) == (360, 640)
        assert float(seen["format"]["duration"]) > 10
        refs = factory.artifacts.refs(c.id)
        assert {"video", "thumbnail", "captions"} <= set(refs) and "-->" in factory.artifacts.get(refs["captions"]).read_text()
    assert len({c.render_sha256 for c in clips}) == 6
    done = factory.decide(clips[0].id, "approve", credential=PHRASE)
    assert [x["ok"] for x in done["data"]["exports"]] == [True], done                 # the check before posting takes it for what it is, too
