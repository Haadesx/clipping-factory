"""What the machine can spare right now.

Everything here only looks: /proc, nvidia-smi, a file or a program name. Nothing is stopped, started or swapped.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from clipfactory.core.config import Config, ResourcesConfig

MB, GB = 1_000_000, 1_000_000_000


@dataclass(frozen=True)
class Gpu:
    name: str
    free_mb: int
    busy_percent: int | None


@dataclass(frozen=True)
class Verdict:
    """``why`` is None when a heavy job may start."""
    why: str | None = None
    fix: str | None = None
    retry_s: float = 30.0
    firm: bool = True                                    # False: patience can run out

    @property
    def ok(self) -> bool:
        return self.why is None


def threads(cfg: ResourcesConfig) -> int:
    cores = len(os.sched_getaffinity(0))
    return min(cfg.threads, cores) if cfg.threads else max(1, cores // 2)


def gpus() -> list[Gpu]:
    """What nvidia-smi says, or an empty list. Read-only."""
    if not shutil.which("nvidia-smi"):
        return []
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.free,utilization.gpu", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    found = []
    for line in out.splitlines():
        parts = [p.strip() for p in line.rsplit(",", 2)]
        if len(parts) == 3 and parts[1].isdigit():
            found.append(Gpu(parts[0], int(parts[1]), int(parts[2]) if parts[2].isdigit() else None))
    return found


def gpu_room(cfg: ResourcesConfig, look: Callable[[], list[Gpu]] = gpus) -> tuple[bool, str]:
    seen = look()
    if not seen:
        return False, "no NVIDIA GPU was found"
    g = seen[0]
    if g.free_mb < cfg.vram_free_mb:
        return False, f"only {g.free_mb} MB of GPU memory is free; {cfg.vram_free_mb} MB must stay available to others"
    if g.busy_percent is not None and g.busy_percent > cfg.gpu_max_busy:
        return False, f"the GPU is {g.busy_percent}% busy with other work"
    return True, "there is room on the GPU"


def pick_encoder(cfg: ResourcesConfig, *, look: Callable[[], list[Gpu]] = gpus, works: Callable[[str], bool] | None = None) -> tuple[str, str]:
    """(encoder, why). NVENC only when it is allowed, there is room, and a real test encode succeeds."""
    if cfg.gpu == "off":
        return "libx264", "the GPU is switched off for this factory"
    room, why = gpu_room(cfg, look)
    if not room:
        return "libx264", why
    if works is None:
        from clipfactory.media.encoders import works
    return ("h264_nvenc", why) if works("h264_nvenc") else ("libx264", "the NVENC test encode failed")


def in_window(windows: list[str], now: datetime) -> bool:
    """Local wall-clock windows; one may cross midnight."""
    if not windows:
        return True
    at = now.strftime("%H:%M")
    for w in windows:
        a, b = w.split("-")
        if (a <= at < b) if a <= b else (at >= a or at < b):
            return True
    return False


def ram_free_mb() -> int | None:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1000
    except OSError:
        pass
    return None


def _ticks() -> tuple[int, int] | None:
    try:
        n = [int(x) for x in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]]
    except (OSError, ValueError):
        return None
    return sum(n), n[3] + n[4]


def cpu_busy(seconds: float = 0.5) -> int | None:
    """Percent busy over a short look."""
    a = _ticks()
    time.sleep(seconds)
    b = _ticks()
    if not a or not b or b[0] == a[0]:
        return None
    return round(100 * (1 - (b[1] - a[1]) / (b[0] - a[0])))


def programs() -> set[str]:
    names = set()
    for p in Path("/proc").glob("[0-9]*/comm"):
        try:
            names.add(p.read_text().strip())
        except OSError:
            continue
    return names


def disk_need(source_bytes: int, duration_s: float) -> int:
    """Room for a working copy, its sound and one render's temporary files. Generous on purpose."""
    return int(source_bytes * 2 + duration_s * 50_000 + 1.5 * GB)


def disk_room(cfg: Config, need_bytes: int = 0) -> Verdict:
    root = cfg.paths.data_dir
    root.mkdir(parents=True, exist_ok=True)
    free, keep = shutil.disk_usage(root).free, cfg.artifacts.min_free_gb * GB
    if free >= keep + need_bytes:
        return Verdict()
    return Verdict(f"the disk has {free / GB:.1f} GB free; this work needs {need_bytes / GB:.1f} GB and {keep / GB:.0f} GB are kept for everything else",
                   "Free some disk space, or lower artifacts.min_free_gb in the config.", 300.0)


class Policy:
    """May a heavy job start now? Asked before each one, while none of ours is running."""

    def __init__(self, cfg: Config, *, local_now: Callable[[], datetime] = lambda: datetime.now().astimezone(), monotonic: Callable[[], float] = time.monotonic,
                 busy: Callable[[], int | None] = cpu_busy, ram: Callable[[], int | None] = ram_free_mb, running: Callable[[], set[str]] = programs) -> None:
        self.cfg, self.r = cfg, cfg.resources
        self.local_now, self.monotonic, self.busy, self.ram, self.running = local_now, monotonic, busy, ram, running
        self._waiting_since: float | None = None

    def heavy(self, need_bytes: int = 0) -> Verdict:
        r = self.r
        if not in_window(r.windows, self.local_now()):
            return Verdict(f"heavy work only starts during {', '.join(r.windows)}", "Wait, or change resources.windows in the config.", 60.0)
        for f in r.yield_to_files:
            if f.exists():
                return Verdict(f"another program has priority: {f.name} exists", "It goes on by itself when that file is gone.")
        if r.yield_to_programs and (hit := self.running() & set(r.yield_to_programs)):
            return Verdict(f"another program has priority: {sorted(hit)[0]} is running", "It goes on by itself when that program ends.")
        if not (disk := disk_room(self.cfg, need_bytes)).ok:
            return disk
        free = self.ram()
        if free is not None and free < r.ram_free_mb:
            return Verdict(f"only {free} MB of memory is available; {r.ram_free_mb} MB are needed", "Close something, or lower resources.ram_free_mb.")
        busy = self.busy()
        if busy is not None and busy > r.cpu_max_busy:
            self._waiting_since = self.monotonic() if self._waiting_since is None else self._waiting_since
            if self.monotonic() - self._waiting_since < r.patience_s:
                return Verdict(f"others keep the CPU {busy}% busy", f"It starts anyway, at low priority, after waiting {r.patience_s / 60:.0f} minutes.", 10.0, firm=False)
        self._waiting_since = None
        return Verdict()
