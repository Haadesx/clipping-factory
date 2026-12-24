"""What a file really is, on the source clock, and a constant-frame-rate mezzanine when it is awkward.

The source clock starts at the container's start time, which is also what ffmpeg's ``-ss`` uses.
"""
from __future__ import annotations

import hashlib
import os
import statistics
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any

from . import ffmpeg as ff

# Playlist-like demuxers can make ffmpeg open other files, so they are refused outright.
REFUSED_FORMATS = {"hls", "concat", "dash", "sdp", "rtsp", "tee", "ffmetadata", "webm_dash_manifest"}
MAX_PIXELS = 8192 * 8192
AV_OFFSET_LIMIT_S = 0.040


@dataclass(frozen=True)
class VideoInfo:
    index: int
    codec: str
    width: int                # as displayed: after rotation and pixel aspect
    height: int
    coded_width: int
    coded_height: int
    fps: float                # average rate actually delivered
    nominal_fps: float
    vfr: bool
    rotation: int             # degrees clockwise, 0/90/180/270
    sar: float
    pix_fmt: str | None
    start_s: float
    duration_s: float | None
    interlaced: bool
    hdr: bool
    rate: Fraction            # what ``fps`` was read from: 30000/1001, not 29.97


@dataclass(frozen=True)
class AudioInfo:
    index: int
    codec: str
    sample_rate: int
    channels: int
    start_s: float
    duration_s: float | None
    language: str | None


@dataclass(frozen=True)
class MediaInfo:
    path: str
    container: str
    duration_s: float
    size_bytes: int
    start_s: float
    video: VideoInfo | None
    audio: tuple[AudioInfo, ...]
    av_offset_s: float                        # audio start minus video start; + means audio is late
    warnings: tuple[str, ...] = field(default=())

    @property
    def has_audio(self) -> bool:
        return bool(self.audio)

    def mezzanine_reasons(self) -> list[str]:
        """Why this file should be normalised first. Empty means use it as it is.

        Rotation is not a reason: ffmpeg applies it on decode, and our geometry is display geometry.
        """
        v, out = self.video, []
        if v is None:
            return out
        if v.vfr:
            out.append("variable frame rate")
        if abs(v.sar - 1.0) > 0.005:
            out.append("non-square pixels")
        if v.interlaced:
            out.append("interlaced")
        if v.hdr:
            out.append("HDR transfer")
        if v.fps > 61:
            out.append("frame rate above 60")
        if self.audio and abs(self.av_offset_s) > AV_OFFSET_LIMIT_S:
            out.append("audio and video start apart")
        return out


def _fraction(txt: str | None) -> Fraction:
    try:
        return Fraction(txt or "0")
    except (ValueError, ZeroDivisionError):
        return Fraction(0)


def _rate(txt: str | None) -> float:
    return float(_fraction(txt))


def _float(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _rotation(stream: dict[str, Any]) -> int:
    for sd in stream.get("side_data_list", []):
        r = _float(sd.get("rotation"))
        if r is not None:                                # the display matrix is counter-clockwise
            return int(round(-r / 90.0)) % 4 * 90
    r = _float(stream.get("tags", {}).get("rotate"))
    return int(round((r or 0) / 90.0)) % 4 * 90


def _sar(stream: dict[str, Any]) -> float:
    r = _rate(str(stream.get("sample_aspect_ratio", "1:1")).replace(":", "/"))
    return r if r > 0 else 1.0


def _packet_times(path: str | Path, index: int, start: float, seconds: float | None = None) -> list[float]:
    data = ff.ffprobe_json(path, ["-select_streams", str(index), "-show_entries", "packet=pts_time",
                                  "-read_intervals", f"{start:.3f}%" + (f"+{seconds:.3f}" if seconds is not None else "")])
    return sorted(t for p in data.get("packets", []) if (t := _float(p.get("pts_time"))) is not None)


def is_vfr(times: list[float]) -> bool:
    """True when frame gaps vary by more than timestamp rounding explains."""
    gaps = [b - a for a, b in zip(times, times[1:], strict=False) if b > a]
    if len(gaps) < 8:
        return False
    mid = statistics.median(gaps)
    tolerance = max(0.0021, 0.12 * mid)                  # Matroska rounds to 1 ms, both ends
    off = sum(abs(g - mid) > tolerance for g in gaps)
    return off > max(1, 0.01 * len(gaps))


def _sample_vfr(path: str | Path, index: int, start: float, duration: float) -> bool:
    spans = [start] if duration <= 30 else [start + duration * f for f in (0.0, 0.33, 0.66, 0.92)]
    window = min(30.0, duration) if len(spans) == 1 else 10.0
    rates = []
    for s in spans:
        times = _packet_times(path, index, s, window)
        if is_vfr(times):
            return True
        if len(times) > 8:
            rates.append((len(times) - 1) / (times[-1] - times[0]))
    # Each window can be steady while the rate differs between them (screen recorders do this).
    return bool(rates) and max(rates) > 1.05 * min(rates)


def probe(path: str | Path, *, timeout: float = 60.0) -> MediaInfo:
    """Read the facts of a media file. Raises MediaNotFound, CorruptMedia, UnsupportedMedia or NoStream."""
    p = Path(path)
    if not p.is_file():
        raise ff.MediaNotFound(f"not a file: {p}")
    size = p.stat().st_size
    if size == 0:
        raise ff.CorruptMedia(f"empty file: {p.name}")
    data = ff.ffprobe_json(p, ["-show_format", "-show_streams"], timeout=timeout)
    fmt = data.get("format", {})
    names = set(str(fmt.get("format_name", "")).split(","))
    if names & REFUSED_FORMATS:
        raise ff.UnsupportedMedia(f"{p.name}: {'/'.join(sorted(names))} can reference other files")
    streams = data.get("streams", [])
    vs = next((s for s in streams if s.get("codec_type") == "video"
               and not s.get("disposition", {}).get("attached_pic")), None)
    aus = [s for s in streams if s.get("codec_type") == "audio" and int(s.get("channels") or 0) > 0]
    if vs is None and not aus:
        raise ff.NoStream(f"{p.name}: no audio or video stream")

    start = _float(fmt.get("start_time")) or 0.0
    durations = [d for d in (_float(s.get("duration")) for s in ([vs] if vs else []) + aus) if d]
    duration = _float(fmt.get("duration")) or (max(durations) if durations else 0.0)
    warnings: list[str] = []
    if duration <= 0:
        raise ff.CorruptMedia(f"{p.name}: no usable duration")

    video = None
    if vs is not None:
        cw, ch = int(vs.get("width") or 0), int(vs.get("height") or 0)
        if cw <= 0 or ch <= 0:
            raise ff.CorruptMedia(f"{p.name}: video has no dimensions")
        if cw * ch > MAX_PIXELS:
            raise ff.UnsupportedMedia(f"{p.name}: {cw}x{ch} is larger than we decode")
        rot, sar = _rotation(vs), _sar(vs)
        w, h = round(cw * sar), ch
        if rot in (90, 270):
            w, h = h, w
        avg, nominal = _rate(vs.get("avg_frame_rate")), _rate(vs.get("r_frame_rate"))
        video = VideoInfo(
            index=int(vs["index"]), codec=vs.get("codec_name", "unknown"), width=w, height=h,
            coded_width=cw, coded_height=ch, fps=avg or nominal or 30.0, nominal_fps=nominal or avg or 30.0,
            vfr=_sample_vfr(p, int(vs["index"]), start, duration), rotation=rot, sar=sar,
            pix_fmt=vs.get("pix_fmt"), start_s=(_float(vs.get("start_time")) or start) - start,
            duration_s=_float(vs.get("duration")),
            interlaced=vs.get("field_order", "progressive") not in ("progressive", "unknown"),
            hdr=vs.get("color_transfer") in ("smpte2084", "arib-std-b67"),
            rate=_fraction(vs.get("avg_frame_rate")) or _fraction(vs.get("r_frame_rate")) or Fraction(30))
        if not (avg or nominal):
            warnings.append("no frame rate recorded; assumed 30")
    audio = tuple(AudioInfo(
        index=int(a["index"]), codec=a.get("codec_name", "unknown"), sample_rate=int(a.get("sample_rate") or 0),
        channels=int(a["channels"]), start_s=(_float(a.get("start_time")) or start) - start,
        duration_s=_float(a.get("duration")), language=a.get("tags", {}).get("language")) for a in aus)
    offset = audio[0].start_s - video.start_s if audio and video else 0.0
    if video and audio and video.duration_s and audio[0].duration_s:
        gap = abs(video.duration_s - audio[0].duration_s)
        if gap > max(1.0, 0.01 * duration):
            warnings.append(f"audio and video lengths differ by {gap:.1f}s")
    if len(audio) > 1:
        warnings.append(f"{len(audio)} audio streams; using the first")
    return MediaInfo(str(p), fmt.get("format_name", ""), duration, size, start, video, audio, offset,
                     tuple(warnings))


def source_facts(info: MediaInfo) -> dict[str, Any]:
    """The fields of ``core.models.Source`` that the file itself decides."""
    v = info.video
    if v is None:
        raise ff.NoStream(f"{Path(info.path).name}: a source needs a picture")
    steady = not v.vfr and abs(v.fps - v.nominal_fps) < 0.02 * v.nominal_fps
    rate = Fraction(v.nominal_fps).limit_denominator(1001) if steady else v.rate   # joins and short tails skew the average
    return {"duration_s": info.duration_s, "width": v.width, "height": v.height, "fps": v.fps, "fps_num": rate.numerator,
            "fps_den": rate.denominator, "is_vfr": v.vfr, "rotation": v.rotation, "video_start_s": v.start_s,
            "audio_start_s": info.audio[0].start_s if info.audio else None, "has_audio": info.has_audio}


def decodable_until(info: MediaInfo) -> float:
    """Last source time with packets. A truncated download claims a length it does not have.

    A seek lands on the key frame before the asked time and the end of an interval is measured from there, so in a file
    with rare key frames a bounded look can stop long before the end. The looks here therefore run to the end of the file."""
    idx = info.video.index if info.video else info.audio[0].index
    for back in (10.0, 60.0, 600.0):
        at = max(0.0, info.duration_s - back)
        times = _packet_times(info.path, idx, info.start_s + at)
        if times:
            return max(0.0, times[-1] - info.start_s)
        if at == 0:
            return 0.0
    lo, hi = 0.0, info.duration_s                        # far more is missing: bisect for the edge
    while hi - lo > 5.0:
        mid = (lo + hi) / 2
        if _packet_times(info.path, idx, info.start_s + mid, 5.0):
            lo = mid
        else:
            hi = mid
    rest = _packet_times(info.path, idx, info.start_s + lo)
    return max([lo, *(t - info.start_s for t in rest)])


def check_decode(path: str | Path, *, seconds: float = 3.0, points: int = 3) -> None:
    """Decode short windows across the file; raises CorruptMedia when none of a window decodes."""
    info = probe(path)
    for i in range(points):
        at = info.duration_s * i / points
        kind = ["-map", "0:v:0"] if info.video else ["-map", "0:a:0"]
        ff.run(["-xerror", *ff.SAFE_INPUT, "-ss", f"{at:.3f}", "-i", ff.input_url(path), "-t", str(seconds),
                *kind, "-f", "null", "-"], timeout=120, what=f"decode check {Path(path).name}")


def mezzanine_fps(v: VideoInfo) -> Fraction:
    """The standard rate closest to what the file delivers, capped at 60."""
    standard = [Fraction(24000, 1001), Fraction(24), Fraction(25), Fraction(30000, 1001), Fraction(30),
                Fraction(48), Fraction(50), Fraction(60000, 1001), Fraction(60)]
    target = min(v.fps, 60.0)
    if v.vfr:                                            # round up, so no delivered frame is lost
        return next((r for r in standard if float(r) >= target - 0.05), standard[-1])
    return min(standard, key=lambda r: abs(float(r) - target))


def mezzanine_args(info: MediaInfo, *, threads: int, encoder: str = "libx264") -> list[str]:
    v = info.video
    if v is None:
        raise ff.NoStream(f"{Path(info.path).name}: no video to normalise")
    vf = []
    if v.interlaced:
        vf.append("bwdif=mode=send_frame")
    if v.hdr:
        vf += ["zscale=t=linear:npl=100", "format=gbrpf32le", "zscale=p=bt709", "tonemap=hable:desat=0",
               "zscale=t=bt709:m=bt709:r=tv"]
    vf.append(f"scale={v.width // 2 * 2}:{v.height // 2 * 2}")
    vf += ["setsar=1", f"fps={mezzanine_fps(v)}:start_time=0", "format=yuv420p"]
    enc = (["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "17", "-b:v", "0"]
           if encoder == "h264_nvenc" else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "16"])
    # start_time / first_pts pad the head, so both streams start at zero on the source clock.
    audio = ["-map", "0:a:0", "-af", "aresample=48000:async=1:first_pts=0", "-c:a", "aac", "-b:a", "256k"]
    return ["-map", "0:v:0", "-vf", ",".join(vf), *enc, "-g", "60", "-threads", str(threads),
            *(audio if info.audio else []), "-movflags", "+faststart"]


def ensure_mezzanine(info: MediaInfo, out_dir: str | Path, *, threads: int = 2, encoder: str = "libx264",
                     cancel: threading.Event | None = None,
                     on_progress: Callable[[ff.Progress], None] | None = None) -> tuple[Path, list[str]]:
    """Return a path that is safe to edit, and why it was normalised (empty when it was not).

    The result is cached by file identity and settings, and appears only once complete.
    """
    reasons = info.mezzanine_reasons()
    src = Path(info.path)
    if not reasons:
        return src, []
    args = mezzanine_args(info, threads=threads, encoder=encoder)
    st = src.stat()
    key = hashlib.sha256(f"{src.resolve()}|{st.st_size}|{st.st_mtime_ns}|{args}".encode()).hexdigest()[:16]
    out = Path(out_dir) / f"{key}.mezz.mp4"
    if out.is_file():
        return out, reasons
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".{key}.{os.getpid()}.part.mp4")
    try:
        ff.run(["-y", *ff.SAFE_INPUT, "-i", ff.input_url(src), *args, str(tmp)], duration_s=info.duration_s,
               cancel=cancel, on_progress=on_progress, what=f"normalise {src.name}")
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)
    return out, reasons
