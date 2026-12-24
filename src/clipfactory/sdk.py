"""The six verbs for Python programs, and the event stream.

    from clipfactory.sdk import Client
    cf = Client.local("config/clipfactory.local.yaml")                        # this account's own factory
    cf = Client.command(["sudo", "-n", "-u", "clipfactory", "/opt/clipfactory/bin/agent-verbs"])   # another account's
    use = cf.add("talk.mp4", creator="self", grant="own-footage")["data"]["use_id"]
    done = cf.wait(cf.run(use, clips=3)["data"]["job_id"])

Every method returns the answer of ``service.Factory`` unchanged. There is no way in here to approve, confirm, accept or
switch anything. ``python -m clipfactory.sdk events --follow`` prints what happens as one JSON object per line.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import traceback
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

VERBS = ("add", "run", "status", "review", "retry", "doctor")
BUSY = ("queued", "running")
Reply = dict[str, Any]
Call = Callable[[str, dict[str, Any]], Reply]


def trouble(what: str, why: str, fix: str, *, state: str = "error", who: str = "operator") -> Reply:
    return {"ok": False, "state": state, "data": {}, "blocked_by": [{"what": what, "why": why, "fix": fix, "who": who}], "next": []}


def for_agent(reply: Reply) -> Reply:
    """The same answer with ``next`` cut down to the six verbs. What only a person may run moves to ``person``."""
    mine, theirs = [], []
    for step in reply["next"]:
        (mine if step.split()[1:2] and step.split()[1] in VERBS else theirs).append(step)
    return {**reply, "next": mine, "person": theirs}


class Client:
    def __init__(self, call: Call) -> None:
        self._call = call

    # -------------------------------------------------------------- where the factory is
    @classmethod
    def local(cls, config: str | Path | None = None) -> Client:
        """In this process. The factory is opened for each call, so a changed config or a restored database is seen."""
        def call(verb: str, args: dict[str, Any]) -> Reply:
            from clipfactory.core.config import Config, ConfigError
            from clipfactory.core.secretscan import redact
            from clipfactory.service import Factory
            try:
                with Factory(Config.load(config)) as f:
                    return getattr(f, verb)(**args)
            except ConfigError as e:
                return trouble("config", str(e), "Correct the config file, then run: clipfactory config check", state="bad_config")
            except Exception as e:  # noqa: BLE001 - the caller gets an answer; the details go to stderr
                print(redact(traceback.format_exc()), file=sys.stderr)
                return trouble("factory", redact(f"{type(e).__name__}: {e}")[:500], "This is a bug. The details are on stderr.", who="factory")
        return cls(call)

    @classmethod
    def command(cls, argv: Sequence[str] = ("clipfactory",), *, timeout_s: float = 120.0) -> Client:
        """Through the command line: another account (``agent-verbs``) or another release."""
        def call(verb: str, args: dict[str, Any]) -> Reply:
            line = [*argv, verb, *_to_argv(args)]
            try:
                done = subprocess.run(line, capture_output=True, text=True, timeout=timeout_s, stdin=subprocess.DEVNULL, check=False)
                reply = json.loads(done.stdout)
            except subprocess.TimeoutExpired:
                return trouble("command", f"no answer within {timeout_s:g} seconds", "See: clipfactory doctor")
            except OSError as e:
                return trouble("command", f"{argv[0]} cannot be started: {e.strerror}", "Check the path and the permission to run it.")
            except ValueError:
                return trouble("command", f"exit code {done.returncode} and no JSON: {done.stderr.strip()[-300:]}", "Run it by hand to see why.")
            return reply
        return cls(call)

    # -------------------------------------------------------------- the six verbs
    def add(self, path: str | Path, *, creator: str, grant: str, campaign: str | None = None, title: str | None = None, niche: str | None = None,
            url: str | None = None, paid: bool = False) -> Reply:
        return self._call("add", {"path": str(path), "creator_id": creator, "grant_id": grant, "campaign_id": campaign, "title": title, "niche": niche, "url": url, "paid": paid})

    def run(self, use_id: str, *, clips: int = 3, style: str = "auto", profile: str = "shorts", selector: str = "auto") -> Reply:
        return self._call("run", {"use_id": use_id, "clips": clips, "style": style, "profile": profile, "selector": selector})

    def status(self, id: str | None = None) -> Reply:  # noqa: A002
        return self._call("status", {"id": id})

    def review(self, clip_id: str | None = None) -> Reply:
        return self._call("review", {"clip_id": clip_id})

    def retry(self, id: str) -> Reply:  # noqa: A002
        return self._call("retry", {"id": id})

    def doctor(self) -> Reply:
        return self._call("doctor", {})

    # -------------------------------------------------------------- a convenience for programs
    def wait(self, id: str, *, timeout_s: float = 7200.0, poll_s: float = 5.0) -> Reply:  # noqa: A002
        """Asks ``status`` until the work has ended or is blocked. On timeout the last answer comes back with state ``timeout``."""
        end = time.monotonic() + timeout_s
        while (now := self.status(id))["state"] in BUSY:
            if time.monotonic() >= end:
                return {**now, "ok": False, "state": "timeout"}
            time.sleep(min(poll_s, max(0.0, end - time.monotonic())))
        return now


_POSITIONAL = {"path", "use_id", "id", "clip_id"}


def _to_argv(args: dict[str, Any]) -> list[str]:
    """Options first, then ``--`` and the ids, so that a name that starts with a dash is not read as an option."""
    options, ids = [], []
    for name, value in args.items():
        if value is None or value is False:
            continue
        if name in _POSITIONAL:
            ids.append(str(value))
        else:
            flag = "--" + name.removesuffix("_id")
            options += [flag] if value is True else [f"{flag}={value}"]
    return [*options, *(["--", *ids] if ids else [])]


# ------------------------------------------------------------------ what happened
def events(config: str | Path | None = None, *, after: int = 0, follow: bool = False, kinds: Sequence[str] = (), poll_s: float = 1.0) -> Iterator[dict[str, Any]]:
    """Events with an id above ``after``, oldest first. Remember the last id you handled and nothing is missed or seen twice."""
    from clipfactory.core.config import Config
    from clipfactory.core.db import Store
    from clipfactory.core.events import Events
    with Store.open(Config.load(config)) as store:
        log = Events(store)
        while batch := log.tail(after, kinds=list(kinds) or None):
            for e in batch:
                after = e.id or after
                yield e.model_dump(mode="json")
        if follow:
            for found in log.subscribe(after, kinds=list(kinds) or None, poll_s=poll_s):
                if found is not None:
                    yield found.model_dump(mode="json")


def main(argv: list[str] | None = None) -> int:
    from clipfactory.core.config import ConfigError
    ap = argparse.ArgumentParser(prog="python -m clipfactory.sdk", description="What happened in the factory, one JSON object per line.")
    ap.add_argument("what", choices=["events"])
    ap.add_argument("--after", type=int, default=0, help="only events with a higher id")
    ap.add_argument("--kind", action="append", default=[], help="a kind, or a group such as clip. (may be given more than once)")
    ap.add_argument("--follow", action="store_true", help="stay and print new ones")
    ap.add_argument("--config")
    a = ap.parse_args(argv)
    try:
        for e in events(a.config, after=a.after, follow=a.follow, kinds=a.kind):
            print(json.dumps(e, ensure_ascii=False), flush=True)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    except (KeyboardInterrupt, BrokenPipeError):
        sys.stderr.close()                               # the reader left; Python would complain while closing stdout
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
