"""Who is asking.

* An **agent** sends ``Authorization: Bearer cfa_...``. It may look, and use the six verbs.
* A **person** signs in with the approval passphrase and gets a cookie. The page never sees the approval token itself; it
  stays in this process. After ``approval.session_minutes`` the browser may still look, but to change something the
  person types the passphrase again.

Browser sessions live in memory: a restart or a new passphrase ends them all.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from clipfactory.core.artifacts import atomic_writer
from clipfactory.orchestrator.approval import Authority, NotAuthorised

Role = Literal["agent", "viewer", "operator"]
PREFIX = "cfa_"
TRIES, WINDOW_S = 8, 60.0


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


# ------------------------------------------------------------------ the agent
class AgentKey:
    """One random token for the agent. We keep its hash; it is shown once, when it is made."""

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "operator" / "agent-token.json"

    def make(self) -> str:
        token = PREFIX + secrets.token_urlsafe(32)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o750)
        with atomic_writer(self.path, mode=0o600) as f:
            f.write(json.dumps({"sha256": _digest(token)}).encode())
        return token

    def matches(self, token: str) -> bool:
        try:
            known = json.loads(self.path.read_text())["sha256"]
        except (OSError, ValueError, KeyError):
            return False
        return token.startswith(PREFIX) and hmac.compare_digest(_digest(token), known)


# ------------------------------------------------------------------ people
@dataclass
class Session:
    name: str
    credential: str = field(repr=False)                  # the signed token from ``Authority``; never leaves this process
    decide_until: float
    look_until: float
    stamp: tuple[int, int, int] | None
    csrf: str = field(default_factory=lambda: secrets.token_hex(24), repr=False)


@dataclass(frozen=True)
class Who:
    role: Role
    name: str
    credential: str | None = field(default=None, repr=False)
    csrf: str | None = field(default=None, repr=False)
    decide_until: float | None = None


class SlowDown(Exception):
    def __init__(self, seconds: int) -> None:
        self.seconds = seconds
        super().__init__(f"too many tries; wait {seconds} seconds")


class Sessions:
    def __init__(self, authority: Authority, look_days: int, decide_minutes: int) -> None:
        self.authority, self.look_s, self.decide_s = authority, look_days * 86400.0, decide_minutes * 60.0
        self._open: dict[str, Session] = {}
        self._tries: list[float] = []
        self._guard, self._one_at_a_time = threading.Lock(), threading.Lock()

    def _stamp(self) -> tuple[int, int, int] | None:
        try:
            s = os.stat(self.authority.path)
            return s.st_ino, s.st_mtime_ns, s.st_size
        except OSError:
            return None

    def _slow_down(self) -> None:
        """For everybody together: behind a proxy all callers look the same, and each try costs 32 MB and 0.1 s."""
        now = time.monotonic()
        with self._guard:
            self._tries = [t for t in self._tries if now - t < WINDOW_S]
            if len(self._tries) >= TRIES:
                raise SlowDown(int(WINDOW_S - (now - self._tries[0])) + 1)
            self._tries.append(now)

    def sign_in(self, passphrase: str) -> tuple[str, Session]:
        """(cookie value, session). Raises ``SlowDown`` or ``NotAuthorised``."""
        self._slow_down()
        with self._one_at_a_time:
            credential = self.authority.token(passphrase)
            person, _ = self.authority.person(credential)
        now = time.time()
        session = Session(person.name, credential, now + self.decide_s, now + self.look_s, self._stamp())
        sid = secrets.token_urlsafe(32)
        with self._guard:
            self._tries = []
            self._open = {k: s for k, s in self._open.items() if s.look_until > now}
            while len(self._open) >= 50:
                self._open.pop(next(iter(self._open)))
            self._open[_digest(sid)] = session
        return sid, session

    def find(self, sid: str | None) -> Who | None:
        if not sid:
            return None
        with self._guard:
            s = self._open.get(_digest(sid))
            if s is None or time.time() > s.look_until or s.stamp != self._stamp():
                self._open.pop(_digest(sid), None)
                return None
        try:                                             # the approval file has the last word, not our own clock
            if time.time() < s.decide_until:
                self.authority.person(s.credential)
                return Who("operator", s.name, s.credential, s.csrf, s.decide_until)
        except NotAuthorised:
            pass
        return Who("viewer", s.name, None, s.csrf)

    def sign_out(self, sid: str | None) -> None:
        with self._guard:
            self._open.pop(_digest(sid or ""), None)
