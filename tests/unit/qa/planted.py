"""Finished clips with one known fault each. Used by the integration test and to calibrate ``config/qa.yaml``.

A fault is made in one of two ways: ``filter`` treats the finished file, as a broken tool chain would, and ``replan``
renders a damaged plan, as a wrong decision would. ``PLANTED`` says which check has to notice each of them.
"""
from __future__ import annotations

import random
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from clipfactory.core.ids import sha256_file
from clipfactory.core.models import (
    Analysis,
    Clip,
    ClipState,
    Cut,
    EditPlan,
    RenderResult,
    Source,
    SourceUse,
    Transcript,
)
from clipfactory.editing import build_plan
from clipfactory.editing.timeline import Timeline
from clipfactory.media.render import render

FAST = {"threads": 2, "preset": "veryfast", "encoder": "libx264"}


@dataclass(frozen=True)
class Case:
    name: str
    clip: Clip
    render: RenderResult
    plan: EditPlan
    transcript: Transcript
    analysis: Analysis
    source: Source
    use: SourceUse | None

    def args(self) -> tuple:
        return self.clip, self.render, self.plan, self.transcript, self.analysis, self.source, self.use


def ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-threads", "2", *args], check=True, capture_output=True, stdin=subprocess.DEVNULL)


def _file(case: Case, name: str, path: Path, **changes) -> Case:
    sha = sha256_file(path)
    r = case.render.model_copy(update={"path": str(path), "sha256": sha, "size_bytes": path.stat().st_size})
    clip = Clip(**{**case.clip.model_dump(exclude={"schema_version"}), "id": f"{case.clip.id}_{name}", "state": ClipState.PLANNED, "render_sha256": sha})
    return replace(case, name=name, clip=clip, render=r, **changes)


ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv", "-movflags", "+faststart"]
AAC = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]


def _spoken(case: Case) -> float:
    """Start of the longest stretch of speech in the middle half: a hole in a pause would harm nobody."""
    ws = [w for p in case.plan.captions for ln in p.lines for w in ln]
    d, best = case.plan.out_duration, (0.0, case.plan.out_duration / 2)
    for i, w in enumerate(ws):
        end = w.out_end
        for v in ws[i + 1:]:
            if v.out_start - end > 0.05:
                break
            end = v.out_end
        if d / 4 < w.out_start < 0.7 * d:
            best = max(best, (min(end - w.out_start, 2.0), w.out_start))
    return best[1]


def filtered(name: str, *, v: str | None = None, a: str | None = None, enc: list[str] | None = None, graph: str | None = None) -> Callable[[Case, Path], Case]:
    def make(case: Case, work: Path) -> Case:
        out = work / f"{case.clip.id}-{name}.mp4"
        mid = _spoken(case)
        fps = case.plan.fps
        fill = lambda s: s.format(t0=mid, t1=mid + 0.3, t2=mid + 0.4, f0=round(mid * fps), f1=round((mid + 2) * fps))  # noqa: E731
        args = ["-i", case.render.path]
        if graph:
            args += ["-i", case.render.path, "-filter_complex", fill(graph), "-map", "[v]", "-map", "0:a:0"]
        if v:
            args += ["-vf", fill(v)]
        if a:
            args += ["-af", fill(a)]
        ffmpeg(*args, *((enc or ENC) if v or graph or enc else ["-c:v", "copy", "-movflags", "+faststart"]), *(AAC if a else ["-c:a", "copy"]), str(out))
        return _file(case, name, out)
    return make


def replanned(name: str, change: Callable[[EditPlan, Case], EditPlan], *, judge_with_original: bool = False, use: SourceUse | None = None) -> Callable[[Case, Path], Case]:
    def make(case: Case, work: Path) -> Case:
        plan = change(case.plan.model_copy(deep=True), case)
        plan.id = f"{case.plan.id}_{name}"
        r = render(plan, case.source, work / name, FAST)
        return _file(replace(case, render=r), name, Path(r.path), plan=case.plan if judge_with_original else plan, use=use or case.use)
    return make


# ---------------------------------------------------------------- damaged plans
def shift_captions(by: float) -> Callable[[EditPlan, Case], EditPlan]:
    def change(p: EditPlan, _: Case) -> EditPlan:
        dur, out = p.out_duration, []
        for pg in p.captions:
            if pg.out_end + by > dur or pg.out_start + by < 0:
                continue
            out.append(pg.model_copy(update={"out_start": pg.out_start + by, "out_end": pg.out_end + by, "lines": [
                [w.model_copy(update={"out_start": w.out_start + by, "out_end": w.out_end + by}) for w in ln] for ln in pg.lines]}))
        p.captions = out
        return p
    return change


def wrong_words(p: EditPlan, _: Case) -> EditPlan:
    """One page says something else, of about the same length."""
    rng = random.Random(4)
    pool = ["basket", "winter", "orange", "ladder", "pocket", "silver", "violin", "harbour"]
    pages = [q for q in p.captions if sum(map(len, q.lines)) >= 3]
    for ln in pages[len(pages) // 2].lines:
        for w in ln:
            w.text = rng.choice(pool)
    return p


def crop_face(p: EditPlan, case: Case) -> EditPlan:
    """Every crop that holds a face slides sideways until the face runs over the edge."""
    for s in p.layouts:
        for q in s.panels:
            if q.role in ("content", "full", "group"):
                continue
            for k in q.keys:
                room = 1 - k.box.w - k.box.x
                step = 0.36 * k.box.w
                k.box = k.box.model_copy(update={"x": k.box.x + step if room >= step else max(0.0, k.box.x - step)})
    return p


def start_mid_word(p: EditPlan, case: Case) -> EditPlan:
    fps = float(Timeline(p.cuts, p.fps).fps)
    a = p.cuts[0].start
    w = next(w for w in case.transcript.words if w.start > a + 0.3 and w.end - w.start > 0.3)
    n = round(((w.start + w.end) / 2 - a) * fps)
    return _drop_head(p, n, fps)


def _drop_head(p: EditPlan, n: int, fps: float) -> EditPlan:
    by = n / fps
    p.cuts = [Cut(**{**p.cuts[0].model_dump(), "start": p.cuts[0].start + by}), *p.cuts[1:]]
    end = p.out_duration
    p.captions = [q for q in shift_captions(-by)(p, None).captions if q.out_start >= 0]   # type: ignore[arg-type]
    spans = []
    for s in p.layouts:
        if s.out_end - by <= 0:
            continue
        s.out_start, s.out_end = max(0.0, s.out_start - by), min(end, s.out_end - by)
        for q in s.panels:
            for k in q.keys:
                k.out_t = max(0.0, k.out_t - by)
        spans.append(s)
    p.layouts = spans
    p.overlays = [o.model_copy(update={"out_end": min(o.out_end, end)}) for o in p.overlays if o.out_start < end]
    return p


def stop_early(p: EditPlan, case: Case) -> EditPlan:
    """The last sentence loses its end, at a word edge."""
    fps = float(Timeline(p.cuts, p.fps).fps)
    words = [w for w in case.transcript.words if w.end <= p.cuts[-1].end]
    last = words[-3]
    cut = p.cuts[-1]
    n = round((last.end + 0.02 - cut.start) * fps)
    p.cuts = [*p.cuts[:-1], Cut(**{**cut.model_dump(), "end": cut.start + n / fps})]
    end = p.out_duration
    p.captions = [q.model_copy(update={"out_end": min(q.out_end, end)}) for q in p.captions if all(w.out_end <= end + 0.05 for ln in q.lines for w in ln)]
    p.layouts = [s for s in p.layouts if s.out_start < end - 0.05]
    p.layouts[-1].out_end = end
    p.overlays = [o.model_copy(update={"out_end": min(o.out_end, end)}) for o in p.overlays if o.out_start < end]
    return p


def no_label(p: EditPlan, _: Case) -> EditPlan:
    p.overlays = [o for o in p.overlays if o.kind != "disclosure"]
    return p


def truncated(case: Case, work: Path) -> Case:
    out = work / f"{case.clip.id}-truncated.mp4"
    data = Path(case.render.path).read_bytes()
    out.write_bytes(data[: int(len(data) * 0.7)])
    return _file(case, "truncated", out)


def _slow_pan(p: EditPlan) -> EditPlan:
    """A smooth 14 px/s drift of the first long span, as a push or follow would make it."""
    s = max(p.layouts, key=lambda s: s.out_end - s.out_start)
    q = s.panels[0]
    k = max((k for k in q.keys), key=lambda k: k.out_t if k.out_t <= s.out_start + 0.1 else -1)
    w, room = k.box.w * 0.94, k.box.w * 0.06
    box = k.box.model_copy(update={"w": w, "h": k.box.h * 0.94})
    q.keys = [k.model_copy(update={"out_t": s.out_start, "box": box, "ease": "linear"}), k.model_copy(update={"out_t": s.out_end, "box": box.model_copy(update={"x": box.x + room}), "ease": "hold"})]
    return p


def stepping_pan(case: Case, work: Path) -> Case:
    """The slow pan above as plain ffmpeg ``crop`` would do it: the window can only stand on whole source pixels."""
    import clipfactory.media.render as R
    smooth, real = R.crop_chain, R._px
    def steps(m, dw, dh, sw, sh, interp):   # type: ignore[no-untyped-def]
        if m.ease == "hold":
            return smooth(m, dw, dh, sw, sh, interp)
        w, h, x, y = real(m.a, sw, sh)
        return f"crop={w}:{h}:x='floor({m.a.x * sw:.4f}+{(m.b.x - m.a.x) * sw:.4f}*n/{m.f1 - m.f0})':y={y},scale={dw}:{dh}:flags=lanczos"
    R.crop_chain = steps
    try:
        return replanned("stepping_pan", lambda p, _: _slow_pan(p))(case, work)
    finally:
        R.crop_chain = smooth


SHAKE = "crop=iw-16:ih-16:x='8+3*(mod(n,2)*2-1)':y='8+2*(mod(n,2)*2-1)',scale=iw+16:ih+16:flags=bicubic"

# name -> (how it is made, the check that must fail, needs a paid use)
PLANTED: dict[str, tuple[Callable[[Case, Path], Case], str, bool]] = {
    "captions_shifted": (replanned("captions_shifted", shift_captions(0.35)), "captions.timing", False),
    "captions_off_plan": (replanned("captions_off_plan", shift_captions(0.35), judge_with_original=True), "captions.burned", False),
    "wrong_words": (replanned("wrong_words", wrong_words), "captions.text", False),
    "cropped_face": (replanned("cropped_face", crop_face), "framing.face_cut", False),
    "mid_word_start": (replanned("mid_word_start", start_mid_word), "narrative.word_edges", False),
    "stops_early": (replanned("stops_early", stop_early), "narrative.end", False),
    "no_disclosure": (replanned("no_disclosure", no_label), "integrity.disclosure", True),
    "label_not_drawn": (replanned("label_not_drawn", no_label, judge_with_original=True), "integrity.disclosure", True),
    "black_gap": (filtered("black_gap", v="drawbox=c=black:t=fill:enable='between(t,{t0:.3f},{t1:.3f})'"), "technical.black", False),
    "frozen": (filtered("frozen", graph="[0:v][1:v]freezeframes=first={f0}:last={f1}:replace={f0}[v]"), "technical.frozen", False),
    "clipped_audio": (filtered("clipped_audio", a="volume=20dB,aformat=sample_fmts=s16,volume=-3dB"), "technical.clipping", False),
    "silent_audio": (filtered("silent_audio", a="volume=0"), "technical.loudness", False),
    "dropout": (filtered("dropout", a="volume=0:enable='between(t,{t0:.3f},{t2:.3f})'"), "technical.dropouts", False),
    "sound_late_120": (filtered("sound_late_120", a="adelay=120:all=1,atrim=end={{dur}}"), "technical.av_sync", False),
    "sound_early_120": (filtered("sound_early_120", a="atrim=start=0.12,asetpts=PTS-STARTPTS,apad=pad_dur=0.12"), "technical.av_sync", False),
    "too_quiet": (filtered("too_quiet", a="volume=-9dB"), "technical.loudness", False),
    "wrong_size": (filtered("wrong_size", v="scale=720:-2"), "technical.size", False),
    "low_bitrate": (filtered("low_bitrate", enc=["-c:v", "libx264", "-preset", "veryfast", "-b:v", "180k", "-maxrate", "180k", "-bufsize", "360k", *ENC[6:]]), "technical.sharpness", False),
    "blurred": (filtered("blurred", v="gblur=sigma=3"), "technical.sharpness", False),
    "shaking": (filtered("shaking", v=SHAKE), "framing.jitter", False),
    "stepping_pan": (stepping_pan, "framing.jitter", False),
    "truncated": (truncated, "technical.decodes", False),
}


def plant(name: str, case: Case, work: Path) -> Case:
    made, _, _ = PLANTED[name]
    if name == "sound_late_120":
        made = filtered(name, a=f"adelay=120:all=1,atrim=end={case.plan.out_duration:.4f}")
    return made(case, work)


def make_case(name: str, source: Source, transcript: Transcript, analysis: Analysis, candidate, style: str, profile: str, use: SourceUse | None, work: Path) -> Case:
    plan = build_plan(candidate, transcript, analysis, source, style, profile, 0, use=use)
    r = render(plan, source, work / name, FAST)
    clip = Clip(id=f"clip_{name}", candidate_id=candidate.id, source_id=source.id, use_id=use.id if use else None, campaign_id=use.campaign_id if use else None, plan_id=plan.id, render_sha256=r.sha256)
    return Case(name, clip, r, plan, transcript, analysis, source, use)
