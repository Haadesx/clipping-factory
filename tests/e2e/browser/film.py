"""An honest stand-in for the slow parts: what is heard and what the check says are made up, the videos are real.

Every clip is cut out of ``examples/bakery-podcast.mp4`` at the seconds the plan names, upright, H.264 and AAC, with a
real picture and a real captions file, so that a browser has something true to play, to seek in and to compare.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import orch_fakes as fk

from clipfactory.core.ids import sha256_file
from clipfactory.core.models import Check, QAReport, RenderResult

SAMPLE = Path(__file__).resolve().parents[3] / "examples" / "bakery-podcast.mp4"
SMALL = (360, 640)


def ffmpeg(*args: object) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def srt(t: float) -> str:
    return f"{int(t // 3600):02d}:{int(t // 60 % 60):02d}:{t % 60:06.3f}".replace(".", ",")


class Film(fk.FakeTools):
    def render(self, plan, source, out_dir, report):
        out_dir.mkdir(parents=True)
        path, still, words = (out_dir / f"{plan.id}{x}" for x in (".mp4", ".jpg", ".srt"))
        start, secs = plan.cuts[0].start, plan.out_duration
        tint = {"kinetic_bold": "hue=s=1.6", "documentary_subtle": "hue=s=0"}.get(plan.style, "null")          # another look has to look different
        ffmpeg("-ss", start, "-t", secs, "-i", source.path, "-vf", f"crop=ih*9/16:ih,scale={SMALL[0]}:{SMALL[1]},setsar=1,{tint}", "-c:v", "libx264", "-preset", "veryfast", "-g", 30, "-threads", 2,
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", path)
        ffmpeg("-ss", 1, "-i", path, "-frames:v", 1, still)
        text = [w for s in fk.transcript(source.id, source.duration_s).segments for w in s.words if start <= w.start < start + secs]
        pages = [text[i:i + 4] for i in range(0, len(text), 4)]
        words.write_text("\n".join(f"{i}\n{srt(p[0].start - start)} --> {srt(p[-1].end - start)}\n{' '.join(w.text for w in p)}\n" for i, p in enumerate(pages, 1)), encoding="utf-8")
        report(1.0)
        return RenderResult(plan_id=plan.id, path=str(path), sha256=sha256_file(path), thumbnail_path=str(still), captions_path=str(words), encoder="libx264", duration_s=secs, width=SMALL[0], height=SMALL[1],
                            fps=plan.fps, size_bytes=path.stat().st_size, wall_s=0.1)

    def qa(self, clip, render, plan, transcript, analysis, source, use):
        checks = [Check(name="technical.decodes", status="pass", hard=True), Check(name="captions.timing", status="pass", hard=True, value=20, limit="at most 200 ms"),
                  Check(name="captions.speed", status="warn", value=26.6, limit="at most 30 characters/s", detail="Fastest page: 27.", out_start=4.0, out_end=5.0)]
        return QAReport(clip_id=clip.id, render_sha256=render.sha256, scorer="stand-in", checks=checks, score=96.0, verdict="pass"), None
