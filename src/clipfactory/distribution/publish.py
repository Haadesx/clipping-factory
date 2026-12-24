"""Handing a clip over. Three routes behind one interface:

``manual_export``  a folder for a person to post from. The default.
``dry_run``        says what would be sent and what is in the way. Sends nothing, records nothing.
``youtube``        uploads, when every gate passes. See ``youtube.py``.

There is no TikTok adapter and no X adapter on purpose; ``config/platforms`` holds the reason with its source.
"""
from __future__ import annotations

import os
import re
import secrets
import threading
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import parse_qs, urlsplit

from ..core.config import Config
from ..core.db import ConflictError, LeaseLost, Store
from ..core.events import Events
from ..core.models import Actor, Clip, ClipState, PublishPackage
from ..rights import Clearance, RuleEngine
from . import publications as pubs
from .export import write_bundle
from .gate import Blocker, Route, Verdict, check
from .package import post_text
from .publications import Publication, publication_id
from .settings import PlatformSpec, platform, settings
from .youtube import Interrupted, NotReady, Refused, Uncertain, YouTube

LEASE_S = 900.0


@dataclass(frozen=True)
class Outcome:
    state: Literal["exported", "would_post", "posted", "already_posted", "blocked", "busy", "try_later", "refused", "ask_person"]
    message: str
    blocked_by: list[Blocker] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.state in ("exported", "would_post", "posted", "already_posted")

    def as_dict(self) -> dict[str, Any]:
        """The shape of the service object in SPEC.md."""
        return {"ok": self.ok, "state": self.state, "data": {"message": self.message, "warnings": self.warnings, **self.data},
                "blocked_by": [asdict(b) for b in self.blocked_by], "next": []}


class Publisher(Protocol):
    """``deliver`` gets a verdict from the gate and must not act without ``verdict.passed``."""
    name: str
    route: Route
    account: str

    def deliver(self, store: Store, cfg: Config, verdict: Verdict, spec: PlatformSpec) -> Outcome: ...


class ManualExport:
    name = "manual_export"
    route: Route = "by_hand"

    def __init__(self, out_dir: str | Path, account: str = "") -> None:
        self.out_dir, self.account = Path(out_dir), account

    def deliver(self, store: Store, cfg: Config, verdict: Verdict, spec: PlatformSpec) -> Outcome:
        if not (verdict.passed and verdict.package):
            return _blocked(verdict)
        folder = write_bundle(store, verdict.passed, verdict.package, spec, self.out_dir, verdict.questions)
        Events(store).emit("distribution.exported", verdict.clip_id, platform=spec.id, folder=str(folder))
        return Outcome("exported", f"Ready to post by hand. Start with {folder / 'CHECKLIST.md'}.", warnings=[q.why for q in verdict.questions], data={"folder": str(folder)})


class DryRun:
    """Goes through the same checks as the real thing. Never opens a connection."""
    name = "dry_run"

    def __init__(self, route: Route = "api", account: str = "") -> None:
        self.route, self.account = route, account

    def deliver(self, store: Store, cfg: Config, verdict: Verdict, spec: PlatformSpec) -> Outcome:
        package, own = verdict.package, settings(cfg)
        data: dict[str, Any] = {"platform": spec.id, "route": self.route}
        blockers = list(verdict.blocked_by)
        if package:
            data |= {"title": package.title, "text": post_text(package, spec), "privacy": package.privacy, "paid_label": package.paid_label, "ai_label": package.ai_label}
        if self.route == "api" and spec.posting.adapter == "youtube":
            yt = YouTube(own.youtube, spec)
            try:
                blockers += [Blocker("youtube", m, "See docs/PUBLISHING.md.") for m in yt.missing()]
                if package:
                    data["request"] = yt.body(package, pubs.stamp(store.clock()))
            except NotReady as e:
                blockers.append(Blocker("youtube", str(e), "Answer these before posting."))
            finally:
                yt.close()
        if blockers:
            return Outcome("blocked", "Nothing was sent. This is in the way.", blockers, data=data)
        return Outcome("would_post", "Nothing was sent. Everything is ready.", data=data)


class YouTubePublisher:
    name = "youtube"
    route: Route = "api"

    def __init__(self, adapter: YouTube) -> None:
        self.adapter, self.account = adapter, adapter.account

    def deliver(self, store: Store, cfg: Config, verdict: Verdict, spec: PlatformSpec) -> Outcome:
        passed, package = verdict.passed, verdict.package
        if passed is None or package is None:
            return _blocked(verdict)
        if missing := self.adapter.missing():
            return Outcome("blocked", "The YouTube adapter is not ready.", [Blocker("youtube", m, "See docs/PUBLISHING.md.") for m in missing])
        most = min(settings(cfg).max_posts_per_day, int(spec.api["uploads_per_day"].value or 0) if "uploads_per_day" in spec.api else 0)
        pid = publication_id(passed.clip_id, spec.id, self.account)
        permit = store.acquire_permit(f"publish:{pid}", f"{os.getpid()}:{threading.get_ident()}:{secrets.token_hex(4)}", ttl_s=LEASE_S)
        if permit is None:
            return Outcome("busy", "Another worker is posting this clip right now.")
        try:
            with store.tx():
                pub = pubs.get(store, passed.clip_id, spec.id, self.account)
                if pub and (done := _settled(pub)):
                    return done
                if pub is None:
                    pub = Publication(id=pid, clip_id=passed.clip_id, platform=spec.id, account=self.account, adapter=self.name,
                                      render_sha256=passed.render_sha256, package_hash=passed.package_hash)
                    pubs.save(store, pub)
            current = [pub]

            def save(**changes: Any) -> Publication:
                with store.tx():
                    store.renew_permit(permit, LEASE_S)  # raises when another worker took over; then nothing is written
                    if len(changes.get("starts", [])) > len(current[0].starts):
                        used = sum(t > store.clock() - 86400 for p in pubs.everything(store, platform=spec.id) for t in p.starts)
                        if used >= most:
                            raise NotReady(f"{used} uploads were started in the last 24 hours and the limit is {most}")
                        changes |= {"render_sha256": passed.render_sha256, "package_hash": passed.package_hash}
                    current[0] = pubs.save(store, current[0].model_copy(update=changes))
                return current[0]

            try:
                done = self.adapter.upload(passed, package, pub, save, lambda: pubs.stamp(store.clock()))
            except NotReady as e:
                return Outcome("blocked", str(e), [Blocker("youtube", str(e), "See docs/PUBLISHING.md.")])
            except Interrupted as e:
                save(error=str(e))
                return Outcome("try_later", str(e), data=current[0].public())
            except Refused as e:
                # Bytes may be waiting in a session we could not ask about: keep it, so that the next try asks again.
                save(error=str(e), **({} if current[0].unsure or e.later else {"state": "failed", "session_url": None}))
                return Outcome("try_later" if e.later or current[0].unsure else "refused", str(e), data=current[0].public())
            except Uncertain as e:
                save(state="uncertain", error=str(e))
                Events(store).emit("distribution.uncertain", passed.clip_id, level="error", platform=spec.id, why=str(e))
                return Outcome("ask_person", _LOOK, data=current[0].public())
            return _posted(store, save, done.remote_id, done.url, done.privacy, done.warnings)
        except LeaseLost:
            return Outcome("busy", "Another worker took this upload over.")
        finally:
            store.release_permit(permit)


_LOOK = "The upload may have worked. Look at the channel, then say with settle() whether the video is there. Nothing is sent again before that."


def _settled(pub: Publication) -> Outcome | None:
    if pub.state == "posted":
        return Outcome("already_posted", f"This clip is already on {pub.platform}.", data=pub.public())
    if pub.state == "uncertain":
        return Outcome("ask_person", _LOOK, data=pub.public())
    return None


def _blocked(v: Verdict) -> Outcome:
    return Outcome("blocked", "The clip stays here. Each line says what is in the way and who can change it.", v.blocked_by)


def _posted(store: Store, save: Any, remote_id: str | None, url: str, privacy: str | None, warnings: list[str]) -> Outcome:
    with store.tx():
        pub = save(state="posted", remote_id=remote_id, url=url, unsure=False, session_url=None, error=None, posted_at=pubs.stamp(store.clock()),
                   **({"privacy": privacy} if privacy in ("private", "unlisted", "public") else {}))
        warnings = [*warnings, *_mark(store, pub)]
        Events(store).emit("distribution.posted", pub.clip_id, level="warning" if warnings else "info", platform=pub.platform, url=url, privacy=privacy, warnings=warnings)
    return Outcome("posted", f"Uploaded to {pub.platform} as {privacy or 'an unknown setting; check it'}.", warnings=warnings, data=pub.public())


def _mark(store: Store, pub: Publication) -> list[str]:
    """Move the clip on. What happened is recorded even when the clip's own state says it should not have."""
    clip = store.get(Clip, pub.clip_id)
    if clip is None or clip.state in (ClipState.PUBLISHED, ClipState.SUBMITTED):
        return []
    try:
        store.set_clip_state(clip.id, ClipState.PUBLISHED)
        return []
    except ConflictError as e:
        return [f"The post is recorded, but {e}."]


# ---------------------------------------------------------------- the way in
def publish(store: Store, engine: RuleEngine, cfg: Config, publisher: Publisher, clip_id: str, platform_id: str, *, clearances: Sequence[Clearance] = ()) -> Outcome:
    """Check everything, then hand over. Safe to call again after any crash or timeout."""
    spec = platform(platform_id, settings(cfg).platforms_dir)
    if publisher.name != "dry_run" and (there := _already(store, publisher, clip_id, platform_id)):
        return there
    verdict = check(store, engine, cfg, clip_id, platform_id, route=publisher.route, account=publisher.account, clearances=clearances)
    if verdict.decision and publisher.name != "dry_run":
        store.add_decision(clip_id, verdict.decision)
    if verdict.passed is None and publisher.name != "dry_run":
        Events(store).emit("distribution.blocked", clip_id, level="warning", platform=platform_id, route=publisher.route, by=[b.what for b in verdict.blocked_by])
        return _blocked(verdict)
    return publisher.deliver(store, cfg, verdict, spec)


def _already(store: Store, publisher: Publisher, clip_id: str, platform_id: str) -> Outcome | None:
    """One clip, one file, one post per platform, whoever posted it and under whatever account name."""
    clip = store.get(Clip, clip_id)
    for p in pubs.everything(store, platform=platform_id):
        if p.state == "failed" or clip is None or not (p.clip_id == clip_id or p.render_sha256 == clip.render_sha256):
            continue
        if p.clip_id != clip_id:
            return Outcome("blocked", "The same video is already there or on its way.", [Blocker(
                "duplicate", f"The same file was handed over as clip {p.clip_id}.", "Do not post it twice; make another clip.", "nobody; choose something else")])
        if done := _settled(p):
            return done
        if publisher.route == "by_hand" or p.account != publisher.account:
            return Outcome("blocked", "An upload of this clip is not finished.", [Blocker(
                "unfinished", f"An upload to {platform_id} was started and may still complete.", "Let it finish, or look at the channel and settle it.")])
    return None


# ---------------------------------------------------------------- what a person tells us
_HOSTS = {"youtube": ("youtube.com", "youtu.be"), "tiktok": ("tiktok.com",), "instagram": ("instagram.com",), "facebook": ("facebook.com", "fb.watch"),
          "x": ("x.com", "twitter.com"), "snapchat": ("snapchat.com",)}


def remote_id_of(platform_id: str, url: str) -> str | None:
    """The platform's own id in a post link, which is how view reports are matched. None when the link has none."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not any(host == h or host.endswith("." + h) for h in _HOSTS.get(platform_id, ())):
        raise ValueError(f"that is not an https link to {platform_id}")
    patterns = {"youtube": r"/(?:shorts|embed|live)/([\w-]{6,20})", "tiktok": r"/video/(\d+)", "instagram": r"/(?:reels?|p)/([\w-]+)", "facebook": r"/(?:reel|videos)/(\d+)",
                "x": r"/status/(\d+)", "snapchat": r"/spotlight/([\w-]+)"}
    if platform_id == "youtube":
        if host == "youtu.be":
            return parts.path.strip("/").split("/")[0] or None
        if v := parse_qs(parts.query).get("v"):
            return v[0]
    m = re.search(patterns.get(platform_id, r"(?!)"), parts.path)
    return m[1] if m else None


def record_post(store: Store, clip_id: str, platform_id: str, url: str, *, actor: Actor, account: str = "", posted_at: datetime | None = None,
                privacy: Literal["private", "unlisted", "public"] | None = None) -> Outcome:
    """A person posted by hand. This is a fact, so it is kept even if the clip was not cleared; then it warns."""
    if actor.kind != "human":
        raise PermissionError("only a person can say that they posted something")
    if posted_at is not None and (posted_at.tzinfo is None or posted_at > pubs.stamp(store.clock() + 60)):
        raise ValueError("the posting time needs a time zone and cannot be in the future")
    remote = remote_id_of(platform_id, url)
    with store.tx():
        clip, old = store.get(Clip, clip_id), pubs.get(store, clip_id, platform_id, account)
        if clip is None or clip.render_sha256 is None:
            raise ValueError(f"there is no finished clip {clip_id}")
        if old and old.state == "posted":
            if old.url == url or (remote and old.remote_id == remote):
                return Outcome("already_posted", "This post is already on record.", data=old.public())
            raise ConflictError(f"clip {clip_id} is already recorded on {platform_id} at another address; a second post of one clip is a duplicate")
        package = store.get(PublishPackage, clip_id, platform_id)
        pub = pubs.save(store, Publication(
            id=publication_id(clip_id, platform_id, account), clip_id=clip_id, platform=platform_id, account=account, adapter="by_hand", render_sha256=clip.render_sha256,
            package_hash=pubs.package_hash(package) if package else "", privacy=privacy, state="posted", remote_id=remote, url=url.strip(),
            posted_at=posted_at or pubs.stamp(store.clock()), recorded_by=actor.name))
        warnings = _mark(store, pub)
        if remote is None:
            warnings.append("The link holds no video id, so view reports have to name the clip themselves.")
        Events(store).emit("distribution.posted", clip_id, level="warning" if warnings else "info", platform=platform_id, url=url, by=actor.name, warnings=warnings)
    return Outcome("posted", "Recorded.", warnings=warnings, data=pub.public())


def settle(store: Store, clip_id: str, platform_id: str, *, actor: Actor, account: str = "", url: str | None = None) -> Outcome:
    """A person looked after an upload whose end we do not know. ``url`` when the video is there, None when it is not."""
    if actor.kind != "human":
        raise PermissionError("only a person can settle this")
    with store.tx():
        pub = pubs.get(store, clip_id, platform_id, account)
        if pub is None or pub.state not in ("uncertain", "uploading"):
            raise ConflictError("there is no unfinished upload to settle")
        Events(store).emit("distribution.settled", clip_id, platform=platform_id, by=actor.name, there=url is not None)
        if url is None:
            pub = pubs.save(store, pub.model_copy(update={"state": "failed", "session_url": None, "unsure": False, "recorded_by": actor.name,
                                                          "error": f"{actor.name} looked and it was not there"}))
            return Outcome("refused", "Noted. The clip can be sent again.", data=pub.public())
        remote = remote_id_of(platform_id, url)
        return _posted(store, lambda **kw: pubs.save(store, pub.model_copy(update=kw | {"recorded_by": actor.name})), remote, url, None, [])
