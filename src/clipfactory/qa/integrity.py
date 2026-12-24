"""Permission, campaign rules and duplicates: questions about records, asked again at the time of the check."""
from __future__ import annotations

import json
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core.models import (
    Campaign,
    Clip,
    ClipState,
    Creator,
    EditPlan,
    RenderResult,
    RightsGrant,
    Source,
    SourceUse,
)
from ..editing.styles import root
from ..media import ffmpeg as ff
from ..media.audio import extract_pcm
from ..media.fingerprint import (
    VideoHasher,
    audio_fingerprint,
    compare_audio,
    compare_video,
)
from ..rights.context import RuleContext, today
from ..rights.rules import RuleEngine, Ruling, Step


def ask_rights(use: SourceUse, source: Source, clip: Clip, store: Any, platform: str | None, rules: str | Path | None = None) -> tuple[Ruling, list[Step], Campaign | None]:
    """The rules engine's answer today to "may this be packaged", rights and campaign rules only."""
    engine = RuleEngine.load(rules or root() / "config" / "rules")
    grant = store.get(RightsGrant, use.grant_id) if use.grant_id else None
    campaign = store.get(Campaign, use.campaign_id) if use.campaign_id else None
    ctx = RuleContext(today=today(), platform=platform, creator=store.get(Creator, source.creator_id), grant=grant, campaign=campaign, source=source, use=use)
    scopes = ("rights", "campaign")
    return engine.evaluate("package", ctx, scopes), engine.what_would_allow("package", ctx, scopes), campaign


# ---------------------------------------------------------------- duplicates
@dataclass(frozen=True)
class Prints:
    audio: str
    video: str
    seconds: float


def _file(work: Path, sha: str) -> Path:
    return work / "qa" / "prints" / f"{sha}.json"


def save_prints(work: Path, sha: str, p: Prints) -> None:
    f = _file(work, sha)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f".{f.name}.{os.getpid()}")
    tmp.write_text(json.dumps({"audio": p.audio, "video": p.video, "seconds": p.seconds}))
    os.replace(tmp, f)


def prints_of(render: RenderResult, work: Path, threads: int = 2) -> Prints | None:
    """Stored fingerprints of an earlier clip; made from its file the first time they are needed."""
    f = _file(work, render.sha256)
    if f.is_file():
        try:
            return Prints(**json.loads(f.read_text()))
        except (json.JSONDecodeError, TypeError):
            pass
    if not Path(render.path).is_file():
        return None
    try:
        pcm = extract_pcm(render.path, work / "qa", threads=threads)
        w, h = render.width // 8, render.height // 8
        hasher = VideoHasher()
        for t, frame in ff.video_frames(render.path, width=w // 2 * 2, height=h // 2 * 2, fps=1.0, threads=threads):
            hasher.push(t, frame)
        p = Prints(audio_fingerprint(pcm), hasher.result(), render.duration_s)
        pcm.path.unlink(missing_ok=True)
    except ff.MediaError:
        return None
    save_prints(work, render.sha256, p)
    return p


@dataclass(frozen=True)
class Twin:
    clip: Clip
    share: float                                         # of the shorter clip
    similarity: float
    same_picture: bool


_LIVE = {ClipState.RENDERED, ClipState.AWAITING_APPROVAL, ClipState.APPROVED, ClipState.PUBLISHED, ClipState.SUBMITTED}


def earlier_clips(store: Any, clip: Clip, profile: str) -> list[tuple[Clip, RenderResult | None]]:
    """Clips this one could repeat. The same moment made for another platform is a version, not a copy."""
    out = []
    for other in store.list(Clip, limit=5000):
        if other.id == clip.id or other.state not in _LIVE or not other.render_sha256:
            continue
        if other.candidate_id == clip.candidate_id:
            plan = store.get(EditPlan, other.plan_id) if other.plan_id else None
            if plan is not None and plan.profile != profile:
                continue
        renders = store.list(RenderResult, sha256=other.render_sha256, limit=1)
        out.append((other, renders[0] if renders else None))
    return out


def find_twin(mine: Prints, others: Sequence[tuple[Clip, Prints]]) -> Twin | None:
    """The earlier clip that shares most sound with this one. A fixed camera makes pictures alike, so the picture
    only counts beside a sound match, or alone when neither clip has usable sound."""
    best: Twin | None = None
    for clip, p in others:
        shorter = max(1.0, min(mine.seconds, p.seconds))
        heard = compare_audio(p.audio, mine.audio)
        seen = compare_video(p.video, mine.video, min_similarity=0.9)
        if heard is None:
            continue
        t = Twin(clip, min(1.0, heard.overlap_s / shorter), heard.similarity, seen is not None)
        if best is None or t.share > best.share:
            best = t
    return best

