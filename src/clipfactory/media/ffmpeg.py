"""Process wrapper for ffmpeg/ffprobe: typed errors, timeouts, progress, whole-group kill.

Input media is untrusted. Every call is limited to local files (no network protocols), and
callers get a typed exception rather than a return code.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

SAFE_INPUT = ("-protocol_whitelist", "file,pipe")
_STDERR_LINES = 60


class MediaError(Exception):
    """Base class. ``retryable`` tells the orchestrator whether trying again can help."""
    retryable = False


class ToolMissing(MediaError):
    """ffmpeg, ffprobe or another required program is not installed."""


class MediaNotFound(MediaError):
    """The input path does not exist or is not a regular file."""


class CorruptMedia(MediaError):
    """The file cannot be parsed or decoded."""


class UnsupportedMedia(MediaError):
    """The file is valid but we refuse or cannot decode its format."""


class NoStream(MediaError):
    """The file lacks the stream (audio or video) the caller needs."""


class MediaTimeout(MediaError):
    """The process ran past its deadline or stopped making progress."""
    retryable = True


class Cancelled(MediaError):
    """The caller asked for the process to stop."""
    retryable = True


class FfmpegFailed(MediaError):
    """A failure we could not classify more precisely."""

    def __init__(self, message: str, returncode: int | None = None, stderr: str = ""):
        super().__init__(message)
        self.returncode, self.stderr = returncode, stderr


_CORRUPT = re.compile(
    r"moov atom not found|Invalid data found when processing input|EBML header parsing failed|"
    r"Failed to read frame size|could not find codec parameters|End of file", re.I)
_UNSUPPORTED = re.compile(
    r"Decoder .* not found|Unknown decoder|not in the whitelist|Protocol .* not on whitelist|"
    r"no decoder|Decoding requested, but no decoder", re.I)
_NO_STREAM = re.compile(r"matches no streams|does not contain any stream|Output file .*no packets", re.I)


def classify(stderr: str, returncode: int | None, what: str) -> MediaError:
    tail = stderr.strip().splitlines()[-1] if stderr.strip() else f"exit code {returncode}"
    msg = f"{what}: {tail}"
    if _NO_STREAM.search(stderr):
        return NoStream(msg)
    if _UNSUPPORTED.search(stderr):
        return UnsupportedMedia(msg)
    if "No such file or directory" in stderr:
        return MediaNotFound(msg)
    if _CORRUPT.search(stderr):
        return CorruptMedia(msg)
    return FfmpegFailed(msg, returncode, stderr)


def tool(name: str) -> str:
    """Path of ffmpeg/ffprobe; ``CLIPFACTORY_FFMPEG`` / ``CLIPFACTORY_FFPROBE`` override."""
    found = os.environ.get(f"CLIPFACTORY_{name.upper()}") or shutil.which(name)
    if not found or not os.access(found, os.X_OK):
        raise ToolMissing(f"{name} not found on PATH")
    return found


def input_url(path: str | Path) -> str:
    """A form ffmpeg cannot mistake for an option or another protocol."""
    p = Path(path)
    if not p.is_file():
        raise MediaNotFound(f"not a file: {p}")
    return f"file:{p.resolve()}"


@dataclass(frozen=True)
class Progress:
    out_time_s: float
    fraction: float | None
    speed: float | None
    frame: int | None


def parse_progress(block: dict[str, str], duration_s: float | None) -> Progress | None:
    raw = block.get("out_time_us") or block.get("out_time_ms")   # both are microseconds in ffmpeg
    if raw is None or raw == "N/A":
        return None
    try:
        t = max(0.0, int(raw) / 1e6)
        speed_txt = block.get("speed", "").strip().rstrip("x")
        speed = float(speed_txt) if speed_txt not in ("", "N/A") else None
        frame = int(block["frame"]) if block.get("frame", "").isdigit() else None
    except ValueError:
        return None
    return Progress(t, min(1.0, t / duration_s) if duration_s else None, speed, frame)


def kill_group(proc: subprocess.Popen[bytes], grace_s: float = 2.0) -> None:
    """Stop the process and everything it started. Safe to call on a finished process."""
    if proc.poll() is not None:
        return
    for sig, wait in ((signal.SIGTERM, grace_s), (signal.SIGKILL, 5.0)):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, sig)                   # start_new_session makes pid == pgid
        try:
            proc.wait(wait)
            return
        except subprocess.TimeoutExpired:
            continue


class _Tail(threading.Thread):
    """Drains a pipe so the child never blocks on it, keeping only the last lines."""

    def __init__(self, pipe: Any):
        super().__init__(daemon=True)
        self._pipe, self.lines = pipe, deque[str](maxlen=_STDERR_LINES)
        self.start()

    def run(self) -> None:
        with contextlib.suppress(ValueError, OSError):
            for raw in self._pipe:
                self.lines.append(raw.decode("utf-8", "replace").rstrip())

    def text(self) -> str:
        self.join(2.0)
        return "\n".join(self.lines)


class _Watchdog(threading.Thread):
    """Kills the group on deadline, stall or cancellation, and remembers why."""

    def __init__(self, proc: subprocess.Popen[bytes], timeout: float | None, stall: float | None,
                 cancel: threading.Event | None):
        super().__init__(daemon=True)
        self._proc, self._cancel = proc, cancel
        self._deadline = time.monotonic() + timeout if timeout else None
        self._stall, self._last = stall, time.monotonic()
        self._halt = threading.Event()
        self.reason: MediaError | None = None
        self.start()

    def beat(self) -> None:
        self._last = time.monotonic()

    def hold(self) -> None:
        """Stop the stall clock while the consumer, not ffmpeg, is the slow side."""
        self._last = float("inf")

    def run(self) -> None:
        while not self._halt.wait(0.05):
            now = time.monotonic()
            if self._cancel is not None and self._cancel.is_set():
                self.reason = Cancelled("cancelled by caller")
            elif self._deadline is not None and now > self._deadline:
                self.reason = MediaTimeout("deadline exceeded")
            elif self._stall is not None and now - self._last > self._stall:
                self.reason = MediaTimeout(f"no progress for {self._stall:.0f}s")
            if self.reason:
                kill_group(self._proc)
                return

    def stop(self) -> None:
        self._halt.set()
        self.join(8.0)


def _spawn(cmd: Sequence[str]) -> subprocess.Popen[bytes]:
    try:
        return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True)
    except FileNotFoundError as e:
        raise ToolMissing(str(e)) from e


def run_cmd(cmd: Sequence[str], *, timeout: float | None = 60.0, cancel: threading.Event | None = None,
            what: str | None = None) -> str:
    """Run any program to completion and return stdout. Raises a MediaError on failure."""
    proc = _spawn(cmd)
    tail, dog = _Tail(proc.stderr), _Watchdog(proc, timeout, None, cancel)
    try:
        assert proc.stdout is not None
        out = proc.stdout.read()
        proc.wait()
    finally:
        dog.stop()
        kill_group(proc)
    if dog.reason:
        raise dog.reason
    if proc.returncode != 0:
        raise classify(tail.text(), proc.returncode, what or Path(cmd[0]).name)
    return out.decode("utf-8", "replace")


def ffprobe_json(path: str | Path, args: Sequence[str], *, timeout: float = 60.0) -> dict[str, Any]:
    out = run_cmd([tool("ffprobe"), "-v", "error", *SAFE_INPUT, "-of", "json", *args, input_url(path)],
                  timeout=timeout, what=f"ffprobe {Path(path).name}")
    try:
        return json.loads(out or "{}")
    except json.JSONDecodeError as e:
        raise CorruptMedia(f"ffprobe returned unreadable output for {Path(path).name}") from e


def run(args: Sequence[str], *, timeout: float | None = None, stall_timeout: float | None = 120.0,
        duration_s: float | None = None, on_progress: Callable[[Progress], None] | None = None,
        cancel: threading.Event | None = None, what: str = "ffmpeg") -> None:
    """Run ffmpeg writing to files. ``args`` is everything after the global options."""
    proc = _spawn([tool("ffmpeg"), "-hide_banner", "-nostdin", "-v", "error", "-progress", "pipe:1",
                   "-nostats", *args])
    tail, dog = _Tail(proc.stderr), _Watchdog(proc, timeout, stall_timeout, cancel)
    block: dict[str, str] = {}
    last_t = -1.0
    try:
        assert proc.stdout is not None
        for raw in proc.stdout:
            key, _, value = raw.decode("utf-8", "replace").strip().partition("=")
            block[key] = value
            if key == "progress":
                p = parse_progress(block, duration_s)
                block = {}
                if p and p.out_time_s > last_t:         # output that repeats a time is a stall
                    last_t = p.out_time_s
                    dog.beat()
                if p and on_progress:
                    on_progress(p)
        proc.wait()
    finally:
        dog.stop()
        kill_group(proc)
    if dog.reason:
        raise dog.reason
    if proc.returncode != 0:
        raise classify(tail.text(), proc.returncode, what)


def stream(args: Sequence[str], chunk_bytes: int, *, stall_timeout: float | None = 120.0,
           cancel: threading.Event | None = None, what: str = "ffmpeg") -> Iterator[bytes]:
    """Yield ffmpeg's stdout in fixed-size chunks (the last may be short).

    Backpressure comes from the pipe, so memory stays at a few chunks however long the file is.
    Closing the generator early kills the process group.
    """
    proc = _spawn([tool("ffmpeg"), "-hide_banner", "-nostdin", "-v", "error", *args])
    tail, dog = _Tail(proc.stderr), _Watchdog(proc, None, stall_timeout, cancel)
    done = False
    try:
        assert proc.stdout is not None
        while True:
            dog.beat()
            data = proc.stdout.read(chunk_bytes)
            if not data:
                break
            dog.hold()
            yield data
        proc.wait()
        done = True
    finally:
        dog.stop()
        if not done and proc.stdout:
            proc.stdout.close()                          # ffmpeg blocked on a full pipe ignores SIGTERM
        kill_group(proc)
    if dog.reason:
        raise dog.reason
    if proc.returncode != 0:
        raise classify(tail.text(), proc.returncode, what)


def video_frames(path: str | Path, *, width: int, height: int, fps: float, start_s: float = 0.0,
                 duration_s: float | None = None, threads: int = 2, hwaccel: str | None = None,
                 cancel: threading.Event | None = None) -> Iterator[tuple[float, np.ndarray]]:
    """Yield ``(source_time, I420 frame)`` on an even grid of ``fps``, one frame in memory at a time.

    Rotation is applied. Frame n is at ``start_s + n / fps`` on the source clock, also when the
    video starts late or its frame rate varies.
    """
    if width % 2 or height % 2:
        raise ValueError("I420 needs even dimensions")
    size = width * height * 3 // 2
    args = [*SAFE_INPUT, "-threads", str(threads)]
    if hwaccel:
        args += ["-hwaccel", hwaccel]
    if start_s > 0:
        args += ["-ss", f"{start_s:.6f}"]
    args += ["-i", input_url(path)]
    if duration_s is not None:
        args += ["-t", f"{duration_s:.6f}"]
    args += ["-map", "0:v:0", "-an", "-sn", "-vf", f"fps={fps:.6f}:start_time=0,scale={width}:{height}:flags=area",
             "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"]
    for i, buf in enumerate(stream(args, size, cancel=cancel, what=f"frames of {Path(path).name}")):
        if len(buf) < size:
            return
        yield start_s + i / fps, np.frombuffer(buf, np.uint8).reshape(height * 3 // 2, width)
