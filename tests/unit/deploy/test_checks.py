"""The licence list has to bite."""
import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("cf_checks", REPO / "deploy/ci/checks.py")
checks = sys.modules["cf_checks"] = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checks)


class Dist:
    def __init__(self, name, **fields):
        import email.message
        self.metadata = email.message.Message()
        self.metadata["Name"] = name
        for k, v in fields.items():
            self.metadata[k.replace("_", "-")] = v


def test_this_repository_is_clean():
    assert checks.licences() == []


def test_the_list_covers_what_the_survey_rejected():
    no = checks.denied(json.loads((REPO / "data/components.json").read_text()))
    assert {"boxmot", "ultralytics", "insightface", "whisper-timestamped", "ctc-forced-aligner", "diarizen", "diar-sortformer-4spk-v1", "postiz-app"} <= set(no)
    assert not {"faster-whisper", "opencv", "sherpa-onnx", "libass", "ffmpeg", "silero-vad"} & set(no)


@pytest.fixture
def copy(tmp_path):
    for f in ("uv.lock", "data/components.json", "config/models.lock.json"):
        (tmp_path / f).parent.mkdir(exist_ok=True)
        shutil.copy(REPO / f, tmp_path / f)
    (tmp_path / "src").mkdir()
    return tmp_path


def test_each_way_in_is_watched(copy):
    assert checks.licences(copy, dists=[]) == []
    (copy / "src/x.py").write_text("def f():\n    import ultralytics\n")
    (copy / "uv.lock").write_text((copy / "uv.lock").read_text() + '\n[[package]]\nname = "boxmot"\nversion = "1"\n')
    lock = json.loads((copy / "config/models.lock.json").read_text())
    lock["models"][0]["licence"]["commercial"] = False
    lock["models"][1]["source"]["url"] = "https://huggingface.co/nvidia/diar_sortformer_4spk-v1/resolve/main/x.nemo"
    (copy / "config/models.lock.json").write_text(json.dumps(lock))
    found = checks.licences(copy, dists=[Dist("bad", License="GNU AGPLv3"), Dist("gone", License_Expression="GPL-3.0-only"), Dist("fine", License="LGPL-2.1"), Dist("both", License_Expression="MIT OR GPL-3.0"), Dist("ok", License="MIT")])
    assert len(found) == 6, found
    for word in ("boxmot", "ultralytics", "may not be used commercially", "things not to use", "package bad", "package gone"):
        assert sum(word in x for x in found) == 1, word
