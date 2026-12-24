"""Proof that a person is answering.

A person types a passphrase; we keep a salted scrypt hash of it. A correct passphrase can be exchanged for a session
token that expires, so that a web page need not ask for every clip.

What this protects against depends on the unix accounts (docs/OPERATIONS.md). When the agent runs under the same account
as the factory, it can write the database and this file, so the passphrase only stops mistakes and simple misuse.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import stat
from pathlib import Path

from clipfactory.core import host
from clipfactory.core.config import Config
from clipfactory.core.db import Store
from clipfactory.core.models import Actor

N, R, P = 2 ** 15, 8, 1                                  # 32 MB and about 0.1 s for each guess
MIN_LENGTH = 10
_FAILURES = "approval.failures"
FREE_TRIES = 5


class NotAuthorised(Exception):
    def __init__(self, why: str, fix: str) -> None:
        self.why, self.fix = why, fix
        super().__init__(why)


def _hash(passphrase: str, salt: bytes, n: int = N, r: int = R, p: int = P) -> bytes:
    return hashlib.scrypt(passphrase.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * 1024 * 1024, dklen=32)


class Authority:
    def __init__(self, cfg: Config, store: Store) -> None:
        self.path = cfg.approval.credential_file or cfg.paths.data_dir / "operator" / "approval.json"
        self.minutes, self.store = cfg.approval.session_minutes, store

    # -------------------------------------------------------------- setting it
    @property
    def is_set(self) -> bool:
        try:
            return self.path.is_file()
        except PermissionError:
            return True

    def set_passphrase(self, name: str, new: str, old: str | None = None) -> Path:
        """The caller makes sure that a person is typing. A change needs the old passphrase."""
        if self.is_set:
            self.check(old or "")
        if len(new) < MIN_LENGTH:
            raise NotAuthorised(f"a passphrase needs at least {MIN_LENGTH} characters", "Use a short sentence that you can remember.")
        if not name.strip():
            raise NotAuthorised("the approval needs a name to put on record", "Give your name with --name.")
        salt = secrets.token_bytes(16)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o750)
        tmp = self.path.with_name(f".{self.path.name}.{secrets.token_hex(4)}")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)   # never readable by others, not even for a moment
        data = {"name": name.strip(), "salt": salt.hex(), "hash": _hash(new, salt).hex(), "n": N, "r": R, "p": P, "session": secrets.token_hex(32)}
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
            f.flush()
            host.fsync(f.fileno())
        os.replace(tmp, self.path)
        return self.path

    def _read(self) -> dict:
        if not self.is_set:
            raise NotAuthorised("no approval passphrase has been set, so nobody can approve yet",
                                "At a terminal, run: clipfactory operator setup")
        try:
            return json.loads(self.path.read_text())
        except PermissionError:
            raise NotAuthorised("this account may not read the approval file, so it cannot approve", "Approve from the account that runs the factory.") from None
        except (OSError, ValueError):
            raise NotAuthorised("the approval file cannot be read", f"Restore {self.path} or set a new passphrase.") from None

    # -------------------------------------------------------------- checking it
    def check(self, passphrase: str) -> Actor:
        data = self._read()
        now = self.store.clock()
        state = self.store.get_setting(_FAILURES, {"count": 0, "until": 0})
        if now < state["until"]:
            raise NotAuthorised("too many wrong passphrases", f"Try again in {int(state['until'] - now) + 1} seconds.")
        good = hmac.compare_digest(_hash(passphrase, bytes.fromhex(data["salt"]), data["n"], data["r"], data["p"]).hex(), data["hash"])
        count = 0 if good else state["count"] + 1
        wait = 0 if count < FREE_TRIES else min(3600, 30 * 2 ** (count - FREE_TRIES))
        if count or state["count"]:
            self.store.set_setting(_FAILURES, {"count": count, "until": now + wait})
        if not good:
            raise NotAuthorised("the passphrase is wrong", "Try again.")
        return Actor(name=data["name"], kind="human")

    def token(self, passphrase: str) -> str:
        """For a web session. Signed with a key from the approval file, so setting a new passphrase ends all sessions."""
        actor = self.check(passphrase)
        body = base64.urlsafe_b64encode(json.dumps({"name": actor.name, "until": self.store.clock() + self.minutes * 60}).encode()).decode()
        return f"cfs.{body}.{self._sign(body)}"

    def _sign(self, body: str) -> str:
        return hmac.new(bytes.fromhex(self._read()["session"]), body.encode(), hashlib.sha256).hexdigest()

    def person(self, credential: str | None) -> tuple[Actor, str]:
        """(who, how) from a passphrase or a session token. Raises ``NotAuthorised``."""
        if not credential:
            raise NotAuthorised("only a person can decide, and nobody has identified themselves", "Run this yourself at a terminal; it asks for your passphrase.")
        if not credential.startswith("cfs."):
            return self.check(credential), "cli"
        try:
            _, body, sig = credential.split(".")
            data = json.loads(base64.urlsafe_b64decode(body)) if hmac.compare_digest(self._sign(body), sig) else None
        except ValueError:
            data = None
        if data is None:
            raise NotAuthorised("this session is not valid", "Sign in again.")
        if self.store.clock() > data["until"]:
            raise NotAuthorised("this session has ended", "Sign in again.")
        return Actor(name=data["name"], kind="human"), "web_session"

    # -------------------------------------------------------------- how good the protection is
    def weaknesses(self) -> list[str]:
        """Plain statements about the approval file as seen from this account."""
        if not self.is_set:
            return ["no passphrase is set"]
        out = []
        try:
            info = self.path.stat()
        except OSError:
            return out
        if info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            out.append("other accounts can change the approval file")
        if info.st_mode & stat.S_IROTH:
            out.append("every account can read the approval file")
        if os.access(self.path, os.W_OK) or os.access(self.path.parent, os.W_OK):
            out.append("this account can replace the approval file; if the agent also runs under it, the passphrase only stops mistakes")
        return out
