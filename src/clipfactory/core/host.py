"""What differs between Linux and macOS, in one place.

Linux answers from /proc, which costs nothing and needs no package. macOS has no /proc, so there psutil answers.
``CLIPFACTORY_HOST=portable`` makes Linux take the macOS road where it can; the tests use it, because most of them run on
Linux. What only a Mac can prove: kqueue, F_FULLFSYNC, F_GETPATH, launchd and VideoToolbox.

The installer loads this file by its path with Python 3.10 and no packages, so it imports the standard library only.
"""
from __future__ import annotations

import contextlib
import fcntl
import os
import re
import select
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

MAC = sys.platform == "darwin"
LINUX = sys.platform.startswith("linux") and os.environ.get("CLIPFACTORY_HOST") != "portable"
_FULL_FSYNC: int | None = getattr(fcntl, "F_FULLFSYNC", None)
_GET_PATH: int | None = getattr(fcntl, "F_GETPATH", None)
# File systems on which SQLite's locks or its shared memory cannot be trusted.
_NETWORK = re.compile(r"(nfs\d*|cifs|smb\w*|afpfs|afs|webdav|davfs2?|ftpfs|ceph|glusterfs|ncpfs|sshfs|(fuse\w*\.)(sshfs|glusterfs|rclone|s3fs|davfs2?|smb\w*|gvfsd-fuse))")


# ------------------------------------------------------------------ processes
def _all() -> Any:
    import psutil
    return psutil


def alive(pid: int | str | None) -> bool:
    if not str(pid).isdigit() or int(str(pid)) < 1:
        return False
    try:
        os.kill(int(str(pid)), 0)
    except ProcessLookupError:
        return False
    except PermissionError:                              # somebody else's, but there
        return True
    return True


def tagged(entry: str) -> list[int]:
    """Pids whose environment holds a variable that starts with ``entry`` (``NAME=begin``). This process is left out."""
    want, me = entry.encode(), os.getpid()
    if LINUX:
        found = []
        for p in Path("/proc").glob("[0-9]*/environ"):
            pid = int(p.parent.name)
            if pid == me:
                continue
            try:
                if any(v.startswith(want) for v in p.read_bytes().split(b"\0")):
                    found.append(pid)
            except OSError:
                continue
        return found
    psutil = _all()
    name, _, begin = entry.partition("=")
    parents, ours = {}, set()
    for p in psutil.process_iter():
        with contextlib.suppress(psutil.Error, OSError, SystemError):
            parents[p.pid] = p.ppid()
            if p.environ().get(name, "\0").startswith(begin):
                ours.add(p.pid)
    # macOS hides the environment of Apple's own programs (/bin/sleep, /bin/sh). Whoever one of ours started is ours too.
    while more := {pid for pid, parent in parents.items() if parent in ours} - ours:
        ours |= more
    return sorted(ours - {me})


def zombie(pid: int) -> bool:
    """Ended, or as good as."""
    if LINUX:
        try:
            return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
        except (OSError, IndexError):
            return True
    psutil = _all()
    try:
        return psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    except psutil.AccessDenied:
        return False
    except psutil.Error:
        return True


def cpu_seconds(pids: list[int]) -> float:
    """Processor time. Linux adds that of children they have waited for; macOS does not know it."""
    total = 0.0
    if LINUX:
        for pid in pids:
            with contextlib.suppress(OSError, ValueError, IndexError):
                f = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
                total += sum(int(x) for x in f[11:15])
        return total / os.sysconf("SC_CLK_TCK")
    psutil = _all()
    for pid in pids:
        with contextlib.suppress(psutil.Error, OSError):
            t = psutil.Process(pid).cpu_times()
            total += t.user + t.system + getattr(t, "children_user", 0.0) + getattr(t, "children_system", 0.0)
    return total


def memory_mb(pids: list[int]) -> int:
    """Memory in use. Linux counts pages that several share once (PSS); macOS counts them for each, so its number is higher."""
    total = 0
    if LINUX:
        for pid in pids:
            with contextlib.suppress(OSError, ValueError, IndexError, StopIteration):
                total += next(int(x.split()[1]) for x in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines() if x.startswith("Pss:"))
        return round(total / 1024)
    psutil = _all()
    for pid in pids:
        with contextlib.suppress(psutil.Error, OSError):
            total += psutil.Process(pid).memory_info().rss
    return round(total / 1024 / 1024)


def programs() -> set[str]:
    """Names of what runs. On macOS also in lower case, because apps are called ``Blender`` there."""
    if LINUX:
        names = set()
        for p in Path("/proc").glob("[0-9]*/comm"):
            try:
                names.add(p.read_text().strip())
            except OSError:
                continue
        return names
    psutil = _all()
    names = set()
    for p in psutil.process_iter():
        with contextlib.suppress(psutil.Error, OSError):
            names.add(p.name())
    return names | {n.lower() for n in names}


def die_with_parent(parent: int, first: Callable[[], Any] = lambda: None) -> None:
    """This process ends when ``parent`` does, however that dies.

    Linux does it in the kernel. Elsewhere a thread waits for the end of the parent, stops new helpers from starting, runs
    ``first`` (which kills the helpers there are) and then kills this process.
    """
    if LINUX:
        import ctypes
        with contextlib.suppress(OSError, AttributeError):
            ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL)   # PR_SET_PDEATHSIG
        if os.getppid() != parent:                       # it died before we asked
            os._exit(1)
        return

    def watch() -> None:
        _wait_for(parent)
        import resource
        with contextlib.suppress(OSError, ValueError):
            resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))   # nothing new from here on; root is not held by this
        try:
            first()
        finally:
            os.kill(os.getpid(), signal.SIGKILL)

    threading.Thread(target=watch, daemon=True, name="parent-watch").start()


def _wait_for(parent: int) -> None:
    if hasattr(select, "kqueue"):                        # wakes at once; the look at getppid covers a missed event
        with contextlib.suppress(OSError):
            kq = select.kqueue()
            try:
                kq.control([select.kevent(parent, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT, fflags=select.KQ_NOTE_EXIT)], 0)
                while os.getppid() == parent:
                    if kq.control(None, 1, 1.0):
                        return
            finally:
                kq.close()
    while os.getppid() == parent:
        time.sleep(0.2)


def stay_awake() -> None:
    """A Mac that nobody touches goes to sleep in the middle of a job. This holds idle sleep off until this process ends."""
    if MAC and os.access("/usr/bin/caffeinate", os.X_OK):
        subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ------------------------------------------------------------------ the machine
def cores() -> int:
    """Those this process may use."""
    return len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1


def ram_free_mb() -> int | None:
    if LINUX:
        try:
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1000
        except OSError:
            pass
        return None
    return _all().virtual_memory().available // 1_000_000


def cpu_ticks() -> tuple[float, float] | None:
    """(all, idle) since the start of the machine."""
    if LINUX:
        try:
            n = [int(x) for x in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]]
        except (OSError, ValueError):
            return None
        return sum(n), n[3] + n[4]
    t = _all().cpu_times()
    return sum(t[:8]), t.idle + getattr(t, "iowait", 0.0)


# ------------------------------------------------------------------ disks
def fsync(fd: int) -> None:
    """On the disk, not in its cache. On macOS plain fsync stops at the cache, and some disks refuse the stronger call."""
    if _FULL_FSYNC is not None:
        with contextlib.suppress(OSError):
            fcntl.fcntl(fd, _FULL_FSYNC)
            return
    os.fsync(fd)


def true_path(path: Path) -> Path:
    """One name for one folder. A Mac disk takes ``/Volumes/Work`` and ``/volumes/work`` for the same place."""
    path = path.resolve()
    if _GET_PATH is None or not path.exists():
        return path
    fd = os.open(path, os.O_RDONLY)
    try:
        return Path(os.fsdecode(fcntl.fcntl(fd, _GET_PATH, bytes(1024)).split(b"\0", 1)[0]))
    except OSError:
        return path
    finally:
        os.close(fd)


def _mounts() -> list[tuple[str, str]]:
    """(folder, kind of file system)"""
    if sys.platform.startswith("linux"):
        def plain(x: str) -> str:
            return re.sub(r"\\(\d{3})", lambda m: chr(int(m[1], 8)), x)
        try:
            return [(plain(f[1]), f[2]) for line in Path("/proc/self/mounts").read_text().splitlines() if len(f := line.split()) > 2]
        except OSError:
            return []
    out = subprocess.run(["/sbin/mount"], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=20, check=False).stdout
    return parse_mount(out)


def parse_mount(text: str) -> list[tuple[str, str]]:
    """Lines of the macOS ``mount`` command: ``//me@nas/share on /Volumes/share (smbfs, nodev, nosuid)``."""
    return [(m[1], m[2]) for m in re.finditer(r"^.*? on (/.*) \(([\w.+-]+)[,)].*$", text, re.M)]


def disk_problem(path: Path, mounts: Callable[[], list[tuple[str, str]]] = _mounts, *, mac: bool = MAC) -> str | None:
    """Why the database cannot live at ``path``, or None."""
    path = Path(os.path.abspath(path.expanduser()))
    if mac and len(path.parts) > 2 and path.parts[1] == "Volumes" and not Path(*path.parts[:3]).is_dir():
        return f"the disk {path.parts[2]} is not connected"
    there = next(p for p in (path, *path.parents) if p.exists()).resolve()
    try:
        here = [(Path(folder), kind) for folder, kind in mounts()]
    except (OSError, subprocess.SubprocessError):
        return None
    holds = [(folder, kind) for folder, kind in here if there == folder or folder in there.parents]
    if not holds:
        return None
    folder, kind = max(enumerate(holds), key=lambda x: (len(x[1][0].parts), x[0]))[1]   # of two on one folder, the later one counts
    if _NETWORK.fullmatch(kind.lower()):
        return f"{folder} is a network folder ({kind}), and a database there gets damaged"
    return None
