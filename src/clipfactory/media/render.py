"""EditPlan -> finished mp4, in one video pass.

Sound is assembled first, sample by sample, because it is cheap and must be exact: kept pieces have whole-frame
lengths like the picture's, are joined with short crossfades that do not change their length, cleaned lightly and
brought to the target loudness by measuring, not by guessing. The picture then goes through three programs at once:
ffmpeg decodes the kept frames -> ``editing.compose`` samples the camera windows -> ffmpeg adds the captions and encodes.

The file only appears under its final name when it is complete and has been checked.
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from clipfactory.core.ids import Stage
from clipfactory.core.models import EditPlan, RenderResult, Source
from clipfactory.editing import ass
from clipfactory.editing.captions import display
from clipfactory.editing.compose import INTERP, Composer, split_planes
from clipfactory.editing.compose import even as _even  # noqa: F401 - the QA stage measures panels with it
from clipfactory.editing.styles import Style, load_profile
from clipfactory.editing.timeline import Piece, Timeline, rational_fps
from clipfactory.editing.tweaks import style_of
from clipfactory.editing.validate import validate

from . import encoders

SR = 48000
STAGE = Stage("render", 3, tuple(f"stages.render.{k}" for k in ("encoder", "quality", "preset", "move_interpolation", "audio_kbps")))   # inputs: EditPlan, Source, Style


class RenderError(RuntimeError):
    pass


class RenderCancelled(RenderError):
    pass


@dataclass
class RenderConfig:
    encoder: str = "auto"
    quality: int = 18
    preset: str | None = None
    threads: int = 0                                     # 0 = let ffmpeg decide
    hwaccel: str | None = None                           # e.g. "cuda": decode on the card, filter on the CPU
    move_interpolation: str = "cubic"                    # linear (quick, softer) | cubic | lanczos (slow)
    timeout_s: float = 3600
    stall_s: float = 120
    min_free_bytes: int = 500_000_000
    audio_kbps: int = 256
    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"
    progress: Callable[[float], None] | None = None      # called with 0..1
    cancel: threading.Event | None = None
    keep_temp: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def of(cls, cfg: Any) -> RenderConfig:
        """Accept nothing, a mapping, this class, or any object with a ``render`` section or matching names."""
        if cfg is None:
            return cls()
        if isinstance(cfg, cls):
            return cfg
        get = cfg.get if isinstance(cfg, dict) else lambda k, d=None: getattr(cfg, k, d)
        sub = get("render")
        if sub is not None:
            return cls.of(sub)
        kw = {k: v for k in cls.__dataclass_fields__ if (v := get(k)) is not None}
        return cls(**kw)


# -------------------------------------------------------------------- running ffmpeg
def _run(cmd: list[str], rc: RenderConfig, deadline: float | None = None) -> str:
    """Run ffmpeg; stop on cancel or timeout. Returns stderr."""
    if rc.cancel is not None and rc.cancel.is_set():
        raise RenderCancelled("cancelled")
    with tempfile.TemporaryFile() as errf:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errf)
        why: RenderError | None = None
        while p.poll() is None:
            why = _stop(rc, deadline)
            if why:
                p.kill()
                break
            try:
                p.wait(0.05)
            except subprocess.TimeoutExpired:
                pass
        p.wait()
        if why:
            raise why
        errf.seek(0)
        err = errf.read().decode("utf-8", "replace")
    if p.returncode:
        raise RenderError(f"ffmpeg failed ({p.returncode}): {err.strip()[-1500:]}")
    return err


def _stop(rc: RenderConfig, deadline: float | None) -> RenderError | None:
    if rc.cancel is not None and rc.cancel.is_set():
        return RenderCancelled("cancelled")
    if deadline is not None and time.monotonic() > deadline:
        return RenderError(f"timed out after {rc.timeout_s:.0f}s")
    return None


def probe_colour(path: str, rc: RenderConfig) -> dict[str, str]:
    r = subprocess.run([rc.ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=color_space,color_transfer,color_primaries,color_range,height", "-of", "json", path],
                       capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise RenderError(f"cannot read {path}: {r.stderr.strip()[-400:]}")
    streams = json.loads(r.stdout).get("streams") or [{}]
    return {k: str(v) for k, v in streams[0].items()}


# -------------------------------------------------------------------- sound
def _decode_audio(source: Source, a: float, b: float, rc: RenderConfig) -> np.ndarray:
    """Stereo float32 from ``a`` to ``b`` on the container clock, padded so sample 0 is exactly ``a``."""
    pre = min(a, 0.5)
    cmd = [rc.ffmpeg, "-hide_banner", "-v", "error", "-nostdin", "-ss", f"{a - pre:.6f}", "-t", f"{b - a + pre + 0.5:.6f}", "-i", source.path, "-map", "0:a:0", "-vn",
           "-af", f"aresample={SR}:async=1:first_pts=0,aformat=sample_fmts=flt:channel_layouts=stereo", "-f", "f32le", "-"]
    r = subprocess.run(cmd, capture_output=True, timeout=rc.timeout_s, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise RenderError(f"cannot decode sound: {r.stderr.decode('utf-8', 'replace').strip()[-600:]}")
    x = np.frombuffer(r.stdout, dtype=np.float32).reshape(-1, 2)[round(pre * SR):]
    want = round((b - a) * SR)
    return x[:want] if len(x) >= want else np.vstack([x, np.zeros((want - len(x), 2), np.float32)])


def splice(x: np.ndarray, origin: float, tl: Timeline, fades_ms: list[float], stretch: Callable[[np.ndarray, float, int], np.ndarray]) -> np.ndarray:
    """Join kept pieces. The join into piece k fades over ``fades_ms[k]`` centred on the cut, borrowing half from
    either side, so every piece keeps its exact length and the picture stays in step."""
    fps = tl.fps
    total = round(Fraction(tl.frames) / fps * SR)
    out = np.zeros((total, 2), np.float32)
    half = [round(ms / 2000 * SR) for ms in fades_ms]
    n = len(tl.pieces)
    for k, p in enumerate(tl.pieces):
        a, b = round(Fraction(p.f0) / fps * SR), round(Fraction(p.f1) / fps * SR)
        pre, post = (half[k] if k else 0), (half[k + 1] if k + 1 < n else 0)
        if p.speed == 1.0:
            s0 = round((p.src0 - origin) * SR)
            idx0, idx1 = s0 - pre, s0 + (b - a) + post
            lo, hi = max(idx0, 0), min(idx1, len(x))
            seg = np.zeros((idx1 - idx0, 2), np.float32)
            if hi > lo:
                seg[lo - idx0:hi - idx0] = x[lo:hi]
        else:
            s0, s1 = round((p.src0 - origin) * SR), round((p.src1 - origin) * SR)
            seg = np.zeros((b - a + pre + post, 2), np.float32)
            mid = stretch(x[max(s0, 0):s1], p.speed, b - a)
            seg[pre:pre + len(mid)] = mid
        seg = seg.copy()
        if pre:                                          # equal power: two unrelated room tones add in power
            seg[:2 * pre] *= np.sin(np.linspace(0, np.pi / 2, 2 * pre, dtype=np.float32))[:, None]
        if post:
            seg[-2 * post:] *= np.cos(np.linspace(0, np.pi / 2, 2 * post, dtype=np.float32))[:, None]
        lo, hi = max(a - pre, 0), min(b + post, total)
        out[lo:hi] += seg[lo - (a - pre):hi - (a - pre)]
    edge = min(round(0.008 * SR), total // 4)            # no click at the very start and end
    if edge:
        ramp = np.linspace(0, 1, edge, dtype=np.float32)[:, None]
        out[:edge] *= ramp
        out[-edge:] *= ramp[::-1]
    return out


VOICE = "highpass=f=70:poles=2,afftdn=nr=8:nf=-48:tn=1,deesser=i=0.15:m=0.4:f=0.35,acompressor=threshold=-22dB:ratio=2.2:attack=10:release=180:knee=6"

VOICE_DELAY = 2 * SR // 80   # afftdn works in hops of 1/80 s and hands sound on two hops late (measured: 25.0 ms)


def measure_loudness(path: str, rc: RenderConfig) -> tuple[float, float]:
    """(integrated LUFS, true peak dBTP) by ffmpeg's EBU R 128 meter."""
    err = _run([rc.ffmpeg, "-hide_banner", "-nostats", "-nostdin", "-i", path, "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"], rc)
    tail = err[err.rfind("Summary:"):]
    i, tp = re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", tail), re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", tail)
    if not i or not tp:
        raise RenderError("loudness could not be measured")
    return float(i[1]), float(tp[1])


def _audio(plan: EditPlan, source: Source, tl: Timeline, tmp: Path, rc: RenderConfig, deadline: float) -> tuple[Path, dict[str, float]]:
    raw, wav = tmp / "raw.f32", tmp / "mix.wav"
    base = ["-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", str(raw)]
    head = [rc.ffmpeg, "-hide_banner", "-v", "error", "-nostdin", "-y"]
    n = round(Fraction(tl.frames) / tl.fps * SR)
    if not source.has_audio:
        np.zeros((n, 2), np.float32).tofile(raw)
        _run([*head, *base, "-c:a", "pcm_f32le", str(wav)], rc, deadline=deadline)
        return wav, {}
    a, b = min(p.src0 for p in tl.pieces), max(p.src1 for p in tl.pieces)
    pad = 0.1
    origin = max(0.0, a - pad)

    def stretch(seg: np.ndarray, speed: float, want: int) -> np.ndarray:
        r = subprocess.run([rc.ffmpeg, "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-", "-af", f"atempo={speed}", "-f", "f32le", "-"],
                           input=seg.tobytes(), capture_output=True, timeout=rc.timeout_s)
        if r.returncode:
            raise RenderError(f"speed change failed: {r.stderr.decode('utf-8', 'replace')[-400:]}")
        return np.frombuffer(r.stdout, np.float32).reshape(-1, 2)[:want]

    x = splice(_decode_audio(source, origin, b + pad, rc), origin, tl,
               [plan.audio.crossfade_ms if c.audio_fade_ms is None else c.audio_fade_ms for c in plan.cuts], stretch)
    x.tofile(raw)
    target, ceiling = plan.audio.lufs, plan.audio.true_peak
    clean = tmp / "clean.wav"
    chain = VOICE if plan.audio.cleanup == "voice" else "anull"
    late = VOICE_DELAY if chain is VOICE else 0
    _run([*head, *base, "-af", f"{chain},apad,atrim=start_sample={late}:end_sample={n + late},asetpts=N/SR/TB", "-c:a", "pcm_f32le", str(clean)], rc, deadline=deadline)
    loud, _ = measure_loudness(str(clean), rc)
    if loud < -60:                                       # silence: lifting it would only lift noise
        shutil.copy(clean, wav)
        return wav, {"lufs": loud}
    gain, got, peak = target - loud, loud, 0.0
    # AAC overshoots the peaks it is given by a few tenths, so the limiter sits below the promised ceiling.
    limit = 10 ** ((ceiling - 0.7) / 20)
    for _ in range(4):
        _run([*head, "-i", str(clean), "-af",
              f"volume={gain:.3f}dB,aresample={SR * 4},alimiter=limit={limit:.5f}:level=false:attack=4:release=60:latency=1,aresample={SR},apad,atrim=end_sample={n}",
              "-c:a", "pcm_f32le", str(wav)], rc, deadline=deadline)
        got, peak = measure_loudness(str(wav), rc)
        if abs(got - target) <= 0.3 or gain > 40:
            break
        gain += target - got
    return wav, {"lufs": got, "true_peak": peak, "gain_db": gain}


# -------------------------------------------------------------------- picture
HDR = {"smpte2084", "arib-std-b67"}


def _to_709(info: dict[str, str]) -> str:
    """Bring any source to BT.709 limited range. Untagged HD is BT.709 and untagged SD is BT.601 by convention."""
    if info.get("color_transfer") in HDR:
        return "zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=mobius:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p"
    space = info.get("color_space", "unknown")
    known = {"bt709": "bt709", "bt470bg": "bt601", "smpte170m": "bt601", "bt2020nc": "bt2020", "fcc": "fcc", "smpte240m": "smpte240m"}
    src = known.get(space) or ("bt709" if int(info.get("height") or 0) >= 720 else "bt601")
    rng = "pc" if info.get("color_range") == "pc" else "tv"
    if src == "bt709" and rng == "tv":
        return "format=yuv420p"
    return f"scale=in_color_matrix={src}:out_color_matrix=bt709:in_range={rng}:out_range=tv:flags=bicubic+accurate_rnd,format=yuv420p"


def decode_graph(pieces: list[Piece], source: Source, fps: Fraction, first: int, info: dict[str, str]) -> str:
    """The kept frames of some pieces that follow each other in the source, as plain BT.709 4:2:0 at the output rate.
    ``first`` is the source frame (at output rate) that the seek lands on, half a frame early unless it is 0."""
    rate = f"{fps.numerator}/{fps.denominator}"
    early = f"setpts=PTS-0.5/({rate})/TB," if first else ""
    lead = f"[0:v]{early}fps={rate}:start_time=0:round=near,{_to_709(info)}"
    size = f"crop={source.width // 2 * 2}:{source.height // 2 * 2}:0:0"
    if all(p.speed == 1.0 for p in pieces):
        keep = "+".join(f"between(n,{round(p.src0 * float(fps)) - first},{round(p.src1 * float(fps)) - first - 1})" for p in pieces)
        return f"{lead},select='{keep}',{size}[v]"
    g, n = [f"{lead},split={len(pieces)}" + "".join(f"[p{i}]" for i in range(len(pieces)))], len(pieces)
    for i, p in enumerate(pieces):
        a, b = round(p.src0 * float(fps)) - first, round(p.src1 * float(fps)) - first
        g.append(f"[p{i}]trim=start_frame={a}:end_frame={b},setpts=(PTS-STARTPTS)/{p.speed},fps={rate}:round=near,tpad=stop_mode=clone:stop=2,trim=end_frame={p.f1 - p.f0},setpts=PTS-STARTPTS[q{i}]")
    return ";\n".join([*g, "".join(f"[q{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0,{size}[v]"])


def _runs(tl: Timeline) -> list[list[Piece]]:
    """Pieces in source order can share one decode; a line replayed from later on needs its own."""
    out: list[list[Piece]] = []
    for p in tl.shown:
        if out and p.src0 >= out[-1][-1].src1 - 1e-6 and p.src0 - out[-1][-1].src1 < 20:
            out[-1].append(p)
        else:
            out.append([p])
    return out


def _picture(plan: EditPlan, source: Source, style: Style, tl: Timeline, rc: RenderConfig, encode: list[str], deadline: float) -> None:
    """Decode, compose and encode at the same time, each in its own process or thread, a few frames apart."""
    fps, info = tl.fps, probe_colour(source.path, rc)
    sw, sh = source.width // 2 * 2, source.height // 2 * 2
    size, th = sw * sh * 3 // 2, ["-threads", str(rc.threads)] if rc.threads else []
    ready: queue.Queue[Any] = queue.Queue(maxsize=4)
    done: queue.Queue[Any] = queue.Queue(maxsize=4)
    halt, alive = threading.Event(), [time.monotonic()]
    procs: list[subprocess.Popen] = []
    errors: list[BaseException] = []

    def put(q: queue.Queue[Any], x: Any) -> None:
        while not halt.is_set():
            try:
                return q.put(x, timeout=0.2)
            except queue.Full:
                continue

    def get(q: queue.Queue[Any]) -> Any:
        while not halt.is_set():
            try:
                return q.get(timeout=0.2)
            except queue.Empty:
                continue
        return None

    def read() -> None:
        try:
            for run in _runs(tl):
                first = round(run[0].src0 * float(fps))
                seek = max(0.0, (first - 0.5) / float(fps))   # half a frame early, so rounding cannot skip the first frame
                cmd = [rc.ffmpeg, "-hide_banner", "-v", "error", "-nostdin", *(["-hwaccel", rc.hwaccel] if rc.hwaccel else []), *th, "-ss", f"{seek:.6f}",
                       "-t", f"{run[-1].src1 - seek + 1.0:.6f}", "-i", source.path, "-filter_complex", decode_graph(run, source, fps, first, info), "-map", "[v]",
                       "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"]
                want, last = run[-1].f1 - run[0].f0, None
                with tempfile.TemporaryFile() as errf:
                    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errf, bufsize=0)
                    procs.append(p)
                    assert p.stdout is not None
                    for n in range(want):
                        buf = bytearray(size)
                        view, got = memoryview(buf), 0
                        while got < size and (k := p.stdout.readinto(view[got:])):   # type: ignore[attr-defined]
                            got += k
                        if halt.is_set():
                            return
                        if got < size:                   # a file may end a frame or two before it says it does
                            if last is None or want - n > 2:
                                p.wait(10)
                                errf.seek(0)
                                raise RenderError(f"the source gave {n} of {want} frames: {errf.read().decode('utf-8', 'replace').strip()[-600:]}")
                            buf = last
                        last = buf
                        put(ready, buf)
                    p.stdout.close()
                    p.wait()
            put(ready, None)
        except BaseException as e:  # noqa: BLE001 - handed to the main thread
            errors.append(e)
            halt.set()

    with tempfile.TemporaryFile() as errf:
        enc = subprocess.Popen(encode, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errf, bufsize=0)
        procs.append(enc)

        def write() -> None:
            try:
                assert enc.stdin is not None
                while (planes := get(done)) is not None:
                    for a in planes:
                        view = memoryview(np.ascontiguousarray(a)).cast("B")
                        while view:
                            view = view[enc.stdin.write(view):]
                enc.stdin.close()
            except BaseException as e:  # noqa: BLE001
                errors.append(e)
                halt.set()

        def watch() -> None:
            while not halt.wait(0.05):
                why = _stop(rc, deadline) or (RenderError(f"no progress for {rc.stall_s:.0f}s") if time.monotonic() - alive[0] > rc.stall_s else None)
                if why:
                    errors.insert(0, why)
                    halt.set()
                    for p in procs:
                        p.kill()

        threads = [threading.Thread(target=f, daemon=True) for f in (read, write, watch)]
        for t in threads:
            t.start()
        cv_threads = cv2.getNumThreads()
        try:
            if rc.threads:
                cv2.setNumThreads(rc.threads)
            composer, f = Composer(plan, source, style, rc.move_interpolation), 0
            while (buf := get(ready)) is not None:
                put(done, composer.frame(f, split_planes(buf, sw, sh)))
                f += 1
                alive[0] = time.monotonic()
                if rc.progress and f % 10 == 0:
                    rc.progress(0.05 + 0.90 * f / tl.frames)
            if not halt.is_set():
                put(done, None)
                threads[1].join()
                while enc.poll() is None and not halt.is_set():
                    time.sleep(0.02)
        finally:
            cv2.setNumThreads(cv_threads)
            finished = not halt.is_set()
            halt.set()
            for p in procs:
                if p.poll() is None and not (finished and p is enc):
                    p.kill()
            for p in procs:
                p.wait()
            for t in threads:
                t.join(10)
        errf.seek(0)
        err = errf.read().decode("utf-8", "replace").strip()[-1500:]
    first = next((e for e in errors if isinstance(e, RenderError)), None)
    if first:
        raise first
    if enc.returncode or errors:
        raise RenderError(f"ffmpeg failed ({enc.returncode}): {err or errors}")


def _fesc(p: str) -> str:
    return p.replace("\\", "/").replace("'", r"'\\\''").replace(":", r"\:")


# -------------------------------------------------------------------- files
def srt(plan: EditPlan, style: Style | None = None) -> str:
    """Sidecar captions with the same page times as the burned-in ones."""
    def ts(t: float) -> str:
        ms = round(t * 1000)
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    rows = [f"{i}\n{ts(p.out_start)} --> {ts(p.out_end)}\n" + "\n".join(" ".join(w.text for w in ln) for ln in p.lines) + "\n" for i, p in enumerate(plan.captions, 1)]
    return "\n".join(rows)


def _thumbnail(video: Path, plan: EditPlan, dest: Path, rc: RenderConfig) -> float:
    """The sharpest of several frames in the first half, taken while a caption or title is up and settled."""
    dur = plan.out_duration
    pages = [p for p in plan.captions if p.out_start < dur * 0.5] or plan.captions
    key = [p for p in pages if any(w.emphasis for ln in p.lines for w in ln)] or pages
    times = sorted({round(min(max(p.out_end - 0.12, 0.3), dur - 0.1), 3) for p in key})[:8] or [min(0.5, dur / 2)]
    best: tuple[float, float, bytes] | None = None
    for t in times:
        r = subprocess.run([rc.ffmpeg, "-v", "error", "-nostdin", "-ss", f"{max(t, 0):.3f}", "-i", str(video), "-frames:v", "1", "-c:v", "png", "-f", "image2pipe", "-"],
                           capture_output=True, timeout=120, stdin=subprocess.DEVNULL)
        img = cv2.imdecode(np.frombuffer(r.stdout, np.uint8), cv2.IMREAD_GRAYSCALE) if r.stdout else None
        if img is None:
            continue
        score = float(cv2.Laplacian(img, cv2.CV_64F).var())
        if best is None or score > best[0]:
            best = (score, t, r.stdout)
    if best is None:
        raise RenderError("no frame for the thumbnail")
    img = cv2.imdecode(np.frombuffer(best[2], np.uint8), cv2.IMREAD_COLOR)
    if not cv2.imwrite(str(dest), img, [cv2.IMWRITE_JPEG_QUALITY, 92]):
        raise RenderError("thumbnail could not be written")
    return best[1]


def _verify(path: Path, plan: EditPlan, tl: Timeline, rc: RenderConfig) -> float:
    """Check the finished file. Returns how many milliseconds the sound starts after the picture."""
    r = subprocess.run([rc.ffprobe, "-v", "error", "-count_packets", "-show_entries",
                        "stream=codec_type,width,height,nb_read_packets,duration,start_time:format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise RenderError(f"finished file cannot be read: {r.stderr[-400:]}")
    j = json.loads(r.stdout)
    v = next(s for s in j["streams"] if s["codec_type"] == "video")
    a = next((s for s in j["streams"] if s["codec_type"] == "audio"), None)
    if (v["width"], v["height"]) != (plan.out_width, plan.out_height):
        raise RenderError(f"finished file is {v['width']}x{v['height']}")
    if int(v["nb_read_packets"]) != tl.frames:
        raise RenderError(f"finished file has {v['nb_read_packets']} frames, the plan has {tl.frames}")
    if a is None or abs(float(a["duration"]) - float(v["duration"])) > 0.03:
        raise RenderError("sound and picture differ in length")
    return round(1000 * (float(a.get("start_time") or 0) - float(v.get("start_time") or 0)), 3)


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def render(plan: EditPlan, source: Source, out_dir: str | Path, cfg: Any = None, *, style: Style | None = None) -> RenderResult:
    """Render ``plan``. Raises PlanError, RenderCancelled or RenderError; never leaves a partial file behind."""
    t0, rc = time.monotonic(), RenderConfig.of(cfg)
    profile = load_profile(plan.profile)
    validate(plan, source, style)
    st = style_of(plan, style)
    quality = max(1, rc.quality - int(plan.tweaks.get("quality", 0)))
    if rc.move_interpolation not in INTERP:
        raise RenderError(f"unknown move_interpolation {rc.move_interpolation!r}; have {sorted(INTERP)}")
    if not Path(source.path).is_file():
        raise RenderError(f"source file is missing: {source.path}")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    need = max(rc.min_free_bytes, int(plan.out_duration * (profile.max_video_kbps + rc.audio_kbps) * 125 * 1.5 + plan.out_duration * SR * 8 * 4))
    free = shutil.disk_usage(out).free
    if free < need:
        raise RenderError(f"not enough disk space in {out}: {free / 1e9:.1f} GB free, {need / 1e9:.1f} GB needed")
    enc = encoders.choose(rc.encoder, rc.ffmpeg)
    tl, deadline = Timeline(plan.cuts, plan.fps), t0 + rc.timeout_s
    tmp = Path(tempfile.mkdtemp(prefix=f".{plan.id}-", dir=out))
    try:
        wav, _ = _audio(plan, source, tl, tmp, rc, deadline)
        if rc.progress:
            rc.progress(0.05)
        script = ass.build(plan, st, profile)
        (tmp / "captions.ass").write_text(script.render(), encoding="utf-8")
        fdir = tmp / "fonts"
        fdir.mkdir()
        for f in script.used.values():
            shutil.copy(f.path, fdir / Path(f.file).name)
        fps = rational_fps(plan.fps)
        rate = f"{fps.numerator}/{fps.denominator}"
        part = tmp / "video.mp4"
        th = ["-threads", str(rc.threads)] if rc.threads else []
        tags = "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
        cmd = [rc.ffmpeg, "-hide_banner", "-v", "error", "-nostats", "-y", *(["-filter_threads", str(rc.threads)] if rc.threads else []),
               "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{plan.out_width}x{plan.out_height}", "-r", rate, "-i", "pipe:0", "-i", str(wav),
               "-vf", f"ass=filename='{_fesc(str(tmp / 'captions.ass'))}':fontsdir='{_fesc(str(fdir))}',{tags},setsar=1,format=yuv420p",
               "-map", "0:v:0", "-map", "1:a:0", "-r", rate, "-frames:v", str(tl.frames),
               *encoders.args(enc.name, fps=float(fps), max_kbps=profile.max_video_kbps, quality=quality, preset=rc.preset), *th,
               "-pix_fmt", "yuv420p", "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
               "-c:a", "aac", "-b:a", f"{rc.audio_kbps}k", "-ar", str(SR), "-ac", "2", "-movflags", "+faststart", "-map_metadata", "-1", str(part)]
        _picture(plan, source, st, tl, rc, cmd, deadline)
        offset = _verify(part, plan, tl, rc)
        thumb, sub = tmp / "thumb.jpg", tmp / "captions.srt"
        _thumbnail(part, plan, thumb, rc)
        sub.write_text(srt(plan, st), encoding="utf-8")
        digest = _sha(part)
        names = {part: out / f"{plan.id}.mp4", thumb: out / f"{plan.id}.jpg", sub: out / f"{plan.id}.srt"}
        for a, b in reversed(list(names.items())):       # the video last: when it is there, everything is there
            os.replace(a, b)
        if rc.progress:
            rc.progress(1.0)
        return RenderResult(plan_id=plan.id, path=str(names[part]), sha256=digest, encoder=enc.name, encoder_fallback=enc.note or None, duration_s=tl.duration, width=plan.out_width,
                            height=plan.out_height, fps=float(fps), size_bytes=names[part].stat().st_size, wall_s=round(time.monotonic() - t0, 3),
                            thumbnail_path=str(names[thumb]), captions_path=str(names[sub]) if plan.captions else None,
                            av_offset_ms=offset, tools={"ffmpeg": encoders.version(rc.ffmpeg)})
    finally:
        if not rc.keep_temp:
            shutil.rmtree(tmp, ignore_errors=True)


__all__ = ["RenderCancelled", "RenderConfig", "RenderError", "decode_graph", "display", "measure_loudness", "render", "srt"]
