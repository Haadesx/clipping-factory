"""The installer and its service command as they behave on macOS, with a pretend launchd. What only a Mac can prove is left to CI."""
import importlib.util
import json
import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from test_install import ONE, THREE, TWO, inst, site  # noqa: F401 - a fixture

from clipfactory.core.config import Config
from clipfactory.orchestrator.worker import is_running

REPO = Path(__file__).resolve().parents[3]

LAUNCHCTL = """#!{python}
# As little of launchd as we use: bootstrap starts what the file says, bootout ends it, print tells the state.
import json, os, plistlib, signal, subprocess, sys
from pathlib import Path
home = Path({home!r}); verb, args = sys.argv[1], sys.argv[2:]
with open(home / "asked", "a") as f: f.write(" ".join(sys.argv[1:]) + "\\n")
def alive(pid):
    try: return open(f"/proc/{{pid}}/stat").read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()[:1] not in ("", "Z")
if verb == "print":
    parts = args[0].split("/")
    if parts[0] != "gui": sys.exit(113)
    if len(parts) == 2: sys.exit(0)
    f = home / parts[2]
    if not f.is_file(): sys.exit(113)
    pid = f.read_text()
    print("\\tstate = " + ("running" if pid and alive(pid) else "not running") + (f"\\n\\tpid = {{pid}}" if pid else ""))
elif verb == "bootstrap":
    d = plistlib.loads(Path(args[1]).read_bytes()); f = home / d["Label"]
    if f.exists(): print("Bootstrap failed: 5: Input/output error", file=sys.stderr); sys.exit(5)
    pid = ""
    if d["RunAtLoad"]:
        with open(d["StandardOutPath"], "ab") as out:
            pid = subprocess.Popen(d["ProgramArguments"], cwd=d["WorkingDirectory"], stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True,
                                   env={{"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": os.environ["HOME"]}}).pid
    f.write_text(str(pid))
elif verb == "bootout":
    f = home / args[0].split("/")[2]
    if not f.is_file(): sys.exit(3)
    if pid := f.read_text(): os.kill(int(pid), signal.SIGTERM) if alive(pid) else None
    if not pid or not alive(pid): f.unlink()
    else:
        if os.fork() == 0:                               # the real one answers at once as well
            import time
            os.setsid()
            while alive(pid): time.sleep(0.05)
            f.unlink(); os._exit(0)
"""


@pytest.fixture
def mac(site, tmp_path, monkeypatch):  # noqa: F811
    launchd = tmp_path / "launchd"
    launchd.mkdir()
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "launchctl").write_text(LAUNCHCTL.format(python=sys.executable, home=str(launchd)))
    (tools / "launchctl").chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    monkeypatch.setattr(inst, "MAC", True)
    monkeypatch.setattr(inst, "BREW", (str(tools), "/usr/local"))
    (tools / "bin").symlink_to(tools)                    # BREW/bin is on the path of every command we write
    monkeypatch.setattr(inst.platform, "mac_ver", lambda: ("26.7.3", ("", "", ""), "arm64"))
    monkeypatch.setattr(inst.time, "sleep", lambda s, real=time.sleep: real(min(s, 0.2)))
    site.home, site.asked, site.launchd = home, lambda: (launchd / "asked").read_text().splitlines() if (launchd / "asked").is_file() else [], launchd
    site.service = lambda *a: subprocess.run([str(site.prefix / "bin/clipfactory-service"), *a], capture_output=True, text=True, timeout=90)
    yield site
    for f in launchd.glob("org.*"):
        if pid := f.read_text():
            subprocess.run(["kill", "-9", pid], check=False, capture_output=True)
    if (site.prefix / "etc/config.yaml").is_file():
        subprocess.run(["pkill", "-9", "-f", str(site.prefix)], check=False)


def until(what, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return
        time.sleep(0.1)
    raise AssertionError("it did not happen")


def test_install_writes_agents_and_starts_nothing(mac):
    mac.version(ONE)
    text = mac()
    folder = mac.prefix / "launchd"
    files = {f.name: plistlib.loads(f.read_bytes()) for f in folder.iterdir()}
    assert set(files) == {f"org.clipfactory.{n}.plist" for n in ("worker", "api", "backup")}
    for name, d in files.items():
        assert d["Label"] == name.removesuffix(".plist") and "@" not in json.dumps(d) and Path(d["ProgramArguments"][-1 if len(d["ProgramArguments"]) == 1 else 1]).is_file()
        assert d["StandardOutPath"].startswith(str(mac.prefix / "logs")) and (mac.prefix / "logs").is_dir()
    w = files["org.clipfactory.worker.plist"]
    assert w["KeepAlive"] == {"SuccessfulExit": False} and w["ProcessType"] == "Standard" and w["Nice"] == 10 and w["ExitTimeOut"] >= 30
    assert not files["org.clipfactory.backup.plist"]["RunAtLoad"] and files["org.clipfactory.backup.plist"]["StartCalendarInterval"]
    assert not (mac.home / "Library").exists() and not any(x.startswith("bootstrap") for x in mac.asked())   # nothing at login, nothing now
    assert "operator setup" in text and "quickstart" in text and "systemctl" not in text
    cfg = (mac.prefix / "etc/config.yaml").read_text()
    assert '\nresources: {gpu: "off"}' not in cfg        # a Mac without NVIDIA still has a video encoder


def test_start_upgrade_and_stop_with_launchd(mac):
    mac.version(ONE)
    mac()
    mac.settle()
    mac("--start")
    until(lambda: is_running(mac.cfg()))
    assert "state = running" in mac.service("status").stdout and "does not start at login" in mac.service("status").stdout
    assert mac.service("start").returncode == 0          # again is no error
    assert mac.service("manager").stdout == "launchd\n"
    mac.version(TWO)
    text = mac()
    assert "stop worker" in text and mac.now() == TWO
    until(lambda: is_running(mac.cfg()))
    mac.version(THREE, "dies on the real data")
    assert "Put back" in mac(code=1) and mac.now() == TWO
    until(lambda: is_running(mac.cfg()))
    mac("rollback")
    assert mac.now() == ONE
    until(lambda: is_running(mac.cfg()))
    assert mac.service("stop").returncode == 0 and not is_running(mac.cfg())
    assert not (mac.launchd / "org.clipfactory.worker").exists() and "not running" in mac.service("status").stdout


def test_login_items_only_when_asked_for(mac):
    mac.version(ONE)
    mac("--enable")
    login = mac.home / "Library/LaunchAgents"
    assert {f.name for f in login.iterdir()} == {"org.clipfactory.worker.plist", "org.clipfactory.backup.plist"}
    (login / "org.somebody.else.plist").write_text("theirs")
    assert "starts at login" in mac.service("status").stdout
    assert mac.service("disable").returncode == 0 and [f.name for f in login.iterdir()] == ["org.somebody.else.plist"]


def test_a_wrong_config_is_not_tried_for_ever(mac):
    mac.version(ONE)
    mac()
    run = lambda code: subprocess.run([str(mac.prefix / "bin/clipfactory-supervised"), "sh", "-c", f"exit {code}"], capture_output=True).returncode  # noqa: E731
    assert [run(c) for c in (0, 1, 2, 3, 5)] == [0, 1, 0, 0, 5]
    p = subprocess.Popen([str(mac.prefix / "bin/clipfactory-supervised"), sys.executable, "-c", "import signal, sys, time\nsignal.signal(signal.SIGTERM, lambda *_: (time.sleep(0.5), sys.exit(0)))\nprint('up', flush=True)\ntime.sleep(60)"],
                         stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline() == "up\n"
    p.terminate()
    assert p.wait(10) == 0                               # it passed the signal on and waited for a clean end


def test_dry_run_says_launchd(mac):
    text = mac("--dry-run", "--enable", "--start")
    assert "launchd files" in text and "at login" in text and not mac.prefix.exists()


def test_a_disk_with_a_space_in_its_name(mac, tmp_path):
    mac.version(ONE)
    place = tmp_path / "My Passport" / "clips"
    mac("--data", str(place))
    assert mac.cfg().paths.data_dir == place and (place / "backups").parent.is_dir()
    mac.settle()
    mac("--start")
    until(lambda: is_running(mac.cfg()))
    assert mac.service("stop").returncode == 0


def test_refusals_on_a_mac(mac, tmp_path, monkeypatch, capsys):
    assert "is for Linux" in mac("--scope", "system", code=1)
    monkeypatch.setattr(inst.platform, "mac_ver", lambda: ("14.6", ("", "", ""), "arm64"))
    assert "macOS 15" in mac(code=1)
    monkeypatch.undo()
    capsys.readouterr()


def test_no_network_folder_and_no_missing_disk(mac, monkeypatch):
    monkeypatch.setattr(inst.host, "disk_problem", lambda p: f"{p} is a network folder (smbfs), and a database there gets damaged")
    assert "network folder" in mac("--dry-run", code=1)


def test_homebrews_plain_ffmpeg_is_refused_with_the_fix(tmp_path, monkeypatch):
    """Its formula has no libass since it was slimmed down; ffmpeg-full has it and stays outside PATH."""
    monkeypatch.setattr(inst, "MAC", True)

    def ffmpeg(folder: Path, filters: str) -> None:
        folder.mkdir(parents=True)
        for n in ("ffmpeg", "ffprobe"):
            (folder / n).write_text(f"#!/bin/sh\ncase \"$*\" in *-version*) echo 'ffmpeg version 9.1 Copyright';; *-encoders*) echo ' V..... libx264 x';; *-filters*) printf '{filters}';; esac\n")
            (folder / n).chmod(0o755)
    ffmpeg(tmp_path / "brew/bin", " .. scale V->V x\\n T. bass A->A x\\n")
    monkeypatch.setenv("PATH", f"{tmp_path}/brew/bin:/usr/bin:/bin")
    monkeypatch.setattr(inst, "BREW", (str(tmp_path / "brew"),))
    assert "without libass" in inst.ffmpeg_problem() and "brew install ffmpeg-full" in inst.ffmpeg_problem() and inst.ffmpeg_folders() == []
    ffmpeg(tmp_path / "brew/opt/ffmpeg-full/bin", " .. ass V->V x\\n")
    assert inst.ffmpeg_folders() == [f"{tmp_path}/brew/opt/ffmpeg-full/bin"]
    monkeypatch.setenv("PATH", f"{inst.ffmpeg_folders()[0]}:{os.environ['PATH']}")
    assert inst.ffmpeg_problem() is None
    p = inst.Place("user", tmp_path / "p", tmp_path / "e", tmp_path / "d", "me")
    for name in ("clipfactory", "agent-verbs", "clipfactory-api"):
        assert f"PATH='{tmp_path}/brew/opt/ffmpeg-full/bin" in inst.wrappers(p)[name] or f"PATH={tmp_path}/brew/opt/ffmpeg-full/bin" in inst.wrappers(p)[name]


@pytest.mark.parametrize("on_mac", [True, False])
def test_scripts_are_sound_shell(tmp_path, monkeypatch, on_mac):
    monkeypatch.setattr(inst, "MAC", on_mac)
    p = inst.Place("user", tmp_path / "p", tmp_path / "e", tmp_path / "d", "me")
    for name, text in inst.wrappers(p).items():
        assert "@" not in text.replace('"$@"', ""), name
        assert subprocess.run(["sh", "-n"], input=text, text=True, capture_output=True).returncode == 0, name
        assert "\\|" not in text and "readlink -f" not in text, f"{name} uses what BSD tools do not know"
        if shutil.which("shellcheck"):
            r = subprocess.run(["shellcheck", "-s", "sh", "-e", "SC1090,SC1091,SC2016,SC2086,SC2123,SC2015,SC2209", "-"], input=text, text=True, capture_output=True)
            assert r.returncode == 0, (name, r.stdout)


def test_service_without_a_manager(site, monkeypatch):  # noqa: F811
    """A container, or a Mac reached through ssh with no session: the worker is a plain process."""
    site.version(ONE)
    site()
    site.settle()
    run = lambda *a: subprocess.run([str(site.prefix / "bin/clipfactory-service"), *a], capture_output=True, text=True, timeout=60)  # noqa: E731
    import pty
    pid, fd = pty.fork()                                 # a terminal that is closed the moment the command is back
    if pid == 0:
        os.execv(site.prefix / "bin/clipfactory-service", ["clipfactory-service", "start"])
    os.waitpid(pid, 0)
    os.close(fd)
    cfg = Config.load(site.prefix / "etc/config.yaml")
    until(lambda: is_running(cfg))
    assert "running, process" in run("status").stdout and run("enable").returncode == 1
    assert run("restart").returncode == 0
    until(lambda: is_running(cfg))
    assert run("stop").returncode == 0 and not is_running(cfg) and "not running" in run("status").stdout
    assert run("manager").stdout == "none\n"
    assert run("dance").returncode == 2 and run("start", "mcp").returncode == 2


def test_the_installer_reads_the_system_without_the_package():
    """It runs with the system's Python and no libraries, so the one file it borrows may not import any."""
    code = (f"import importlib.util, sys\nspec = importlib.util.spec_from_file_location('h', {str(REPO / 'src/clipfactory/core/host.py')!r})\nm = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(m)\n"
            "print(m.cores() > 0, [x for x in ('psutil', 'pydantic', 'clipfactory') if x in sys.modules])")
    assert subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True).stdout.strip() == "True []"
    assert importlib.util.find_spec("tomllib")
