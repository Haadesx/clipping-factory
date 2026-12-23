"""Pick a video encoder that really works on this machine, by trying it."""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from functools import lru_cache
from math import ceil

NVENC = ("h264_nvenc", "hevc_nvenc", "av1_nvenc")
KNOWN = (*NVENC, "libx264")


@dataclass(frozen=True)
class Encoder:
    name: str
    note: str = ""


@lru_cache(maxsize=16)
def works(name: str, ffmpeg: str = "ffmpeg") -> bool:
    """Being compiled in is not enough: NVENC also needs a card, a driver and a free session."""
    cmd = [ffmpeg, "-hide_banner", "-v", "error", "-f", "lavfi", "-i", "color=black:s=640x360:r=30:d=0.2", "-frames:v", "4",
           "-pix_fmt", "yuv420p", "-c:v", name, "-f", "null", "-"]
    try:
        return subprocess.run(cmd, capture_output=True, timeout=30, stdin=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@lru_cache(maxsize=4)
def version(ffmpeg: str = "ffmpeg") -> str:
    """The third word of ``ffmpeg version 6.1.1-3ubuntu5 Copyright ...``."""
    try:
        out = subprocess.run([ffmpeg, "-version"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return (out.split(maxsplit=3) + ["unknown"] * 3)[2]


def choose(wanted: str = "auto", ffmpeg: str = "ffmpeg") -> Encoder:
    """``auto`` prefers h264_nvenc (every platform accepts H.264), then x264. A named encoder that fails
    here falls back to x264 and says so."""
    if wanted not in ("auto", *KNOWN):
        raise ValueError(f"unknown encoder {wanted!r}; have {KNOWN}")
    for name in ("h264_nvenc", "libx264") if wanted == "auto" else (wanted, "libx264"):
        if works(name, ffmpeg):
            return Encoder(name, "" if wanted in ("auto", name) else f"{wanted} is not usable here, fell back to {name}")
    raise RuntimeError("no working video encoder: ffmpeg cannot run libx264 or NVENC")


def args(enc: str, *, fps: float, max_kbps: int, quality: int = 18, preset: str | None = None) -> list[str]:
    """Constant quality under the platform's ceiling, closed GOP of two seconds, two B-frames.

    GOP, profile and B-frames follow YouTube's upload guidance (support.google.com/youtube/answer/1722171).
    """
    rate = ["-maxrate", f"{max_kbps}k", "-bufsize", f"{max_kbps * 2}k", "-g", str(ceil(fps * 2)), "-bf", "2"]
    if enc == "libx264":
        return ["-c:v", enc, "-preset", preset or "medium", "-crf", str(quality), "-profile:v", "high", "-flags", "+cgop", *rate]
    if enc not in NVENC:
        raise ValueError(enc)
    # NVENC's cq scale sits about one step above x264's crf for the same look (house rule, to be checked on the 5090).
    out = ["-c:v", enc, "-preset", preset or "p6", "-tune", "hq", "-rc", "vbr", "-cq", str(quality + 1 + (8 if enc == "av1_nvenc" else 0)), "-b:v", "0",
           "-spatial-aq", "1", "-temporal-aq", "1", "-rc-lookahead", "32", *rate]
    if enc == "h264_nvenc":
        out += ["-profile:v", "high"]
    if enc == "hevc_nvenc":
        out += ["-profile:v", "main", "-tag:v", "hvc1"]
    return out
