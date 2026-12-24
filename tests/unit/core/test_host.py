"""Both roads of the platform module on this machine, and the texts a Mac would give it."""
import fcntl
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from clipfactory.core import host

pytest.importorskip("psutil")


def until(what, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.05)
    return False


def sleeper(**env):
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], env=os.environ | env)


@pytest.fixture(params=["as here", "portable"])
def road(request, monkeypatch):
    if request.param == "portable":
        monkeypatch.setattr(host, "LINUX", False)
    return request.param


def test_processes_are_found_by_their_tag(road):
    a, b = sleeper(CF_T="home1:job_1"), sleeper(CF_T="home2:job_1")
    try:
        assert until(lambda: a.pid in host.tagged("CF_T=home1:"))
        found = host.tagged("CF_T=home1:")
        assert b.pid not in found and os.getpid() not in found
        assert host.memory_mb([a.pid]) > 0 and host.cpu_seconds([a.pid]) >= 0 and not host.zombie(a.pid) and host.alive(a.pid)
        a.kill()
        assert until(lambda: host.zombie(a.pid)) and a.pid not in host.tagged("CF_T=home1:")
        a.wait()
        assert host.zombie(a.pid) and not host.alive(a.pid)
    finally:
        for p in (a, b):
            p.kill()
            p.wait()


def test_children_whose_environment_is_hidden_are_found_through_their_parent(monkeypatch):
    """macOS shows nothing of the environment of Apple's own programs."""
    monkeypatch.setattr(host, "LINUX", False)
    p = subprocess.Popen([sys.executable, "-c", "import subprocess, sys; subprocess.run([sys.executable, '-c', 'import time; time.sleep(60)'], env={})"], env=os.environ | {"CF_T": "home3:x"})
    try:
        assert until(lambda: len(host.tagged("CF_T=home3:")) == 2)
    finally:
        for pid in host.tagged("CF_T=home3:"):
            os.kill(pid, 9)
        p.wait()


def test_the_machine_answers(road):
    assert host.cores() >= 1 and host.ram_free_mb() > 0
    a = host.cpu_ticks()
    assert a[0] > a[1] > 0
    assert any("python" in n.lower() or "pytest" in n.lower() for n in host.programs())


def test_nobody_outlives_a_killed_parent():
    """The road macOS takes: parent -> job -> helper in a session of its own; kill -9 of the parent ends all three."""
    helper = "import subprocess, sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], start_new_session=True)"
    job = f"import os, time\nfrom clipfactory.orchestrator import procs\n{helper}\nprocs.die_with_parent(os.getppid())\ntime.sleep(60)"
    parent = f"import subprocess, sys, time\nsubprocess.Popen([sys.executable, '-c', {job!r}], start_new_session=True)\ntime.sleep(60)"
    tag = f"test{os.getpid()}:job"
    p = subprocess.Popen([sys.executable, "-c", parent], env=os.environ | {"CLIPFACTORY_JOB": tag, "CLIPFACTORY_HOST": "portable", "PYTHONPATH": os.pathsep.join(sys.path)})
    find = lambda: host.tagged(f"CLIPFACTORY_JOB={tag}")  # noqa: E731
    assert until(lambda: len(find()) == 3, 30), find()
    time.sleep(1.0)                                      # the watch has to be up
    p.kill()
    p.wait()
    assert until(lambda: not find()), find()


def test_a_parent_that_is_gone_before_we_look():
    code = "import os, time\nfrom clipfactory.core import host\nhost.die_with_parent(1 if os.getppid() != 1 else 2)\ntime.sleep(20)"
    assert subprocess.run([sys.executable, "-c", code], env=os.environ | {"CLIPFACTORY_HOST": "portable", "PYTHONPATH": os.pathsep.join(sys.path)}, timeout=15).returncode == -9


def test_fsync_falls_back_when_a_disk_refuses_the_strong_call(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(host, "_FULL_FSYNC", 51)
    monkeypatch.setattr(host.os, "fsync", lambda fd: asked.append("plain"))
    monkeypatch.setattr(host.fcntl, "fcntl", lambda fd, cmd: asked.append(cmd))
    with open(tmp_path / "f", "wb") as f:
        host.fsync(f.fileno())
        assert asked == [51]

        def refuses(fd, cmd):
            raise OSError(45, "Operation not supported")
        monkeypatch.setattr(host.fcntl, "fcntl", refuses)
        host.fsync(f.fileno())
    assert asked == [51, "plain"]


def test_one_folder_has_one_name(tmp_path, monkeypatch):
    real = tmp_path / "Work"
    real.mkdir()
    (tmp_path / "link").symlink_to(real)
    assert host.true_path(tmp_path / "link") == host.true_path(real)
    monkeypatch.setattr(host, "_GET_PATH", 50)
    monkeypatch.setattr(host.fcntl, "fcntl", lambda fd, cmd, buf: str(real).encode() + b"\0" * 20)
    other = tmp_path / "work"                            # the same folder on a disk that does not mind the case
    other.mkdir(exist_ok=True)
    assert host.true_path(other) == real
    if hasattr(fcntl, "F_GETPATH"):
        monkeypatch.undo()
        assert host.true_path(tmp_path / "WORK") == host.true_path(real)


MOUNT = """/dev/disk3s1s1 on / (apfs, sealed, local, read-only, journaled)
/dev/disk3s5 on /System/Volumes/Data (apfs, local, journaled, nobrowse, protect, root data)
//me@nas._smb._tcp.local/video on /Volumes/video (smbfs, nodev, nosuid, mounted by me)
/dev/disk5s2 on /Volumes/My Passport (exfat, local, nodev, nosuid, noowners)
nas:/export on /private/nfs (nfs, nodev)
"""


def test_network_folders_are_refused(tmp_path):
    mounts = host.parse_mount(MOUNT)
    assert ("/Volumes/My Passport", "exfat") in mounts and ("/Volumes/video", "smbfs") in mounts and len(mounts) == 5
    here = str(tmp_path)
    for kind, bad in (("smbfs", True), ("nfs", True), ("nfs4", True), ("cifs", True), ("fuse.sshfs", True), ("apfs", False), ("exfat", False), ("ext4", False), ("overlay", False), ("9p", False), ("fuseblk", False)):
        why = host.disk_problem(tmp_path / "not" / "there yet", lambda k=kind: [("/", "apfs"), (here, k)], mac=False)
        assert bool(why) == bad, kind
    assert host.disk_problem(tmp_path, lambda: [("/", "nfs"), (here, "ext4")], mac=False) is None      # the nearest one counts
    assert host.disk_problem(tmp_path, mac=False) is None


def test_a_disk_that_is_not_plugged_in():
    assert "My Passport is not connected" in host.disk_problem(Path("/Volumes/My Passport/clips"), lambda: [], mac=True)
