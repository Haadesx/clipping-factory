"""Built-in stand-ins for quality control and packaging, used when the full modules are not there or fail.

The technical check can find a broken file. It cannot say that a clip is good, so its best answer is "a person has to look".
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from clipfactory.core.ids import sha256_file
from clipfactory.core.models import (
    Campaign,
    Candidate,
    Check,
    Clip,
    EditPlan,
    PublishPackage,
    QAReport,
    RenderResult,
    SourceUse,
    Transcript,
)

SCORER = "technical-1"
QA_WHY = "only the built-in technical checks ran; nobody judged the content"
PACKAGE_WHY = "title and description come from the built-in template"


def _filters(path: str, threads: int) -> str:
    """One decode of the finished file through ffmpeg's own detectors."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-threads", str(threads), "-i", path, "-vf", "scale=270:-2,blackdetect=d=0.4:pix_th=0.08,freezedetect=n=0.0005:d=4",
                        "-af", "ebur128=peak=true,silencedetect=n=-50dB:d=2.5", "-f", "null", "-"], capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL)
    return r.stderr if r.returncode == 0 else ""


def check(clip: Clip, render: RenderResult, plan: EditPlan, transcript: Transcript, *, has_audio: bool, threads: int = 2) -> QAReport:
    checks: list[Check] = []

    def add(name: str, ok: bool | None, *, hard: bool = True, value: float | str | None = None, limit: float | str | None = None, detail: str | None = None, fix: str | None = None) -> None:
        checks.append(Check(name=name, status="skip" if ok is None else "pass" if ok else "fail" if hard else "warn", hard=hard, value=value, limit=limit, detail=detail, fix=fix))

    path = Path(render.path)
    same = path.is_file() and sha256_file(path) == render.sha256
    add("file_intact", same, detail=None if same else "the file is missing or not the one that was rendered", fix="Render again.")
    add("length", abs(render.duration_s - plan.out_duration) < 0.1, value=round(render.duration_s, 3), limit=round(plan.out_duration, 3), fix="Render again.")
    add("sound_offset", None if render.av_offset_ms is None else abs(render.av_offset_ms) <= 40, value=render.av_offset_ms, limit=40, fix="Render again.")
    log = _filters(render.path, threads) if same else ""
    add("decodes", bool(log), fix="Render again.")
    if log:
        black = [float(x) for x in re.findall(r"black_duration:([\d.]+)", log)]
        add("black_picture", not black, value=round(sum(black), 2), limit=0, fix="Move the start or the end of the clip.")
        frozen = [float(x) for x in re.findall(r"freeze_duration: ([\d.]+)", log)]
        add("frozen_picture", not frozen, hard=False, value=round(sum(frozen), 2), limit=0, detail="the picture stands still for more than 4 seconds" if frozen else None)
        tail = log[log.rfind("Summary:"):]
        loud, peak = re.search(r"I:\s+(-?[\d.]+) LUFS", tail), re.search(r"Peak:\s+(-?[\d.]+) dBFS", tail)
        if has_audio and loud and peak:
            add("loudness", abs(float(loud[1]) - plan.audio.lufs) <= 1.5, hard=False, value=float(loud[1]), limit=plan.audio.lufs)
            add("true_peak", float(peak[1]) <= plan.audio.true_peak + 0.5, value=float(peak[1]), limit=plan.audio.true_peak, fix="Render again.")
        quiet = [float(x) for x in re.findall(r"silence_duration: ([\d.]+)", log)]
        add("long_silence", not quiet, hard=False, value=round(sum(quiet), 2), limit=0)
    spoken = [w for w in transcript.words if any(c.start <= (w.start + w.end) / 2 < c.end for c in plan.cuts)]
    add("captions", bool(plan.captions) if spoken else None, hard=False, value=len(plan.captions), detail=None if spoken else "no speech was recognised in this clip")
    bad = [c for c in checks if c.hard and c.status == "fail"]
    soft = [c for c in checks if c.status == "warn"]
    return QAReport(clip_id=clip.id, render_sha256=render.sha256, scorer=SCORER, checks=checks, score=round(sum(c.status == "pass" for c in checks) / len(checks), 3),
                    verdict="reject" if bad else "human_review", reasons=[f"{c.name}: {c.detail or f'{c.value} (limit {c.limit})'}" for c in bad + soft] or [QA_WHY])


def package(clip: Clip, candidate: Candidate, use: SourceUse, campaign: Campaign | None, platform: str) -> PublishPackage:
    from clipfactory.editing.plan import DISCLOSURE

    first = re.split(r"(?<=[.!?])\s", candidate.transcript_text.strip(), maxsplit=1)[0]
    title = " ".join((candidate.title or candidate.hook or first or "Untitled clip").split())
    title = title if len(title) <= 90 else title[:87].rsplit(" ", 1)[0] + "..."
    label = use.disclosure or (DISCLOSURE if campaign else None)
    tags = [t if t.startswith("#") else f"#{t}" for t in (campaign.required_hashtags if campaign else [])]
    lines = [label, candidate.summary, " ".join(campaign.required_mentions) if campaign else None]
    return PublishPackage(clip_id=clip.id, platform=platform, title=title, description="\n".join(x for x in lines if x), hashtags=tags, disclosure=label,
                          paid_label=True if campaign else None)
