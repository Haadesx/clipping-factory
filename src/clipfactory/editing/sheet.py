"""Contact sheets: look at the finished file, not at the plan."""
from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path

import cv2
import numpy as np

from .styles import Profile


def grab(video: str | Path, times: Sequence[float], width: int, ffmpeg: str = "ffmpeg") -> list[np.ndarray]:
    out = []
    for t in times:
        r = subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-ss", f"{max(t, 0):.3f}", "-i", str(video), "-frames:v", "1", "-vf",
                            f"scale={width}:-2:flags=area:in_color_matrix=bt709", "-c:v", "png", "-f", "image2pipe", "-"], capture_output=True, timeout=120, stdin=subprocess.DEVNULL)
        img = cv2.imdecode(np.frombuffer(r.stdout, np.uint8), cv2.IMREAD_COLOR) if r.stdout else None
        if img is None:
            raise RuntimeError(f"no frame at {t:.2f}s in {video}: {r.stderr.decode('utf-8', 'replace')[-300:]}")
        out.append(img)
    return out


def contact_sheet(video: str | Path, dest: str | Path, times: Sequence[float] | None = None, *, count: int = 12, columns: int = 6,
                  width: int = 300, profile: Profile | None = None, title: str = "", ffmpeg: str = "ffmpeg") -> Path:
    """Tile frames with their times. With ``profile``, the area the app's buttons cover is outlined."""
    if times is None:
        r = subprocess.run([ffmpeg.replace("ffmpeg", "ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
                           capture_output=True, text=True, timeout=60)
        d = float(r.stdout)
        times = [d * (k + 0.5) / count for k in range(count)]
    cells = []
    for t, img in zip(times, grab(video, times, width, ffmpeg), strict=True):
        h, w = img.shape[:2]
        if profile:
            k, s = w / profile.width, profile.safe
            cv2.rectangle(img, (round(s.left * k), round(s.top * k)), (w - round(s.right * k), h - round(s.bottom * k)), (80, 80, 255), 1)
        bar = np.full((24, w, 3), 24, np.uint8)
        cv2.putText(bar, f"{t:.2f}s", (6, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (230, 230, 230), 1, cv2.LINE_AA)
        cells.append(np.pad(np.vstack([bar, img]), ((3, 3), (3, 3), (0, 0)), constant_values=60))
    while len(cells) % columns:
        cells.append(np.full_like(cells[0], 60))
    sheet = np.vstack([np.hstack(cells[i:i + columns]) for i in range(0, len(cells), columns)])
    if title:
        head = np.full((34, sheet.shape[1], 3), 24, np.uint8)
        cv2.putText(head, title, (8, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
        sheet = np.vstack([head, sheet])
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(dest), sheet, [cv2.IMWRITE_JPEG_QUALITY, 90]):
        raise RuntimeError(f"cannot write {dest}")
    return dest


def main() -> None:
    import argparse

    from .styles import load_profile
    p = argparse.ArgumentParser(description="Tile frames of a video into one picture")
    p.add_argument("video")
    p.add_argument("dest")
    p.add_argument("--at", type=float, nargs="*", help="seconds; default is evenly spaced")
    p.add_argument("--count", type=int, default=12)
    p.add_argument("--columns", type=int, default=6)
    p.add_argument("--width", type=int, default=300)
    p.add_argument("--profile", help="outline this platform's safe area")
    a = p.parse_args()
    print(contact_sheet(a.video, a.dest, a.at or None, count=a.count, columns=a.columns, width=a.width, profile=load_profile(a.profile) if a.profile else None))


if __name__ == "__main__":
    main()
