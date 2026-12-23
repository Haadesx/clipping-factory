"""Finding new campaigns and creators to look at.

Adapters only return leads: untrusted text for a person or a later step to read. A lead never becomes a
campaign or a permission by itself. Allowed sources are files, public feeds and official APIs. There is no
adapter for pages behind a login, and none should be added.
"""
from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable
from urllib.parse import urlsplit
from xml.etree import ElementTree

import httpx
from pydantic import Field, model_validator

from clipfactory.core.models import M, now

MAX_BYTES = 5_000_000
Fetch = Callable[[str, Mapping[str, str]], bytes]


class DiscoveryError(RuntimeError):
    pass


class Lead(M):
    id: str
    adapter: str
    title: str
    url: str | None = None
    summary: str | None = None
    published_at: datetime | None = None
    found_at: datetime = Field(default_factory=now)


@runtime_checkable
class DiscoveryAdapter(Protocol):
    name: str

    def discover(self, since: datetime | None = None) -> list[Lead]: ...


def _clean(x: Any, limit: int) -> str:
    text = " ".join("".join(c if c.isprintable() else " " for c in str(x or "")).split())
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _is_public_https(url: str) -> bool:
    try:
        p = urlsplit(url)
        return p.scheme == "https" and bool(p.hostname) and "." in (p.hostname or "") and not p.username and not p.password
    except ValueError:
        return False


def make_lead(adapter: str, title: Any, url: Any = None, summary: Any = None, published_at: datetime | None = None, key: Any = None) -> Lead | None:
    """None when there is nothing to show. The id is stable, so the same item is recognised next time."""
    title, link = _clean(title, 200), str(url).strip() if url else None
    if link and not (_is_public_https(link) or link.startswith("http://")):
        link = None
    if not title:
        return None
    ident = hashlib.sha256(f"{adapter}\n{key or link or title}".encode()).hexdigest()[:16]
    if published_at and published_at.tzinfo is None:
        published_at = published_at.replace(tzinfo=UTC)
    return Lead(id=ident, adapter=adapter, title=title, url=link, summary=_clean(summary, 1000) or None, published_at=published_at)


def _recent(leads: Iterable[Lead | None], since: datetime | None) -> list[Lead]:
    return [x for x in leads if x and (since is None or x.published_at is None or x.published_at >= since)]


def _date(text: Any) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.fromisoformat(str(text).strip())
    except ValueError:
        try:
            return parsedate_to_datetime(str(text))
        except (ValueError, TypeError):
            return None


def https_get(url: str, headers: Mapping[str, str], *, transport: httpx.BaseTransport | None = None) -> bytes:
    """Plain read: https only, no redirects (a redirect could carry a key elsewhere), capped size."""
    if not _is_public_https(url):
        raise DiscoveryError("only public https addresses can be read")
    try:
        with httpx.Client(transport=transport, timeout=20, follow_redirects=False) as client, client.stream("GET", url, headers=dict(headers)) as r:
            if r.status_code != 200:
                raise DiscoveryError(f"the server answered {r.status_code}")
            data = bytearray()
            for chunk in r.iter_bytes():
                data += chunk
                if len(data) > MAX_BYTES:
                    raise DiscoveryError("the answer is too large")
            return bytes(data)
    except httpx.HTTPError as e:
        raise DiscoveryError(f"could not read it: {type(e).__name__}") from None


# ---------------------------------------------------------------- adapters
class FileAdapter:
    """Leads a person or another agent saved as JSON: a list of objects with title, url, summary, published_at."""

    def __init__(self, path: str | Path, name: str = "file"):
        self.name, self.path = name, Path(path)

    def discover(self, since: datetime | None = None) -> list[Lead]:
        files = sorted(self.path.glob("*.json")) if self.path.is_dir() else [self.path]
        out: list[Lead | None] = []
        for f in files:
            try:
                rows = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError) as e:
                raise DiscoveryError(f"{f.name}: {e}") from None
            if not isinstance(rows, list):
                raise DiscoveryError(f"{f.name}: expected a list")
            out += [make_lead(self.name, r.get("title"), r.get("url"), r.get("summary"), _date(r.get("published_at")), r.get("id"))
                    for r in rows if isinstance(r, dict)]
        return _recent(out, since)


class _Remote(M):
    name: str = Field(min_length=1)
    url: str
    terms_url: str                                       # where the source allows this kind of reading
    requires_login: Literal[False] = False

    @model_validator(mode="after")
    def _public(self) -> _Remote:
        if not _is_public_https(self.url) or not _is_public_https(self.terms_url):
            raise ValueError("url and terms_url must be public https addresses without a user name or password")
        return self


class FeedSource(_Remote):
    pass


class FeedAdapter:
    """A public RSS or Atom feed."""

    def __init__(self, source: FeedSource, fetch: Fetch = https_get):
        self.name, self.source, self._fetch = source.name, source, fetch

    def discover(self, since: datetime | None = None) -> list[Lead]:
        data = self._fetch(self.source.url, {"Accept": "application/rss+xml, application/atom+xml, application/xml"})
        if b"\x00" in data or b"<!DOCTYPE" in data[:100_000].upper() or b"<!ENTITY" in data.upper():
            raise DiscoveryError("the feed uses XML features that are not accepted")
        try:
            root = ElementTree.fromstring(data)
        except (ElementTree.ParseError, ValueError, LookupError) as e:
            raise DiscoveryError(f"not a readable feed: {e}") from None
        out: list[Lead | None] = []
        for item in (e for e in root.iter() if e.tag.rpartition("}")[2] in ("item", "entry")):
            fields: dict[str, str] = {}
            for child in item:
                tag = child.tag.rpartition("}")[2]
                value = "".join(child.itertext()).strip()
                if tag == "link" and not value and child.get("rel", "alternate") == "alternate":
                    value = child.get("href", "")
                if value:
                    fields.setdefault(tag, value)
            when = next((d for k in ("pubDate", "published", "updated", "date") if (d := _date(fields.get(k)))), None)
            out.append(make_lead(self.name, fields.get("title"), fields.get("link"), fields.get("description") or fields.get("summary"),
                                 when, fields.get("guid") or fields.get("id")))
        return _recent(out, since)


class ApiSource(_Remote):
    """An official, documented API that returns JSON. Field names map to the answer with dotted paths."""
    items: str = ""                                      # path to the list; empty when the answer is the list
    title: str
    link: str | None = None
    summary: str | None = None
    published_at: str | None = None
    key: str | None = None                               # field with a stable id
    token_env: str | None = None                         # name of the environment variable, never the token itself
    token_header: str = "Authorization"
    token_prefix: str = "Bearer "


def _dig(node: Any, path: str | None) -> Any:
    for part in (path or "").split(".") if path else []:
        node = node.get(part) if isinstance(node, dict) else None
    return node


class OfficialApiAdapter:
    def __init__(self, source: ApiSource, fetch: Fetch = https_get, env: Mapping[str, str] | None = None):
        self.name, self.source, self._fetch, self._env = source.name, source, fetch, env

    def discover(self, since: datetime | None = None) -> list[Lead]:
        s, headers = self.source, {"Accept": "application/json"}
        if s.token_env:
            token = (os.environ if self._env is None else self._env).get(s.token_env)
            if not token:
                raise DiscoveryError(f"set {s.token_env} to use this source")
            headers[s.token_header] = s.token_prefix + token
        try:
            rows = _dig(json.loads(self._fetch(s.url, headers)), s.items)
        except ValueError:
            raise DiscoveryError("the answer is not JSON") from None
        if not isinstance(rows, list):
            raise DiscoveryError(f"no list at '{s.items or 'the top level'}' in the answer")
        return _recent((make_lead(self.name, _dig(r, s.title), _dig(r, s.link) if s.link else None, _dig(r, s.summary) if s.summary else None,
                                  _date(_dig(r, s.published_at)) if s.published_at else None, _dig(r, s.key) if s.key else None)
                        for r in rows if isinstance(r, dict)), since)


class DiscoveryRun(M):
    leads: list[Lead]
    errors: dict[str, str]


def discover(adapters: Iterable[DiscoveryAdapter], seen: Iterable[str] = (), since: datetime | None = None) -> DiscoveryRun:
    """Ask every source; one that fails does not hide the others."""
    known, links = set(seen), set()
    run = DiscoveryRun(leads=[], errors={})
    for a in adapters:
        try:
            found = a.discover(since)
        except DiscoveryError as e:
            run.errors[a.name] = str(e)
            continue
        for x in found:
            if x.id not in known and (x.url is None or x.url not in links):
                known.add(x.id)
                links.add(x.url)
                run.leads.append(x)
    return run
