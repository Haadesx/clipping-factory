"""Numbers that platforms and campaigns report, kept as snapshots over time.

Three counts look alike and are not: ``views`` (a play started), engaged views (YouTube: watched past the opening) and
``qualified_views`` (what a payer counts). Each goes in its own place. ``qualified_views`` is only filled from a column
the operator named as such; engaged views are kept in ``extra`` and are never used as qualified ones.
"""
from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, model_validator

from ..core.db import Store
from ..core.models import Clip, M, MetricsSnapshot, Publication
from ..distribution.publications import everything
from ..distribution.publish import remote_id_of

COUNTS = ("views", "qualified_views", "engaged_views", "likes", "comments", "shares")
_EMPTY = {"", "-", "--", "n/a", "na", "null", "none", "\u2013", "\u2014"}


class CsvFormat(M):
    """Which column holds what. Exports change their headings, so this is settings, and a missing column is an error."""
    name: str = Field(min_length=1)
    platform: str | None = None                          # one platform for the whole file, or:
    platform_column: str | None = None
    clip_id: str | None = None                           # at least one of these three finds the clip
    video_id: str | None = None
    url: str | None = None
    captured_at: str | None = None                       # None: the whole file has one time, given on import
    date_format: str = "%Y-%m-%d"
    views: str | None = None
    qualified_views: str | None = None
    engaged_views: str | None = None
    likes: str | None = None
    comments: str | None = None
    shares: str | None = None
    avg_watch_s: str | None = None
    source: Literal["manual", "campaign_dashboard", "official_api"] = "manual"

    @model_validator(mode="after")
    def _enough(self) -> CsvFormat:
        if bool(self.platform) == bool(self.platform_column):
            raise ValueError("give either platform or platform_column")
        if not (self.clip_id or self.video_id or self.url):
            raise ValueError("name a column that says which video a row is about")
        given = [c for c in (getattr(self, k) for k in (*COUNTS, "avg_watch_s")) if c]
        if not given:
            raise ValueError("name at least one column with numbers")
        if twice := {c for c in given if given.count(c) > 1}:
            raise ValueError(f"the column '{min(twice)}' is used for two different counts; raw and qualified views are not the same thing")
        return self


OURS = CsvFormat(name="our own sheet", platform_column="platform", url="post_url", captured_at="date", views="views", qualified_views="qualified_views",
                 engaged_views="engaged_views", likes="likes", comments="comments", shares="shares", avg_watch_s="avg_watch_s")


class Row(M):
    row: int
    platform: str
    clip_id: str | None = None
    video_id: str | None = None
    captured_at: datetime
    numbers: dict[str, float]


class Problem(M):
    row: int
    message: str


class Batch(M):
    source: Literal["manual", "campaign_dashboard", "official_api"]
    rows: list[Row] = Field(default_factory=list)
    problems: list[Problem] = Field(default_factory=list)
    covers: tuple[date, date] | None = None


class Imported(M):
    added: int = 0
    unchanged: int = 0
    unknown_videos: list[str] = Field(default_factory=list)
    problems: list[Problem] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


def count(text: str) -> int | None:
    """'1,234' to 1234. '1.2K' is refused: it is rounded, and rounded numbers make false growth."""
    s = text.strip()
    if s.lower() in _EMPTY:
        return None
    if not re.fullmatch(r"\d{1,3}(,\d{3})+|\d+(\.0+)?", s):
        raise ValueError(f"cannot read '{s[:20]}' as a whole number")
    return int(float(s.replace(",", "")))


def seconds(text: str) -> float | None:
    """'34.5', '0:34' or '1:02:03'."""
    s = text.strip()
    if s.lower() in _EMPTY:
        return None
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return float(s)
    if re.fullmatch(r"(\d+:)?\d{1,2}:\d{2}", s):
        out = 0.0
        for part in s.split(":"):
            out = out * 60 + int(part)
        return out
    raise ValueError(f"cannot read '{s[:20]}' as a length of time")


def read_csv(data: str | bytes | Path, fmt: CsvFormat, *, captured_at: datetime | None = None) -> Batch:
    raw = data.read_bytes() if isinstance(data, Path) else data.encode() if isinstance(data, str) else data
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    wanted = [c for c in (fmt.platform_column, fmt.clip_id, fmt.video_id, fmt.url, fmt.captured_at, *(getattr(fmt, k) for k in (*COUNTS, "avg_watch_s"))) if c]
    if lost := [c for c in wanted if c not in (reader.fieldnames or [])]:
        raise ValueError(f"the file has no column {', '.join(repr(c) for c in lost)}; it has {', '.join(reader.fieldnames or ['nothing'])}")
    if fmt.captured_at is None and (captured_at is None or captured_at.tzinfo is None):
        raise ValueError("say when these numbers were read, with a time zone")
    batch = Batch(source=fmt.source)
    for n, r in enumerate(reader, start=2):
        def cell(column: str | None, r: dict[str, str | None] = r) -> str:
            return (r.get(column) or "").strip() if column else ""
        try:
            platform = fmt.platform or cell(fmt.platform_column).lower()
            if not platform:
                raise ValueError("no platform")
            at = _day_end(datetime.strptime(cell(fmt.captured_at), fmt.date_format)) if fmt.captured_at else captured_at
            assert at
            numbers = {k: float(v) for k in COUNTS if (v := count(cell(getattr(fmt, k)))) is not None}
            if (w := seconds(cell(fmt.avg_watch_s))) is not None:
                numbers["avg_watch_s"] = w
            clip, video = cell(fmt.clip_id) or None, cell(fmt.video_id) or None
            if not video and (link := cell(fmt.url)):
                video = remote_id_of(platform, link)
                if not video and not clip:
                    raise ValueError("this link holds no video id; add a clip id column")
            if not numbers or not (clip or video):
                raise ValueError("no numbers" if clip or video else "nothing says which video this is")
            batch.rows.append(Row(row=n, platform=platform, clip_id=clip, video_id=video, captured_at=at, numbers=numbers))
        except ValueError as e:
            batch.problems.append(Problem(row=n, message=str(e)))
    return batch


def _day_end(d: datetime) -> datetime:
    """A date without a time means the end of that day, so that a post of that day is not measured before it existed."""
    if d.tzinfo is None:
        d = d.replace(tzinfo=UTC)
    return d if d.time() != time(0) else d + timedelta(days=1) - timedelta(seconds=1)


_YT = {"views": "views", "engagedViews": "engaged_views", "likes": "likes", "comments": "comments", "shares": "shares", "averageViewDuration": "avg_watch_s"}


def read_youtube_analytics(data: str | dict[str, Any], *, start: date, end: date) -> Batch:
    """The answer of ``reports.query`` with ``dimensions=video``
    (https://developers.google.com/youtube/analytics/reference/reports/query). It holds totals for start..end only."""
    doc = json.loads(data) if isinstance(data, str) else data
    names = [c["name"] for c in doc.get("columnHeaders", [])]
    if not names or names[0] != "video" or any(d in names for d in ("day", "month")):
        raise ValueError("ask for dimensions=video, and nothing else, so that each row is one video's total")
    batch = Batch(source="official_api", covers=(start, end))
    for n, values in enumerate(doc.get("rows", []), start=1):
        r = dict(zip(names, values, strict=True))
        batch.rows.append(Row(row=n, platform="youtube", video_id=str(r["video"]), captured_at=_day_end(datetime.combine(end, time(0))),
                              numbers={ours: float(r[theirs]) for theirs, ours in _YT.items() if r.get(theirs) is not None}))
    return batch


def import_batch(store: Store, batch: Batch) -> Imported:
    """Importing a file twice changes nothing. Rows about videos we do not know are listed, never guessed."""
    out = Imported(problems=list(batch.problems))
    posts = [p for p in everything(store) if p.state == "posted"]
    by_video = {(p.platform, p.remote_id): p for p in posts if p.remote_id}
    by_clip = {(p.platform, p.clip_id): p for p in posts}
    for r in batch.rows:
        post = by_video.get((r.platform, r.video_id)) if r.video_id else by_clip.get((r.platform, r.clip_id or ""))
        clip_id = post.clip_id if post else r.clip_id
        if r.clip_id and post and post.clip_id != r.clip_id:
            out.problems.append(Problem(row=r.row, message=f"the clip id says {r.clip_id} and the video belongs to {post.clip_id}"))
            continue
        if not clip_id or store.get(Clip, clip_id) is None:
            out.unknown_videos.append(r.video_id or r.clip_id or "?")
            continue
        if why := _impossible(r, post, batch):
            out.problems.append(Problem(row=r.row, message=why))
            continue
        whole = {k: int(v) for k, v in r.numbers.items() if k not in ("avg_watch_s", "engaged_views")}
        extra: dict[str, Any] = {"engaged_views": int(r.numbers["engaged_views"])} if "engaged_views" in r.numbers else {}
        if batch.covers:
            extra["covers"] = [d.isoformat() for d in batch.covers]
        snap = MetricsSnapshot(clip_id=clip_id, platform=r.platform, captured_at=r.captured_at, source=batch.source, avg_watch_s=r.numbers.get("avg_watch_s"), extra=extra, **whole)
        history = store.metrics(clip_id, r.platform)
        same = next((s for s in history if s.captured_at == snap.captured_at), None)
        if same == snap:
            out.unchanged += 1
            continue
        if same and same.source != snap.source:
            snap = snap.model_copy(update={"captured_at": snap.captured_at + timedelta(milliseconds=1 + ["manual", "campaign_dashboard", "official_api"].index(snap.source))})
            if any(s == snap for s in history):
                out.unchanged += 1
                continue
        store.add_metrics(snap)
        out.added += 1
        before = next((s for s in reversed(history) if s.captured_at < snap.captured_at and s.source == snap.source), None)
        for k in ("views", "qualified_views"):
            a, b = getattr(before, k) if before else None, getattr(snap, k)
            if a is not None and b is not None and b < a:
                out.notes.append(f"{clip_id}: {k.replace('_', ' ')} fell from {a:,} to {b:,}. Platforms do remove views; look if it is large.")
    return out


def _impossible(r: Row, post: Publication | None, batch: Batch) -> str | None:
    views, qualified, engaged = (r.numbers.get(k) for k in ("views", "qualified_views", "engaged_views"))
    if views is not None and qualified is not None and qualified > views:
        return "more qualified views than views; the columns are probably swapped"
    if views is not None and engaged is not None and engaged > views:
        return "more engaged views than views; the columns are probably swapped"
    if post and post.posted_at:
        if r.captured_at < post.posted_at:
            return "these numbers are older than the post"
        if batch.covers and batch.covers[0] > post.posted_at.date():
            return f"the report starts on {batch.covers[0]}, after the post went up, so it is not the total"
    return None


# ---------------------------------------------------------------- reading
class Reading(M):
    value: float
    at: datetime
    source: str


def value(snap: MetricsSnapshot, name: str) -> float | None:
    return snap.extra.get("engaged_views") if name == "engaged_views" else getattr(snap, name)


def latest(store: Store, clip_id: str, platform: str, name: str = "views") -> Reading | None:
    """The newest known value of one count, with where it came from."""
    for s in reversed(store.metrics(clip_id, platform)):
        if (v := value(s, name)) is not None:
            return Reading(value=v, at=s.captured_at, source=s.source)
    return None


def at_age(snaps: Iterable[MetricsSnapshot], posted_at: datetime, days: float, name: str = "views", slack: float = 0.25) -> Reading | None:
    """The value when the post was ``days`` old. Posts of different ages cannot be compared, so a reading more than
    ``slack`` of the age away is not used."""
    want, best = timedelta(days=days), None
    for s in snaps:
        v, off = value(s, name), abs((s.captured_at - posted_at) - want)
        if v is not None and off <= want * slack and (best is None or off < best[0]):
            best = (off, Reading(value=v, at=s.captured_at, source=s.source))
    return best[1] if best else None
