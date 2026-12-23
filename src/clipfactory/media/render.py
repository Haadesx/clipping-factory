"""EditPlan -> finished mp4, in one video pass.

Sound is assembled first, sample by sample, because it is cheap and must be exact: kept pieces are cut at the
same instants as the picture, joined with short crossfades that do not change their length, cleaned lightly and
brought to the target loudness by measuring, not by guessing. The picture pass then runs one ffmpeg filtergraph:
select kept frames -> one chain per camera hold or move -> panels -> captions and cards -> encoder.

The file only appears under its final name when it is complete and has been checked.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from fractions import Fraction
from math import ceil, floor
from pathlib import Path
from typing import Any

import numpy as np

from clipfactory.core.ids import Stage
from clipfactory.core.models import Box, EditPlan, Panel, RenderResult, Source
from clipfactory.editing import ass
from clipfactory.editing.captions import display
from clipfactory.editing.styles import Style, load_profile, load_style
from clipfactory.editing.timeline import Timeline, rational_fps
from clipfactory.editing.validate import validate

from . import encoders

SR = 48000
STAGE = Stage("render", 1, tuple(f"stages.render.{k}" for k in ("encoder", "quality", "preset", "move_interpolation", "audio_kbps")))   # inputs: EditPlan, Source, Style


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
    move_interpolation: str = "cubic"                    # "linear" is about twice as fast on moving crops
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
def _run(cmd: list[str], rc: RenderConfig, total_s: float | None = None, span: tuple[float, float] = (0, 1), deadline: float | None = None,
         stdin: bytes | None = None) -> str:
    """Run ffmpeg; report progress; stop on cancel, stall or timeout. Returns stderr."""
    if rc.cancel is not None and rc.cancel.is_set():
        raise RenderCancelled("cancelled")
    with tempfile.TemporaryFile() as errf:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE if stdin else subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errf)
        last = [time.monotonic()]

        def pump() -> None:
            assert p.stdout is not None
            for raw in p.stdout:
                last[0] = time.monotonic()
                if total_s and raw.startswith(b"out_time_us=") and rc.progress:
                    try:
                        done = int(raw[12:]) / 1e6 / total_s
                    except ValueError:
                        continue
                    rc.progress(span[0] + (span[1] - span[0]) * min(max(done, 0.0), 1.0))

        t = threading.Thread(target=pump, daemon=True)
        t.start()
        why: RenderError | None = None
        if stdin:
            assert p.stdin is not None
            p.stdin.write(stdin)
            p.stdin.close()
        while p.poll() is None:
            now = time.monotonic()
            if rc.cancel is not None and rc.cancel.is_set():
                why = RenderCancelled("cancelled")
            elif deadline is not None and now > deadline:
                why = RenderError(f"timed out after {rc.timeout_s:.0f}s")
            elif total_s and now - last[0] > rc.stall_s:
                why = RenderError(f"ffmpeg made no progress for {rc.stall_s:.0f}s")
            if why:
                p.kill()
                break
            try:
                p.wait(0.05)
            except subprocess.TimeoutExpired:
                pass
        p.wait()
        t.join(5)
        if why:
            raise why
        errf.seek(0)
        err = errf.read().decode("utf-8", "replace")
    if p.returncode:
        raise RenderError(f"ffmpeg failed ({p.returncode}): {err.strip()[-1500:]}")
    return err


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
@dataclass(frozen=True)
class Move:
    f0: int
    f1: int
    a: Box
    b: Box
    ease: str


def moves(panel: Panel, f0: int, f1: int, fps: float) -> list[Move]:
    """Crop keys -> whole-frame runs that cover f0..f1 exactly, still or moving."""
    ks = panel.keys
    at = [min(max(round(k.out_t * fps), f0), f1) for k in ks]
    at[0] = f0
    out: list[Move] = []
    for i, k in enumerate(ks):
        end = at[i + 1] if i + 1 < len(ks) else f1
        if end <= at[i]:
            continue
        nxt = ks[i + 1].box if i + 1 < len(ks) else k.box
        still = k.ease == "hold" or i + 1 == len(ks) or nxt == k.box
        m = Move(at[i], end, k.box, k.box if still else nxt, "hold" if still else k.ease)
        if still and out and out[-1].ease == "hold" and out[-1].b == m.a:
            out[-1] = Move(out[-1].f0, end, m.a, m.a, "hold")
        else:
            out.append(m)
    return out


def _even(v: float) -> int:
    return max(2, int(round(v / 2)) * 2)


def _px(box: Box, src_w: int, src_h: int) -> tuple[int, int, int, int]:
    """Box -> even pixel rectangle inside the source."""
    w, h = min(_even(box.w * src_w), src_w // 2 * 2), min(_even(box.h * src_h), src_h // 2 * 2)
    x, y = floor(box.x * src_w / 2 + 0.5) * 2, floor(box.y * src_h / 2 + 0.5) * 2
    return w, h, min(max(x, 0), src_w - w), min(max(y, 0), src_h - h)


def crop_chain(m: Move, dw: int, dh: int, sw: int, sh: int, interp: str) -> str:
    if m.ease == "hold":
        w, h, x, y = _px(m.a, sw, sh)
        return f"crop={w}:{h}:{x}:{y},scale={dw}:{dh}:flags=lanczos"
    # Moving: cut out the area the window sweeps, enlarge it once, then sample the window from it at sub-pixel
    # precision. A plain moving crop can only step in whole pixels, which shows as shake on slow moves.
    x0, y0 = min(m.a.x, m.b.x), min(m.a.y, m.b.y)
    x1, y1 = max(m.a.x + m.a.w, m.b.x + m.b.w), max(m.a.y + m.a.h, m.b.y + m.b.h)
    rx, ry = floor(x0 * sw / 2) * 2, floor(y0 * sh / 2) * 2
    rw, rh = min(ceil(x1 * sw / 2) * 2, sw // 2 * 2) - rx, min(ceil(y1 * sh / 2) * 2, sh // 2 * 2) - ry
    kx, ky = rw / (min(m.a.w, m.b.w) * sw), rh / (min(m.a.h, m.b.h) * sh)
    cw = dw if kx <= 1.3 else _even(dw * min(kx, 2.5))
    ch = dh if ky <= 1.3 else _even(dh * min(ky, 2.5))
    n = max(1, m.f1 - m.f0)
    p = f"((on-1)/{n})"
    e = f"({p}*{p}*(3-2*{p}))" if m.ease == "smooth" else p

    def at(va: float, vb: float, dim: str) -> str:
        return f"{dim}*({va:.7f}+({vb - va:.7f})*{e})"

    left = at((m.a.x * sw - rx) / rw, (m.b.x * sw - rx) / rw, "W")
    right = at(((m.a.x + m.a.w) * sw - rx) / rw, ((m.b.x + m.b.w) * sw - rx) / rw, "W")
    top = at((m.a.y * sh - ry) / rh, (m.b.y * sh - ry) / rh, "H")
    bot = at(((m.a.y + m.a.h) * sh - ry) / rh, ((m.b.y + m.b.h) * sh - ry) / rh, "H")
    warp = (f"perspective=x0='{left}':y0='{top}':x1='{right}':y1='{top}':x2='{left}':y2='{bot}':x3='{right}':y3='{bot}'"
            f":interpolation={interp}:sense=source:eval=frame")
    tail = "" if (cw, ch) == (dw, dh) else f",scale={dw}:{dh}:flags=area"
    return f"crop={rw}:{rh}:{rx}:{ry},scale={cw}:{ch}:flags=lanczos,{warp}{tail}"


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


def filtergraph(plan: EditPlan, source: Source, tl: Timeline, first: int, info: dict[str, str], ass_path: str, fonts_dir: str, interp: str, canvas: str = "#0B0B0F", letterbox_y: float = 0.5) -> str:
    """``first`` is the source frame (at output rate) that the seek lands on, half a frame early unless it is 0."""
    W, H, fps = plan.out_width, plan.out_height, tl.fps
    rate = f"{fps.numerator}/{fps.denominator}"
    g: list[str] = []
    early = f"setpts=PTS-0.5/({rate})/TB," if first else ""
    lead = f"[0:v]{early}fps={rate}:start_time=0:round=near,{_to_709(info)}"
    if all(p.speed == 1.0 for p in tl.pieces):
        keep = "+".join(f"between(n,{round(p.src0 * float(fps)) - first},{round(p.src1 * float(fps)) - first - 1})" for p in tl.pieces)
        g.append(f"{lead},select='{keep}',setpts=N/({rate})/TB,settb=1/({rate})[cut]")
    else:
        n = len(tl.pieces)
        g.append(f"{lead},split={n}" + "".join(f"[p{i}]" for i in range(n)))
        for i, p in enumerate(tl.pieces):
            a, b = round(p.src0 * float(fps)) - first, round(p.src1 * float(fps)) - first
            g.append(f"[p{i}]trim=start_frame={a}:end_frame={b},setpts=(PTS-STARTPTS)/{p.speed},fps={rate}:round=near,tpad=stop_mode=clone:stop=2,trim=end_frame={p.f1 - p.f0},setpts=PTS-STARTPTS[q{i}]")
        g.append("".join(f"[q{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0,setpts=N/({rate})/TB,settb=1/({rate})[cut]")
    spans = plan.layouts
    g.append(f"[cut]split={len(spans)}" + "".join(f"[s{i}]" for i in range(len(spans))))
    for i, s in enumerate(spans):
        f0, f1 = tl.frame(s.out_start), (tl.frames if i + 1 == len(spans) else tl.frame(s.out_end))
        head = f"[s{i}]trim=start_frame={f0}:end_frame={f1},setpts=PTS-STARTPTS"
        plain = len(s.panels) == 1 and s.panels[0].fit == "cover" and (s.panels[0].dest.w, s.panels[0].dest.h) == (1.0, 1.0)
        if plain:
            g.append(f"{head}[i{i}_0]")
        else:
            k = len(s.panels)
            g.append(f"{head},split={k}" + "".join(f"[i{i}_{j}]" for j in range(k)))
        for j, p in enumerate(s.panels):
            x0, y0 = round(p.dest.x * W / 2) * 2, round(p.dest.y * H / 2) * 2
            dw, dh = _even((p.dest.x + p.dest.w) * W) - x0, _even((p.dest.y + p.dest.h) * H) - y0
            runs, t = moves(p, f0, f1, float(fps)), f"{i}_{j}"
            g.append(f"[i{t}]split={len(runs)}" + "".join(f"[r{t}_{k}]" for k in range(len(runs))))
            for k, m in enumerate(runs):
                cut = f"[r{t}_{k}]trim=start_frame={m.f0 - f0}:end_frame={m.f1 - f0},setpts=PTS-STARTPTS"
                if p.fit == "cover":
                    g.append(f"{cut},{crop_chain(m, dw, dh, source.width, source.height, interp)},setsar=1[c{t}_{k}]")
                else:
                    g.append(_blurred(cut, m, dw, dh, source, f"{t}_{k}", letterbox_y))
            g.append("".join(f"[c{t}_{k}]" for k in range(len(runs))) + f"concat=n={len(runs)}:v=1:a=0,settb=1/({rate}),setpts=N[o{t}]")
        if plain:
            g.append(f"[o{i}_0]null[z{i}]")
        else:
            # The canvas alone decides how many frames there are: overlay's shortest=1 can drop the last one.
            g.append(f"color=c=0x{canvas.lstrip('#')}:s={W}x{H}:r={rate},trim=end_frame={f1 - f0},format=yuv420p[b{i}_0]")
            for j, p in enumerate(s.panels):
                x0, y0 = round(p.dest.x * W / 2) * 2, round(p.dest.y * H / 2) * 2
                g.append(f"[b{i}_{j}][o{i}_{j}]overlay={x0}:{y0}:format=yuv420[b{i}_{j + 1}]")
            g.append(f"[b{i}_{len(s.panels)}]setsar=1[z{i}]")
    tags = "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
    g.append("".join(f"[z{i}]" for i in range(len(spans))) + f"concat=n={len(spans)}:v=1:a=0,setpts=N/({rate})/TB,"
             f"ass=filename='{_fesc(ass_path)}':fontsdir='{_fesc(fonts_dir)}',{tags},format=yuv420p[vout]")
    return ";\n".join(g)


def _blurred(cut: str, m: Move, dw: int, dh: int, source: Source, tag: str, y_share: float) -> str:
    """The whole crop in the frame, over its own soft enlargement, dark enough for white type on any footage.
    The surround is computed in 10 bits and dithered, or its slow gradients would show bands."""
    w, h, x, y = _px(m.a, source.width, source.height)
    k = min(dw / w, dh / h)
    fw, fh = min(_even(w * k), dw), min(_even(h * k), dh)
    bw, bh = (w, _even(w * dh / dw)) if w / h < dw / dh else (_even(h * dw / dh), h)
    sw, sh = _even(dw / 12), _even(dh / 12)
    top = min(max(round((dh * y_share - fh / 2) / 2) * 2, 0), dh - fh)
    return (f"{cut},crop={w}:{h}:{x}:{y},split=2[fa{tag}][ba{tag}];"
            f"[ba{tag}]crop={bw}:{bh},scale={sw}:{sh}:flags=area,format=yuv420p10le,gblur=sigma=6,lutyuv=y='64+(val-64)*0.40':u='512+(val-512)*0.75':v='512+(val-512)*0.75',"
            f"scale={dw}:{dh}:flags=bicubic:sws_dither=bayer,format=yuv420p,setsar=1[bb{tag}];"
            f"[fa{tag}]scale={fw}:{fh}:flags=lanczos,setsar=1[fb{tag}];"
            f"[bb{tag}][fb{tag}]overlay={(dw - fw) // 2 // 2 * 2}:{top}:format=yuv420,setsar=1[c{tag}]")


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
    import cv2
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
    st = style or load_style(plan.style, profile.aspect)
    validate(plan, source, st)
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
        first = min(round(p.src0 * float(fps)) for p in tl.pieces)
        last = max(p.src1 for p in tl.pieces)
        graph = tmp / "graph.txt"
        graph.write_text(filtergraph(plan, source, tl, first, probe_colour(source.path, rc), str(tmp / "captions.ass"), str(fdir), rc.move_interpolation, st.palette.get("canvas", "#0B0B0F"), st.framing.letterbox_y))
        seek = max(0.0, (first - 0.5) / float(fps))      # half a frame early, so rounding cannot skip the first frame
        part = tmp / "video.mp4"
        th = ["-threads", str(rc.threads)] if rc.threads else []
        cmd = [rc.ffmpeg, "-hide_banner", "-v", "error", "-nostdin", "-y", *(["-filter_complex_threads", str(rc.threads)] if rc.threads else []),
               *(["-hwaccel", rc.hwaccel] if rc.hwaccel else []), *th, "-ss", f"{seek:.6f}", "-t", f"{last - seek + 1.0:.6f}", "-i", source.path, "-i", str(wav),
               "-filter_complex_script", str(graph), "-map", "[vout]", "-map", "1:a:0", "-r", f"{fps.numerator}/{fps.denominator}", "-frames:v", str(tl.frames),
               *encoders.args(enc.name, fps=float(fps), max_kbps=profile.max_video_kbps, quality=rc.quality, preset=rc.preset), *th,
               "-pix_fmt", "yuv420p", "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
               "-c:a", "aac", "-b:a", f"{rc.audio_kbps}k", "-ar", str(SR), "-ac", "2", "-movflags", "+faststart", "-map_metadata", "-1",
               "-progress", "pipe:1", "-stats_period", "0.5", str(part)]
        _run(cmd, rc, tl.duration, (0.05, 0.97), deadline)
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


__all__ = ["RenderCancelled", "RenderConfig", "RenderError", "display", "filtergraph", "measure_loudness", "render", "srt"]
