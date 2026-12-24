"""The one list of platform names.

A render profile, an upload form and a permission call the same place by different names. Everywhere outside this file a
platform has the name on the left: the names of ``config/rules/platforms.yaml``, ``config/platforms`` and stored records.
"""
from __future__ import annotations

NAMES: dict[str, tuple[str, ...]] = {
    "youtube": ("youtube_shorts", "shorts", "yt"),
    "tiktok": ("tik_tok",),
    "instagram": ("instagram_reels", "reels", "feed_square", "ig"),
    "facebook": ("facebook_reels", "fb"),
    "snapchat": ("snapchat_spotlight", "spotlight"),
    "x": ("twitter",),
}
_BY_ALIAS = {alias: name for name, aliases in NAMES.items() for alias in (name, *aliases)}


def canonical(name: str) -> str:
    """``youtube_shorts`` -> ``youtube``. A name we do not know stays as it is, and the rules then say so."""
    key = name.strip().casefold().replace("-", "_").replace(" ", "_")
    return _BY_ALIAS.get(key, key)
