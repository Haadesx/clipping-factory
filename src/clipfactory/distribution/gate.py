"""One question with one answer: may this clip leave, and if not, what has to happen first.

Everything is read from the database and the disk at the moment of asking. Nothing the caller says about approval,
quality or permission is taken into account. ``check`` is the only place that makes a ``Passed``, and every adapter
that can post refuses to work without one.
"""
from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from ..core.config import Config
from ..core.db import Store
from ..core.ids import sha256_file
from ..core.models import (
    Campaign,
    Candidate,
    Clip,
    ClipState,
    Creator,
    Decision,
    EditPlan,
    PublishPackage,
    RightsGrant,
    Source,
    SourceUse,
)
from ..rights import AccountFacts, Clearance, ClipFacts, OperatorFacts, RuleContext, RuleEngine
from ..rights.rules import WHO, Finding
from .package import check_text
from .publications import out_there, package_hash, posts_since
from .review import render_of, report_for, text_approved
from .settings import OPENNESS, DistributionSettings, PlatformSpec, platform, settings

Route = Literal["by_hand", "api"]
_KEY = object()
PASS_SECONDS = 300.0

_ONLY_API = "operator.publishing_off"                    # says nothing to a person who posts by hand
_ASK_PERSON = "disclosure.ai_label"                      # the person answers this one in the platform's own form


@dataclass(frozen=True)
class Blocker:
    what: str
    why: str
    fix: str
    who: str = "you"


class Passed:
    """Proof that ``check`` said yes to this file and this text a moment ago."""

    __slots__ = ("at", "clip_id", "package_hash", "path", "platform", "render_sha256", "route")

    def __init__(self, key: object, *, clip_id: str, platform: str, route: Route, render_sha256: str, package_hash: str, path: Path) -> None:
        if key is not _KEY:
            raise PermissionError("only gate.check can say that a clip may leave")
        for k, v in {"clip_id": clip_id, "platform": platform, "route": route, "render_sha256": render_sha256, "package_hash": package_hash,
                     "path": path, "at": time.monotonic()}.items():
            object.__setattr__(self, k, v)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("a pass cannot be changed")

    @property
    def fresh(self) -> bool:
        return time.monotonic() - self.at < PASS_SECONDS


@dataclass(frozen=True)
class Verdict:
    route: Route
    clip_id: str
    platform: str
    blocked_by: list[Blocker]
    questions: list[Blocker] = field(default_factory=list)   # by hand: what the person must decide while posting
    passed: Passed | None = None
    package: PublishPackage | None = None
    decision: Decision | None = None

    @property
    def ok(self) -> bool:
        return self.passed is not None


def check(store: Store, engine: RuleEngine, cfg: Config, clip_id: str, platform_id: str, *, route: Route, account: str = "",
          clearances: Sequence[Clearance] = (), account_facts: AccountFacts | None = None, probe_file: bool = True) -> Verdict:
    """``by_hand`` hands files to a person; ``api`` lets an adapter post. Both need permission, quality and approval."""
    stops: list[Blocker] = []

    def stop(what: str, why: str, fix: str, who: str = "you") -> None:
        if what in ("text", "file") or what not in {b.what for b in stops}:
            stops.append(Blocker(what, why, fix, who))

    clip = store.get(Clip, clip_id)
    if clip is None:
        return Verdict(route, clip_id, platform_id, [Blocker("clip", f"There is no clip {clip_id}.", "Check the id.")])
    own = settings(cfg)
    spec = platform(platform_id, own.platforms_dir)
    package = store.get(PublishPackage, clip_id, platform_id)
    if package and package.render_sha256 and package.render_sha256 != clip.render_sha256:
        stop("text", "The post text was written for an earlier version of the video.", "Write the post text again.", "the factory")
    use = store.get(SourceUse, clip.use_id) if clip.use_id else None
    campaign = store.get(Campaign, use.campaign_id) if use and use.campaign_id else None

    # ---- switches
    if route == "api" and not cfg.publishing.enabled:
        stop("publishing.enabled", "Publishing is switched off for the whole factory.", "Post by hand from the export folder, or set publishing.enabled in the config file.")
    if route == "api" and spec.posting.adapter is None:
        stop("adapter", f"{spec.name} is posted by hand. {spec.posting.why.strip()}", "Use the export folder.", "nobody; choose something else")
    money = use is None or bool(use.campaign_id) or bool(use.disclosure) or package is None or package.paid_label is not False or bool(package.disclosure)
    if money and package is not None and not cfg.operator.commercial_activation:
        stop("operator.commercial_activation", "Money is attached to this clip and earning is not switched on.",
             "Only you can set operator.commercial_activation in the config file, when you want to earn from this.")

    plan = store.get(EditPlan, clip.plan_id) if clip.plan_id else None
    if money and package is not None and not (plan and any(o.kind == "disclosure" and (o.text or "").strip() for o in plan.overlays)):
        stop("disclosure", "Money is attached and the picture itself carries no ad label. A line in the text is not enough.",
             "Render the clip again with its disclosure; it then needs a new approval.", "the factory")

    # ---- quality, approval, text
    if clip.state not in (ClipState.APPROVED, ClipState.PUBLISHED, ClipState.SUBMITTED):
        stop("clip.state", f"The clip is {clip.state.value.replace('_', ' ')}.", "Watch the clip and approve it.")
    qa = report_for(store, clip)
    if qa is None or qa.verdict != "pass":
        stop("quality", f"The quality check of this exact file says {qa.verdict if qa else 'nothing'}.", "Fix what it found and render again.", "the factory")
    approval = store.approval(clip_id)
    valid = (approval is not None and approval.outcome == "approved" and approval.actor.kind == "human" and approval.method != "unrecorded"
             and clip.render_sha256 is not None and approval.render_sha256 == clip.render_sha256)
    if not valid:
        stop("approval", "No person has approved this exact file.", "Watch the clip and approve it.")
    if package is None:
        stop("text", f"There is no post text for {spec.name}.", "Write the post text first.", "the factory")
    else:
        if valid and approval and not text_approved(store, package, approval):
            stop("text", "The post text is new or changed since a person approved it.", "Read the current text and approve it.")
        for problem in check_text(package, spec, campaign):
            stop("text", f"In the post text, {problem}.", "Write the post text again.", "the factory")
        if OPENNESS[package.privacy] > OPENNESS[own.privacy]:
            stop("privacy", f"The post is set to {package.privacy} and the settings allow {own.privacy} at most.", "Change stages.distribution.privacy in the config file, or the post.")

    # ---- the file
    path = _file(store, clip, spec, stop, probe_file, own)

    # ---- permission
    decision, questions = _rules(store, engine, cfg, clip, spec, route, package, use, campaign, qa.verdict if qa else None, valid, account, clearances, account_facts,
                                 money, stop)
    passed = None
    if not stops and package and path and clip.render_sha256:
        passed = Passed(_KEY, clip_id=clip_id, platform=platform_id, route=route, render_sha256=clip.render_sha256, package_hash=package_hash(package), path=path)
    return Verdict(route, clip_id, platform_id, stops, questions, passed, package, decision)


def _file(store: Store, clip: Clip, spec: PlatformSpec, stop: Any, probe_file: bool, own: DistributionSettings) -> Path | None:
    render = render_of(store, clip)
    path = Path(render.path) if render else None
    if path is None or not path.is_file():
        stop("file", "The finished video is not on disk.", "Render the clip again; it then needs a new approval.", "the factory")
        return None
    if sha256_file(path) != clip.render_sha256:
        stop("file", "The video on disk is not the one on record.", "Render the clip again and look at it again.", "the factory")
        return None
    if probe_file and (why := container_problem(path, spec)):
        stop("file", why, "Render the clip again.", "the factory")
        return None
    return path


def container_problem(path: Path, spec: PlatformSpec) -> str | None:
    """Would the platform take this file? A tool that is missing is a no, not a maybe."""
    from ..media.ffmpeg import MediaError
    from ..media.probe import probe
    if (most := spec.api.get("file_bytes_max")) and most.value and path.stat().st_size > most.value:
        return f"The file is larger than {spec.name} takes."
    try:
        info = probe(path)
    except (MediaError, OSError) as e:
        return f"The video file cannot be read ({type(e).__name__})."
    if "mp4" not in info.container and "mov" not in info.container:
        return f"The file is {info.container}, not mp4."
    if info.video is None or info.video.codec != "h264":
        return "The file has no H.264 picture."
    if any(a.codec != "aac" for a in info.audio):
        return "The sound is not AAC."
    return None


def _rules(store: Store, engine: RuleEngine, cfg: Config, clip: Clip, spec: PlatformSpec, route: Route, package: PublishPackage | None, use: SourceUse | None,
           campaign: Campaign | None, verdict: str | None, approved: bool, account: str, clearances: Sequence[Clearance], facts: AccountFacts | None, money: bool,
           stop: Any) -> tuple[Decision, list[Blocker]]:
    source, grant = store.get(Source, clip.source_id), store.get(RightsGrant, use.grant_id) if use and use.grant_id else None
    render, now = render_of(store, clip), store.clock()
    counted = posts_since(store, spec.id, account, now - 86400)
    facts = facts or AccountFacts(platform=spec.id)
    facts = facts.model_copy(update={"posts_last_24h": max(counted, facts.posts_last_24h or 0)})
    ctx = RuleContext(
        today=datetime.fromtimestamp(now, UTC).date(), platform=spec.id, automated=route == "api", source=source, use=use, grant=grant, campaign=campaign,
        creator=store.get(Creator, source.creator_id) if source else None, candidate=store.get(Candidate, clip.candidate_id), package=package, account=facts,
        clip=ClipFacts(id=clip.id, duration_s=render.duration_s if render else None, paid=money, synthetic_realistic=package.ai_label if package else None,
                       qa_verdict=verdict, human_approved=approved, published_platforms=out_there(store, clip.id)),
        operator=OperatorFacts(commercial_activation=cfg.operator.commercial_activation, publishing_enabled=cfg.publishing.enabled), clearances=list(clearances))
    questions: list[Blocker] = []

    def blocker(f: Finding) -> Blocker:
        return Blocker(f.rule.split("@")[0], f.reason, f.fix or f.reason, WHO[f.fix_by or "operator"])

    if route == "api":
        ruling = engine.evaluate("publish", ctx)
        if ruling.decision.outcome != "allow":
            for f in ruling.findings:
                if f.effect != "allow" and not f.cleared_by:
                    stop(*_args(blocker(f)))
            if not ruling.findings:                      # cannot happen; a silent refusal must still stop
                stop("rules", "The rules do not allow this.", "Run the rule linter.")
        return ruling.decision, questions

    # By hand is not a way round the rules: what blocks the publish step for reasons of permission, campaign or
    # platform blocks the hand-over too. Only questions about a machine posting become questions for the person.
    packaged = engine.evaluate("package", ctx.model_copy(update={"automated": True}))
    seen: set[str] = set()
    for f in packaged.findings:
        if f.effect != "allow" and not f.cleared_by:
            seen.add(f.rule)
            stop(*_args(blocker(f)))
    skip = {_ONLY_API} if money else {_ONLY_API, "operator.commercial_activation"}   # by hand, unpaid clips need no switch
    for f in engine.evaluate("publish", ctx).findings:
        name = f.rule.split("@")[0]
        if f.effect == "allow" or f.cleared_by or f.rule in seen or name in skip:
            continue
        if f.effect == "escalate" or name == _ASK_PERSON:
            questions.append(blocker(f))
        else:
            stop(*_args(blocker(f)))
    return packaged.decision, questions


def _args(b: Blocker) -> tuple[str, str, str, str]:
    return b.what, b.why, b.fix, b.who
