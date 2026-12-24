#!/usr/bin/env python3
"""Install, upgrade and roll back the clip factory. Standard library only.

    ./deploy/install.sh --dry-run          # say what would happen, change nothing
    ./deploy/install.sh                    # install this checkout's last commit, or upgrade to it
    ./deploy/install.sh rollback           # back to the version before
    ./deploy/install.sh list               # versions that are installed

Everything goes under one prefix: releases/<version>-<commit>/ holds one finished version, the link ``current`` says
which one runs. Settings, data and speech models live outside the releases and survive every change. A new version is
tried on a copy of the database first; if anything fails, the old version stays or comes back.

It only touches its own files and its own services: systemd units on Linux, launchd agents on macOS. It opens no port, needs
no root unless ``--scope system`` (Linux only), and starts nothing at boot or login unless you say ``--enable``.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import importlib.util
import json
import os
import platform
import pwd
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SOURCE = Path(__file__).resolve().parents[1]
PYTHON = "3.12"
UNITS = ("clipfactory-worker.service", "clipfactory-api.service", "clipfactory-mcp.service", "clipfactory-backup.service", "clipfactory-backup.timer",
         "clipfactory-inbox.service", "clipfactory-inbox.timer")
MAIN = ("clipfactory-worker.service", "clipfactory-backup.timer")     # what --start and --enable mean
KEEP_RELEASES = 3
MAC, LINUX = sys.platform == "darwin", sys.platform.startswith("linux")
AGENTS = ("worker", "api", "backup")                                  # on macOS: org.clipfactory.<name>
BREW = ("/opt/homebrew", "/usr/local")                                # Apple silicon, Intel


def _host() -> Any:
    """The factory's own answers about this system: one standard-library file, loaded without the package."""
    spec = importlib.util.spec_from_file_location("clipfactory_host", SOURCE / "src/clipfactory/core/host.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


host = _host()


class Stop(Exception):
    """An expected reason to end: what is wrong, and what to do."""


# ------------------------------------------------------------------ where things go
@dataclass(frozen=True)
class Place:
    scope: str                                           # user | system
    prefix: Path
    etc: Path
    data: Path
    account: str                                         # who runs the factory

    @property
    def releases(self) -> Path:
        return self.prefix / "releases"

    @property
    def current(self) -> Path:
        return self.prefix / "current"

    @property
    def config(self) -> Path:
        return self.etc / "config.yaml"

    @property
    def env_file(self) -> Path:
        return self.etc / "clipfactory.env"

    @property
    def models(self) -> Path:
        return self.prefix / "models"

    @property
    def record(self) -> Path:
        return self.prefix / "install.json"

    @property
    def units(self) -> Path:
        return Path("/etc/systemd/system") if self.scope == "system" else Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"

    @property
    def systemctl(self) -> list[str]:
        return ["systemctl", "--no-ask-password"] if self.scope == "system" else ["systemctl", "--user"]

    @property
    def as_account(self) -> list[str]:
        """The factory's own files are only ever made by the factory's account."""
        return ["runuser", "-u", self.account, "--"] if self.scope == "system" else []


def place(a: argparse.Namespace) -> Place:
    if a.scope == "system":
        prefix, etc, data, account = Path("/opt/clipfactory"), Path("/etc/clipfactory"), Path("/srv/clipfactory/data"), a.account or "clipfactory"
    else:
        home = Path.home()
        prefix, etc, data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share") / "clipfactory", Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "clipfactory", None
        account = pwd.getpwuid(os.getuid()).pw_name
    prefix = (a.prefix or prefix).expanduser().absolute()
    if a.prefix:
        etc = prefix / "etc"
    known = json.loads((prefix / "install.json").read_text()) if (prefix / "install.json").is_file() else {}
    if known and known["scope"] != a.scope:
        raise Stop(f"{prefix} holds a {known['scope']} installation; add --scope {known['scope']}")
    data = a.data or known.get("data") or data or prefix / "data"
    p = Place(a.scope, prefix, Path(a.etc or known.get("etc") or etc).expanduser().absolute(), Path(data).expanduser().absolute(), known.get("account") or account)
    for x in (p.prefix, p.etc, p.data):                  # systemd has rules of its own for spaces; a Mac's disks often have one in the name
        if not re.fullmatch(r"[\w./+@ -]+" if MAC and x == p.data else r"[\w./+@-]+", str(x)):
            raise Stop(f"use a path without spaces or special characters: {x}")
    return p


# ------------------------------------------------------------------ doing, or only saying
class Doer:
    def __init__(self, dry: bool) -> None:
        self.dry = dry

    def __call__(self, text: str, fn: Callable[[], Any] | None = None) -> Any:
        print(f"{'would: ' if self.dry else '  - '}{text}", flush=True)
        return fn() if fn and not self.dry else None


def run(argv: Sequence[str | Path], *, env: dict[str, str] | None = None, cwd: Path | None = None, check: bool = True, quiet: bool = False) -> subprocess.CompletedProcess[str]:
    p = subprocess.run([str(x) for x in argv], env=env, cwd=cwd or "/", text=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE if quiet else subprocess.STDOUT, check=False)
    if check and p.returncode:
        tail = "\n".join(((p.stdout or "") + (p.stderr or "")).strip().splitlines()[-15:])
        raise Stop(f"{Path(str(argv[0])).name} {argv[1] if len(argv) > 1 else ''} ended with code {p.returncode}:\n{tail}")
    return p


def write(path: Path, text: str, mode: int = 0o644) -> bool:
    """Whole or not at all. Says whether anything changed."""
    if path.is_file() and path.read_text() == text:
        os.chmod(path, mode)
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(fd, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    return True


def point(link: Path, target: Path) -> None:
    """Swap a link in one step, so there is never a moment without one."""
    tmp = link.with_name(f".{link.name}.{os.getpid()}")
    with contextlib.suppress(FileNotFoundError):
        tmp.unlink()
    tmp.symlink_to(os.path.relpath(target, link.parent))
    os.replace(tmp, link)


# ------------------------------------------------------------------ what the machine has
def gpu_name() -> str | None:
    if not shutil.which("nvidia-smi"):
        return None
    p = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL, check=False)
    return p.stdout.strip().splitlines()[0] if p.returncode == 0 and p.stdout.strip() else None


def ffmpeg_folders() -> list[str]:
    """Where to look before PATH. Homebrew keeps ffmpeg-full, the one that can draw captions, outside PATH."""
    return [f"{b}/opt/ffmpeg-full/bin" for b in BREW if (Path(b) / "opt/ffmpeg-full/bin/ffmpeg").exists()] if MAC else []


def ffmpeg_problem() -> str | None:
    get = "Get it with: brew install ffmpeg-full" if MAC else "On Debian 13 or Ubuntu 24.04: sudo apt install ffmpeg"
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        return f"ffmpeg is not installed. {get}"

    def says(*args: str) -> str:
        return subprocess.run(["ffmpeg", "-hide_banner", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False).stdout
    m = re.match(r"ffmpeg version n?(\d+)", says("-version"))
    if m and int(m[1]) < 6:
        return f"ffmpeg {m[1]} is too old; version 6 or newer is needed. {get}"
    if "libx264" not in says("-encoders"):
        return f"this ffmpeg ({shutil.which('ffmpeg')}) has no libx264; install one that has it. {get}"
    if not re.search(r"^ *[A-Z.]+ ass +", says("-filters"), re.M):
        return f"this ffmpeg ({shutil.which('ffmpeg')}) was built without libass, so it cannot draw captions. {get}" + (
            ". Homebrew's plain ffmpeg leaves libass out; both can be installed side by side" if MAC else "")
    return None


def limits() -> dict[str, str]:
    """Shares of this machine: three quarters of the cores, half of the memory. Edit them with: systemctl edit"""
    cores = host.cores()
    ram_mb = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 1_000_000
    top = max(3000, min(ram_mb // 2, 32_000))
    return {"CPU_QUOTA": f"{max(100, cores * 75)}%", "MEMORY_HIGH": f"{top * 85 // 100}M", "MEMORY_MAX": f"{top}M"}


def has_systemd(p: Place) -> bool:
    return bool(shutil.which("systemctl")) and subprocess.run([*p.systemctl, "show-environment"], capture_output=True, stdin=subprocess.DEVNULL, check=False).returncode == 0


def has_launchd() -> bool:
    return bool(shutil.which("launchctl")) and any(subprocess.run(["launchctl", "print", f"{d}/{os.getuid()}"], capture_output=True, stdin=subprocess.DEVNULL, check=False).returncode == 0 for d in ("gui", "user"))


# ------------------------------------------------------------------ releases
def git(*args: str) -> str | None:
    p = subprocess.run(["git", "-c", f"safe.directory={SOURCE}", "-C", str(SOURCE), *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)
    return p.stdout.strip() if p.returncode == 0 else None


def wanted(ref: str) -> tuple[str, str]:
    """(release name, full commit). Only committed work is installed, so a name always means the same bytes."""
    commit = git("rev-parse", "--verify", f"{ref}^{{commit}}")
    if not commit:
        raise Stop(f"{SOURCE} is not a git checkout with a commit called {ref}. Install from a clone of the repository.")
    project = git("show", f"{commit}:pyproject.toml") or ""
    m = re.search(r'^version = "([\w.+-]+)"', project, re.M)
    return f"{m[1] if m else '0'}-{commit[:12]}", commit


def complete(release: Path) -> dict[str, Any] | None:
    f = release / "release.json"
    return json.loads(f.read_text()) if f.is_file() else None


def installed(p: Place) -> list[dict[str, Any]]:
    found = [r for d in p.releases.glob("*") if (r := complete(d))] if p.releases.is_dir() else []
    return sorted(found, key=lambda r: r["built_at"])


def running_release(p: Place) -> str | None:
    return p.current.resolve().name if p.current.is_symlink() and p.current.exists() else None


def build(p: Place, name: str, commit: str, extras: Sequence[str]) -> None:
    """``release.json`` is written last: a directory without it is a build that did not finish, and is thrown away."""
    home = p.releases / name
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir(parents=True, mode=0o755)
    with tempfile.TemporaryFile() as tar:
        subprocess.run(["git", "-c", f"safe.directory={SOURCE}", "-C", str(SOURCE), "archive", "--format=tar", commit], stdout=tar, check=True, stdin=subprocess.DEVNULL)
        tar.seek(0)
        with tarfile.open(fileobj=tar) as t:
            t.extractall(home, filter="data") if hasattr(tarfile, "data_filter") else t.extractall(home)  # noqa: S202 - our own repository
    env = {k: v for k, v in os.environ.items() if not k.startswith(("VIRTUAL_ENV", "PYTHON"))} | {"UV_PROJECT_ENVIRONMENT": str(home / ".venv")}
    if p.scope == "system":
        env["UV_PYTHON_INSTALL_DIR"] = str(p.prefix / "python")      # readable for the factory's account, unlike root's home
    run(["uv", "sync", "--frozen", "--no-dev", "--compile-bytecode", "--python", PYTHON, *(x for e in extras for x in ("--extra", e))], env=env, cwd=home)
    python = home / ".venv" / "bin" / "python"
    run([python, "-m", "compileall", "-q", home / "src"])
    schema = run([python, "-c", "from clipfactory.core.db import load_migrations as m; print(max(v for v, *_ in m()))"], quiet=True).stdout.strip()
    write(home / "release.json", json.dumps({"name": name, "commit": commit, "extras": list(extras), "schema": int(schema), "built_at": time.time()}, indent=1))


# ------------------------------------------------------------------ settings and wrappers
def keep_free_gb(p: Place) -> int:
    """The example leaves 50 GB of the disk alone. On a small or full disk that would mean no work at all, so there it is a third of what is free."""
    there = next(x for x in (p.data, *p.data.parents) if x.exists())
    return max(5, min(50, int(shutil.disk_usage(there).free / 3e9)))


def first_config(p: Place, *, gpu: bool, release: Path) -> str:
    """The example with this installation's paths. After the first time the file is yours and is never written again."""
    text = (release / "config" / "clipfactory.example.yaml").read_text()
    text = re.sub(r"^  min_free_gb: 50 ", f"  min_free_gb: {keep_free_gb(p)} ", text, flags=re.M)
    for pattern, value in ((r"^  data_dir: \S+", f"  data_dir: {json.dumps(str(p.data)) if ' ' in str(p.data) else p.data}"), (r"^  tasks_file: \S+", f"  tasks_file: {p.current}/config/tasks.yaml"), (r"^      dir: \S+", f"      dir: {json.dumps(f'{p.data}/replay') if ' ' in str(p.data) else f'{p.data}/replay'}")):
        text, n = re.subn(pattern, lambda _, v=value: v, text, flags=re.M)
        if n != 1:
            raise Stop(f"the example config has changed and the installer cannot place '{pattern}' in it; this is a bug")
    return re.sub(r"\A(#[^\n]*\n)+", "# Settings of this installation. Upgrades never change this file. All options: "
                  f"{p.current}/config/clipfactory.example.yaml\n# No secrets here: put them in {p.env_file} and name the variable with api_key_env.\n", text) + (
        "" if gpu or MAC or re.search(r"^resources:", text, re.M) else "\nresources: {gpu: \"off\"}             # no NVIDIA GPU was found when this was installed\n")


ENV_FILE = """# Addresses and keys for the factory, as NAME=value. Only the factory's account may read this file.
#CLIPFACTORY_RIG_URL=http://HOST:PORT/v1
#CLIPFACTORY_RIG_KEY=
#DEEPSEEK_API_KEY=
"""


SUPERVISED = """#!/bin/sh
# Written by deploy/install.py. launchd starts a program again after every bad ending. Two of ours are final: 2, the config is
# wrong, and 3, another one has this data folder. They become a success here, so launchd leaves it at that.
"$@" &
child=$!
trap 'kill -TERM "$child" 2>/dev/null' TERM INT HUP
code=0
wait "$child" || code=$?
while kill -0 "$child" 2>/dev/null; do code=0; wait "$child" || code=$?; done    # a signal ends the first wait early
case $code in 2|3) echo "ended with code $code; not started again until you do it" >&2; exit 0 ;; esac
exit $code
"""

SERVICE = """#!/bin/sh
# Written by deploy/install.py. One command for systemd, launchd and machines with neither.
set -eu
usage() { echo "use: clipfactory-service start|stop|restart|status|enable|disable [worker|api|backup]
enable and disable: at every login (Linux: also at boot, with loginctl enable-linger). Without a name: the worker, and for start, enable and disable the daily backup too." >&2; exit 2; }
verb=${1:-status}; what=${2:-worker}; bin='@PREFIX@/bin'; logs='@PREFIX@/logs'
case "$verb" in start|stop|restart|status|enable|disable|manager) ;; *) usage ;; esac
case "$what" in worker|api|backup) ;; *) usage ;; esac
if [ $# -lt 2 ]; then case "$verb" in start|enable|disable) "$0" "$verb" backup || true ;; esac; fi
if [ "$verb" = restart ]; then "$0" stop "$what"; exec "$0" start "$what"; fi
@MANAGER@
[ "$verb" != manager ] || { echo none; exit 0; }
# Nobody here looks after services, so it becomes a plain process that goes on when the terminal closes.
mkdir -p "$logs"; pid_file="$logs/$what.pid"
runs() { [ -r "$pid_file" ] && kill -0 "$(cat "$pid_file")" 2>/dev/null && ps -o command= -p "$(cat "$pid_file")" | grep -q clipfactory; }
case "$what" in worker) set -- "$bin/clipfactory" worker ;; api) set -- "$bin/clipfactory-api" ;; backup) set -- "$bin/clipfactory-maintain" ;; esac
case "$verb" in
  start) [ "$what" = backup ] && { echo "no daily backup without a service manager; the worker makes a copy a day"; exit 0; }
         trap '' HUP                                      # before the start, or a terminal that closes at once takes it along
         runs || { nohup "$@" >>"$logs/$what.log" 2>&1 </dev/null & echo $! >"$pid_file"; }; echo "$what runs; its words go to $logs/$what.log" ;;
  stop) runs || { echo "$what does not run from here"; exit 0; }
        kill -TERM "$(cat "$pid_file")"; n=0; while runs && [ $n -lt 45 ]; do sleep 1; n=$((n + 1)); done; ! runs && rm -f "$pid_file" ;;
  status) if runs; then echo "running, process $(cat "$pid_file")"; else echo "not running"; fi ;;
  *) echo "nothing here can start it by itself" >&2; exit 1 ;;
esac
"""

SYSTEMD = """unit=clipfactory-$what.service; [ "$what" != backup ] || unit=clipfactory-backup.timer
if [ -f '@UNITS@'/"$unit" ] && @SYSTEMCTL@ show-environment >/dev/null 2>&1; then
  case "$verb" in manager) echo systemd; exit ;; status) exec @SYSTEMCTL@ --no-pager status "$unit" ;; *) exec @SYSTEMCTL@ "$verb" "$unit" ;; esac
fi"""

LAUNCHD = """label=org.clipfactory.$what; plist='@PREFIX@/launchd/'"$label.plist"; login="$HOME/Library/LaunchAgents/$label.plist"
domain="gui/$(id -u)"; launchctl print "$domain" >/dev/null 2>&1 || domain="user/$(id -u)"
loaded() { launchctl print "$domain/$label" >/dev/null 2>&1; }
if [ -f "$plist" ] && launchctl print "$domain" >/dev/null 2>&1; then
  case "$verb" in
    manager) echo launchd ;;
    start) if loaded; then [ "$what" = backup ] || launchctl kickstart "$domain/$label" >/dev/null; else launchctl bootstrap "$domain" "$plist"; fi ;;
    stop) launchctl bootout "$domain/$label" 2>/dev/null || true               # it answers before the program has ended
          n=0; while loaded && [ $n -lt 60 ]; do sleep 1; n=$((n + 1)); done; ! loaded ;;
    enable) mkdir -p "${login%/*}"; cp "$plist" "$login"; launchctl enable "$domain/$label" ;;
    disable) rm -f "$login" ;;
    status) if loaded; then launchctl print "$domain/$label" | grep -E '^[[:space:]]*(state|pid|last exit code) =' ; else echo "not running"; fi
            if [ -f "$login" ]; then echo "starts at login"; else echo "does not start at login"; fi ;;
  esac
  exit
fi"""


def wrappers(p: Place) -> dict[str, str]:
    """Small programs in bin/. They look up ``current`` once at the start, so a running worker keeps its own version."""
    cuda = "" if MAC else '\nfor d in "$root"/.venv/lib/python*/site-packages/nvidia/*/lib; do [ -d "$d" ] && LD_LIBRARY_PATH="$d${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"; done\nexport LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}"'
    system = "/usr/local/bin:/usr/bin:/bin"
    if MAC:                                              # launchd and ssh know nothing of Homebrew
        system = ":".join([*ffmpeg_folders(), *(f"{b}/bin" for b in BREW), "/usr/bin", "/bin", "/usr/sbin", "/sbin"])
    path = f"PATH='{system}'\"${{PATH:+:$PATH}}\"; export PATH\n" if MAC else ""
    head = f"#!/bin/sh\n# Written by deploy/install.py. Changes are lost at the next install.\nset -eu\nroot=$(CDPATH='' cd -- '{p.current}' && pwd -P)\n"
    settings = (f"if [ -r '{p.env_file}' ]; then set -a; . '{p.env_file}'; set +a; fi\nexport CLIPFACTORY_CONFIG='{p.config}' CLIPFACTORY_MODELS='{p.models}'{cuda}\n"
                f"export CLIPFACTORY_ENV_FILE='{p.env_file}' CLIPFACTORY_SERVICE='{p.prefix}/bin/clipfactory-service' CLIPFACTORY_LOGS='{p.prefix}/logs'\n")
    clean = f"""# Nothing of the caller's environment may steer the factory.
for v in $(env | LC_ALL=C sed -nE 's/^((CLIPFACTORY|PYTHON|LD_|DYLD_)[A-Za-z0-9_]*|FFREPORT)=.*/\\1/p'); do unset "$v"; done
PATH={system}; export PATH
"""
    verbs = clean + """no() { printf '{"ok": false, "state": "usage", "data": {}, "blocked_by": [{"what": "command", "why": "%s", "fix": "Use add, run, status, review, retry, doctor or quickstart.", "who": "operator"}], "next": []}\\n' "$1"; exit 2; }
case "${1:-}" in add|run|status|review|retry|doctor) ;; quickstart) case "$#:${2:-}" in 1:|2:--again|2:--json) ;; *) no "quickstart makes clips from the bundled sample only and takes no file" ;; esac ;;
  *) no "this account may only use the six verbs and quickstart" ;; esac
for a in "$@"; do case "$a" in --config|--config=*|--wait) no "--config and --wait are not allowed here" ;; esac; done
"""
    manager = LAUNCHD if MAC else SYSTEMD.replace("@UNITS@", str(p.units)).replace("@SYSTEMCTL@", "systemctl" if p.scope == "system" else "systemctl --user")
    return {
        "clipfactory": head + path + settings.replace(f"CLIPFACTORY_CONFIG='{p.config}'", f"CLIPFACTORY_CONFIG=\"${{CLIPFACTORY_CONFIG:-{p.config}}}\"") + 'exec "$root/.venv/bin/clipfactory" "$@"\n',
        "clipfactory-api": head + path + settings + 'exec "$root/.venv/bin/python" -m clipfactory.api "$@"\n',
        "clipfactory-mcp": head + path + settings + 'exec "$root/.venv/bin/clipfactory-mcp" "$@"\n',
        "clipfactory-maintain": head + path + settings + 'exec "$root/.venv/bin/python" "$root/deploy/maintain.py" "$@"\n',
        "clipfactory-inbox": head + path + settings + 'exec "$root/.venv/bin/python" "$root/scripts/shared_inbox.py" "$@"\n',
        "agent-verbs": head + verbs + settings + 'exec "$root/.venv/bin/clipfactory" "$@" --json\n',
        "agent-mcp": head + clean + settings + 'exec "$root/.venv/bin/clipfactory-mcp"\n',
        "clipfactory-service": SERVICE.replace("@MANAGER@", manager).replace("@PREFIX@", str(p.prefix)),
        **({"clipfactory-supervised": SUPERVISED} if MAC else {}),
    }


def agent_texts(p: Place, release: Path) -> dict[str, str]:
    """launchd's files, by name. No path of ours holds a character that XML would mind; ``place`` sees to it."""
    d = release / "deploy" / "launchd"
    return {name: (d / f"org.clipfactory.{name}.plist.in").read_text().replace("@PREFIX@", str(p.prefix)) for name in AGENTS if (d / f"org.clipfactory.{name}.plist.in").is_file()}


def unit_texts(p: Place, release: Path) -> dict[str, str]:
    d = release / "deploy" / "systemd"
    values = limits() | {"PREFIX": str(p.prefix), "DATA": str(p.data), "ETC": str(p.etc), "TARGET": "multi-user.target" if p.scope == "system" else "default.target",
                         "ACCOUNT": f"User={p.account}\nGroup={p.account}" if p.scope == "system" else "# runs as you",
                         "HARDENING": (d / f"hardening-{p.scope}.conf").read_text().strip()}
    out = {}
    for name in UNITS:
        text = (d / f"{name}.in").read_text()
        for k in ("HARDENING", *values):                 # the hardening text has places to fill as well
            text = text.replace(f"@{k}@", values[k])
        if left := re.findall(r"@[A-Z_]+@", text):
            raise Stop(f"{name} still has {left}; this is a bug")
        out[name] = text
    if not (release / "src" / "clipfactory" / "api" / "__main__.py").is_file():
        out.pop("clipfactory-api.service")
    return out


# ------------------------------------------------------------------ the factory's own state
class Site:
    """Questions to and work on the data directory, always asked through a release's own Python and as the factory's account."""

    def __init__(self, p: Place, release: Path) -> None:
        self.p, self.release = p, release

    def _env(self, **more: str) -> dict[str, str]:
        keep = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "TMPDIR")}
        return keep | {"HOME": pwd.getpwnam(self.p.account).pw_dir, "USER": self.p.account,
                       "CLIPFACTORY_CONFIG": str(self.p.config), "CLIPFACTORY_MODELS": str(self.p.models), "PYTHONDONTWRITEBYTECODE": "1"} | self._tasks() | more

    def _tasks(self) -> dict[str, str]:
        """The settings name the task file under ``current``, which is still the old version, or none, while a new one is tried."""
        mine = f"{self.p.current}/config/tasks.yaml" in (self.p.config.read_text() if self.p.config.is_file() else "")
        return {"CLIPFACTORY__LLM__TASKS_FILE": str(self.release / "config/tasks.yaml")} if mine else {}

    def python(self, code: str, *args: str | Path, **env: str) -> str:
        return run([*self.p.as_account, self.release / ".venv/bin/python", "-c", code, *args], env=self._env(**env), quiet=True).stdout.strip()

    @property
    def db(self) -> Path:
        return Path(self.python("from clipfactory.core.config import Config; print(Config.load().paths.resolved('db'))"))

    def worker_runs(self) -> bool:
        return self.python("from clipfactory.core.config import Config; from clipfactory.orchestrator.worker import is_running; print(is_running(Config.load()))") == "True"

    def schema(self) -> int:
        return int(self.python("import sys\nfrom clipfactory.core.db import Store\nprint(Store(sys.argv[1], migrate=False).schema_version)", self.db)) if self.db.is_file() else 0

    def backup(self, name: str) -> Path:
        return Path(self.python("import sys\nfrom pathlib import Path\nfrom clipfactory.core.config import Config\nfrom clipfactory.core.db import Store\nc = Config.load()\n"
                                "print(Store(c.paths.resolved('db'), migrate=False).backup(Path(c.paths.resolved('backups')) / sys.argv[1]))", name))

    def restore(self, backup: Path) -> str:
        return run([*self.p.as_account, self.release / ".venv/bin/python", self.release / "deploy/maintain.py", "restore", backup, "--yes"], env=self._env()).stdout.strip()

    def migrate(self) -> str:
        return self.python("from clipfactory.core.config import Config\nfrom clipfactory.core.db import Store\nprint(Store.open(Config.load()).schema_version)")

    def keys(self) -> dict[str, str]:
        """What the commands in bin/ read from the env file before they start."""
        found = re.findall(r"^([A-Za-z_]\w*)=(.*)$", self.p.env_file.read_text() if self.p.env_file.is_file() else "", re.M)
        return {k: v.strip().strip("'\"") for k, v in found}

    def doctor(self, **env: str) -> dict[str, Any]:
        p = run([*self.p.as_account, self.release / ".venv/bin/python", "-m", "clipfactory.cli", "doctor", "--json"], env=self._env(**env), check=False, quiet=True)
        try:
            reply = json.loads(p.stdout)
        except ValueError:
            reply = None
        if p.returncode not in (0, 5) or not isinstance(reply, dict):
            raise Stop(f"the new version does not start (code {p.returncode}): {(p.stdout + p.stderr).strip()[-1200:]}")
        return reply


@contextlib.contextmanager
def only_me(p: Place, dry: bool) -> Iterator[None]:
    if dry:
        yield
        return
    p.prefix.mkdir(parents=True, exist_ok=True)
    with open(p.prefix / ".install.lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop("another install or rollback is running") from None
        yield


class Units:
    """Our own units and nothing else."""

    def __init__(self, p: Place, on: bool) -> None:
        self.p, self.on = p, on

    def _ctl(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return run([*self.p.systemctl, *args], env=dict(os.environ), check=check)

    def active(self) -> list[str]:
        """Services that hold the database open."""
        return [u for u in UNITS if u.endswith(".service") and self._ctl("is-active", "--quiet", u, check=False).returncode == 0] if self.on else []

    def write(self, texts: dict[str, str]) -> bool:
        changed = [write(self.p.units / n, t) for n, t in texts.items()]
        for name in set(UNITS) - set(texts):             # a service this version does not have
            if (self.p.units / name).is_file():
                (self.p.units / name).unlink()
                changed.append(True)
        if any(changed):
            self._ctl("daemon-reload")
        return any(changed)

    def stop(self, units: Sequence[str]) -> None:
        if units:
            self._ctl("stop", *units)

    def start(self, units: Sequence[str]) -> None:
        if there := [u for u in units if (self.p.units / u).is_file()]:
            self._ctl("start", *there)

    def enable(self) -> None:
        self._ctl("enable", *MAIN)


class Agents(Units):
    """The same for launchd. A file in ~/Library/LaunchAgents starts at every login, so ours stay in launchd/ under the prefix
    and only ``--enable`` puts copies there. Starting and stopping is the work of bin/clipfactory-service."""

    @property
    def login(self) -> Path:
        return Path.home() / "Library" / "LaunchAgents"

    @property
    def folder(self) -> Path:
        return self.p.prefix / "launchd"

    def _file(self, name: str) -> str:
        return f"org.clipfactory.{name}.plist"

    def _state(self, name: str) -> str:
        """What launchd knows about it; empty when it is not loaded."""
        for domain in ("gui", "user"):
            if (r := run(["launchctl", "print", f"{domain}/{os.getuid()}/org.clipfactory.{name}"], env=dict(os.environ), check=False, quiet=True)).returncode == 0:
                return r.stdout
        return ""

    def _service(self, verb: str, name: str) -> None:
        run([self.p.prefix / "bin" / "clipfactory-service", verb, name], env=dict(os.environ))

    def active(self) -> list[str]:
        return [n for n in ("worker", "api") if self.on and "state = running" in self._state(n)]

    def write(self, texts: dict[str, str]) -> bool:
        (self.p.prefix / "logs").mkdir(parents=True, exist_ok=True)
        changed = [write(self.folder / self._file(n), t) for n, t in texts.items()]
        for n, t in texts.items():
            if (self.login / self._file(n)).is_file():
                write(self.login / self._file(n), t)
        if any(changed) and self._state("backup"):
            self._service("restart", "backup")
        return any(changed)

    def stop(self, units: Sequence[str]) -> None:
        for n in units:
            self._service("stop", n)

    def start(self, units: Sequence[str]) -> None:
        for n in units:
            if (self.folder / self._file(n)).is_file():
                self._service("start", n)

    def enable(self) -> None:
        for n in ("worker", "backup"):
            self._service("enable", n)


def services(p: Place, wanted: bool) -> tuple[Units, tuple[str, ...], Path]:
    """(who starts and stops them, what --start and --enable mean, where their files go)"""
    if MAC:
        agents = Agents(p, wanted and has_launchd())
        return agents, ("worker", "backup"), agents.folder
    return Units(p, wanted and has_systemd(p)), MAIN, p.units


def service_texts(p: Place, release: Path) -> dict[str, str]:
    return agent_texts(p, release) if MAC else unit_texts(p, release)


def remember(p: Place, event: dict[str, Any]) -> None:
    old = json.loads(p.record.read_text()) if p.record.is_file() else {"history": []}
    write(p.record, json.dumps({"scope": p.scope, "etc": str(p.etc), "data": str(p.data), "account": p.account, "history": [*old["history"], event | {"at": time.time()}][-50:]}, indent=1))


# ------------------------------------------------------------------ install and upgrade
def preflight(p: Place, a: argparse.Namespace) -> None:
    if not MAC and not LINUX:
        raise Stop("this installer is for macOS and Linux")
    if MAC and p.scope == "system":
        raise Stop("--scope system is for Linux. On a Mac the factory runs as you")
    if MAC and (v := platform.mac_ver()[0]) and int(v.split(".")[0]) < 15:
        raise Stop(f"this is macOS {v}. The picture library that uv.lock pins is built for macOS 15 (Sequoia) and newer")
    if why := host.disk_problem(p.data):
        raise Stop(f"{why}. Choose a disk of this machine with --data")
    if p.scope == "system":
        if os.getuid():
            raise Stop("--scope system writes to /opt and /etc, so it needs root")
        try:
            pwd.getpwnam(p.account)
        except KeyError:
            raise Stop(f"there is no account '{p.account}' yet. Make it first (DEPLOYMENT.md, 'Two accounts'): useradd --system --home-dir /srv/clipfactory --shell /usr/sbin/nologin {p.account}") from None
    if not shutil.which("uv"):
        raise Stop(f"uv is not installed. It builds the Python environment from the lock file: https://docs.astral.sh/uv/getting-started/installation/ (for example: {'brew install uv' if MAC else 'pipx install uv'})")
    if why := ffmpeg_problem():
        raise Stop(why)
    if p.prefix.is_dir() and not p.record.is_file() and any(x.name not in (".install.lock", "releases", "models", "etc", "data") for x in p.prefix.iterdir()):
        raise Stop(f"{p.prefix} exists and is not one of our installations; give an empty place with --prefix")
    there = next(x for x in (p.prefix, *p.prefix.parents) if x.exists())
    need = 12 if a.gpu == "nvidia" or (a.gpu == "auto" and gpu_name()) else 5
    if shutil.disk_usage(there).free < need * 1e9:
        raise Stop(f"{there} has less than {need} GB free, which the programs and speech models need")


def install(a: argparse.Namespace) -> int:
    p = place(a)
    preflight(p, a)
    do = Doer(a.dry_run)
    gpu = gpu_name() if a.gpu != "none" else None
    if a.gpu == "nvidia" and not gpu:
        raise Stop("--gpu nvidia was given, but nvidia-smi finds no GPU")
    extras = ["media", "asr-onnx", "mcp", "api", *(["asr", "asr-cuda"] if gpu else [])]
    name, commit = wanted(a.ref)
    release, before = p.releases / name, running_release(p)
    if git("status", "--porcelain", "--untracked-files=no") and a.ref == "HEAD":
        print("Note: this checkout has changes that are not committed. They are not installed.")
    units, main_ones, where = services(p, a.service)
    print(f"{'Upgrade' if before and before != name else 'Install'} {name}{f' (now {before})' if before else ''} in {p.prefix}, for account {p.account}; {gpu or (f'macOS {platform.mac_ver()[0]}, {platform.machine()}' if MAC else 'no NVIDIA GPU')}")

    with only_me(p, a.dry_run):
        if complete(release):
            do(f"use the finished build in {release}")
        else:
            do(f"build {release} from commit {commit[:12]} with the locked versions in uv.lock ({', '.join(extras)})", lambda: build(p, name, commit, extras))
        if a.models == "fetch":
            do(f"fetch the speech, voice and face models that are missing into {p.models} and check every checksum",
               lambda: run([release / ".venv/bin/python", release / "scripts/fetch_models.py", "--dest", p.models], env=dict(os.environ)))
        first = not p.config.is_file()
        if first:
            def configure() -> None:
                write(p.config, first_config(p, gpu=gpu is not None, release=release), 0o644)
                if not p.env_file.is_file():
                    write(p.env_file, ENV_FILE, 0o600)
                p.data.mkdir(parents=True, exist_ok=True, mode=0o700)
                if p.scope == "system":                  # the account may read its settings, only root may change them
                    shutil.chown(p.data, p.account, p.account)
                    shutil.chown(p.env_file, "root", p.account)
                    os.chmod(p.env_file, 0o640)
            do(f"write the first settings to {p.config} and an empty {p.env_file}; data goes to {p.data}", configure)
        else:
            do(f"leave your settings in {p.config} as they are")

        site = Site(p, release)
        if before != name:
            do("try the new version on a copy of the database", lambda: rehearse(site))
            busy = units.active()
            if busy:
                do(f"stop {', '.join(busy)} for the change")
            if not a.dry_run:
                switch(p, site, units, busy, before)
            else:
                do("copy the database to the backups folder, bring it up to date, and point 'current' at the new version" if before else "point 'current' at it")
        texts = service_texts(p, release) if not a.dry_run else {}

        def put_wrappers() -> None:
            for n, text in wrappers(p).items():
                write(p.prefix / "bin" / n, text, 0o755)
        do(f"write the commands in {p.prefix / 'bin'}", put_wrappers)
        if units.on:
            changed = False
            try:
                changed = do(f"write the {'launchd' if MAC else 'unit'} files in {where}" + ("" if a.start or a.enable else " (written, not started, not enabled)"), lambda: units.write(texts))
            finally:
                if before != name and not a.dry_run:
                    units.start(busy)
            if before == name and changed and units.active():
                print(f"Note: the {'launchd' if MAC else 'unit'} files changed. They count after the next restart of the service.")
            if a.enable:
                do(f"start {' and '.join(main_ones)} at {'login' if MAC else 'boot'} from now on" + ("" if MAC or p.scope == "system" else " (at your next login; to run without a login: loginctl enable-linger)"), units.enable)
            if a.start:
                do(f"start {' and '.join(main_ones)} now", lambda: units.start(main_ones))
        elif a.service:
            print(f"Note: no {'launchd session' if MAC else 'systemd'} is running here, so no service files were written. {p.prefix / 'bin/clipfactory-service'} start still starts the worker.")
            if a.start:
                do("start the worker now, as a plain process", lambda: run([p.prefix / "bin/clipfactory-service", "start", "worker"], env=dict(os.environ)))
        do(f"remove old versions, keeping {KEEP_RELEASES}", lambda: prune(p))
    if a.dry_run:
        print("Nothing was changed.")
        return 0
    after(p, site, units.on)
    return 0


def rehearse(site: Site) -> None:
    """The new code opens, migrates and checks a copy. Whatever goes wrong here costs nothing."""
    if site.db.is_file():
        copy = site.backup(f".rehearsal-{os.getpid()}/clipfactory.db").parent
    else:
        copy = Path(site.python("import sys, pathlib\np = pathlib.Path(sys.argv[1]); p.mkdir(parents=True, exist_ok=True); print(p)", site.p.data / "backups" / f".rehearsal-{os.getpid()}"))
    try:
        site.doctor(CLIPFACTORY__PATHS__DATA_DIR=str(copy))
    finally:
        shutil.rmtree(copy, ignore_errors=True)


def switch(p: Place, site: Site, units: Units, busy: Sequence[str], before: str | None) -> None:
    """Stop our own services, back up, migrate, move the link. Any failure puts everything back."""
    units.stop(busy)
    saved, had_db = None, site.db.is_file()
    try:
        if site.worker_runs():
            raise Stop(f"a worker that {'launchd' if MAC else 'systemd'} did not start is running. Stop it (Ctrl-C, or {p.prefix / 'bin/clipfactory-service'} stop) and run this again")
        schema = site.schema()
        if had_db:
            saved = site.backup(f"before-{site.release.name}-{time.strftime('%Y%m%dT%H%M%S')}.db")
            print(f"    database saved to {saved}")
        now = site.migrate()
        site.doctor()
        point(p.current, site.release)
    except BaseException:
        if saved and site.schema() != schema:
            site.restore(saved)
        if before:
            units.start(busy)
            print(f"Put back: {before} runs as before.", file=sys.stderr)
        raise
    remember(p, {"did": "install", "release": site.release.name, "before": before, "backup": str(saved) if saved else None, "schema_before": schema, "schema_after": int(now)})


def prune(p: Place) -> None:
    history = json.loads(p.record.read_text())["history"] if p.record.is_file() else []
    keep = {x for x in (running_release(p), history[-1].get("before") if history else None) if x}
    for r in reversed(installed(p)):
        if len(keep) < KEEP_RELEASES:
            keep.add(r["name"])
    for d in p.releases.iterdir():
        if d.name not in keep:
            shutil.rmtree(d, ignore_errors=True)


def after(p: Place, site: Site, service: bool) -> None:
    if service and services(p, True)[0].active():
        time.sleep(3)                                    # a worker that was just started takes its lock
    reply = site.doctor(**site.keys())
    unset = any(c["what"] == "approval" and "no passphrase" in c["why"] for c in reply["data"]["checks"])
    print(f"\n{site.release.name} is installed. The factory is {reply['state']}.")
    for c in reply["data"]["checks"]:
        if c["status"] != "good":
            print(f"  {'!!' if c['status'] == 'bad' else ' .'} {c['what']}: {c['why']}\n       {c.get('fix', '')}")
    cli = p.prefix / "bin" / "clipfactory"
    start = "systemctl start clipfactory-worker" if p.scope == "system" and service else f"{cli}-service start"
    steps = [f"{cli} operator setup"] if unset else [start] if not site.worker_runs() else []
    if p.scope == "system":
        steps = [f"sudo -u {p.account} {x}" if x.startswith(str(cli)) else x for x in steps]
    if steps:
        print("Next, in your own terminal" + (" (passphrase, permissions, worker; two minutes)" if unset else "") + ":\n  " + "\n  ".join(steps))
        print(f"Or first see it work, with a sample video and no questions:\n  {cli} quickstart")
    print(f"Give the agent: {p.prefix / 'bin' / 'agent-verbs'}")


# ------------------------------------------------------------------ rollback
def rollback(a: argparse.Namespace) -> int:
    p, do = place(a), Doer(a.dry_run)
    if not p.record.is_file():
        raise Stop(f"nothing is installed in {p.prefix}")
    now = running_release(p)
    history = json.loads(p.record.read_text())["history"]
    last = next((h for h in reversed(history) if h["release"] == now), None)
    target = a.to or (last or {}).get("before")
    if not target:
        raise Stop("there is no earlier version to go back to. See: install.sh list")
    if target == now:
        raise Stop(f"{now} is what runs now")
    old = complete(p.releases / target)
    if not old:
        raise Stop(f"{target} is not installed. See: install.sh list")
    units, _, _ = services(p, a.service)
    here, there = Site(p, p.releases / str(now)), Site(p, p.releases / target)
    schema, saved = here.schema(), None
    if schema > old["schema"]:
        saved = next((h["backup"] for h in reversed(history) if h.get("backup") and h.get("schema_before") is not None and h["schema_before"] <= old["schema"]), None)
        if not saved or not Path(saved).is_file():
            raise Stop(f"the database has a newer layout ({schema}) than {target} knows ({old['schema']}), and there is no copy from before")
        if not a.restore_db:
            made = time.strftime("%Y-%m-%d %H:%M", time.localtime(Path(saved).stat().st_mtime))
            raise Stop(f"the database has a newer layout than {target} can read. With --restore-db the copy from {made} comes back; what happened since then is set aside in a file, not merged")
    print(f"Back from {now} to {target}")
    with only_me(p, a.dry_run):
        busy = units.active()
        if busy:
            do(f"stop {', '.join(busy)}", lambda: units.stop(busy))
        if not a.dry_run and here.worker_runs():
            units.start(busy)
            raise Stop(f"a worker that {'launchd' if MAC else 'systemd'} did not start is running. Stop it and run this again")
        kept = do(f"save the database once more{' and bring back ' + saved if saved else ''}", lambda: here.backup(f"before-rollback-{time.strftime('%Y%m%dT%H%M%S')}.db") if here.db.is_file() else None)
        if saved:
            do("restore it", lambda: here.restore(Path(saved)))
        try:
            do("check that the earlier version starts", there.doctor)
        except Stop:
            if saved and kept:
                here.restore(kept)
            units.start(busy)
            raise
        do(f"point 'current' at {target}", lambda: point(p.current, p.releases / target))
        if units.on:
            do("write its service files", lambda: units.write(service_texts(p, p.releases / target)))
        if busy:
            do(f"start {', '.join(busy)}", lambda: units.start(busy))
        do("write it down", lambda: remember(p, {"did": "rollback", "release": target, "before": now, "backup": str(kept) if kept else None, "schema_before": schema, "schema_after": old["schema"]}))
    if a.dry_run:
        print("Nothing was changed.")
        return 0
    after(p, there, units.on)
    return 0


def show(a: argparse.Namespace) -> int:
    p = place(a)
    now = running_release(p)
    for r in installed(p):
        print(f"{'*' if r['name'] == now else ' '} {r['name']}  built {time.strftime('%Y-%m-%d %H:%M', time.localtime(r['built_at']))}  database layout {r['schema']}  {', '.join(r['extras'])}")
    if not now:
        print(f"nothing is installed in {p.prefix}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="install.sh", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", choices=["install", "rollback", "list"], default="install")
    ap.add_argument("--dry-run", action="store_true", help="say what would happen and change nothing")
    ap.add_argument("--scope", choices=["user", "system"], default="user", help="user: in your home, runs as you. system: /opt, /etc and /srv, runs as its own account; needs root")
    ap.add_argument("--prefix", type=Path, help="another place for programs, settings and data")
    ap.add_argument("--data", type=Path, help="where videos, clips and the database go; choose a disk with room")
    ap.add_argument("--etc", type=Path, help=argparse.SUPPRESS)
    ap.add_argument("--account", help="for --scope system (default: clipfactory)")
    ap.add_argument("--ref", default="HEAD", help="the commit or tag to install")
    ap.add_argument("--gpu", choices=["auto", "none", "nvidia"], default="auto", help="nvidia adds speech recognition on the GPU; encoding needs nothing extra")
    ap.add_argument("--models", choices=["fetch", "skip"], default="fetch", help="the speech, voice and face models, about 500 MB")
    ap.add_argument("--no-service", dest="service", action="store_false", help="write no systemd units or launchd agents")
    ap.add_argument("--start", action="store_true", help="start the worker and the daily backup now")
    ap.add_argument("--enable", action="store_true", help="also start them at boot (macOS: at login)")
    ap.add_argument("--to", help="rollback: the version to go back to")
    ap.add_argument("--restore-db", action="store_true", help="rollback: also bring back the database copy from before the upgrade")
    a = ap.parse_args(argv)
    os.umask(0o022)                                      # programs are readable; private files get their own mode
    if MAC:                                              # an agent's shell may know nothing of Homebrew
        os.environ["PATH"] = ":".join([*ffmpeg_folders(), os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin"), *(f"{b}/bin" for b in BREW)])
    try:
        return {"install": install, "rollback": rollback, "list": show}[a.command](a)
    except Stop as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted. Run it again; it goes on where it can.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
