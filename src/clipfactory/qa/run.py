"""``run_qa``: judge a finished file. Every number is measured on the file; the plan only says what to look for."""
from __future__ import annotations

import logging
import struct
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from ..core.ids import Stage, sha256_file
from ..core.models import (
    Analysis,
    Box,
    Campaign,
    Candidate,
    Check,
    Clip,
    EditPlan,
    PublishPackage,
    QAReport,
    RenderResult,
    Source,
    SourceUse,
    Track,
    Transcript,
)
from ..core.platforms import canonical
from ..editing.captions import anchor_at, display, place
from ..editing.framing import box_at, crop_at, face_cover, faces_on_screen
from ..editing.plan import DISCLOSURE
from ..editing.sheet import grab
from ..editing.styles import load_profile
from ..editing.timeline import Timeline
from ..editing.tweaks import style_of
from ..media import ffmpeg as ff
from ..media.asr import AsrConfig, Transcriber, load_section
from ..media.audio import Pcm
from ..media.faces import FaceConfig
from ..media.fingerprint import audio_fingerprint
from ..providers.base import NoProvider, TaskInputError
from . import integrity, overlay, picture, sound, speech, story
from .limits import Fix, Limits, Sheet, fix, load_limits

log = logging.getLogger(__name__)
VERSION = "1"
STAGE = Stage("qa", 2, ("stages.qa",))                   # inputs: Clip, RenderResult, plan, transcript, analysis, Source, use, config/qa.yaml


@dataclass
class QAConfig:
    limits: Limits
    asr: AsrConfig
    faces: FaceConfig
    threads: int = 2
    rules_dir: str | None = None

    @classmethod
    def of(cls, cfg: Any) -> QAConfig:
        """None, a mapping, or the application config; settings live in ``stages.qa``."""
        if isinstance(cfg, cls):
            return cfg
        stages = getattr(cfg, "stages", None) if not isinstance(cfg, Mapping) else cfg.get("stages")
        whole = {**(stages or {})} if stages is not None else dict(cfg or {})
        own = dict(whole.get("qa") or {})
        threads = int(own.get("threads") or whole.get("threads") or 2)
        limits = load_limits(own.get("limits_file"), own)
        base: AsrConfig = load_section(whole, "asr", AsrConfig)
        asr = AsrConfig(**{"device": "cpu", **limits.sampling.asr, "threads": threads, "diarize": False, "models_dir": base.models_dir, "work_dir": base.work_dir})
        faces: FaceConfig = replace(load_section(whole, "faces", FaceConfig), threads=threads)
        return cls(limits, asr, faces, threads, own.get("rules_dir"))


def run_qa(clip: Clip, render: RenderResult, plan: EditPlan, transcript: Transcript, analysis: Analysis, source: Source, use: SourceUse | None,
           cfg: Any = None, llm: Any = None, store: Any = None, *, engine: Transcriber | None = None) -> QAReport:
    """Measure ``render.path`` and judge it. Never raises for a bad clip: what cannot be measured is reported as such.

    ``llm`` is only asked about doubtful cases. Without it, and without an answer, they go to a person.
    ``engine`` replaces the speech engine (tests).
    """
    return _Run(clip, render, plan, transcript, analysis, source, use, QAConfig.of(cfg), llm, store, engine).report()


@dataclass
class _Run:
    clip: Clip
    render: RenderResult
    plan: EditPlan
    transcript: Transcript
    analysis: Analysis
    source: Source
    use: SourceUse | None
    cfg: QAConfig
    llm: Any
    store: Any
    engine: Transcriber | None
    judges: list[str] = field(default_factory=list)
    drop: bool = False                                   # no edit can repair it

    def __post_init__(self) -> None:
        self.sheet = Sheet(self.cfg.limits)
        self.profile = load_profile(self.plan.profile)
        self.style = style_of(self.plan)
        self.tl = Timeline(self.plan.cuts, self.plan.fps)
        self.fps = float(self.tl.fps)
        self.dur = self.tl.duration
        self.probe: dict[str, Any] = {}
        self.sound: sound.SoundFacts | None = None
        self.match: sound.SoundMatch | None = None
        self.pic: picture.PictureFacts | None = None
        self.src: picture.SourceMatch | None = None
        self.heard: speech.Compared | None = None
        self.told = story.read(self.plan, self.transcript)
        self.candidate: Candidate | None = self.store.get(Candidate, self.clip.candidate_id) if self.store else None
        self.campaign: Campaign | None = None
        self.lit: dict[str, Any] = {}
        self._judged: Any = None

    # -------------------------------------------------------------- running
    def report(self) -> QAReport:
        ok = self._part(self.file, "technical.same_file", "technical.decodes", "technical.format", "technical.size", "technical.fps", "technical.duration",
                        "technical.file_size", "technical.bitrate", "technical.stream_lengths")
        if ok:
            self._part(self.hear)
            self._part(self.look)
            self._part(self.levels, "technical.loudness", "technical.true_peak", "technical.clipping", "technical.dropouts", "technical.audio_matches", "technical.long_silence")
            self._part(self.frames, "technical.black", "technical.frozen", "technical.repeated_frames", "technical.picture_matches", "technical.sharpness", "technical.upscale")
            self._part(self.sync, "technical.av_sync")
            self._part(self.caption_words, "captions.text", "captions.timing", "captions.drift")
            self._part(self.caption_pixels, "captions.burned", "captions.speed", "captions.contrast", "captions.safe_area", "captions.over_face")
            self._part(self.framing, "framing.speaker_visible", "framing.face_cut", "framing.headroom", "framing.content_cut", "captions.over_text", "framing.jitter")
        self._part(self.narrative, *(n for n in self.cfg.limits.checks if n.startswith("narrative.")))
        self._part(self.records, "integrity.rights", "integrity.flags", "integrity.forbidden_topics", "integrity.campaign")
        self._part(self.disclosure, "integrity.disclosure")
        self._part(self.duplicates, "integrity.duplicate")
        for name in self.sheet.missing():
            self.sheet.unsure(name, "Not measured, because the file could not be read." if not ok else "Not measured, because an earlier measurement failed.")
        return self._conclude()

    def _part(self, fn: Callable[[], Any], *names: str) -> bool:
        """A part that breaks leaves its checks open, which sends the clip to a person. It never lets the clip through."""
        try:
            return fn() is not False
        except Exception as e:
            if not isinstance(e, (ff.MediaError, RuntimeError, OSError)):
                log.exception("QA part %s failed on clip %s", fn.__name__, self.clip.id)
            why = f"Could not be measured: {type(e).__name__}: {str(e)[:200]}"
            for n in names:
                if n not in self.sheet.checks:
                    self.sheet.unsure(n, why, fix=fix("rerender", "Render the clip again and repeat the check.") if n == "technical.decodes" else None)
            return False

    def _conclude(self) -> QAReport:
        order = {n: i for i, n in enumerate(self.cfg.limits.checks)}
        checks = sorted(self.sheet.checks.values(), key=lambda c: order[c.name])
        p = self.cfg.limits.score
        cost = {("warn", True): p.warn, ("warn", False): p.warn, ("fail", False): p.soft_fail, ("fail", True): p.hard_fail, ("skip", True): p.warn}
        score = max(0.0, 100.0 - sum(cost.get((c.status, c.hard), 0.0) for c in checks))
        bad = [c for c in checks if c.hard and c.status == "fail"]
        open_ = [c for c in checks if c.hard and c.status == "skip"]
        if self.drop or any(self.cfg.limits.checks[c.name].reject for c in bad):
            verdict = "reject"
        elif bad:
            verdict = "revise" if all(c.fix for c in bad) else "human_review"
        elif open_:
            verdict = "human_review"
        elif score < p.pass_at:
            verdict = "revise" if any(c.fix for c in checks if c.status in ("fail", "warn")) else "human_review"
        else:
            verdict = "pass"
        told = bad + open_ + [c for c in checks if not c.hard and c.status == "fail"]
        reasons = [f"{c.name}: {_plain(c)}" for c in told]
        if verdict != "pass" and not told:
            reasons = [f"score {score:.0f} is below {p.pass_at:.0f}: " + ", ".join(c.name for c in checks if c.status == "warn")]
        revision = 0
        if self.store:
            seen = self.store.list(QAReport, clip_id=self.clip.id)
            same = next((r for r in seen if r.render_sha256 == self.render.sha256), None)
            revision = same.revision if same else max((r.revision for r in seen), default=-1) + 1
        heard = f"; heard by {self.heard.engine}" if self.heard else ""
        return QAReport(clip_id=self.clip.id, render_sha256=self.render.sha256, checks=checks, score=round(score, 1), verdict=verdict, reasons=reasons, revision=revision,
                        scorer=f"clipfactory.qa {VERSION}, limits {self.cfg.limits.version}, deterministic{heard}" + (f"; doubts judged by {', '.join(dict.fromkeys(self.judges))}" if self.judges else ""))

    # -------------------------------------------------------------- the file
    def file(self) -> None | bool:
        s, path = self.sheet, Path(self.render.path)
        if not path.is_file():
            s.add("technical.same_file", "missing", f"There is no file at {path.name}.", status="fail", fix=fix("rerender", "Render the clip again."))
            return False
        same = sha256_file(path) == self.render.sha256
        s.add("technical.same_file", "same" if same else "different", "The file is the one the render reported." if same else "The file changed after it was rendered.",
              status="pass" if same else "fail", fix=fix("rerender", "Render the clip again; do not touch the file afterwards."))
        j = ff.ffprobe_json(path, ["-show_streams", "-show_format"])
        self.probe = j
        streams = j.get("streams", [])
        v = next((x for x in streams if x.get("codec_type") == "video"), None)
        a = next((x for x in streams if x.get("codec_type") == "audio"), None)
        if v is None or a is None:
            s.add("technical.decodes", "no picture" if v is None else "no sound", "The file lacks a stream.", status="fail", fix=fix("rerender", "Render the clip again."))
            return False
        self.video, self.audio = v, a
        want = s.limit("technical.format").more
        wrong = []
        for what, got, ok in (("codec", v.get("codec_name"), want["codec"]), ("profile", v.get("profile"), want["profile"]), ("pixels", v.get("pix_fmt"), want["pix_fmt"]),
                              ("sound codec", a.get("codec_name"), want["audio"]), ("sample rate", int(a.get("sample_rate") or 0), want["audio_rate"]), ("channels", a.get("channels"), want["channels"])):
            if got not in ok:
                wrong.append(f"{what} {got}")
        for k in ("color_space", "color_primaries", "color_transfer"):
            if v.get(k) != want["colour"]:
                wrong.append(f"{k.replace('color_', 'colour ')} {v.get(k, 'not stated')}")
        if v.get("color_range", "tv") != "tv":
            wrong.append("full range")
        if v.get("field_order", "progressive") not in ("progressive", "unknown"):
            wrong.append("interlaced")
        if not _index_first(path):
            wrong.append("the index is at the end of the file")
        s.add("technical.format", ", ".join(wrong) or f"{v.get('codec_name')} {v.get('profile')} {v.get('pix_fmt')}", "", status="fail" if wrong else "pass",
              fix=fix("rerender", "Encode again with the standard settings."))
        w, h, p = int(v["width"]), int(v["height"]), self.profile
        self.size = (w, h)
        s.add("technical.size", f"{w}x{h}", f"Profile {p.id}, {p.aspect}.", limit=f"{p.width}x{p.height}", status="pass" if (w, h) == (p.width, p.height) else "fail",
              fix=fix("rerender", f"Render at {p.width}x{p.height}.", width=p.width, height=p.height))
        n, _, d = str(v.get("avg_frame_rate", "0/1")).partition("/")
        fps = int(n) / max(1, int(d or 1))
        fair = fps <= p.max_fps + 0.01 and abs(fps - self.fps) < 0.05
        s.add("technical.fps", round(fps, 3), f"The plan has {self.fps:.3f}, the profile allows {p.max_fps:g}.", status=None if fair else "fail", fix=fix("rerender", "Render at the planned frame rate.", fps=self.fps))
        secs = float(v.get("duration") or j["format"]["duration"])
        long = secs > p.max_duration_s + 0.05
        s.add("technical.duration", round(secs, 3), f"Longest for {p.id}: {p.max_duration_s:g} s.", status="fail" if long else None,
              fix=fix("shorten", f"Cut to {p.max_duration_s:g} s or less.", max_s=p.max_duration_s) if long else fix("extend", "Pick a longer moment."))
        size = path.stat().st_size
        s.add("technical.file_size", round(size / 1e6, 1), "", fix=fix("rerender", "Encode with fewer bits.", max_mb=s.limit("technical.file_size").high[1]))   # type: ignore[index]
        s.add("technical.bitrate", round(size * 8 / max(secs, 0.1) / 1e6, 2), "", fix=fix("rerender", "Encode with fewer bits."))
        asecs = float(a.get("duration") or j["format"]["duration"])
        self.starts = (float(v.get("start_time") or 0), float(a.get("start_time") or 0))
        gap = 1000 * max(abs(secs - asecs), abs(secs - self.dur))
        s.add("technical.stream_lengths", round(gap, 1), f"Picture {secs:.2f} s, sound {asecs:.2f} s, plan {self.dur:.2f} s.", fix=fix("rerender", "Render again; a stream was cut short."))
        return None

    # -------------------------------------------------------------- measuring
    def hear(self) -> None:
        self.sound = sound.measure(self.render.path, float(self.sheet.limit("technical.long_silence").more["below_db"]), self.cfg.threads)
        if self.source.has_audio:
            self.match = sound.against_source(self.sound, self.plan, self.source, self.cfg.threads)

    def look(self) -> None:
        lim = self.cfg.limits
        plan = self.plan
        looks = overlay.plan_looks(plan, self.fps, self.tl.frames, lim.sampling.pages)
        overlay.draw(plan, self.style, self.profile, looks, threads=self.cfg.threads)
        self.boxes = self._lettering()
        keep = picture.choose_frames(plan, lim.sampling.source_frames)
        black = lim.checks["technical.black"].more
        try:
            self.pic = picture.watch(self.render.path, self.size, self.fps, plan, looks, keep, self.boxes, face_every_s=lim.sampling.face_every_s, black_luma=int(black["luma"]),
                                     black_share=float(black["share"]), face_cfg=self.cfg.faces, threads=self.cfg.threads)
        except ff.MediaError as e:
            self.sheet.add("technical.decodes", "damaged", f"Decoding stopped: {str(e)[:160]}", status="fail", fix=fix("rerender", "Render the clip again."))
            raise
        packets = int(self.video.get("nb_frames") or self.pic.frames)
        whole = self.pic.frames == packets and abs(self.pic.frames - self.tl.frames) <= 1
        self.sheet.add("technical.decodes", f"{self.pic.frames} frames", f"The plan has {self.tl.frames}.", limit="every frame", status="pass" if whole else "fail", fix=fix("rerender", "Render the clip again."))
        self.src = picture.compare_source(self.pic.kept, plan, self.source, self.boxes, self.style.framing.letterbox_y, threads=self.cfg.threads)

    def _lettering(self) -> list[tuple[float, float, int, int, int, int]]:
        """Generous boxes round everything drawn over the picture."""
        W, H, u = self.plan.out_width, self.plan.out_height, self.profile.unit
        out = []
        for pg in self.plan.captions:
            b = place(pg, self.style, self.profile, anchor_at(self.plan, self.style, pg))
            m = 46 * u
            out.append((pg.out_start, pg.out_end, b.x0 - m, b.y0 - m, b.x1 + m, b.y1 + m))
        for o in self.plan.overlays:
            b = o.box
            if o.style.get("design") in ("scrim_left", "chapter"):
                out.append((o.out_start, o.out_end, 0, b.y * H - 150 * u, W, (b.y + b.h) * H + 170 * u))
            else:
                m = 60 * u if o.kind == "text" else 6
                out.append((o.out_start, o.out_end, b.x * W - m, b.y * H - m, (b.x + b.w) * W + m, (b.y + b.h) * H + m))
        return [(a, b, max(0, int(x0)), max(0, int(y0)), min(W, int(x1)), min(H, int(y1))) for a, b, x0, y0, x1, y1 in out]

    # -------------------------------------------------------------- sound
    def levels(self) -> None:
        s, x = self.sheet, self.sound
        if x is None:
            raise RuntimeError("the sound could not be read")
        again = fix("rerender", "Render the sound again.", part="sound")
        target = self.profile.lufs
        silent = x.lufs is None
        if silent and not self.source.has_audio:
            s.none("technical.loudness", "the source has no sound")
        elif silent:
            s.add("technical.loudness", "silent", f"No sound above -69 LUFS; the target is {target:g}.", status="fail", fix=again)
        else:
            s.add("technical.loudness", round(abs(x.lufs - target), 2), f"{x.lufs:.1f} LUFS; the target is {target:g}.", fix=fix("set_loudness", f"Bring the clip to {target:g} LUFS.", lufs=target))
        if x.true_peak is None:
            s.none("technical.true_peak", "there is no sound")
        else:
            room = self.profile.true_peak - -1.0
            s.add("technical.true_peak", round(x.true_peak - room, 2), "" if not room else f"Measured {x.true_peak:.1f}; the profile's ceiling is {self.profile.true_peak:g}.",
                  fix=fix("set_loudness", "Limit the peaks lower.", true_peak=self.profile.true_peak))
        given = self.match.source_pile if self.match else 0.0
        if s.limit("technical.clipping").judge(x.pile) == "fail" and given > 0.8 * x.pile:
            s.add("technical.clipping", round(x.pile, 2), "The source is flattened in the same way.", status="warn")
        else:
            s.add("technical.clipping", round(x.pile, 2), "", fix=again)
        q = x.quiet
        loud_there = q and self.match and self.match.drop
        s.add("technical.long_silence", round(q[1] - q[0], 2) if q else 0.0, "The source is silent there too." if q and not loud_there else "", at=q if q and q[1] - q[0] > 1 else None,
              fix=fix("tighten", "Shorten the pause.", out_start=q[0], out_end=q[1]) if q else None)
        m = self.match
        if m is None:
            s.none("technical.dropouts", "the source has no sound to compare with")
            s.none("technical.audio_matches", "the source has no sound to compare with")
            return
        s.add("technical.dropouts", round(m.drop[1] - m.drop[0], 2) if m.drop else 0.0, f"{m.dropped_s:.2f} s in all." if m.drop else "", at=m.drop, fix=again)
        if m.pieces:
            s.add("technical.audio_matches", round(m.found / m.pieces, 2), f"{m.found} of {m.pieces} pieces were found where the plan puts them, or up to 0.6 s away.", fix=again)
        else:
            s.none("technical.audio_matches", "no piece is long and loud enough to compare")

    def sync(self) -> None:
        a = self.match.offset_ms if self.match else None
        p = self.src.offset_ms() if self.src else None
        start = 1000 * (self.starts[1] - self.starts[0])
        if a is None:
            if self.match is None or not self.match.pieces:
                self.sheet.none("technical.av_sync", "there is no sound to compare")
            else:
                self.sheet.unsure("technical.av_sync", "The sound was not recognised in the source, so its place cannot be told.", fix=fix("rerender", "Render the clip again."))
            return
        # The sound is already read on the container's clock; the picture is counted in frames and needs its start added.
        off = a + (p or 0.0) - 1000 * self.starts[0]
        how = f"Sound {a:+.0f} ms, picture {-(p or 0) + 1000 * self.starts[0]:+.0f} ms against the plan" if p is not None else f"Sound {a:+.0f} ms against the plan; too little moves in the picture to time it"
        self.sheet.add("technical.av_sync", round(off, 1), f"{how}. The streams start {start:+.0f} ms apart. Plus means the sound is late.",
                       fix=fix("shift_audio", "Move the sound back into step.", by_ms=round(-off)))

    # -------------------------------------------------------------- picture
    def frames(self) -> None:
        s, x, fps = self.sheet, self.pic, self.fps
        if x is None:
            raise RuntimeError("the picture could not be read")
        again = fix("rerender", "Render the picture again.", part="picture")
        gap = picture.longest_true(x.black)
        s.add("technical.black", round((gap[1] - gap[0]) / fps, 3) if gap else 0.0, "", at=(gap[0] / fps, gap[1] / fps) if gap else None, fix=again)
        # A picture that stands still is only a fault when the source moves there.
        eps = float(s.limit("technical.frozen").more["change"])
        worst: tuple[int, int] | None = None
        for a, b in sorted(picture.still_runs(x.change, eps, round(0.4 * fps)), key=lambda r: r[0] - r[1])[:4]:
            if self._source_moves(a, b) and (worst is None or b - a > worst[1] - worst[0]):
                worst = (a, b)
        s.add("technical.frozen", round((worst[1] - worst[0]) / fps, 2) if worst else 0.0, "", at=(worst[0] / fps, worst[1] / fps) if worst else None, fix=again)
        c = np.array(x.change[1:])
        once = (c[1:-1] <= 1) & (c[:-2] > 3) & (c[2:] > 3) if len(c) > 3 else np.zeros(0, bool)
        moving = int(np.count_nonzero(c > 3)) + int(once.sum())
        share = 100.0 * float(once.sum()) / moving if moving > 2 * fps else 0.0
        if share > s.limit("technical.repeated_frames").high[0] and self._source_repeats():   # type: ignore[index]
            s.add("technical.repeated_frames", round(share, 1), "The source repeats frames in the same way.", status="pass")
        else:
            s.add("technical.repeated_frames", round(share, 1), "", fix=fix("rerender", "Render at the frame rate of the source."))
        ms = self.src.moments if self.src else []
        if not ms:
            s.unsure("technical.picture_matches", "No moment could be compared with the source.")
            s.none("technical.sharpness", "nothing to compare")
        else:
            low = min(ms, key=lambda m: m.likeness)
            s.add("technical.picture_matches", round(float(np.median([m.likeness for m in ms])) if low.likeness > 0.6 else low.likeness, 3), f"{len(ms)} moments compared; the least alike has {low.likeness:.2f}.",
                  at=(low.frame / fps, low.frame / fps + 0.1) if low.likeness < 0.8 else None, fix=again)
            fine = [m for m in ms if m.detail is not None and m.likeness > 0.6]
            if fine:
                s.add("technical.sharpness", round(float(np.median([m.detail for m in fine])), 3), f"{len(fine)} moments.", fix=fix("rerender", "Encode with more bits or a slower preset.", quality="higher"))
            else:
                s.none("technical.sharpness", "the picture has no fine detail to lose")
        up, at = 0.0, 0.0
        for sp in self.plan.layouts:
            for p in sp.panels:
                for k in p.keys:
                    area = picture.picture_px(p, k.box, self.source, self.plan.out_width, self.plan.out_height, self.style.framing.letterbox_y)
                    if (v := area[3] / (k.box.h * self.source.height)) > up:
                        up, at = v, max(k.out_t, sp.out_start)
        s.add("technical.upscale", round(up, 2), "The largest enlargement of the source.", at=(at, at + 1.0), fix=fix("reframe", "Use a wider crop or a layout that shows less of this window.", out_t=at))

    def _source_moves(self, a: int, b: int) -> bool:
        """Is there movement in the source, inside the planned crop, during a still stretch of the clip?"""
        t0, t1 = self.tl.to_src((a + 1) / self.fps), self.tl.to_src((b - 1) / self.fps)
        if t1 - t0 < 0.1:
            return False
        w = 640
        h = round(self.source.height * w / self.source.width / 2) * 2
        prev, moved, n = None, 0, 0
        panels = [(p, crop_at(p.keys, (a + b) / 2 / self.fps)) for p in picture.layout_at(self.plan, (a + b) / 2 / self.fps).panels]
        for _, f in ff.video_frames(self.source.path, width=w, height=h, fps=10, start_s=t0, duration_s=min(4.0, t1 - t0), threads=self.cfg.threads):
            small = np.hstack([cv2.resize(picture.take_crop(f[:h], c, 128, 128), (64, 64), interpolation=cv2.INTER_AREA) for _, c in panels])
            if prev is not None:
                n += 1
                moved += float(cv2.absdiff(small, prev).max()) > 6
            prev = small
        return n > 0 and moved >= 0.3 * n

    def _source_repeats(self) -> bool:
        t0 = self.tl.pieces[0].src0
        prev, still, n = None, 0, 0
        for _, f in ff.video_frames(self.source.path, width=320, height=180, fps=self.fps, start_s=t0, duration_s=min(4.0, self.tl.pieces[0].src1 - t0), threads=self.cfg.threads):
            if prev is not None:
                n += 1
                still += float(cv2.absdiff(f[:180], prev).max()) <= 1
            prev = f[:180].copy()
        return n > 0 and still > 0.04 * n

    # -------------------------------------------------------------- captions
    def caption_words(self) -> None:
        s = self.sheet
        words = speech.shown_words(self.plan)
        if not words:
            if not self.told.kept:
                for n in ("captions.text", "captions.timing", "captions.drift"):
                    s.none(n, "nobody speaks and nothing is captioned")
                return
            s.add("captions.text", "none", "The clip has speech and no captions.", status="fail", fix=fix("recaption", "Add captions."))
            s.none("captions.timing", "there are no captions")
            s.none("captions.drift", "there are no captions")
            return
        heard, engine = speech.listen(self.render.path, self.cfg.asr, self.engine)
        got = self.heard = speech.compare([(w, t) for w, t, _ in words], heard, engine)
        rule = s.limit("captions.text").more
        pages = [r for r in speech.page_errors(self.plan, got) if r[2] >= rule["page_words"] and r[1] >= rule["page_wrong"] * r[2]]
        note = f"{got.errors} of {got.shown} words differ from what {engine} hears."
        far = [d for d in got.differences if not d.near and (d.shown or d.heard)]
        if far:
            note += " " + "; ".join(f"shown \"{d.shown}\", heard \"{d.heard}\"" for d in sorted(far, key=lambda d: -d.count)[:4]) + "."
        if self.transcript.engine == engine:
            note += " The same engine wrote the captions, so a word it always mishears is not caught here."
        state = s.limit("captions.text").judge(got.rate)
        at = None
        if pages:
            i, n, size, sure = max(pages, key=lambda r: r[1])
            pg = self.plan.captions[i]
            at = (pg.out_start, pg.out_end)
            state = "fail" if state == "fail" or sure is None or sure >= 0.5 else "skip"
        elif far:
            i = words[min(max(far, key=lambda d: d.count).first, len(words) - 1)][2]
            at = (self.plan.captions[i].out_start, self.plan.captions[i].out_end)
        s.add("captions.text", round(got.rate, 3), note, status=state, at=at, fix=fix("recaption", "Transcribe this part again and rebuild the captions.", out_start=at[0] if at else None, out_end=at[1] if at else None))
        off, drift = got.offset(), got.drift()
        if off is None:
            s.unsure("captions.timing", f"Only {len(got.offsets)} caption words were heard, too few to time them.")
            s.none("captions.drift", "too few words to see a drift")
            return
        s.add("captions.timing", round(1000 * abs(off), 0), f"Captions are {abs(1000 * off):.0f} ms {'late' if off > 0 else 'early'}, over {len(got.offsets)} words.",
              fix=fix("shift_captions", "Move all captions.", by_ms=round(-1000 * off)))
        if drift is None:
            s.none("captions.drift", "the clip is too short to see a drift")
        else:
            s.add("captions.drift", round(1000 * abs(drift), 0), "", fix=fix("recaption", "Rebuild the captions from the finished cuts."))

    def caption_pixels(self) -> None:
        s, x = self.sheet, self.pic
        if x is None:
            raise RuntimeError("the picture could not be read")
        W, H, safe = self.plan.out_width, self.plan.out_height, self.profile.safe
        if not self.plan.captions:
            for n in ("captions.burned", "captions.speed"):
                s.none(n, "there are no captions")
        else:
            cap = [f for f in x.letters if f.group == "caption"]
            miss = [f for f in cap if f.present < 0.72]
            seen = 1 - len(miss) / max(1, len(cap))
            first = min(miss, key=lambda f: f.frame) if miss else None
            where = {w: sum(f.when == w for f in miss) for w in ("early", "middle", "late")}
            hint = " Mostly at page edges, so the pages change at another time than planned." if miss and where["middle"] == 0 and len(miss) > 2 else ""
            s.add("captions.burned", round(seen, 3), f"{len(cap)} looks at {len({f.page for f in cap})} pages.{hint}", at=self._page(first.page) if first else None, fix=fix("rerender", "Burn the captions in again."))
            speeds = []
            for i, pg in enumerate(self.plan.captions):
                ws = [display(w.text, self.style) for ln in pg.lines for w in ln]
                if len(ws) > 1:
                    speeds.append(((sum(map(len, ws)) + len(ws) - 1) / max(pg.out_end - pg.out_start, 0.04), i))
            if speeds:
                v = float(np.percentile([a for a, _ in speeds], 95))
                s.add("captions.speed", round(v, 1), f"Fastest page: {max(speeds)[0]:.0f}.", at=self._page(max(speeds)[1]), fix=fix("recaption", "Give fast pages more time or fewer words.", max_cps=24))
            else:
                s.none("captions.speed", "every page has one word")
        there = [f for f in x.letters if f.present >= 0.6]
        rows = [(r, f, w) for f in there for w, r in f.contrast.items() if f.group != "label" and (f.when == "late" or f.group == "title")]
        if rows:
            r, f, w = min(rows, key=lambda z: z[0])
            words = [q.text for ln in self.plan.captions[f.page].lines for q in ln] if f.group == "caption" and f.page is not None else []
            s.add("captions.contrast", round(r, 2), f"Weakest: {('the word ' + repr(words[w])) if 0 <= w < len(words) else 'the ' + f.group}. Middle value {np.median([z[0] for z in rows]):.1f}.",
                  at=(f.frame / self.fps - 0.1, f.frame / self.fps + 0.1), fix=fix("restyle", "Put a darker bed or a stronger edge behind the letters.", out_t=f.frame / self.fps))
        else:
            s.none("captions.contrast", "there is no lettering")
        if there:
            def out_by(f: picture.LetterFacts) -> float:
                a, b, c, d = f.box
                return max(safe.left - a, c - (W - safe.right), safe.top - b, d - (H - safe.bottom), 0)
            f = max(there, key=out_by)
            s.add("captions.safe_area", round(float(out_by(f)), 0), f"Free area of {self.profile.id}: {safe.left}-{W - safe.right} by {safe.top}-{H - safe.bottom}.",
                  at=(f.frame / self.fps, f.frame / self.fps + 0.1) if out_by(f) > 2 else None, fix=fix("move_text", "Move the lettering into the free area.", group=f.group))
        else:
            s.none("captions.safe_area", "there is no lettering")
        self._over_face(there)

    def _page(self, i: int | None) -> tuple[float, float] | None:
        return None if i is None else (self.plan.captions[i].out_start, self.plan.captions[i].out_end)

    def _over_face(self, there: Sequence[picture.LetterFacts]) -> None:
        s, x = self.sheet, self.pic
        assert x is not None
        W, H, u = self.plan.out_width, self.plan.out_height, self.profile.unit
        worst: tuple[float, picture.LetterFacts] | None = None
        any_face = False
        for f in there:
            t = f.frame / self.fps
            span = picture.layout_at(self.plan, t)
            faces = [Box(x=max(0, q.x) / W, y=max(0, q.y) / H, w=q.w / W, h=q.h / H) for g, qs in x.faces if abs(g - f.frame) <= 0.35 * self.fps and span.out_start <= g / self.fps < span.out_end
                     for q in qs if q.conf >= 0.7]
            # Letters over a face can hide it from the detector, so the source's own faces are added where the plan puts them.
            faces += faces_on_screen([span], self.analysis, self.tl, max(span.out_start, t - 0.1), min(span.out_end, t + 0.1))
            any_face |= bool(faces)
            x0, y0, x1, y1 = f.box
            grade = 1.0
            hook = next((o for o in self.plan.overlays if f.group == "title" and o.style.get("design") in ("scrim_left", "chapter") and o.out_start <= t < o.out_end), None)
            cover = max((face_cover(y0 / H, y1 / H, x0 / W, x1 / W, q) for q in faces if q.h > 0.05), default=0.0)
            if hook:                                     # its dark bed runs across the whole frame and hides three quarters of the light
                grade = 0.75
                cover = max(cover, grade * max((face_cover(hook.box.y - 40 * u / H, hook.box.y + hook.box.h + 40 * u / H, 0, 1, q) for q in faces if q.h > 0.05), default=0.0))
            if worst is None or cover > worst[0]:
                worst = (cover, f)
        if not worst or not any_face:
            s.none("captions.over_face", "no lettering and face are up together")
            return
        v, f = worst
        s.add("captions.over_face", round(v, 2), f"By the {f.group}.", at=(f.frame / self.fps, f.frame / self.fps + 0.1), fix=fix("move_text", "Move the lettering off the face.", group=f.group, out_t=f.frame / self.fps))

    # -------------------------------------------------------------- framing
    def _talker(self, src_t: float) -> Track | None:
        """The face of whoever is talking at a source time, if it is on camera and large enough."""
        low = float(self.sheet.limit("framing.speaker_visible").more["min_face"])
        now = [w for w in self.told.words[max(0, self._near(src_t) - 3):self._near(src_t) + 3] if w.start - 0.05 <= src_t <= w.end + 0.15]
        names = {w.speaker for w in now if w.speaker}
        faces = [t for t in self.analysis.tracks if t.kind == "face" and self._same_shot(t, src_t) and (b := box_at(t, src_t)) and b.h >= low]
        if not now:
            return None
        named = [t for t in faces if t.speaker in names] if names else []
        if named:
            return max(named, key=lambda t: box_at(t, src_t).h)   # type: ignore[union-attr]
        if names and any(t.speaker for t in self.analysis.tracks):
            return None                                  # a voice whose face is known, and not here
        moving = [(p.speaking, t) for t in faces for p in t.points if abs(p.t - src_t) < 0.4 and (p.speaking or 0) > 0.6]
        return max(moving, key=lambda m: m[0])[1] if moving else None

    def _same_shot(self, track: Track, src_t: float) -> bool:
        """A track says nothing about the time after a camera cut, however close."""
        near = [p.t for p in track.points if abs(p.t - src_t) <= 1.0]
        before, after = max((t for t in near if t <= src_t), default=None), min((t for t in near if t >= src_t), default=None)
        a, b = before if before is not None else src_t, after if after is not None else src_t
        return (before is not None or after is not None) and not any(a + 0.01 < c <= b + 0.01 for c in self.analysis.camera_cuts)

    def _near(self, src_t: float) -> int:
        import bisect
        if not hasattr(self, "_starts"):
            self._starts = [w.start for w in self.told.words]
        return bisect.bisect_right(self._starts, src_t)

    def framing(self) -> None:
        s, x = self.sheet, self.pic
        if x is None:
            raise RuntimeError("the picture could not be read")
        W, H, step = self.plan.out_width, self.plan.out_height, 0.25
        cut_at = float(s.limit("framing.face_cut").more["cut"])
        talk, hidden, cut = [], [], []
        for k in range(int(self.dur / step)):
            t = (k + 0.5) * step
            src_t = self.tl.to_src(t)
            face = self._talker(src_t)
            if face is None:
                continue
            box = box_at(face, src_t)
            assert box is not None
            talk.append(t)
            shares = []
            for p in picture.layout_at(self.plan, t).panels:
                crop = crop_at(p.keys, t)
                area = picture.picture_px(p, crop, self.source, W, H, self.style.framing.letterbox_y)
                shares.append((picture.inside(picture.project(box, crop, area), area), p.role != "content"))
            best = max(shares, key=lambda q: (q[0] * (1.0 if q[1] else 0.99)))
            if best[0] < 0.5:
                hidden.append(t)
            if 0.1 < best[0] < 1 - cut_at:
                cut.append(t)
        cut += self._detected_cuts(cut_at)
        agree = s.checks.get("technical.picture_matches")
        trusted = agree is not None and agree.status in ("pass", "warn")
        move = lambda ts: fix("reframe", "Move the crop so that the speaker is whole and in the picture.", out_start=min(ts), out_end=max(ts))   # noqa: E731
        if not talk:
            s.none("framing.speaker_visible", "nobody who talks is on camera")
        elif not trusted:
            s.unsure("framing.speaker_visible", "The picture does not match the plan, so where the face should be is not known.")
        else:
            v = len(hidden) / len(talk)
            blind = x.faces_skipped is None and v <= s.limit("framing.speaker_visible").high[1] and not any(q.conf > 0.6 for _, fs in x.faces for q in fs)   # type: ignore[index]
            if blind:
                self._ask_frames("framing.speaker_visible", "Is a person's face visible in the picture?", talk, round(v, 2), "The plan puts a face in the picture, but the face detector finds none on the finished frames.")
            else:
                s.add("framing.speaker_visible", round(v, 3), f"{len(talk) * step:.0f} s of on-camera speech.", at=(min(hidden), max(hidden) + step) if hidden else None, fix=move(hidden) if hidden else None)
        ts = sorted(set(cut))
        s.add("framing.face_cut", round(len(ts) * step, 2), "", at=(ts[0], ts[-1] + step) if ts else None, fix=move(ts) if ts else None)
        self._headroom()
        self._content()
        limit = s.limit("framing.jitter").high[0]            # type: ignore[index]
        v, at = 0.0, 0.0
        spans = [(a, b) for _, a, b in picture.shaky_seconds(x.shake, self.fps, limit)[:2]] + picture.moving_seconds(x.shake, self.plan, self.fps)
        for a, b in spans:
            own = picture.own_shake(self.render.path, x.shake, a, b, self.plan, self.source, self.style.framing.letterbox_y, self.cfg.threads)
            if own > v:
                v, at = own, x.shake[a][0] / self.fps
        s.add("framing.jitter", round(v, 2), f"{len(x.shake)} steps measured.", at=(at, at + 1.0) if v > limit else None, fix=fix("rerender", "Render the camera move with sub-pixel steps, or hold the crop still.", out_t=at))

    def _detected_cuts(self, cut_at: float) -> list[float]:
        """Faces the detector itself sees running over a panel edge, whoever they belong to."""
        out = []
        for f, faces in self.pic.faces if self.pic else ():
            t = f / self.fps
            for p in picture.layout_at(self.plan, t).panels:
                if p.role == "content":
                    continue
                area = picture.picture_px(p, crop_at(p.keys, t), self.source, self.plan.out_width, self.plan.out_height, self.style.framing.letterbox_y)
                for q in faces:
                    middle = area[0] <= q.x + q.w / 2 < area[0] + area[2] and area[1] <= q.y + q.h / 2 < area[1] + area[3]
                    if q.conf > 0.7 and q.h > 0.12 * area[3] and middle and picture.inside((q.x, q.y, q.x + q.w, q.y + q.h), area) < 1 - cut_at:
                        out.append((int(t / 0.25) + 0.5) * 0.25)
        return out

    def _headroom(self) -> None:
        s, more = self.sheet, self.sheet.limit("framing.headroom").more
        looks, bad = 0, []
        for f, faces in self.pic.faces if self.pic else ():
            t = f / self.fps
            for p in picture.layout_at(self.plan, t).panels:
                if p.role not in ("speaker", "facecam"):
                    continue
                x0, y0, w, h = picture.panel_px(p, self.plan.out_width, self.plan.out_height)
                own = [q for q in faces if q.conf > 0.7 and x0 <= q.x + q.w / 2 < x0 + w and y0 <= q.y + q.h / 2 < y0 + h and q.h > 0.1 * h]
                if own:
                    q = max(own, key=lambda q: q.h)
                    looks += 1
                    if (q.y - y0) / h < more["top"] or (q.eyes_y - y0) / h > more["eyes_low"]:
                        bad.append(t)
        if not looks:
            s.none("framing.headroom", "no close view of a speaker")
        else:
            s.add("framing.headroom", round(len(bad) / looks, 2), f"{looks} looks.", at=(min(bad), max(bad)) if bad else None, fix=fix("reframe", "Put the eyes about a third of the way down.", out_start=min(bad), out_end=max(bad)) if bad else None)

    def _content(self) -> None:
        """Is a shared screen whole, and do our letters stay off its own?"""
        s, rows, under = self.sheet, [], []
        seen = [r.is_game for r in self.analysis.regions if r.kind in ("screen", "content") and r.is_game is not None]
        game = all(seen) if seen else "gam" in (self.source.niche or "").lower()       # an older analysis could take a game for a screen
        for sp in self.plan.layouts if not game else ():
            t = (sp.out_start + sp.out_end) / 2
            src_t = self.tl.to_src(t)
            r = self.analysis.region("screen", src_t - 0.2, src_t + 0.2)
            if r is None:
                continue
            shown = []
            for p in sp.panels:
                c = crop_at(p.keys, t)
                over = max(0.0, min(c.x + c.w, r.box.x + r.box.w) - max(c.x, r.box.x)) * max(0.0, min(c.y + c.h, r.box.y + r.box.h) - max(c.y, r.box.y))
                if p.role not in ("speaker", "facecam") and over >= 0.35 * r.box.w * r.box.h:
                    shown.append((c, picture.picture_px(p, c, self.source, self.plan.out_width, self.plan.out_height, self.style.framing.letterbox_y)))
            if not shown:
                continue                                 # a close view of a person, not of the screen
            looks = [f for f in (self.pic.letters if self.pic else ()) if f.group == "caption" and f.when == "late" and f.present >= 0.6 and sp.out_start <= f.frame / self.fps < sp.out_end]
            looks = looks[:: max(1, -(-len(looks) // 5))]
            for at, f in [(t, None), *((f.frame / self.fps, f) for f in looks)]:
                ink = picture.screen_ink(self.source, r.box, self.tl.to_src(at), self.cfg.threads)
                if ink is None:
                    continue
                for c, area in shown:
                    if f is not None:
                        under.append((picture.ink_under(ink, c, area, f.box), f))
                    elif (v := picture.ink_outside(ink, c)) is not None:
                        rows.append((v, sp))
        why = "a game may lose its edges" if game else "no shared screen is shown"
        if rows:
            v, sp = max(rows, key=lambda q: q[0])
            s.add("framing.content_cut", round(v, 3), "", at=(sp.out_start, sp.out_end), fix=fix("reframe", "Show the whole screen, for example with classroom_cards.", out_start=sp.out_start, out_end=sp.out_end, content_fit="contain"))
        else:
            s.none("framing.content_cut", why)
        if under:
            v = float(np.median([q[0] for q in under]))
            f = max(under, key=lambda q: q[0])[1]
            s.add("captions.over_text", round(v, 3), f"{len(under)} pages looked at.", at=(f.frame / self.fps - 0.1, f.frame / self.fps + 0.1), fix=fix("move_text", "Move the captions off the screen's own lettering.", group="caption", out_t=f.frame / self.fps))
        else:
            s.none("captions.over_text", why)

    # -------------------------------------------------------------- narrative
    def narrative(self) -> None:
        s, told = self.sheet, self.told
        if not told.kept:
            for n in s.missing():
                if n.startswith("narrative."):
                    s.none(n, "the source transcript has no words here")
            return
        deep = story.deepest_cut(self.plan, told)
        first, last = self.plan.cuts[0], self.plan.cuts[-1]
        if deep:
            ms, t, w = deep
            out_t = self.tl.to_out(t) or 0.0
            edge = {"start_s": w.start - 0.12} if abs(t - first.start) < 0.02 else {"end_s": w.end + 0.3} if abs(t - last.end) < 0.02 else {"cut_at_s": w.end if t - w.start > w.end - t else w.start}
            s.add("narrative.word_edges", round(ms), f"Cuts into \"{w.text}\".", at=(max(0, out_t - 0.2), out_t + 0.2), fix=fix("rebound", "Move the edit point into the pause beside the word.", **edge))
        else:
            s.add("narrative.word_edges", 0, "")
        got = story.start(told)
        self._say("narrative.start", got, at=(0, 1), fix=fix("rebound", "Start where the sentence starts.", start_s=got.to))
        got = story.end(told)
        self._say("narrative.end", got, at=(max(0, self.dur - 1), self.dur), fix=fix("rebound", "Let the speaker finish.", end_s=got.to))
        got = story.opening(told, self.candidate)
        b = told.sentence_start(max(0, told.first - 1))
        self._say("narrative.opening", got, at=(0, 3), fix=fix("rebound", "Start one sentence earlier, or say in the title who or what is meant.", start_s=max(0.0, told.words[b].start - 0.12)), judge="opening")
        got = story.payoff(told, self.plan, self.candidate)
        self._say("narrative.payoff", got, at=(max(0, self.dur - 3), self.dur), fix=fix("rebound", "Run on to the answer.", end_s=got.to), judge="payoff")
        got = story.removed(told)
        self._say("narrative.removed_words", got, fix=fix("keep_words", "Put the removed words back.", src_start=got.at[0] if got.at else None, src_end=got.at[1] if got.at else None), judge="context")
        more = s.limit("narrative.context").more
        got = story.context(told, more["before_s"], more["after_s"])
        self._say("narrative.context", got, at=(max(0, self.dur - 1), self.dur),
                  fix=fix("rebound", "Include the correction, or drop the moment.", end_s=got.to) if got.to else fix("rebound", "Start earlier, where it is said whose words these are, or drop the moment.", start_s=got.at[0] if got.at else None), judge="context")

    def _say(self, name: str, got: story.Finding, *, at: tuple[float, float] | None = None, fix: Fix | None = None, judge: str | None = None) -> None:
        quote = f" \"{_short(got.quote)}\"" if got.quote and got.state != "ok" else ""
        text = f"{got.why[0].upper()}{got.why[1:]}.{quote}"
        if got.state != "doubt":
            self.sheet.add(name, None, text, status={"ok": "pass", "warn": "warn", "fail": "fail"}[got.state], at=at if got.state != "ok" else None, fix=fix)   # type: ignore[arg-type]
            return
        said = self._judge() if judge else None
        if said is None:
            self.sheet.unsure(name, f"{text} A person has to decide.", at=at, fix=fix)
            return
        j, model = said
        bad = {"opening": not j.complete, "payoff": j.payoff <= 4, "context": j.misleading_without_context}[judge or "context"]
        self.sheet.add(name, None, f"{text} {model} was asked and sees {'a problem' if bad else 'none'}: {_short(j.reason, 160)}", status="fail" if bad else "pass", at=at, fix=fix)

    def _judge(self) -> tuple[Any, str] | None:
        """One question to the judging model for all doubts of a clip. No answer leaves the doubt standing."""
        if self.llm is None:
            return None
        if self._judged is None:
            self._judged = False
            pre, post = story.around(self.told, 30, 30)
            join = lambda idx: " ".join(self.told.words[i].text for i in idx)  # noqa: E731
            try:
                answer, usage = self.llm.complete("judge_moment", {"transcript": self.told.clip_text(), "context_before": join(pre), "context_after": join(post)})
                if not usage.model_mismatch:
                    self._judged = (answer, usage.model)
                    self.judges.append(usage.model)
            except (NoProvider, TaskInputError, KeyError) as e:
                log.info("no judge for clip %s: %s", self.clip.id, e)
        return self._judged or None

    def _ask_frames(self, name: str, question: str, times: Sequence[float], value: float, why: str) -> None:
        if self.llm is not None:
            ts = [times[round(i * (len(times) - 1) / 2)] for i in range(3)]
            try:
                images = [cv2.imencode(".jpg", g)[1].tobytes() for g in grab(self.render.path, ts, 540)]
                a, usage = self.llm.complete("qc_frames", {"question": question, "facts": {"times_s": [round(t, 2) for t in ts]}}, images)
                if a.answer != "cannot_tell" and not usage.model_mismatch:
                    self.judges.append(usage.model)
                    self.sheet.add(name, value, f"{why} {usage.model}: {_short(a.evidence, 160)}", status="pass" if a.answer == "ok" else "fail", fix=fix("reframe", "Move the crop to the speaker."))
                    return
            except (NoProvider, TaskInputError, KeyError, RuntimeError) as e:
                log.info("no look at frames for clip %s: %s", self.clip.id, e)
        self.sheet.unsure(name, f"{why} A person has to look.", value=value, at=(times[0], times[-1]))

    # -------------------------------------------------------------- integrity
    def records(self) -> None:
        s, c = self.sheet, self.candidate
        if self.use is None or self.use.source_id != self.source.id:
            s.add("integrity.rights", "none", "No permission is attached to this use of the source.", status="fail", fix=fix("attach_permission", "Record the permission that covers this file.", who="operator"))
        elif self.store is None:
            s.unsure("integrity.rights", "There was no record store to ask, so the permission was not checked.")
        else:
            platform = canonical(self.profile.platform)
            ruling, steps, self.campaign = integrity.ask_rights(self.use, self.source, self.clip, self.store, platform, self.cfg.rules_dir)
            why = " ".join(ruling.decision.reasons)[:400]
            todo = "; ".join(f"{x.do} ({x.who})" for x in steps)[:300]
            if ruling.decision.outcome == "allow":
                s.add("integrity.rights", "allowed", why, status="pass")
            elif any(x.dead_end or x.who == "rights_holder" for x in steps):
                self.drop = True
                s.add("integrity.rights", "blocked", why, status="fail", fix=fix("drop", todo))
            else:
                s.unsure("integrity.rights", why, value="blocked" if ruling.decision.outcome == "block" else "a person decides", fix=fix("ask_operator", todo))
        if c is None:
            s.none("integrity.flags", "the chosen moment is not on record")
        elif c.vetoes:
            self.drop = True
            s.add("integrity.flags", ", ".join(c.vetoes), "The moment was ruled out when it was chosen.", status="fail", fix=fix("drop", "Choose another moment."))
        elif c.risk_flags:
            s.unsure("integrity.flags", "Flagged when the moment was chosen. A person has to watch it.", value=", ".join(c.risk_flags))
        else:
            s.add("integrity.flags", "none", "", status="pass")
        packages = self.store.list(PublishPackage, clip_id=self.clip.id) if self.store else []
        camp = self.campaign
        if camp is None and self.use is not None and self.use.campaign_id:
            s.unsure("integrity.forbidden_topics", f"Campaign {self.use.campaign_id} is not on record, so its rules are not known.")
            s.unsure("integrity.campaign", f"Campaign {self.use.campaign_id} is not on record, so its rules are not known.")
            return
        if camp is None:
            s.none("integrity.forbidden_topics", "the clip belongs to no campaign")
            s.none("integrity.campaign", "the clip belongs to no campaign")
            return
        text = "\n".join([self.told.clip_text(), " ".join(h.text for h in self.heard.heard) if self.heard else "", *(o.text or "" for o in self.plan.overlays), (c.title or "") if c else "",
                          *(f"{p.title} {p.description} {' '.join(p.hashtags)}" for p in packages)])
        hits = story.topic_hits(camp.forbidden_topics, text)
        s.add("integrity.forbidden_topics", ", ".join(t for t, _ in hits) or "none", f"\"{hits[0][1]}\"" if hits else f"{len(camp.forbidden_topics)} topics looked for.", status="fail" if hits else "pass",
              limit=", ".join(camp.forbidden_topics) or "none listed", fix=fix("drop", "Choose another moment."))
        wrong, todo, args = [], [], {}
        if camp.min_duration_s and self.dur < camp.min_duration_s - 0.05:
            wrong.append(f"{self.dur:.1f} s is shorter than {camp.min_duration_s:g} s")
            args["min_s"] = camp.min_duration_s
        if camp.max_duration_s and self.dur > camp.max_duration_s + 0.05:
            wrong.append(f"{self.dur:.1f} s is longer than {camp.max_duration_s:g} s")
            args["max_s"] = camp.max_duration_s
        need = [*camp.required_hashtags, *camp.required_mentions]
        for p in packages:
            have = " ".join([p.title, p.description, *(f"#{h.lstrip('#')}" for h in p.hashtags)]).lower()
            tags = {w.lstrip("#@") for w in have.split()}
            lost = [n for n in need if n.lower().lstrip("#@") not in tags]
            if lost:
                wrong.append(f"the {p.platform} post lacks {', '.join(lost)}")
                args["add"] = lost
        if need and not packages:
            todo.append(f"{', '.join(need)} will be asked for when the post is written")
        s.add("integrity.campaign", "; ".join(wrong) or "met", ". ".join(todo), status="fail" if wrong else "pass", limit=f"{camp.min_duration_s or 0:g}-{camp.max_duration_s or 0:g} s" if camp.max_duration_s else None,
              fix=fix("meet_campaign", "Change the length or the post text to fit the campaign.", **args))

    def disclosure(self) -> None:
        s, more = self.sheet, self.sheet.limit("integrity.disclosure").more
        due = self.use is not None and (self.use.campaign_id or self.use.disclosure)
        if not due:
            s.none("integrity.disclosure", "nobody pays for this clip")
            return
        want = (self.use.disclosure if self.use else None) or DISCLOSURE
        add = fix("add_disclosure", "Show the label from the first second.", text=want)
        need = min(3.0, self.dur)
        shown = [o for o in self.plan.overlays if o.kind == "disclosure" and " ".join(want.lower().split()) in " ".join((o.text or "").lower().split())]
        if not shown:
            s.add("integrity.disclosure", 0.0, f"\"{want}\" is required and is not in the picture.", status="fail", fix=add)
            return
        if self.pic is None:
            s.unsure("integrity.disclosure", "The picture could not be read.")
            return
        rows = sorted((f for f in self.pic.letters if f.group == "label"), key=lambda f: f.frame)
        good = [f for f in rows if f.present >= 0.72 and max(f.contrast.values(), default=0) >= more["contrast"]]
        secs = sum(o.out_end - o.out_start for o in shown) * len(good) / max(1, len(rows))
        late = not good or good[0].frame / self.fps > max(more["start_by"], (rows[0].frame / self.fps + 0.1) if shown[0].out_start < more["start_by"] else 0)
        x0, y0, x1, y1 = rows[0].box if rows else (0, 0, 0, 0)
        s.add("integrity.disclosure", round(secs, 1), f"\"{want}\" was readable in {len(good)} of {len(rows)} looks, {y1 - y0} px high." + (" It comes too late." if late and good else ""),
              limit=f"at least {need:g} s, from the start", status="fail" if secs < need - 0.05 or late else "pass", fix=add)

    def duplicates(self) -> None:
        s = self.sheet
        if self.sound is None or self.pic is None:
            raise RuntimeError("the file could not be fingerprinted")
        work = self.cfg.asr.work_dir
        pcm = Pcm.from_array(self.sound.mono, _scratch(work, self.render.sha256))
        mine = integrity.Prints(audio_fingerprint(pcm), self.pic.video_hash, self.sound.seconds)
        pcm.path.unlink(missing_ok=True)
        integrity.save_prints(work, self.render.sha256, mine)
        if self.store is None:
            s.unsure("integrity.duplicate", "There was no record store, so earlier clips were not compared.")
            return
        others, lost = [], 0
        for clip, r in integrity.earlier_clips(self.store, self.clip, self.plan.profile):
            p = mine if r is not None and r.sha256 == self.render.sha256 else integrity.prints_of(r, work, self.cfg.threads) if r else None
            if p is None:
                lost += 1
            else:
                others.append((clip, p))
        twin = integrity.find_twin(mine, others)
        note = f"{len(others)} earlier clips compared." + (f" {lost} have no file left to compare." if lost else "")
        if twin is None:
            s.add("integrity.duplicate", 0.0, note)
        else:
            s.add("integrity.duplicate", round(twin.share, 2), f"Clip {twin.clip.id} has the same sound{' and picture' if twin.same_picture else ''} (likeness {twin.similarity:.2f}). {note}",
                  fix=fix("drop", "Keep the earlier clip.", twin=twin.clip.id))


# -------------------------------------------------------------------- helpers
def _scratch(work: Path, sha: str) -> Path:
    d = work / "qa"
    d.mkdir(parents=True, exist_ok=True)
    return d / f".{sha[:16]}.s16"


def _index_first(path: Path) -> bool:
    """True when ``moov`` comes before ``mdat``, so that a player can start before the whole file is there."""
    with open(path, "rb") as f:
        while len(head := f.read(8)) == 8:
            size, kind = struct.unpack(">I4s", head)
            if kind == b"moov":
                return True
            if kind == b"mdat":
                return False
            if size == 1:
                size = struct.unpack(">Q", f.read(8))[0] - 8
            if size < 8:
                return False
            f.seek(size - 8, 1)
    return False


def _short(text: str, n: int = 220) -> str:
    return text if len(text) <= n else "..." + text[-(n - 3):]


def _plain(c: Check) -> str:
    text = (c.detail or "").strip()
    value = f"{c.value}" if c.value is not None else ""
    if isinstance(c.value, (int, float)) and c.limit:
        value = f"{c.value:g}, limit {c.limit}"
    return ". ".join(x.rstrip(".") for x in (value, text) if x)


__all__ = ["STAGE", "QAConfig", "run_qa"]
