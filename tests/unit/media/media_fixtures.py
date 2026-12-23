"""Helpers that make test media. Everything is synthesised here; nothing is downloaded footage."""
from __future__ import annotations

import subprocess
from pathlib import Path


def make(out: Path, *args: str) -> Path:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-nostdin", *args, str(out)], check=True, timeout=120)
    return out
