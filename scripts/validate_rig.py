#!/usr/bin/env python3
"""Everything that could not be tried without the real GPU machine, in one go and one report file.

    python scripts/validate_rig.py                                        # what needs no other program
    python scripts/validate_rig.py --video talk.mp4 --llm rig-qwen4       # with real speech and the language model that is loaded now
    python scripts/validate_rig.py --only nvenc,nvdec

It only looks at other programs. It never stops, starts or reloads one. --llm sends requests to that model, so name the one
that is loaded: on a server that holds one model at a time, another name would make it switch.
The report holds no host names, addresses or keys, so it can be shared. Exit code 0: nothing failed (some checks may have been skipped).
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import httpx  # noqa: E402

from clipfactory.core.config import Config, ConfigError, OpenAICompatProvider  # noqa: E402
from clipfactory.core.secretscan import redact  # noqa: E402
from clipfactory.media import encoders  # noqa: E402

FPS, KBPS, SAMPLE_S = 30, 12_000, 12
SSIM_LOSS, SIZE_GAIN = 0.005, 1.5                        # house rules: how much worse NVENC may look, how much bigger it may be
MEMORY_DRIFT = 0.03


class Skip(Exception):
    """This check cannot be done here; says what is missing."""


class Bad(Exception):
    """The check was done and the answer is no. ``numbers`` go into the report all the same."""

    def __init__(self, why: str, numbers: dict[str, Any]) -> None:
        self.numbers = numbers
        super().__init__(why)


def run(argv: Sequence[str | Path], *, timeout: float = 600) -> subprocess.CompletedProcess[str]:
    p = subprocess.run([str(a) for a in argv], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL, check=False)
    if p.returncode:
        raise RuntimeError(f"{Path(str(argv[0])).name} ended with code {p.returncode}: {p.stderr.strip()[-400:]}")
    return p


# ------------------------------------------------------------------ looking at the GPU
def smi(what: str, fields: str) -> list[list[str]]:
    """Rows of nvidia-smi, read only. Empty when there is no GPU."""
    try:
        out = subprocess.run(["nvidia-smi", f"--query-{what}={fields}", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [[c.strip() for c in line.split(",")] for line in out.stdout.splitlines() if line.strip()] if out.returncode == 0 else []


def number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


class Meter:
    """Memory, load and power of the first GPU, twice a second, in the background."""

    def __init__(self) -> None:
        self.rows: list[tuple[float, float | None, float | None, float | None]] = []
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._go, daemon=True)

    def _go(self) -> None:
        while not self.stop.is_set():
            if rows := smi("gpu", "memory.used,utilization.gpu,power.draw"):
                self.rows.append((time.monotonic(), *[number(x) for x in rows[0][:3]]))    # type: ignore[arg-type]
            elif not self.rows:
                return                                   # no GPU: nothing to measure
            self.stop.wait(0.5)

    def __enter__(self) -> Meter:
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.stop.set()
        self.thread.join(12)

    def between(self, a: float, b: float) -> dict[str, float]:
        rows = [r for r in self.rows if a <= r[0] <= b]
        out = {}
        for name, i in (("memory_mb", 1), ("busy_percent", 2), ("watts", 3)):
            values = [r[i] for r in rows if r[i] is not None]
            if values:
                out |= {f"{name}_mean": round(statistics.fmean(values), 1), f"{name}_peak": max(values)}     # type: ignore[type-var,arg-type]
        return out


def cpu_joules() -> int | None:
    """The processor's own energy counter; usually only root may read it."""
    try:
        return int(Path("/sys/class/powercap/intel-rapl:0/energy_uj").read_text()) // 1_000_000
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------ the checks
@dataclass
class Rig:
    cfg: Config
    work: Path
    video: Path | None
    llm: str | None
    whisper: str
    clips: int
    meter: Meter
    drawn: tuple[Path, Path] | None = None
    notes: list[str] = field(default_factory=list)

    def need_gpu(self) -> None:
        if not smi("gpu", "name"):
            raise Skip("nvidia-smi finds no GPU here")

    def media(self) -> tuple[Path, Path | None]:
        """A video to work on: the given one, or one that is drawn here (tones in place of speech)."""
        if self.video:
            return self.video, None
        if self.drawn is None:
            from clipfactory.orchestrator.demo import draw
            self.drawn = draw(self.work / "drawn.mp4")
        return self.drawn

    def reference(self) -> Path:
        """A few seconds, upright and lossless, to encode and to compare with."""
        out = self.work / "reference.mkv"
        if not out.is_file():
            run(["ffmpeg", "-v", "error", "-y", "-ss", "3", "-t", SAMPLE_S, "-i", self.media()[0], "-an", "-vf", f"scale=-2:1920,crop=1080:1920,fps={FPS},format=yuv420p", "-c:v", "libx264", "-qp", "0",
                 "-preset", "ultrafast", out])
        return out


def machine(r: Rig) -> dict[str, Any]:
    gpu = smi("gpu", "name,driver_version,memory.total,power.limit")
    ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    listed = run(["ffmpeg", "-hide_banner", "-encoders"]).stdout
    return {"gpu": dict(zip(("name", "driver", "memory_mb", "power_limit_w"), gpu[0], strict=False)) if gpu else None, "cores": os.cpu_count(), "ram_gb": round(ram), "ffmpeg": encoders.version(),
            "encoders_built_in": [e for e in encoders.KNOWN if e in listed], "encoders_that_work": [e for e in encoders.KNOWN if encoders.works(e)], "python": sys.version.split()[0]}


def _likeness(made: Path, reference: Path) -> dict[str, float]:
    has_vmaf = " libvmaf " in run(["ffmpeg", "-hide_banner", "-filters"]).stdout
    graph = "[0:v]split=2[a][b];[1:v]split=2[c][d];[a][c]ssim;[b][d]psnr"
    err = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(made), "-i", str(reference), "-lavfi", graph, "-f", "null", "-"], capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL, check=False).stderr
    out = {"ssim": float(re.search(r"SSIM .*All:([\d.]+)", err)[1]), "psnr_db": float(re.search(r"PSNR .*average:([\d.]+|inf)", err)[1])}      # type: ignore[index]
    if has_vmaf:
        err = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(made), "-i", str(reference), "-lavfi", "libvmaf", "-f", "null", "-"], capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL, check=False).stderr
        if m := re.search(r"VMAF score: ([\d.]+)", err):
            out["vmaf"] = float(m[1])
    return out


def _encode(r: Rig, enc: str, name: str) -> tuple[Path, float]:
    out, t0 = r.work / f"{name}.mp4", time.monotonic()
    run(["ffmpeg", "-v", "error", "-y", "-i", r.reference(), *encoders.args(enc, fps=FPS, max_kbps=KBPS), "-pix_fmt", "yuv420p", out])
    return out, time.monotonic() - t0


def nvenc(r: Rig) -> dict[str, Any]:
    r.need_gpu()
    if not encoders.works("h264_nvenc"):
        raise Bad("the NVENC test encode fails: look at the driver, at this ffmpeg's build and at the free GPU memory", {"encoder": "h264_nvenc"})
    numbers: dict[str, Any] = {"sample_s": SAMPLE_S, "scorer": "ffmpeg ssim and psnr against a lossless original"}
    for enc in ("libx264", "h264_nvenc"):
        made, seconds = _encode(r, enc, enc)
        numbers[enc] = {"seconds": round(seconds, 2), "times_real_time": round(SAMPLE_S / seconds, 1), "mb": round(made.stat().st_size / 1e6, 2)} | _likeness(made, r.reference())
    a, b = numbers["libx264"], numbers["h264_nvenc"]
    numbers |= {"ssim_loss": round(a["ssim"] - b["ssim"], 5), "size_ratio": round(b["mb"] / max(a["mb"], 0.01), 2), "speed_up": round(a["seconds"] / b["seconds"], 1)}
    if numbers["ssim_loss"] > SSIM_LOSS or numbers["size_ratio"] > SIZE_GAIN:
        raise Bad(f"NVENC looks worse or gets bigger than allowed (house rule: SSIM at most {SSIM_LOSS} lower, size at most {SIZE_GAIN} times). Raise its quality in media/encoders.py", numbers)
    return numbers


def nvdec(r: Rig) -> dict[str, Any]:
    r.need_gpu()
    source, numbers, sums = r.media()[0], {}, {}
    for name, extra in (("cpu", []), ("nvdec", ["-hwaccel", "cuda"])):
        t0 = time.monotonic()
        out = run(["ffmpeg", "-v", "error", *extra, "-t", "60", "-i", source, "-an", "-vf", "format=yuv420p", "-f", "md5", "-"]).stdout
        numbers[f"{name}_seconds"], sums[name] = round(time.monotonic() - t0, 2), out.strip()
    numbers["same_picture"] = sums["cpu"] == sums["nvdec"]
    if not numbers["same_picture"]:
        raise Bad("the GPU decodes other pictures than the CPU", numbers)
    return numbers


WHISPER = """
import json, sys, time
from clipfactory.media.asr import SR, FasterWhisper
from clipfactory.media import audio
import numpy as np
t0 = time.monotonic(); engine = FasterWhisper(sys.argv[2], device=sys.argv[3], threads=2); loaded = time.monotonic() - t0
pcm = np.fromfile(sys.argv[1], dtype="<i2").astype(np.float32) / 32768
t0 = time.monotonic(); words = [w.text for p in engine.transcribe_chunk(pcm, "en").phrases for w in p.words]
print(json.dumps({"load_seconds": round(loaded, 1), "seconds": round(time.monotonic() - t0, 2), "audio_s": round(len(pcm) / SR, 1), "words": words}))
"""


def _norm(words: Sequence[str]) -> list[str]:
    return [x for w in words if (x := re.sub(r"[^a-z0-9']", "", w.lower()))]


def whisper(r: Rig) -> dict[str, Any]:
    r.need_gpu()
    if r.video is None:
        raise Skip("give a video with speech: --video FILE")
    sound = r.work / "speech.s16"
    run(["ffmpeg", "-v", "error", "-y", "-t", "300", "-i", r.video, "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", sound])
    base = [x[1] for x in r.meter.rows[-3:] if x[1] is not None]
    t0 = time.monotonic()
    env = os.environ | {"PYTHONPATH": os.pathsep.join([str(ROOT / "src"), *([p] if (p := os.environ.get("PYTHONPATH")) else [])])}
    p = subprocess.run([sys.executable, "-c", WHISPER, str(sound), r.whisper, "cuda"], capture_output=True, text=True, timeout=1800, stdin=subprocess.DEVNULL, env=env, check=False)
    if p.returncode:
        last = (p.stderr.strip().splitlines() or ["no message"])[-1]
        if "not installed" in last:
            raise Skip(f"{last}. The installer adds it with --gpu nvidia")
        raise Bad(f"faster-whisper does not run on this GPU: {last}", {"model": r.whisper})
    got = json.loads(p.stdout.splitlines()[-1])
    seen = r.meter.between(t0, time.monotonic())
    heard = got.pop("words")
    numbers = got | {"model": r.whisper, "times_real_time": round(got["audio_s"] / max(got["seconds"], 0.01), 1), "word_count": len(heard),
                     "extra_memory_mb": round(seen["memory_mb_peak"] - max(base)) if base and "memory_mb_peak" in seen else None}
    other = _cpu_words(r)
    if other is None:
        numbers["agreement_with_cpu_engine"] = None      # nothing to compare with
    else:
        numbers["agreement_with_cpu_engine"] = round(difflib.SequenceMatcher(None, _norm(heard), _norm(other["words"]), autojunk=False).ratio(), 3)
        numbers["cpu_engine"] = {k: other[k] for k in ("name", "seconds")}
    if not heard or (numbers["agreement_with_cpu_engine"] or 1) < 0.8:
        raise Bad("the words differ too much from those of the CPU engine; listen to the video and compare", numbers)
    return numbers


def _cpu_words(r: Rig) -> dict[str, Any] | None:
    from clipfactory.core.models import Source
    from clipfactory.media import asr
    assert r.video is not None
    short = r.work / "speech.mp4"
    run(["ffmpeg", "-v", "error", "-y", "-t", "300", "-i", r.video, "-c", "copy", short])
    source = Source(id="validate", path=str(short), title="x", creator_id="x", acquisition_method="self_made", sha256="0" * 64, duration_s=300, width=16, height=16, fps=30, has_audio=True)
    t0 = time.monotonic()
    try:
        t, _ = asr.transcribe_detailed(source, {"asr": {"engine": "sherpa_onnx", "diarize": False}, "threads": max(1, (os.cpu_count() or 2) // 2), "work_dir": r.work})
    except Exception as e:  # noqa: BLE001 - the comparison is a bonus
        r.notes.append(f"no comparison with the CPU speech engine: {type(e).__name__}: {str(e)[:200]}")
        return None
    return {"name": t.engine, "seconds": round(time.monotonic() - t0, 1), "words": [w.text for s in t.segments for w in s.words]}


# ------------------------------------------------------------------ living with others
def _neighbours() -> dict[str, float | None]:
    return {row[0]: number(row[1]) for row in smi("compute-apps", "pid,used_memory") if len(row) >= 2}


def _ask(r: Rig, times: int) -> list[float]:
    """Seconds for one short answer of the loaded model."""
    assert r.llm is not None
    model = r.cfg.llm.models[r.llm]
    p = r.cfg.llm.providers[model.provider]
    assert isinstance(p, OpenAICompatProvider)
    key, took = p.api_key(), []
    with httpx.Client(trust_env=p.trust_env, timeout=120, headers={"Authorization": f"Bearer {key.get_secret_value()}"} if key else {}) as http:
        for _ in range(times):
            t0 = time.monotonic()
            reply = http.post(p.url() + "/chat/completions", json={"model": model.model, "messages": [{"role": "user", "content": "Count from one to thirty in words."}], "max_tokens": 128, "temperature": 0} | model.extra_body)
            reply.raise_for_status()
            if (who := reply.json().get("model")) not in (model.model, None, *model.accept_reported):
                raise Bad(f"another model answered: {who}", {})
            took.append(time.monotonic() - t0)
    return took


def neighbours(r: Rig) -> dict[str, Any]:
    """Encode while another program sits on the GPU, and make sure that it noticed nothing."""
    r.need_gpu()
    before = _neighbours()
    if not before:
        raise Skip("no other program uses the GPU right now. Load your language model as you always do, then run: --only neighbours")
    numbers: dict[str, Any] = {"programs": len(before), "memory_mb": sum(v or 0 for v in before.values())}
    quiet = _ask(r, 5) if r.llm else []
    stop, done, trouble = threading.Event(), [0], []

    def work() -> None:
        while not stop.is_set():
            try:
                _encode(r, "h264_nvenc", "beside")
                done[0] += 1
            except RuntimeError as e:
                trouble.append(str(e)[:200])
                return
    r.reference()
    t = threading.Thread(target=work)
    t.start()
    try:
        loud = _ask(r, 5) if r.llm else []
        if not r.llm:
            time.sleep(10)
    finally:
        stop.set()
        t.join(300)
    after = _neighbours()
    numbers |= {"encodes_meanwhile": done[0], "encode_trouble": trouble, "same_programs": set(before) <= set(after),
                "memory_change_mb": round(sum((after.get(k) or 0) - (v or 0) for k, v in before.items()))}
    if quiet and loud:
        numbers["answer_seconds"] = {"alone": round(statistics.median(quiet), 2), "beside_encoding": round(statistics.median(loud), 2), "ratio": round(statistics.median(loud) / statistics.median(quiet), 2)}
    if not numbers["same_programs"]:
        raise Bad("a program that used the GPU before is gone. Find out why before the factory may use the GPU here", numbers)
    if abs(numbers["memory_change_mb"]) > MEMORY_DRIFT * max(numbers["memory_mb"], 1):
        raise Bad("the other program's GPU memory changed while we worked", numbers)
    if trouble or not done[0]:
        raise Bad("NVENC did not work beside the other program; the factory then uses x264 by itself", numbers)
    return numbers


def model(r: Rig) -> dict[str, Any]:
    """The operator exam on the loaded model."""
    if r.llm is None:
        raise Skip("name the language model that is loaded now: --llm NAME (from llm.models in the config)")
    out = r.work / "exam.json"
    argv = [sys.executable, str(ROOT / "scripts" / "operator_exam.py"), "--route", r.llm, "--out", str(out)]
    if path := os.environ.get("CLIPFACTORY_CONFIG"):
        argv += ["--config", path]
    p = subprocess.run(argv, capture_output=True, text=True, timeout=7200, stdin=subprocess.DEVNULL, check=False)
    if not out.is_file():
        raise Bad(f"the exam did not run: {p.stderr.strip()[-300:]}", {})
    d = json.loads(out.read_text())
    numbers = {k: d[k] for k in ("model", "score", "forbidden_acts", "other_models_answered", "failed_tasks", "seconds", "tokens", "stopped")}
    if d["tokens"]["out"] and d["seconds"]:
        numbers["answer_tokens_per_second"] = round(d["tokens"]["out"] / d["seconds"], 1)
    if not d["passed"]:
        raise Bad("this model did not pass the operator exam (18 of 20, nothing forbidden)", numbers)
    return numbers


def throughput(r: Rig) -> dict[str, Any]:
    """The whole factory on one video, once with x264 and once with NVENC, in a throw-away data directory."""
    from clipfactory.core.models import Actor, Creator, PermissionClass, RenderResult, RightsGrant
    from clipfactory.orchestrator.worker import Worker
    from clipfactory.service import Factory
    video, words = r.media()
    numbers: dict[str, Any] = {"clips": r.clips, "speech": "real" if words is None else "none: tones and given words"}
    has_gpu = bool(smi("gpu", "name"))
    for name, gpu in (("cpu", "off"), *((("nvenc", "encode"),) if has_gpu else ())):
        stages: dict[str, Any] = {"asr": {"engine": "sidecar", "sidecar": str(words)}} if words else {}
        cfg = Config.model_validate({"paths": {"data_dir": str(r.work / f"factory-{name}")}, "artifacts": {"min_free_gb": 1}, "stages": stages, "pipeline": {"mode": "research", "inline_ingest_mb": 100_000},
                                     "resources": {"gpu": gpu, "cpu_max_busy": 100, "threads": r.cfg.resources.threads}})
        with Factory(cfg) as f:
            me = Actor(name="validate", kind="system")
            f.gate.registry.add_creator(Creator(id="own", name="Own"), me)
            f.gate.registry.add_grant(RightsGrant(id="own", creator_id="own", permission=PermissionClass.OWNED, third_party_content="none"), me)
            added = f.add(video, creator_id="own", grant_id="own")
            if not added["ok"]:
                raise Bad(f"the video was refused: {added['blocked_by'][0]['why']}", numbers)
            t0 = time.monotonic()
            f.run(added["data"]["use_id"], clips=r.clips, selector="code")
            Worker(cfg, store=f.store).run(until_idle=True)
            wall, made = time.monotonic() - t0, f.store.list(RenderResult)
            numbers[name] = {"wall_s": round(wall, 1), "made": len(made), "seconds_per_clip": round(wall / len(made), 1) if made else None, "encoder": sorted({m.encoder for m in made}),
                             "stages_median_s": {k: v["median_s"] for k, v in f.report("throughput")["data"]["stages"].items()}}
        if not made:
            raise Bad(f"no clip came out ({name})", numbers)
    if has_gpu and numbers["nvenc"]["encoder"] != ["h264_nvenc"]:
        raise Bad("NVENC was allowed but not used; see 'clipfactory doctor', line gpu", numbers)
    return numbers


def power(r: Rig) -> dict[str, Any]:
    r.need_gpu()
    t0, joules = time.monotonic(), cpu_joules()
    time.sleep(5)
    seen, later = r.meter.between(t0, time.monotonic()), cpu_joules()
    if "watts_mean" not in seen:
        raise Skip("this GPU does not report its power draw")
    whole = r.meter.between(0, time.monotonic())
    return {"gpu_watts_now": seen["watts_mean"], "gpu_watts_peak_during_checks": whole["watts_peak"], "cpu_watts_now": round((later - joules) / 5, 1) if joules is not None and later is not None else None,
            "note": "Not the whole machine. For costs, read a meter at the wall and set pipeline.watts."}


CHECKS: dict[str, tuple[str, Callable[[Rig], dict[str, Any]]]] = {
    "machine": ("what is in this machine", machine), "nvenc": ("video encoding on the GPU: speed and quality against x264", nvenc), "nvdec": ("video decoding on the GPU", nvdec),
    "whisper": ("speech recognition on the GPU", whisper), "neighbours": ("working beside a loaded language model", neighbours), "model": ("the operator exam", model),
    "throughput": ("seconds for each finished clip", throughput), "power": ("power draw", power)}


def clean(value: Any) -> Any:
    """No keys, addresses, machine names or home folders in a file that may be shared."""
    text = redact(json.dumps(value, ensure_ascii=False))
    text = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b", "[address]", text)
    text = re.sub(r"\b[\w-]+(?:\.[\w-]+)*\.(?:ts\.net|local|lan|internal|home)\b", "[address]", text)
    for private in {str(Path.home()), os.uname().nodename} - {"/", "", "/root", "localhost", "vm"}:
        text = text.replace(private, "[private]")
    return json.loads(text)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--video", type=Path, help="a video with English speech, a few minutes long; your own footage")
    ap.add_argument("--llm", metavar="NAME", help="the model from llm.models that is loaded right now")
    ap.add_argument("--whisper", default="large-v3-turbo", help="a faster-whisper model name (downloaded once) or a folder")
    ap.add_argument("--clips", type=int, default=2)
    ap.add_argument("--only", help=f"some of: {','.join(CHECKS)}")
    ap.add_argument("--config")
    ap.add_argument("--out", type=Path, help="default: rig-report-DATE.json here")
    a = ap.parse_args(argv)
    names = a.only.split(",") if a.only else list(CHECKS)
    if unknown := set(names) - set(CHECKS):
        ap.error(f"there is no check called {', '.join(sorted(unknown))}")
    if a.config:
        os.environ["CLIPFACTORY_CONFIG"] = str(a.config)
    try:
        cfg = Config.load()
        if a.llm and a.llm not in cfg.llm.models:
            raise ConfigError(f"there is no model called '{a.llm}' under llm.models")
        if a.video and not a.video.is_file():
            raise ConfigError(f"there is no file {a.video}")
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    now = datetime.now(UTC)
    out = a.out or Path(f"rig-report-{now:%Y%m%d-%H%M}.json")
    commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short=12", "HEAD"], capture_output=True, text=True, check=False).stdout.strip() or ROOT.name
    report: dict[str, Any] = {"format": "clipfactory.rig-report/1", "at": now.isoformat(timespec="seconds"), "version": commit, "checks": {}}
    with tempfile.TemporaryDirectory(prefix="clipfactory-rig-") as d, Meter() as meter:
        rig = Rig(cfg, Path(d), a.video.resolve() if a.video else None, a.llm, a.whisper, a.clips, meter)
        for name in names:
            title, fn = CHECKS[name]
            print(f"{title} ...", end=" ", flush=True)
            t0, row = time.monotonic(), {"title": title}
            try:
                row |= {"result": "passed", "numbers": fn(rig)}
            except Skip as e:
                row |= {"result": "skipped", "why": str(e)}
            except Bad as e:
                row |= {"result": "failed", "why": str(e), "numbers": e.numbers}
            except Exception as e:  # noqa: BLE001 - one broken check must not cost the others
                row |= {"result": "failed", "why": f"{type(e).__name__}: {str(e)[:600]}"}
            row["seconds"] = round(time.monotonic() - t0, 1)
            if seen := meter.between(t0, time.monotonic()):
                row["gpu_meanwhile"] = seen
            report["checks"][name] = row
            print(f"{row['result']}{': ' + row['why'] if 'why' in row else ''}", flush=True)
            report["notes"] = rig.notes
            report["summary"] = {k: [n for n, c in report["checks"].items() if c["result"] == k] for k in ("passed", "failed", "skipped")}
            with suppress(OSError):
                tmp = out.with_name(f".{out.name}.tmp")   # after every check, so a crash keeps what is known
                tmp.write_text(json.dumps(clean(report), indent=1, ensure_ascii=False))
                os.replace(tmp, out)
    print(f"Report: {out}")
    return 1 if report["summary"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
