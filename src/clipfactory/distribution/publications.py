"""What left this machine, once per clip, platform and account.

A record is written before anything is sent and is never removed, so a retry, a crash or a second worker finds it.
States: ``claimed`` nothing sent yet, ``uploading`` a session is open, ``posted``, ``failed`` the platform refused and
nothing exists there, ``uncertain`` it may exist and only a person can look.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from ..core.db import Store
from ..core.ids import content_hash
from ..core.models import Publication, PublishPackage

_NOT_WORDS = {"schema_version", "scheduled_for", "campaign_submission", "render_sha256", "copy_source", "schedule_basis", "notes"}


def package_hash(package: PublishPackage) -> str:
    """The words, labels and privacy a person approved. Moving the time does not change them."""
    return content_hash(package.model_dump(mode="json", exclude=_NOT_WORDS))


def publication_id(clip_id: str, platform: str, account: str) -> str:
    return content_hash([clip_id, platform, account])[:24]


def get(store: Store, clip_id: str, platform: str, account: str) -> Publication | None:
    return store.get(Publication, publication_id(clip_id, platform, account))


def save(store: Store, pub: Publication) -> Publication:
    return store.put(pub.model_copy(update={"updated_at": store.clock()}))


def everything(store: Store, **where: Any) -> list[Publication]:
    """``where`` names columns: clip_id, platform, account, state, remote_id."""
    return store.list(Publication, order="id", limit=-1, **where)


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
