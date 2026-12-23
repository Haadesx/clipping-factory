"""Circuit breaker: stop asking something that is down, try it again later with one probe."""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class _State:
    failures: int = 0
    open_until: float = 0.0
    reason: str = ""
    probing: bool = False


class Breaker:
    """Per process. Workers learn of an outage separately, which costs a few extra calls and no coordination."""

    def __init__(self, failures: int, cooldown_s: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.failures, self.cooldown_s, self.clock = failures, cooldown_s, clock
        self._states: dict[str, _State] = {}
        self._guard = threading.Lock()

    def blocked(self, key: str) -> str | None:
        """Why not to call now, or None. Changes nothing."""
        with self._guard:
            return self._blocked(self._states.get(key))

    def _blocked(self, s: _State | None) -> str | None:
        if s is None or not s.open_until:
            return None
        left = s.open_until - self.clock()
        if left > 0:
            return f"{s.reason}; trying again in {left:.0f} s"
        return f"{s.reason}; one probe is under way" if s.probing else None

    def start(self, key: str) -> str | None:
        """Like ``blocked``, but a None commits the caller to report ``success``, ``failure`` or ``neutral``."""
        with self._guard:
            s = self._states.get(key)
            why = self._blocked(s)
            if why is None and s is not None and s.open_until:
                s.probing = True
            return why

    def success(self, key: str) -> None:
        with self._guard:
            self._states.pop(key, None)

    def neutral(self, key: str) -> None:
        with self._guard:
            if s := self._states.get(key):
                s.probing = False

    def failure(self, key: str, reason: str) -> None:
        with self._guard:
            s = self._states.setdefault(key, _State())
            s.failures += 1
            if s.failures >= self.failures or s.open_until:
                s.open_until, s.reason, s.probing = self.clock() + self.cooldown_s, reason, False

    def block(self, key: str, seconds: float, reason: str) -> None:
        with self._guard:
            s = self._states.setdefault(key, _State())
            s.open_until, s.reason, s.probing = max(s.open_until, self.clock() + seconds), reason, False
