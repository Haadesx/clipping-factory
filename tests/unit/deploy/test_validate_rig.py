"""The rig checks with a pretend GPU: a fake nvidia-smi, and an ffmpeg that turns NVENC into x264. The commands are real."""
import json
import os
import subprocess
import sys
import textwrap
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "darwin", reason="the checks are for a machine with an NVIDIA GPU, and no Mac has one")
REPO = Path(__file__).resolve().parents[3]
REAL = subprocess.run(["which", "ffmpeg"], capture_output=True, text=True).stdout.strip()

SMI = """#!/bin/sh
echo "$@" >> "$FAKE_LOG"
case "$1" in
  --query-gpu=name,memory.free,utilization.gpu) echo "NVIDIA GeForce RTX 5090, 20000, 5";;
  --query-gpu=name,driver_version*) echo "NVIDIA GeForce RTX 5090, 590.10, 32607, 575.00";;
  --query-gpu=name) echo "NVIDIA GeForce RTX 5090";;
  --query-gpu=memory.used*) echo "21000, 12, 88.5";;
  --query-compute-apps*) if [ -f "$FAKE_LOG.gone" ]; then echo "999, 100"; else echo "4242, 20480"; fi;;
  *) exit 9;;
esac
"""
FFMPEG = f"""#!{sys.executable}
import os, sys
a, out = sys.argv[1:], []
drop = {{"-rc", "-cq", "-spatial-aq", "-temporal-aq", "-rc-lookahead", "-tune", "-hwaccel", "-b:v"}} if "h264_nvenc" in a or "-hwaccel" in a else set()
it = iter(a)
for x in it:
    if x in drop:
        next(it)
    elif x == "-preset" and "h264_nvenc" in a:
        next(it); out += ["-preset", "veryfast", "-crf", os.environ.get("FAKE_CRF", "17")]
    else:
        out.append({{"h264_nvenc": "libx264"}}.get(x, x))
if any(x in a for x in ("hevc_nvenc", "av1_nvenc")):
    sys.exit(1)
os.execv({REAL!r}, ["ffmpeg", *out])
"""
WHISPER = """
class W:
    def __init__(self, w, i): self.word, self.start, self.end, self.probability = w, i, i + 0.3, 0.9
class S:
    no_speech_prob, avg_logprob, compression_ratio = 0.0, -0.1, 1.0
    words = [W(w, i) for i, w in enumerate("one two three four five".split())]
class WhisperModel:
    def __init__(self, model, device, **k): assert device == "cuda"
    def transcribe(self, samples, **k):
        class I: language = "en"
        return [S()], I
"""


@pytest.fixture(scope="module")
def talk(tmp_path_factory):
    out = tmp_path_factory.mktemp("media") / "talk.mp4"
    subprocess.run([REAL, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=20", "-f", "lavfi", "-i", "sine=d=20", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-threads", "1", str(out)], check=True)
    return out


@pytest.fixture
def rig(tmp_path):
    fakes = tmp_path / "bin"
    fakes.mkdir()
    for name, text in (("nvidia-smi", SMI), ("ffmpeg", FFMPEG)):
        (fakes / name).write_text(text)
        (fakes / name).chmod(0o755)
    (tmp_path / "lib" / "faster_whisper").mkdir(parents=True)
    (tmp_path / "lib" / "faster_whisper" / "__init__.py").write_text(textwrap.dedent(WHISPER))
    config = tmp_path / "cfg.yaml"
    config.write_text(json.dumps({"paths": {"data_dir": str(tmp_path / "data")}, "resources": {"threads": 2}}))

    def go(*args, gpu=True, **env):
        out = tmp_path / "report.json"
        out.unlink(missing_ok=True)
        path = f"{fakes}:{os.environ['PATH']}" if gpu else os.environ["PATH"]
        e = os.environ | {"PATH": path, "PYTHONPATH": f"{tmp_path / 'lib'}:{REPO / 'src'}", "CLIPFACTORY_CONFIG": str(config), "FAKE_LOG": str(tmp_path / "smi.log"), "CLIPFACTORY_MODELS": str(tmp_path / "none")} | env
        p = subprocess.run([sys.executable, str(REPO / "scripts/validate_rig.py"), "--out", str(out), *args], capture_output=True, text=True, env=e, timeout=280)
        return p, json.loads(out.read_text()) if out.is_file() else None
    go.tmp, go.config = tmp_path, config
    return go


def test_encoding_and_decoding(rig, talk):
    p, r = rig("--only", "machine,nvenc,nvdec,power", "--video", str(talk))
    assert p.returncode == 0, p.stdout + p.stderr
    c = r["checks"]
    assert r["summary"] == {"passed": ["machine", "nvenc", "nvdec", "power"], "failed": [], "skipped": []}
    assert c["machine"]["numbers"]["gpu"]["name"] == "NVIDIA GeForce RTX 5090" and c["machine"]["numbers"]["encoders_that_work"] == ["h264_nvenc", "libx264"]
    n = c["nvenc"]["numbers"]
    assert 0.9 < n["h264_nvenc"]["ssim"] <= 1 and n["libx264"]["times_real_time"] > 0 and n["size_ratio"] > 0
    assert c["nvdec"]["numbers"]["same_picture"] is True and c["power"]["numbers"]["gpu_watts_now"] == 88.5
    assert c["nvenc"]["gpu_meanwhile"]["memory_mb_peak"] == 21000


def test_poor_quality_is_a_failure(rig, talk):
    p, r = rig("--only", "nvenc", "--video", str(talk), FAKE_CRF="45")
    assert p.returncode == 1 and r["checks"]["nvenc"]["result"] == "failed" and r["checks"]["nvenc"]["numbers"]["ssim_loss"] > 0.005


def test_without_a_gpu_everything_is_skipped_and_said(rig):
    p, r = rig("--only", "machine,nvenc,nvdec,whisper,neighbours,model,power", gpu=False)
    assert p.returncode == 0, p.stdout
    assert r["summary"]["passed"] == ["machine"] and len(r["summary"]["skipped"]) == 6 and all(c.get("why") for c in list(r["checks"].values())[1:])


def test_speech_on_the_gpu(rig, talk):
    p, r = rig("--only", "whisper", "--video", str(talk))
    n = r["checks"]["whisper"]["numbers"]
    assert p.returncode == 0 and n["word_count"] == 5 and n["times_real_time"] > 1 and n["extra_memory_mb"] == 0
    assert n["agreement_with_cpu_engine"] is None and "no comparison" in r["notes"][0]


@pytest.fixture
def engine(rig):
    seen = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            seen.append(body["model"])
            out = json.dumps({"model": "the-loaded-one", "choices": [{"message": {"role": "assistant", "content": "one two"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}).encode()
            self.send_response(200)
            self.send_header("content-length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    rig.config.write_text(json.dumps({"paths": {"data_dir": str(rig.tmp / "data")}, "llm": {"providers": {"p": {"kind": "openai_compat", "base_url": f"http://127.0.0.1:{s.server_port}/v1", "trust_env": False}},
                                      "models": {"m": {"provider": "p", "model": "the-loaded-one", "context": 8192, "billing": "electricity", "watts": 100}}}}))
    yield seen
    s.shutdown()


def test_beside_a_loaded_model(rig, engine, talk):
    p, r = rig("--only", "neighbours", "--video", str(talk), "--llm", "m")
    n = r["checks"]["neighbours"]["numbers"]
    assert p.returncode == 0, p.stdout
    assert n["same_programs"] and n["memory_change_mb"] == 0 and n["encodes_meanwhile"] >= 1 and n["answer_seconds"]["ratio"] > 0
    assert set(engine) == {"the-loaded-one"} and len(engine) == 10
    asked = (rig.tmp / "smi.log").read_text().splitlines()
    assert asked and all(x.startswith("--query-") for x in asked)        # nvidia-smi can also change things; we only ever ask


def test_a_neighbour_that_disappears_is_a_failure(rig, engine, talk):
    stop = threading.Timer(4.0, (rig.tmp / "smi.log.gone").touch)
    stop.start()
    p, r = rig("--only", "neighbours", "--video", str(talk))
    stop.cancel()
    assert p.returncode == 1 and "is gone" in r["checks"]["neighbours"]["why"]


def test_a_model_that_cannot_operate_the_factory_fails(rig, engine):
    p, r = rig("--only", "model", "--llm", "m")
    c = r["checks"]["model"]
    assert p.returncode == 1 and c["result"] == "failed" and c["numbers"]["model"] == "the-loaded-one" and "exam" in c["why"]


def test_the_report_tells_nothing_private(rig):
    import importlib.util
    spec = importlib.util.spec_from_file_location("validate_rig", REPO / "scripts/validate_rig.py")
    mod = sys.modules["validate_rig"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    dirty = {"a": "cannot connect to http://" + "192.168." + "1.20:8080/v1", "b": ["box." + "tail0abc.ts.net"], "c": "Authorization: Bearer " + "a1B2c3" * 5, "d": "ffmpeg 6.1.1, 590.10, 32607"}
    text = json.dumps(mod.clean(dirty))
    assert "192.168" not in text and "tail0abc" not in text and "a1B2c3" not in text and "ffmpeg 6.1.1, 590.10, 32607" in text


@pytest.mark.slow
def test_throughput_makes_real_clips(rig):
    p, r = rig("--only", "throughput", "--clips", "1")
    assert p.returncode == 0, p.stdout
    n = r["checks"]["throughput"]["numbers"]
    assert n["cpu"]["encoder"] == ["libx264"] and n["nvenc"]["encoder"] == ["h264_nvenc"] and n["nvenc"]["seconds_per_clip"] > 0


def test_usage(rig):
    assert rig("--only", "frobnicate")[0].returncode == 2
    assert rig("--llm", "nobody")[0].returncode == 2
