"""The real work behind each stage, imported only when it is needed.

``Tools`` is the one place where the orchestrator meets the other modules. Tests swap single functions for fakes.
"""
from __future__ import annotations

import contextlib
import importlib
import inspect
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

from . import resources, technical, windows

log = logging.getLogger(__name__)
Report = Callable[[float], None]
SELECTORS = ("auto", "code", "windows")                  # auto: with models; code: the full selector without models; windows: built-in rules
PREPARE = Stage("prepare", 1)
_HIDDEN = os.environ.get("CUDA_VISIBLE_DEVICES")


def _module(name: str, function: str) -> Any:
    """A sibling module that may not be there yet."""
    try:
        mod = importlib.import_module(f"clipfactory.{name}")
    except ImportError as e:
        log.warning("clipfactory.%s cannot be imported: %s", name, e)
        return None
    return mod if callable(getattr(mod, function, None)) else None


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

    def select_stage(self, selector: str) -> tuple[Stage, str | None]:
        """The stage and the models it would ask, for its key."""
        mod = _module("intelligence", "select") if selector != "windows" else None
        if mod is None:
            return Stage("select", 1), "windows-1"
        llm = self.llm if selector == "auto" else None
        own = getattr(mod, "fingerprints", None)
        model = own(self.shared, llm) if own else None if llm is None else "|".join(llm.fingerprint(t) for t in llm.tasks)
        return getattr(mod, "STAGE", None) or Stage("select", 1, ("stages.select",)), model

    def select(self, transcript: Transcript, analysis: Analysis, source: Source, k: int, selector: str) -> tuple[list[Candidate], str | None]:
        mod, why = _module("intelligence", "select") if selector != "windows" else None, windows.WHY
        if mod is not None:
            try:
                found = mod.select(transcript, analysis, source, self.shared, llm=self.llm if selector == "auto" else None, k=k)
                if usable := [c for c in found if not c.vetoes][:k]:
                    return usable, "; ".join(dict.fromkeys(d for c in usable for d in c.degraded)) or None
                why = "the selector found nothing it would stand behind; " + windows.WHY
            except Exception as e:  # noqa: BLE001 - a selector that breaks must not stop the factory
                log.exception("the selector failed")
                why = f"the selector failed ({type(e).__name__}: {e}); {windows.WHY}"[:500]
        return windows.select(transcript, analysis, source, k), why

    # -------------------------------------------------------------- one clip
    def plan(self, candidate: Candidate, transcript: Transcript, analysis: Analysis, source: Source, use: SourceUse, style: str, profile: str, seed: int) -> EditPlan:
        from clipfactory.editing import build_plan, validate
        plan = build_plan(candidate, transcript, analysis, source, style, profile, seed, use=use)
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
        mod = _module("qa", "run_qa")
        if mod is None:
            return Stage("qa", 1), technical.SCORER
        limits = root() / "config" / "qa.yaml"
        model = [sha256_file(limits) if limits.is_file() else None, self.llm.fingerprint("qc_frames") if self.llm is not None and "qc_frames" in self.llm.tasks else None]
        return getattr(mod, "STAGE", None) or Stage("qa", 1, ("stages.qa",)), content_hash(model)

    def qa(self, clip: Clip, render: RenderResult, plan: EditPlan, transcript: Transcript, analysis: Analysis, source: Source, use: SourceUse) -> tuple[QAReport, str | None]:
        mod, why = _module("qa", "run_qa"), technical.QA_WHY
        if mod is not None:
            try:
                return mod.run_qa(clip, render, plan, transcript, analysis, source, use, self.shared, llm=self.llm, store=self.store), None
            except Exception as e:  # noqa: BLE001 - then a person has to look, with the technical checks to help
                log.exception("the quality check failed")
                why = f"the quality check failed ({type(e).__name__}: {e}); {technical.QA_WHY}"[:500]
        return technical.check(clip, render, plan, transcript, has_audio=source.has_audio, threads=self.threads), why

    def package(self, clip: Clip, candidate: Candidate, use: SourceUse, campaign: Campaign | None, platform: str, **facts: Any) -> tuple[PublishPackage, str | None]:
        """``facts`` (grant, creator, source, plan) go to a packager that takes them."""
        mod, why = _module("distribution", "build_package"), technical.PACKAGE_WHY
        if mod is not None:
            try:
                takes = inspect.signature(mod.build_package).parameters
                more = facts if any(p.kind is p.VAR_KEYWORD for p in takes.values()) else {k: v for k, v in facts.items() if k in takes}
                return mod.build_package(clip, candidate, use, campaign, platform, self.shared, llm=self.llm, **more), None
            except Exception as e:  # noqa: BLE001
                log.exception("packaging failed")
                why = f"the packager failed ({type(e).__name__}: {e}); {technical.PACKAGE_WHY}"[:500]
        return technical.package(clip, candidate, use, campaign, platform), why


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
