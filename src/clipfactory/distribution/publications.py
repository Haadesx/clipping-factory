"""What left this machine, once per clip, platform and account.

A record is written before anything is sent and is never removed, so a retry, a crash or a second worker finds it.
States: ``claimed`` nothing sent yet, ``uploading`` a session is open, ``posted``, ``failed`` the platform refused and
nothing exists there, ``uncertain`` it may exist and only a person can look.

Kept in the settings table until ``core`` has a table for it; see the wishes at the end of docs/PUBLISHING.md.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import Field

from ..core.db import Store
from ..core.ids import content_hash
from ..core.models import M, PublishPackage, Sha256
from .settings import Privacy

State = Literal["claimed", "uploading", "posted", "failed", "uncertain"]
PREFIX = "publication:"
_NOT_WORDS = {"schema_version", "scheduled_for", "campaign_submission"}


class Publication(M):
    id: str
    clip_id: str
    platform: str
    account: str
    adapter: str                                         # youtube, or "by_hand" when a person told us
    render_sha256: Sha256
    package_hash: str
    privacy: Privacy | None = None                       # as the platform reported it, else as sent
    state: State = "claimed"
    session_url: str | None = None                       # lets a retry ask about the first attempt; treat it as a secret
    session_for: str | None = None                       # the text and file that session was opened for
    unsure: bool = False                                 # bytes were sent and we have not heard what became of them
    starts: list[float] = Field(default_factory=list)    # times an upload was opened; each one costs quota
    remote_id: str | None = None
    url: str | None = None
    error: str | None = None
    posted_at: datetime | None = None
    recorded_by: str | None = None
    updated_at: float = 0.0

    def public(self) -> dict[str, Any]:
        """Without the session address."""
        return self.model_dump(mode="json", exclude={"session_url", "session_for", "starts"})


def package_hash(package: PublishPackage) -> str:
    """The words, labels and privacy a person approved. Moving the time does not change them."""
    return content_hash(package.model_dump(mode="json", exclude=_NOT_WORDS))


def publication_id(clip_id: str, platform: str, account: str) -> str:
    return content_hash([clip_id, platform, account])[:24]


def get(store: Store, clip_id: str, platform: str, account: str) -> Publication | None:
    row = store.get_setting(PREFIX + publication_id(clip_id, platform, account))
    return Publication.model_validate(row) if row else None


def save(store: Store, pub: Publication) -> Publication:
    pub = pub.model_copy(update={"updated_at": store.clock()})
    store.set_setting(PREFIX + pub.id, Publication.model_validate(pub.model_dump()).model_dump(mode="json"))
    return pub


def everything(store: Store, **where: Any) -> list[Publication]:
    rows = store.conn.execute("SELECT value FROM settings WHERE substr(key, 1, ?)=? ORDER BY key", (len(PREFIX), PREFIX))
    found = [Publication.model_validate(json.loads(r[0])) for r in rows]
    return [p for p in found if all(getattr(p, k) == v for k, v in where.items())]


def out_there(store: Store, clip_id: str) -> list[str]:
    """Platforms where the clip is, or may be."""
    return sorted({p.platform for p in everything(store, clip_id=clip_id) if p.state in ("posted", "uncertain")})


def posts_since(store: Store, platform: str, account: str, since: float) -> int:
    """Posts and upload attempts, whichever we can count. An attempt that failed still used quota."""
    n = 0
    for p in everything(store, platform=platform, account=account):
        times = p.starts or ([p.posted_at.timestamp()] if p.posted_at else [])
        n += sum(t > since for t in times)
    return n


def stamp(t: float) -> datetime:
    return datetime.fromtimestamp(t, UTC)
