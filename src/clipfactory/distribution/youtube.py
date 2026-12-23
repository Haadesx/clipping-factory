"""Uploads to the operator's own YouTube channel. Off by default; never tried against YouTube itself.

Written from the official pages, read 2026-12-23:
  https://developers.google.com/youtube/v3/docs/videos/insert
  https://developers.google.com/youtube/data/reference/rest/v3/videos
  https://developers.google.com/youtube/data/guides/using_resumable_upload_protocol
  https://developers.google.com/youtube/data/revision_history

Three facts there shape this file. A missing ``privacyStatus`` means *public* since 2026-11-02. A missing
``hasPaidProductPlacement`` no longer means false since 2026-11-16. ``publishAt`` makes a private video public at that
time. So all three are decided here and nothing is left to a default.

No double posts: the address of the upload session is stored before the first byte is sent. A video exists only once
all its bytes arrived in one session, so a retry asks that session what happened before it sends anything. If the
session is gone and the last bytes may have arrived, the answer is ``uncertain`` and a person looks.
"""
from __future__ import annotations

import hashlib
import os
import random
import re
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, BinaryIO
from urllib.parse import urlsplit

import httpx

from ..core.ids import content_hash
from ..core.models import PublishPackage
from .gate import Passed
from .package import post_text
from .publications import Publication
from .settings import OPENNESS, PlatformSpec, YouTubeSettings

UPLOAD = "https://youtube.googleapis.com/upload/youtube/v3/videos"
TOKEN = "https://oauth2.googleapis.com/token"
PARTS = "snippet,status,paidProductPlacementDetails"
RETRYABLE = {500, 502, 503, 504}
LATER = {"quotaExceeded", "rateLimitExceeded", "uploadLimitExceeded", "userRateLimitExceeded"}
_BLOCK = 1024 * 1024


class NotReady(RuntimeError):
    """Refused before anything was sent."""


class Refused(RuntimeError):
    """The platform said no. Nothing was posted."""

    def __init__(self, reason: str, *, later: bool = False) -> None:
        super().__init__(reason)
        self.later = later


class Uncertain(RuntimeError):
    """The video may be there. Do not send it again before a person has looked."""


class Interrupted(RuntimeError):
    """Not finished. Trying again later continues the same upload."""


@dataclass(frozen=True)
class Endpoints:
    """Google's addresses. Anything else is accepted only on this machine, for tests."""
    upload: str = UPLOAD
    token: str = TOKEN

    def __post_init__(self) -> None:
        for given, real in ((self.upload, UPLOAD), (self.token, TOKEN)):
            if given != real and urlsplit(given).hostname != "127.0.0.1":
                raise ValueError("only Google's own addresses or 127.0.0.1 can be used")

    def session_ok(self, url: str) -> bool:
        """The bearer token follows this address, so it has to be Google's."""
        a, b = urlsplit(url), urlsplit(self.upload)
        if b.hostname == "127.0.0.1":
            return (a.scheme, a.netloc) == (b.scheme, b.netloc)
        return a.scheme == "https" and (a.hostname or "").endswith(".googleapis.com") and not a.username


@dataclass(frozen=True)
class Done:
    remote_id: str
    url: str
    privacy: str | None
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _At:
    offset: int


class _Gone:
    pass


Answer = Done | _At | _Gone


class YouTube:
    name = "youtube"
    posts = True

    def __init__(self, own: YouTubeSettings, spec: PlatformSpec, *, env: Mapping[str, str] | None = None, endpoints: Endpoints | None = None,
                 sleep: Callable[[float], None] = time.sleep, tries: int = 5, timeout_s: float = 60.0) -> None:
        if spec.posting.adapter != self.name:
            raise NotReady(f"{spec.name} has no upload adapter")
        self.own, self.spec, self.to = own, spec, endpoints or Endpoints()
        self.env, self.sleep, self.tries = os.environ if env is None else env, sleep, tries
        self._token: str | None = None
        self.http = httpx.Client(timeout=httpx.Timeout(timeout_s), follow_redirects=False)

    def close(self) -> None:
        self.http.close()

    @property
    def account(self) -> str:
        return self.own.account or ""

    # ------------------------------------------------------------ what would be sent
    def missing(self) -> list[str]:
        """What the operator still has to give. Names of variables, never their contents."""
        out = [] if self.own.enabled else ["stages.distribution.youtube.enabled is false"]
        if not self.own.account:
            out.append("stages.distribution.youtube.account is not set")
        if self.own.made_for_kids is None:
            out.append("stages.distribution.youtube.made_for_kids is not set; only you can say it")
        for name in ("client_id_env", "client_secret_env", "refresh_token_env"):
            var = getattr(self.own, name)
            if not var or not self.env.get(var, "").strip():
                out.append(f"{var or name} is not set")
        return out

    def body(self, package: PublishPackage, now: datetime) -> dict[str, Any]:
        """The ``video`` resource. Raises rather than leave a label or the privacy to a default."""
        if package.privacy not in OPENNESS:
            raise NotReady("the post does not say who may see it")
        if self.own.made_for_kids is None or package.paid_label is None or package.ai_label is None:
            raise NotReady("the paid label, the AI label and the made-for-kids answer must all be yes or no")
        snippet: dict[str, Any] = {"title": package.title, "description": post_text(package, self.spec)}
        if self.own.category_id:
            snippet["categoryId"] = self.own.category_id
        status: dict[str, Any] = {"privacyStatus": package.privacy, "selfDeclaredMadeForKids": self.own.made_for_kids, "containsSyntheticMedia": package.ai_label}
        # A time only matters for a post that someone made public. On a private one it would publish it.
        if package.privacy == "public" and package.scheduled_for and package.scheduled_for > now:
            status |= {"privacyStatus": "private", "publishAt": package.scheduled_for.isoformat().replace("+00:00", "Z")}
        return {"snippet": snippet, "status": status, "paidProductPlacementDetails": {"hasPaidProductPlacement": package.paid_label}}

    # ------------------------------------------------------------ sending
    def upload(self, passed: Passed, package: PublishPackage, pub: Publication, save: Callable[..., Publication], now: Callable[[], datetime]) -> Done:
        """``save(**changes)`` must be durable when it returns and must raise if another worker took this over."""
        if not isinstance(passed, Passed) or passed.route != "api" or not passed.fresh:
            raise NotReady("the checks have not just said yes to this upload")
        if (passed.clip_id, passed.platform) != (package.clip_id, self.spec.id) or pub.clip_id != passed.clip_id:
            raise NotReady("the checks said yes to another clip or platform")
        if missing := self.missing():
            raise NotReady("; ".join(missing))
        body = self.body(package, now())
        with open(passed.path, "rb") as f:
            size, digest = _measure(f)
            if digest != passed.render_sha256:
                raise NotReady("the video on disk is not the approved one")
            wanted = content_hash([digest, passed.package_hash])
            pub, at = self._resume(pub, wanted, size, save)
            if isinstance(at, Done):
                return at
            for restart in range(2):
                if not pub.session_url:
                    pub = save(starts=[*pub.starts, now().timestamp()], state="claimed", session_url=None, session_for=wanted, unsure=False)
                    pub, at = save(session_url=self._open(body, size), state="uploading"), 0
                result = self._send(f, size, at, pub, save)
                if isinstance(result, Done):
                    return self._compare(result, body)
                pub, at = save(session_url=None, unsure=False), 0   # the session ended before the last bytes; no video exists
                if restart:
                    break
        raise Interrupted("the upload session expired twice; try again later")

    def _resume(self, pub: Publication, wanted: str, size: int, save: Callable[..., Publication]) -> tuple[Publication, int | Done]:
        """Find out what became of an earlier attempt."""
        if not pub.session_url:
            return pub, 0
        try:
            answer = self._ask(pub.session_url, size)
        except _Again:
            raise Interrupted("YouTube is not answering; the next try asks again what became of the upload") from None
        if isinstance(answer, Done):
            if pub.session_for != wanted:
                answer = Done(answer.remote_id, answer.url, answer.privacy, [*answer.warnings, "An earlier attempt had finished, with the text it had then."])
            return pub, answer
        if isinstance(answer, _Gone):
            if pub.unsure:
                raise Uncertain("the upload session is gone and the last bytes may have arrived")
            return save(session_url=None), 0
        if pub.session_for != wanted:                    # incomplete and out of date: it never becomes a video
            return save(session_url=None, unsure=False), 0
        return save(unsure=False), answer.offset

    def _send(self, f: BinaryIO, size: int, offset: int, pub: Publication, save: Callable[..., Publication]) -> Done | _Gone:
        assert pub.session_url
        url = pub.session_url
        for attempt in range(1, self.tries + 1):
            save(unsure=True)                            # before the bytes: a crash after this line must not look like "nothing sent"
            headers = {"Content-Type": "video/mp4", "Content-Length": str(size - offset)}
            if offset:
                headers["Content-Range"] = f"bytes {offset}-{size - 1}/{size}"
            wait: float | None = None
            try:
                r = self._call("PUT", url, headers=headers, content=_blocks(f, offset))
                answer = self._read(r, size)
                if isinstance(answer, Done):
                    return answer
                if isinstance(answer, _Gone):
                    return answer                        # this request was turned away, and before it the server lacked bytes
            except _Again as e:
                wait = e.after
            except Refused:
                save(unsure=False)
                raise
            self.sleep(_pause(attempt, wait))
            asked = 0
            while True:                                  # never send again before we know what arrived
                try:
                    answer = self._ask(url, size)
                    break
                except _Again as e:
                    asked += 1
                    if asked >= self.tries:
                        raise Interrupted("YouTube is not answering; the next try continues this upload") from None
                    self.sleep(_pause(asked, e.after))
            if isinstance(answer, Done):
                return answer
            if isinstance(answer, _Gone):
                raise Uncertain("the upload session disappeared after bytes were sent")
            offset = answer.offset
            save(unsure=False)
        raise Interrupted(f"not finished after {self.tries} tries; the next try continues this upload")

    # ------------------------------------------------------------ requests
    def _open(self, body: dict[str, Any], size: int) -> str:
        for attempt in range(1, self.tries + 1):
            try:
                r = self._call("POST", self.to.upload, params={"uploadType": "resumable", "part": PARTS, "notifySubscribers": str(self.own.notify_subscribers).lower()},
                               headers={"X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"}, json=body)
                if r.status_code in RETRYABLE:
                    raise _Again(_retry_after(r))
                if r.status_code != 200:
                    raise _refused(r)
                url = r.headers.get("location", "")
                if not self.to.session_ok(url):
                    raise Refused("YouTube answered with an upload address that is not Google's")
                return url
            except _Again as e:                          # no bytes were sent, so opening another session is harmless
                if attempt < self.tries:
                    self.sleep(_pause(attempt, e.after))
        raise Interrupted("YouTube did not open an upload; nothing was sent")

    def _ask(self, url: str, size: int) -> Answer:
        if not self.to.session_ok(url):
            raise NotReady("the stored upload address is not Google's")
        return self._read(self._call("PUT", url, headers={"Content-Length": "0", "Content-Range": f"bytes */{size}"}), size)

    def _read(self, r: httpx.Response, size: int) -> Answer:
        if r.status_code in (200, 201):
            try:
                video = r.json()
                remote_id = str(video["id"])
            except (ValueError, KeyError, TypeError):
                raise Uncertain("YouTube said the upload is complete but gave no video id") from None
            if not re.fullmatch(r"[\w-]{6,20}", remote_id):
                raise Uncertain("YouTube gave a video id we cannot read")
            status = video.get("status") or {}
            return Done(remote_id, f"https://www.youtube.com/watch?v={remote_id}", status.get("privacyStatus"))
        if r.status_code == 308:
            m = re.fullmatch(r"(?:bytes=)?0-(\d+)", r.headers.get("range", "").strip())
            offset = int(m[1]) + 1 if m else 0
            if offset >= size:
                raise _Again(_retry_after(r))            # everything arrived and it is still working on it
            return _At(offset)
        if r.status_code == 404:
            return _Gone()
        if r.status_code in RETRYABLE:
            raise _Again(_retry_after(r))
        raise _refused(r)

    def _call(self, method: str, url: str, *, headers: dict[str, str], **kw: Any) -> httpx.Response:
        for fresh in (False, True):
            try:
                r = self.http.request(method, url, headers={**headers, "Authorization": f"Bearer {self._bearer(fresh)}"}, **kw)
            except httpx.TransportError as e:
                raise _Again(None) from e
            if r.status_code != 401 or fresh or not isinstance(kw.get("content", b""), bytes):
                break                                    # a stream cannot be sent twice from here; the caller asks and goes on
        if r.status_code == 401 and not fresh:
            self._token = None
            raise _Again(0.0)
        return r

    def _bearer(self, fresh: bool = False) -> str:
        """An access token from the refresh token the operator made. It lives in memory only."""
        if self._token is None or fresh:
            data = {"grant_type": "refresh_token"}
            for field_name, var in (("client_id", self.own.client_id_env), ("client_secret", self.own.client_secret_env), ("refresh_token", self.own.refresh_token_env)):
                data[field_name] = self.env.get(var or "", "").strip()
            r = self.http.post(self.to.token, data=data)
            token = r.json().get("access_token") if r.status_code == 200 else None
            if not token:
                raise Refused("Google did not accept the stored sign-in. The operator has to sign in again (docs/PUBLISHING.md)", later=True)
            self._token = str(token)
        return self._token

    def _compare(self, done: Done, body: dict[str, Any]) -> Done:
        asked = body["status"]["privacyStatus"]
        if done.privacy and OPENNESS.get(done.privacy, 9) > OPENNESS[asked]:
            return Done(done.remote_id, done.url, done.privacy, [*done.warnings, f"YouTube shows the video as {done.privacy} although {asked} was asked for. Change it now by hand."])
        return done


class _Again(Exception):
    def __init__(self, after: float | None) -> None:
        super().__init__("try again")
        self.after = after


def _measure(f: BinaryIO) -> tuple[int, str]:
    digest = hashlib.file_digest(f, "sha256").hexdigest()
    return f.tell(), digest


def _blocks(f: BinaryIO, offset: int) -> Iterator[bytes]:
    f.seek(offset)
    while block := f.read(_BLOCK):
        yield block


def _pause(attempt: int, after: float | None) -> float:
    return min(after, 600.0) if after is not None else min(64.0, 2.0 ** attempt) * random.uniform(0.5, 1.0)


def _retry_after(r: httpx.Response) -> float | None:
    try:
        return max(0.0, float(r.headers["retry-after"]))
    except (KeyError, ValueError):
        return None


def _refused(r: httpx.Response) -> Refused:
    """Only the short reason word is kept. A body can echo what we sent."""
    try:
        error = r.json()["error"]
        reason = str((error.get("errors") or [{}])[0].get("reason") or error.get("status") or "")
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        reason = ""
    reason = reason if re.fullmatch(r"\w{2,60}", reason) else "no reason given"
    return Refused(f"YouTube refused the upload: {reason} ({r.status_code})", later=reason in LATER)

