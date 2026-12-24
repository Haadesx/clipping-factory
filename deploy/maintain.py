#!/usr/bin/env python3
"""Daily care: a checked copy of the database for each day and each week, old event files packed. And bringing a copy back.

    clipfactory-maintain                     # what the timer does
    clipfactory-maintain restore FILE        # put a copy back; the present database is kept beside it

The copies hold all state, but not the videos in <data_dir>/artifacts. Copy <data_dir>/backups to another disk yourself.
"""
from __future__ import annotations

import argparse
import contextlib
import gzip
import os
import re
import shutil
import sqlite3
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from clipfactory.core import host
from clipfactory.core.config import Config, ConfigError
from clipfactory.core.db import Store
from clipfactory.orchestrator.worker import lock

DAILY = re.compile(r"clipfactory-(\d{8})T\d{6}Z\.db")        # the name the worker uses when it makes the daily copy itself
WEEKLY = re.compile(r"weekly-\d{4}W\d{2}\.db")
OTHER = re.compile(r"(before-.*\.db|.*\.pre-migration-v.*)")
FRESH_S = 20 * 3600


def problem(db: Path) -> str | None:
    try:
        with contextlib.closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as c:
            state = c.execute("PRAGMA integrity_check").fetchone()[0]
            c.execute("SELECT max(version) FROM schema_migrations").fetchone()
        return None if state == "ok" else str(state)
    except sqlite3.Error as e:
        return str(e)


def care(cfg: Config, *, days: int = 14, weeks: int = 8, zip_after: int = 7, drop_after: int = 180) -> list[str]:
    said: list[str] = []
    db, backups, events = (cfg.paths.resolved(x) for x in ("db", "backups", "events"))
    if not db.is_file():
        return ["there is no database yet, so there is nothing to save"]
    backups.mkdir(parents=True, exist_ok=True)
    copies = sorted(f for f in backups.iterdir() if DAILY.fullmatch(f.name))
    if copies and time.time() - copies[-1].stat().st_mtime < FRESH_S and not (why := problem(copies[-1])):
        said.append(f"{copies[-1].name} is from today and checks out")
    else:
        if copies and (why := problem(copies[-1])):
            said.append(f"{copies[-1].name} is damaged ({why}); it stays for you to look at")
        store = Store(db, migrate=False)
        try:
            copies.append(store.backup(backups / f"clipfactory-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.db"))
        finally:
            store.close()
        said.append(f"saved {copies[-1]} ({copies[-1].stat().st_size / 1e6:.1f} MB), and it checks out")
    year, week, _ = datetime.now(UTC).isocalendar()
    if not (first := backups / f"weekly-{year}W{week:02d}.db").exists():
        tmp = first.with_name(f".{first.name}.tmp")
        shutil.copyfile(copies[-1], tmp)
        os.replace(tmp, first)
        said.append(f"kept as {first.name}")
    for f in [*copies[:-days], *sorted(f for f in backups.iterdir() if WEEKLY.fullmatch(f.name))[:-weeks]]:
        f.unlink()
        said.append(f"removed {f.name}")
    others = sorted((f for d in {backups, db.parent} for f in d.iterdir() if f.is_file() and OTHER.fullmatch(f.name)), key=lambda f: f.stat().st_mtime)
    for f in others[:-10]:
        f.unlink()
        said.append(f"removed {f.name}")
    now = time.time()
    for f in events.glob("events-*.jsonl*") if events.is_dir() else ():
        age = (now - f.stat().st_mtime) / 86400
        if age > drop_after:                             # the database still has them
            f.unlink()
            said.append(f"removed {f.name}")
        elif age > zip_after and f.suffix == ".jsonl":
            tmp = f.with_name(f".{f.name}.tmp")
            with f.open("rb") as a, gzip.open(tmp, "wb") as b:
                shutil.copyfileobj(a, b)
            os.utime(tmp, (f.stat().st_atime, f.stat().st_mtime))
            os.replace(tmp, f"{f}.gz")
            f.unlink()
            said.append(f"packed {f.name}")
    for f in Path(os.environ["CLIPFACTORY_LOGS"]).glob("*.log") if os.environ.get("CLIPFACTORY_LOGS") else ():
        if f.stat().st_size > 20_000_000:                # nobody else limits these; journald does it for its own
            with f.open("r+b") as log:
                log.seek(-1_000_000, os.SEEK_END)
                end = log.read()
                log.seek(0)
                log.write(end)
                log.truncate()
            said.append(f"shortened {f.name}")
    return said


def restore(cfg: Config, copy: Path) -> list[str]:
    """Needs a stopped worker. The copy is checked first, and what is there now is moved aside, not deleted."""
    if why := problem(copy):
        raise SystemExit(f"Stopped: {copy} is not a sound database: {why}")
    db = cfg.paths.resolved("db")
    fd = lock(cfg)
    if fd is None:
        raise SystemExit("Stopped: a worker is running. Stop it first: clipfactory-service stop")
    try:
        said = []
        new = db.with_name(f".{db.name}.new")
        shutil.copyfile(copy, new)
        with new.open("rb") as f:
            host.fsync(f.fileno())
        if db.is_file():
            aside = db.with_name(f"{db.name}.before-restore-{time.strftime('%Y%m%dT%H%M%S')}")
            for end in ("", "-wal", "-shm"):
                if (part := Path(f"{db}{end}")).exists():
                    os.replace(part, f"{aside}{end}")
            said.append(f"the database as it was is in {aside}")
        os.replace(new, db)
        return [*said, f"restored {copy.name}"]
    finally:
        os.close(fd)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="clipfactory-maintain", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", nargs="?", choices=["care", "restore"], default="care")
    ap.add_argument("file", nargs="?", type=Path)
    ap.add_argument("--config")
    ap.add_argument("--yes", action="store_true", help="restore without asking")
    a = ap.parse_args(argv)
    os.umask(0o077)
    try:
        cfg = Config.load(a.config)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    if a.what == "restore":
        if a.file is None:
            ap.error("restore needs the file to bring back")
        if not a.yes and (not sys.stdin.isatty() or input(f"Put {a.file} in place of the present database? [y/N] ").strip().lower() != "y"):
            print("Nothing was changed.")
            return 1
        print("\n".join(restore(cfg, a.file)))
        return 0
    print("\n".join(care(cfg)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
