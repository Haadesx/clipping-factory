"""The real work behind each stage, imported only when it is needed.

``Tools`` is the one place where the orchestrator meets the other modules. Tests swap single functions for fakes.
"""
from __future__ import annotations

import contextlib
import logging
import os
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from clipfactory.core.config import Config
from clipfactory.core.ids import Stage, content_hash, sha256_file
from clipfactory.core.models import (
    Analysis,
    Campaign,
    Candidate,
    Clip,
    EditPlan,
    PublishPackage,
    QAReport,
    RenderResult,
    Source,
    SourceUse,
    Transcript,
)
from clipfactory.editing.styles import root

from . import resources, windows

log = logging.getLogger(__name__)
Report = Callable[[float], None]
SELECTORS = ("auto", "deterministic", "single_llm", "hybrid", "windows")   # auto: stages.select.selector; windows: for recordings without speech
OLD_NAMES = {"code": "deterministic"}                    # accepted from callers and queued jobs of version 2.0
PREPARE = Stage("prepare", 1)
_HIDDEN = os.environ.get("CUDA_VISIBLE_DEVICES")


@contextlib.contextmanager
def gpu_visible(visible: bool) -> Iterator[None]:
    """Speech and vision libraries grab a GPU when they see one, so they only see it when policy says so."""
    before = os.environ.get("CUDA_VISIBLE_DEVICES")
    if not visible:
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
    elif _HIDDEN is None:
        os.environ.pop("CUDA_VISIBLE_DEVICES", None)
    else:
        os.environ["CUDA_VISIBLE_DEVICES"] = _HIDDEN
    try:
        yield
    finally:
        if before is None:
            os.environ.pop("CUDA_VISIBLE_DEVICES", None)
        else:
            os.environ["CUDA_VISIBLE_DEVICES"] = before


class Tools:
    def __init__(self, cfg: Config, *, cancel: threading.Event | None = None, llm: Any = None, store: Any = None) -> None:
        self.cfg, self.cancel, self.llm, self.store = cfg, cancel or threading.Event(), llm, store
        self.threads = resources.threads(cfg.resources)
        self.work = cfg.paths.data_dir / "work"
        # Sibling modules read ``cfg.stages``; the shared caps go in there too, where they look for them.
        self.shared = cfg.model_copy(update={"stages": self.settings()})

    def settings(self) -> dict[str, Any]:
        """The stage settings as the media modules read them, with our caps on top."""
        s: dict[str, Any] = {k: dict(v) for k, v in self.cfg.stages.items()}
        for name in s:
            if "threads" in s[name]:
                s[name]["threads"] = min(int(s[name]["threads"]) or self.threads, self.threads)
        s |= {"threads": self.threads, "work_dir": self.work}
        if models := os.environ.get("CLIPFACTORY_MODELS"):
            s["models_dir"] = models
        return s

    def _gpu(self) -> bool:
        return self.cfg.resources.gpu == "all" and resources.gpu_room(self.cfg.resources)[0]

    # -------------------------------------------------------------- understanding the source
    def prepare(self, source: Source, report: Report) -> tuple[Path | None, list[str]]:
        """A constant-frame-rate copy when the file needs one, else None. Times stay the same."""
        from clipfactory.media.probe import ensure_mezzanine, probe
        info = probe(source.path)
        path, why = ensure_mezzanine(info, self.work / source.id, threads=self.threads, cancel=self.cancel, on_progress=lambda p: report(p.fraction or 0.0))
        return (path if why else None), why

    def transcribe(self, source: Source, report: Report) -> tuple[Transcript, str | None]:
        if not source.has_audio:
            return Transcript(source_id=source.id, engine="none", segments=[]), None
        from clipfactory.media import asr
        from clipfactory.media.diarize import DiarizeConfig, available
        s = self.settings()
        try:
            with gpu_visible(self._gpu()):
                transcript, _ = asr.transcribe_detailed(source, s, on_progress=report)
        except asr.AsrUnavailable as e:
            return Transcript(source_id=source.id, engine="none", segments=[]), f"no speech recognition: {e}"
        lacking = transcript.words and not transcript.speakers and not available(asr.load_section(s, "diarize", DiarizeConfig))
        return transcript, "speakers are unknown: the voice models are missing" if lacking else None

    def analyse(self, source: Source, transcript: Transcript, report: Report) -> tuple[Analysis, dict[str, Any]]:
        from clipfactory.media.analyse import analyse_detailed
        with gpu_visible(self._gpu()):
            analysis, r = analyse_detailed(source, self.settings(), transcript, cancel=self.cancel, on_progress=report)
        missing = [x for x in r.skipped if "the file has none" not in x]
        return analysis, {"audio_fingerprint": r.audio_fingerprint, "video_hash": r.video_hash, "missing": "; ".join(missing) or None}

    def _selecting(self, selector: str) -> tuple[Config, Any]:
        """The settings and the model client for one selector."""
        if selector == "auto":
            return self.shared, self.llm
        stages = dict(self.shared.stages)
        stages["select"] = dict(stages.get("select", {})) | {"selector": selector}
        return self.shared.model_copy(update={"stages": stages}), None if selector == "deterministic" else self.llm

    def select_stage(self, selector: str) -> tuple[Stage, str | None]:
        """The stage and the models it would ask, for its key."""
        selector = OLD_NAMES.get(selector, selector)
        if selector == "windows":
            return Stage("select", 1), "windows-1"
        from clipfactory.intelligence import STAGE, fingerprints
        return STAGE, fingerprints(*self._selecting(selector))

    def select(self, transcript: Transcript, analysis: Analysis, source: Source, k: int, selector: str) -> tuple[list[Candidate], str | None]:
        """No candidates is an answer: a model or the rules read everything and found nothing worth a clip."""
        selector = OLD_NAMES.get(selector, selector)
        if selector == "windows" or not transcript.words:    # the selectors read words; without any, sound and picture are all there is
            return windows.select(transcript, analysis, source, k), windows.WHY
        from clipfactory.intelligence import select
        cfg, llm = self._selecting(selector)
        found = [c for c in select(transcript, analysis, source, cfg, llm=llm, k=k) if not c.vetoes][:k]
        return found, "; ".join(dict.fromkeys(d for c in found for d in c.degraded)) or None

    # -------------------------------------------------------------- one clip
    def plan(self, candidate: Candidate, transcript: Transcript, analysis: Analysis, source: Source, use: SourceUse, style: str, profile: str, seed: int,
             tweaks: Any = None) -> EditPlan:
        from clipfactory.editing import build_plan, validate
        from clipfactory.editing.tweaks import Tweaks
        plan = build_plan(candidate, transcript, analysis, source, style, profile, seed, use=use, tweaks=Tweaks.model_validate(tweaks or {}))
        validate(plan, source)
        return plan

    def render(self, plan: EditPlan, source: Source, out_dir: Path, report: Report) -> RenderResult:
        from clipfactory.media.render import RenderCancelled, RenderError, render
        rc = dict(self.cfg.stages.get("render", {}))
        rc["threads"] = min(int(rc.get("threads") or self.threads), self.threads)
        rc |= {"progress": report, "cancel": self.cancel}
        wanted, note = rc.get("encoder") or "auto", None
        with gpu_visible(self.cfg.resources.gpu != "off"):
            if wanted != "libx264":
                can, note = resources.pick_encoder(self.cfg.resources)
                rc["encoder"] = can if wanted == "auto" or can == "libx264" else wanted
            try:
                done = render(plan, source, out_dir, rc)
            except RenderCancelled:
                raise
            except RenderError as e:
                if rc.get("encoder") == "libx264":
                    raise
                note = f"{rc['encoder']} failed ({str(e)[:200]})"
                done = render(plan, source, out_dir, rc | {"encoder": "libx264"})
        if done.encoder == "libx264" and wanted != "libx264" and note:
            done = done.model_copy(update={"encoder_fallback": note})
        return done

    def qa_stage(self) -> tuple[Stage, str | None]:
        """The stage and what else its answer depends on: the limits file and the model that is asked about doubtful cases."""
        from clipfactory.qa.run import STAGE
        asked = [self.llm.fingerprint(t) for t in ("qc_frames", "judge_moment") if self.llm is not None and t in self.llm.tasks]
        return STAGE, content_hash([sha256_file(root() / "config" / "qa.yaml"), asked])

    def qa(self, clip: Clip, render: RenderResult, plan: EditPlan, transcript: Transcript, analysis: Analysis, source: Source, use: SourceUse) -> tuple[QAReport, str | None]:
        from clipfactory.qa import run_qa
        return run_qa(clip, render, plan, transcript, analysis, source, use, self.shared, llm=self.llm, store=self.store), None

    def package(self, clip: Clip, candidate: Candidate, use: SourceUse, campaign: Campaign | None, platform: str, **facts: Any) -> tuple[PublishPackage, str | None]:
        """``facts``: grant, creator, source, plan."""
        from clipfactory.distribution import build_package
        return build_package(clip, candidate, use, campaign, platform, self.shared, llm=self.llm, **facts), None


def style_for(analysis: Analysis, source: Source, start: float, end: float) -> str:
    """What ``style="auto"`` means: the look that fits what is on screen, then the niche."""
    seen: dict[str, float] = {}
    for s in analysis.shots:
        seen[s.kind] = seen.get(s.kind, 0.0) + max(0.0, min(s.end, end) - max(s.start, start))
    kind = max(seen, key=lambda k: seen[k]) if seen and max(seen.values()) > 0 else None
    niche = (source.niche or "").lower()
    if kind == "gameplay_facecam" or "gam" in niche:
        return "gaming_stack"
    if kind == "screen_share" or any(w in niche for w in ("edu", "tutorial", "class", "tech")):
        return "classroom_cards"
    if any(w in niche for w in ("documentary", "history", "nature")):
        return "documentary_subtle"
    if kind in ("two_shot", "talking_head") or "podcast" in niche:
        return "podcast_clean"
    return "kinetic_bold"
