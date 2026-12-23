import hashlib
import importlib.util
import json
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("fetch_models", ROOT / "scripts" / "fetch_models.py")
fm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fm)
sha = lambda b: hashlib.sha256(b).hexdigest()  # noqa: E731


def test_every_locked_model_is_pinned_and_its_licence_recorded():
    models = json.loads((ROOT / "config" / "models.lock.json").read_text())["models"]
    for m in models:
        assert len(m["sha256"]) == 64 and m["files"] and all(len(d) == 64 for d in m["files"].values())
        assert m["licence"]["id"] and m["licence"]["url"].startswith("https://") and m["licence"]["evidence"]
        assert m["group"] != "core" or m["licence"]["commercial"] is True
        assert all(not Path(f).is_absolute() and ".." not in Path(f).parts for f in m["files"])


def test_the_code_asks_for_models_the_lock_provides():
    from clipfactory.media.asr import PARAKEET, SILERO
    from clipfactory.media.diarize import DiarizeConfig
    from clipfactory.media.faces import FaceConfig
    files = {f for m in json.loads((ROOT / "config" / "models.lock.json").read_text())["models"] for f in m["files"]}
    assert {SILERO, DiarizeConfig().segmentation, DiarizeConfig().embedding, FaceConfig().model, f"{PARAKEET}/tokens.txt"} <= files


@pytest.fixture
def archive(tmp_path, monkeypatch):
    for name in ("m/a.onnx", "m/extra.sh"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_bytes(name.encode())
    with tarfile.open(tmp_path / "x.tar.bz2", "w:bz2") as t:
        t.add(tmp_path / "m", "m")
    body = (tmp_path / "x.tar.bz2").read_bytes()
    monkeypatch.setattr(fm, "download", lambda url, out: out.write_bytes(body))
    return {"name": "m", "group": "core", "size": 1, "sha256": sha(body), "files": {"m/a.onnx": sha(b"m/a.onnx")},
            "source": {"type": "archive", "url": "https://x"}}


def test_only_pinned_files_are_unpacked(archive, tmp_path):
    fm.install(archive, tmp_path / "models")
    assert sorted(p.name for p in (tmp_path / "models").rglob("*")) == ["a.onnx", "m"]
    assert fm.problems(archive, tmp_path / "models") == []


def test_a_wrong_checksum_installs_nothing(archive, tmp_path):
    with pytest.raises(fm.FetchError):
        fm.install(archive | {"sha256": "0" * 64}, tmp_path / "models")
    assert list((tmp_path / "models").rglob("*")) == []


def test_check_reports_an_altered_file(archive, tmp_path, capsys):
    fm.install(archive, tmp_path / "models")
    lock = tmp_path / "lock.json"
    lock.write_text(json.dumps({"models": [archive]}))
    args = ["--check", "--lock", str(lock), "--dest", str(tmp_path / "models")]
    assert fm.main(args) == 0
    (tmp_path / "models" / "m" / "a.onnx").write_bytes(b"altered")
    assert fm.main(args) == 1 and "checksum differs" in capsys.readouterr().out


def test_plain_http_is_refused(tmp_path):
    with pytest.raises(fm.FetchError):
        fm.download("http://example.com/x", tmp_path / "x")
