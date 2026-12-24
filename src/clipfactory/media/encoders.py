"""Pick a video encoder that really works on this machine, by trying it."""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from math import ceil
from pathlib import Path

from clipfactory.core import host

NVENC = ("h264_nvenc", "hevc_nvenc", "av1_nvenc")
APPLE = ("h264_videotoolbox", "hevc_videotoolbox")
KNOWN = (*NVENC, *APPLE, "libx264")
HARDWARE = "h264_videotoolbox" if host.MAC else "h264_nvenc"      # H.264, because every platform accepts it


@dataclass(frozen=True)
class Encoder:
    name: str
    note: str = ""


@lru_cache(maxsize=16)
def works(name: str, ffmpeg: str = "ffmpeg") -> bool:
    """Being compiled in is not enough: NVENC also needs a card, a driver and a free session. VideoToolbox has settings that
    only some Macs take, and is missing in many virtual ones, so it is tried with exactly the settings a clip would get."""
    codec = args(name, fps=30, max_kbps=8000) if name in APPLE else ["-c:v", name]
    cmd = [ffmpeg, "-hide_banner", "-v", "error", "-f", "lavfi", "-i", "color=black:s=640x360:r=30:d=0.2", "-frames:v", "4",
           "-pix_fmt", "yuv420p", *codec, "-f", "null", "-"]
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


@lru_cache(maxsize=4)
def filters(ffmpeg: str = "ffmpeg") -> frozenset[str]:
    """Names of the filters this ffmpeg was built with. Homebrew's plain ffmpeg has no ``ass`` and no ``zscale``."""
    try:
        out = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.TimeoutExpired):
        return frozenset()
    return frozenset(f[1] for line in out.splitlines() if len(f := line.split()) > 2 and "->" in f[2])


def captions_problem(font: Path, family: str, ffmpeg: str = "ffmpeg") -> str | None:
    """Draw a word the way a clip gets its captions, and say what is wrong: no libass, or somebody else's font."""
    if "ass" not in filters(ffmpeg):
        return "this ffmpeg was built without libass, so it cannot draw captions"
    script = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 320\nPlayResY: 120\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, Alignment\n"
              f"Style: a,{family},80,&H00FFFFFF,5\n\n[Events]\nFormat: Layer, Start, End, Style, Text\nDialogue: 0,0:00:00.00,0:00:09.00,a,Hx\n")
    with tempfile.TemporaryDirectory(prefix="cf-font-") as d:
        (Path(d) / "a.ass").write_text(script, encoding="utf-8")
        shutil.copy(font, d)
        try:
            p = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-v", "info", "-f", "lavfi", "-i", "color=black:s=320x120:r=10:d=0.1", "-vf", "ass=filename=a.ass:fontsdir=.,format=gray",
                                "-frames:v", "1", "-f", "rawvideo", "-"], cwd=d, capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as e:
            return f"ffmpeg could not draw a test word ({type(e).__name__})"
    if p.returncode or max(p.stdout or b"\0") < 128:
        return "ffmpeg could not draw a test word"
    picked = re.findall(r"fontselect: \(.*?\) -> (.*?),", p.stderr.decode("utf-8", "replace"))
    if picked and not any(Path(x).stem == font.stem for x in picked):
        return f"captions would come out in {Path(picked[0]).name} instead of our own font"
    return None


def choose(wanted: str = "auto", ffmpeg: str = "ffmpeg") -> Encoder:
    """``auto`` prefers the machine's own hardware (NVENC, on a Mac VideoToolbox), then x264. A named encoder that fails
    here falls back to x264 and says so."""
    if wanted not in ("auto", *KNOWN):
        raise ValueError(f"unknown encoder {wanted!r}; have {KNOWN}")
    for name in (HARDWARE, "libx264") if wanted == "auto" else (wanted, "libx264"):
        if works(name, ffmpeg):
            return Encoder(name, "" if wanted in ("auto", name) else f"{wanted} is not usable here, fell back to {name}")
    raise RuntimeError(f"no working video encoder: ffmpeg cannot run libx264 or {HARDWARE}")


def args(enc: str, *, fps: float, max_kbps: int, quality: int = 18, preset: str | None = None) -> list[str]:
    """Constant quality under the platform's ceiling, closed GOP of two seconds, two B-frames.

    GOP, profile and B-frames follow YouTube's upload guidance (support.google.com/youtube/answer/1722171).
    """
    rate = ["-maxrate", f"{max_kbps}k", "-bufsize", f"{max_kbps * 2}k", "-g", str(ceil(fps * 2)), "-bf", "2"]
    if enc == "libx264":
        return ["-c:v", enc, "-preset", preset or "medium", "-crf", str(quality), "-profile:v", "high", "-flags", "+cgop", *rate]
    if enc in APPLE:
        # Constant quality runs from 1 to 100 upwards and exists on Apple silicon only; elsewhere the trial fails and x264 does
        # the work. 65 for crf 18 and three steps for each step of crf are a house rule, to be measured on a real Mac.
        out = ["-c:v", enc, "-q:v", str(min(90, max(30, 65 + 3 * (18 - quality)))), "-flags", "+cgop", *rate]
        return out + (["-profile:v", "high"] if enc == "h264_videotoolbox" else ["-profile:v", "main", "-tag:v", "hvc1"])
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
