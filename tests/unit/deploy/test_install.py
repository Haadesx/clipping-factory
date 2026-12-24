"""The installer against pretend releases: real files, real database, real failure paths. No network and no build."""
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

from clipfactory.core.config import Config
from clipfactory.core.db import Store
from clipfactory.orchestrator import worker

REPO = Path(__file__).resolve().parents[3]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = sys.modules[name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


inst, maintain = _load("cf_install", REPO / "deploy/install.py"), _load("cf_maintain", REPO / "deploy/maintain.py")


NOW = max(int(f.name[:4]) for f in (REPO / "src/clipfactory/core/migrations").glob("*.sql"))


@pytest.fixture
def site(tmp_path, monkeypatch, capsys):
    """``go(...)`` runs the installer. A build becomes a folder with our code; ``mood`` makes a version misbehave."""
    prefix = tmp_path / "cf"
    monkeypatch.setattr(inst, "MAC", False)              # Linux here, wherever the tests run; macOS has its own below
    monkeypatch.setattr(inst, "LINUX", True)
    monkeypatch.setattr(inst, "ffmpeg_problem", lambda: None)
    monkeypatch.setattr(inst, "has_systemd", lambda p: False)
    monkeypatch.setattr(inst, "gpu_name", lambda: None)
    monkeypatch.setattr(inst.shutil, "which", lambda x: f"/bin/{x}")
    state = {"name": "0.1.0-aaaaaaaaaaaa", "mood": "", "extra": "", "builds": []}
    monkeypatch.setattr(inst, "wanted", lambda ref: (state["name"], state["name"].split("-")[1] * 3))

    def build(p, name, commit, extras):
        home = p.releases / name
        shutil.rmtree(home, ignore_errors=True)
        (home / ".venv/bin").mkdir(parents=True)
        for d in ("config", "deploy", "scripts", "assets", "data"):
            (home / d).symlink_to(REPO / d)
        shutil.copytree(REPO / "src", home / "src", ignore=shutil.ignore_patterns("__pycache__"))
        if state["extra"]:
            (home / f"src/clipfactory/core/migrations/{NOW + 1:04d}_later.sql").write_text(state["extra"])
        fail = {"dies": 'case "$*" in *cli*doctor*) echo "it is broken" >&2; exit 1;; esac', "dies on the real data": 'case "$*" in *cli*doctor*) [ -n "${CLIPFACTORY__PATHS__DATA_DIR:-}" ] || { echo "it is broken" >&2; exit 1; };; esac'}.get(state["mood"], "")
        (home / ".venv/bin/python").write_text(f"#!/bin/sh\n{fail}\nPYTHONPATH={home}/src exec {sys.executable} \"$@\"\n")
        (home / ".venv/bin/clipfactory").write_text(f"#!/bin/sh\nPYTHONPATH={home}/src exec {sys.executable} -m clipfactory.cli \"$@\"\n")
        for f in (home / ".venv/bin").iterdir():
            f.chmod(0o755)
        schema = NOW + 1 if state["extra"] else NOW
        inst.write(home / "release.json", json.dumps({"name": name, "commit": commit, "extras": list(extras), "schema": schema, "built_at": time.time()}))
        state["builds"].append(name)
    monkeypatch.setattr(inst, "build", build)

    def go(*args, code=0):
        got = inst.main([*args, "--prefix", str(prefix), "--models", "skip"])
        text = capsys.readouterr()
        assert got == code, text.out + text.err
        return text.out + text.err

    def version(name, mood="", extra=""):
        state.update(name=name, mood=mood, extra=extra)
    go.prefix, go.version, go.state, go.data = prefix, version, state, prefix / "data"
    go.now = lambda: (prefix / "current").resolve().name
    go.cfg = lambda: Config.load(prefix / "etc/config.yaml")
    go.settle = lambda: (prefix / "etc/config.yaml").write_text((prefix / "etc/config.yaml").read_text().replace(f"min_free_gb: {site_free(go)}", "min_free_gb: 0"))
    return go


def site_free(go):
    return int(go.cfg().artifacts.min_free_gb)


def test_a_small_disk_still_gets_to_work(site, monkeypatch):
    p = inst.place(inst.argparse.Namespace(scope="user", prefix=site.prefix, etc=None, data=None, account=None))
    usage = lambda gb: lambda _: type("U", (), {"free": gb * 1e9})()  # noqa: E731
    for free, keep in ((1000, 50), (150, 50), (42, 14), (8, 5)):
        monkeypatch.setattr(inst.shutil, "disk_usage", usage(free))
        assert inst.keep_free_gb(p) == keep
    monkeypatch.setattr(inst.shutil, "disk_usage", usage(42))
    assert "  min_free_gb: 14 " in inst.first_config(p, gpu=False, release=REPO)


ONE, TWO, THREE, FOUR = (f"0.{i}.0-{c * 12}" for i, c in enumerate("abcd", 1))
TABLE = "CREATE TABLE later (id INTEGER PRIMARY KEY) STRICT;\n"


def test_dry_run_changes_nothing(site):
    text = site("--dry-run")
    assert "would: build" in text and "Nothing was changed" in text and not site.prefix.exists()


def test_install_twice_is_harmless(site):
    site.version(ONE)
    site()
    cfg = site.cfg()
    assert site.now() == ONE and cfg.paths.data_dir == site.data and not cfg.publishing.enabled and not cfg.operator.commercial_activation
    assert stat.S_IMODE((site.prefix / "etc/clipfactory.env").stat().st_mode) == 0o600 and stat.S_IMODE(site.data.stat().st_mode) == 0o700
    site.settle()
    mine = (site.prefix / "etc/config.yaml").read_text()
    text = site()
    assert "use the finished build" in text and site.state["builds"] == [ONE] and (site.prefix / "etc/config.yaml").read_text() == mine
    assert not list((site.data / "backups").glob(".rehearsal*"))


def test_the_last_words_know_the_keys(site):
    """The set-up wrote the model server's address; the next upgrade must not say that it is missing."""
    site.version(ONE)
    assert "CLIPFACTORY_RIG_URL" in site()
    (site.prefix / "etc/clipfactory.env").write_text("CLIPFACTORY_RIG_URL='http://127.0.0.1:9/v1'\nCLIPFACTORY_RIG_KEY='none'\n")
    assert "CLIPFACTORY_RIG_URL" not in site()


def test_upgrade_and_rollback_keep_the_data(site):
    site.version(ONE)
    site()
    with Store.open(site.cfg()) as s:
        s.set_setting("mine", "kept")
    site.version(TWO, extra=TABLE)
    assert "database saved to" in site()
    assert site.now() == TWO
    db = site.data / "clipfactory.db"
    import sqlite3
    assert sqlite3.connect(db).execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == NOW + 1
    text = site("rollback", code=1)
    assert "--restore-db" in text and site.now() == TWO
    site("rollback", "--restore-db", "--dry-run")
    assert site.now() == TWO
    site("rollback", "--restore-db")
    assert site.now() == ONE
    with Store.open(site.cfg()) as s:
        assert s.get_setting("mine") == "kept"
    assert list(site.data.glob("clipfactory.db.before-restore-*"))    # nothing is thrown away
    assert "*" in next(x for x in site("list").splitlines() if ONE in x)


def test_rollback_without_a_new_layout_needs_no_flag(site):
    site.version(ONE)
    site()
    site.version(TWO)
    site()
    with Store.open(site.cfg()) as s:
        s.set_setting("since", "the upgrade")
    site("rollback")
    with Store.open(site.cfg()) as s:
        assert site.now() == ONE and s.get_setting("since") == "the upgrade"


@pytest.mark.parametrize("mood", ["dies", "dies on the real data", "bad migration"])
def test_a_bad_version_changes_nothing(site, mood):
    site.version(ONE)
    site()
    with Store.open(site.cfg()) as s:
        s.set_setting("mine", "kept")
        before = s.schema_version
    site.version(TWO, mood, TABLE if mood != "bad migration" else "CREATE NONSENSE;")
    assert "Stopped" in site(code=1)
    with Store.open(site.cfg()) as s:
        assert site.now() == ONE and s.schema_version == before and s.get_setting("mine") == "kept"
    site.version(THREE)
    site()
    assert site.now() == THREE


def test_a_worker_of_somebody_else_is_left_alone(site):
    site.version(ONE)
    site()
    fd = worker.lock(site.cfg())
    site.version(TWO)
    assert "systemd did not start is running" in site(code=1) and site.now() == ONE
    os.close(fd)
    site()
    assert site.now() == TWO


def test_old_versions_go(site):
    for v in (ONE, TWO, THREE, FOUR):
        site.version(v)
        site()
    assert {d.name for d in (site.prefix / "releases").iterdir()} == {TWO, THREE, FOUR} and site.now() == FOUR


def test_an_unfinished_build_is_made_again(site):
    site.version(ONE)
    (site.prefix / "releases" / ONE).mkdir(parents=True)
    site()
    assert site.state["builds"] == [ONE]


def test_refusals(site, tmp_path, capsys, monkeypatch):
    assert inst.main(["--prefix", str(tmp_path / "with space")]) == 1
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / "thesis.txt").touch()
    assert inst.main(["--prefix", str(tmp_path / "home")]) == 1 and "not one of our installations" in capsys.readouterr().err
    assert inst.main(["rollback", "--prefix", str(tmp_path / "none")]) == 1
    monkeypatch.setattr(inst.os, "getuid", lambda: 1000)
    assert inst.main(["--scope", "system", "--dry-run", "--prefix", str(tmp_path / "s")]) == 1 and "needs root" in capsys.readouterr().err
    monkeypatch.setattr(inst.os, "getuid", lambda: 0)
    assert inst.main(["--scope", "system", "--dry-run", "--prefix", str(tmp_path / "s"), "--account", "nobody-such"]) == 1 and "useradd" in capsys.readouterr().err
    monkeypatch.undo()
    monkeypatch.setattr(inst.platform, "mac_ver", lambda: ("26.7.3", ("", "", ""), "arm64"))
    monkeypatch.setattr(inst.shutil, "which", lambda x: None)
    assert inst.main(["--dry-run", "--prefix", str(tmp_path / "s")]) == 1 and "uv is not installed" in capsys.readouterr().err


# ------------------------------------------------------------------ the agent's door
@pytest.fixture(params=["linux", "mac"])
def door(tmp_path, request, monkeypatch):
    monkeypatch.setattr(inst, "MAC", request.param == "mac")
    p = inst.Place("user", tmp_path / "cf", tmp_path / "cf/etc", tmp_path / "cf/data", "me")
    home = p.releases / "r1/.venv/bin"
    home.mkdir(parents=True)
    (home / "clipfactory").write_text('#!/bin/sh\nenv -0 | tr "\\n\\0" " \\n" | grep -E "^(CLIPFACTORY|PYTHON|LD_|KEY)"; echo "ARGS $*"\n')
    (home / "clipfactory").chmod(0o755)
    inst.point(p.current, p.releases / "r1")
    inst.write(p.env_file, "KEY=from-the-file\n", 0o600)
    for n, t in inst.wrappers(p).items():
        inst.write(p.prefix / "bin" / n, t, 0o755)

    def go(*args, name="agent-verbs", **env):
        return subprocess.run([str(p.prefix / "bin" / name), *args], capture_output=True, text=True, env={"PATH": os.environ["PATH"]} | env)
    go.p = p
    return go


@pytest.mark.parametrize("args", [["decide", "c", "approve"], ["operator", "confirm", "g"], ["worker"], ["revise", "c"], ["--config", "/x", "status"], ["status", "--config", "/x"], ["status", "--config=/x"],
                                  ["run", "u", "--wait"], [], [""], ["status;decide"], ["pause"], ["demo"], ["start"], ["quickstart", "/x.mp4"], ["quickstart", "--again", "/x.mp4"], ["quickstart", "--wait"]])
def test_agent_verbs_lets_nothing_else_through(door, args):
    r = door(*args)
    assert r.returncode == 2 and "ARGS" not in r.stdout and json.loads(r.stdout)["ok"] is False


def test_agent_verbs_ignores_the_callers_environment(door):
    r = door("status", CLIPFACTORY_CONFIG="/evil", CLIPFACTORY__PATHS__DATA_DIR="/evil", CLIPFACTORY_ROOT="/evil", PYTHONPATH="/evil", LD_PRELOAD="", LD_LIBRARY_PATH="/evil", CLIPFACTORY_FFMPEG="/evil",
             X="a\nCLIPFACTORY_CONFIG=/evil")
    assert r.returncode == 0 and "ARGS status --json" in r.stdout and "KEY=from-the-file" in r.stdout
    seen = [x for x in r.stdout.splitlines() if x.startswith(("CLIPFACTORY", "PYTHON", "LD_"))]
    assert not any("/evil" in x for x in seen) and f"CLIPFACTORY_CONFIG={door.p.config}" in seen


def test_an_agent_may_make_the_sample(door):
    assert "ARGS quickstart --json" in door("quickstart").stdout and "ARGS quickstart --again --json" in door("quickstart", "--again").stdout


def test_a_strange_byte_in_the_environment_does_not_stop_the_cleaning(door):
    """BSD sed gives up at a byte that is no letter in the locale; then nothing would be cleaned."""
    r = subprocess.run([str(door.p.prefix / "bin/agent-verbs"), "status"], capture_output=True, env={b"PATH": os.environb[b"PATH"], b"LANG": b"en_US.UTF-8", b"ODD": b"\xff\xfe", b"CLIPFACTORY_ROOT": b"/evil"})
    assert r.returncode == 0 and b"CLIPFACTORY_ROOT" not in r.stdout and b"ARGS status" in r.stdout


def test_the_persons_command_may_name_a_config(door):
    assert "CLIPFACTORY_CONFIG=/mine" in door("status", name="clipfactory", CLIPFACTORY_CONFIG="/mine").stdout


# ------------------------------------------------------------------ units, container, workflow
@pytest.mark.parametrize("scope", ["user", "system"])
def test_units(tmp_path, scope):
    prefix = tmp_path / "cf"
    p = inst.Place(scope, prefix, prefix / "etc", prefix / "data", "clipfactory")
    texts = inst.unit_texts(p, REPO)
    assert set(texts) >= {"clipfactory-worker.service", "clipfactory-backup.timer", "clipfactory-mcp.service", "clipfactory-inbox.timer"}
    w = texts["clipfactory-worker.service"]
    for want in ("NoNewPrivileges=yes", "CPUQuota=", "MemoryMax=", "IOWeight=", "OOMPolicy=continue", "KillMode=mixed"):
        assert want in w
    assert not re.search(r"^(PrivateDevices|ProtectProc|PrivatePIDs)=", w, re.M)     # the GPU and other programs have to stay visible
    assert ("ProtectSystem=strict" in w) == ("User=clipfactory" in w) == (scope == "system")
    for name, t in texts.items():
        assert "@" not in re.sub(r"@system-service", "", t) and not re.search(r"systemctl (stop|start|restart)|0\.0\.0\.0", t), name
    if shutil.which("systemd-analyze"):
        units = tmp_path / "units"
        for n, t in texts.items():
            inst.write(units / n, t.replace("User=clipfactory\nGroup=clipfactory", ""))
        for n in inst.wrappers(p):
            inst.write(prefix / "bin" / n, "#!/bin/sh\n", 0o755)
        (prefix / "current").mkdir()
        for doc in ("DEPLOYMENT.md", "HERMES_INTEGRATION.md"):
            (prefix / "current" / doc).touch()
        r = subprocess.run(["systemd-analyze", "verify", "--man=no", *(["--user"] if scope == "user" else []), *map(str, units.iterdir())], capture_output=True, text=True, env=os.environ | {"XDG_RUNTIME_DIR": str(tmp_path)})
        assert r.returncode == 0, r.stderr


def test_services_stop_and_come_back_and_nothing_else_is_touched(site, monkeypatch, tmp_path):
    asked, active = [], {"clipfactory-worker.service", "clipfactory-api.service"}

    def ctl(self, *args, check=True):
        asked.append(args)
        return subprocess.CompletedProcess(args, 0 if args[0] != "is-active" or args[-1] in active else 3)
    monkeypatch.setattr(inst.Units, "_ctl", ctl)
    monkeypatch.setattr(inst, "has_systemd", lambda p: True)
    monkeypatch.setattr(inst.time, "sleep", lambda s: None)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    units = tmp_path / "xdg/systemd/user"
    units.mkdir(parents=True)
    (units / "other.service").write_text("theirs")
    (units / "clipfactory-api.service").write_text("of a version that had it")
    site.version(ONE)
    site()
    assert not any(a[0] in ("enable", "disable", "restart", "mask") for a in asked)
    has_api = (REPO / "src/clipfactory/api/__main__.py").is_file()
    assert (units / "clipfactory-api.service").is_file() == has_api and (units / "clipfactory-worker.service").is_file() and (units / "other.service").read_text() == "theirs"
    asked.clear()
    site.version(TWO)
    site()
    changes = [a for a in asked if a[0] not in ("is-active", "daemon-reload")]
    assert [a[0] for a in changes] == ["stop", "start"] and set(changes[0][1:]) == active
    assert set(changes[1][1:]) == (active if has_api else {"clipfactory-worker.service"})
    asked.clear()
    site.version(THREE, "dies on the real data")
    site(code=1)
    assert [a[0] for a in asked if a[0] in ("stop", "start")] == ["stop", "start"] and site.now() == TWO    # the old one runs again
    asked.clear()
    site.version(TWO)
    site("--enable", "--start")
    assert ("enable", *inst.MAIN) in asked and ("start", *inst.MAIN) in asked
    assert all(x.startswith("clipfactory-") for a in asked for x in a[1:] if not x.startswith("--"))


def test_limits_fit_the_machine():
    v = inst.limits()
    assert 3000 <= int(v["MEMORY_MAX"][:-1]) <= 32_000 and int(v["MEMORY_HIGH"][:-1]) < int(v["MEMORY_MAX"][:-1]) and int(v["CPU_QUOTA"][:-1]) >= 100


def test_container_files():
    d = REPO / "deploy/docker"
    compose = yaml.safe_load((d / "compose.yaml").read_text())
    for name, s in compose["services"].items():
        assert "ports" not in s and "privileged" not in s, name
        assert s["read_only"] and s["cap_drop"] == ["ALL"] and s["restart"] in ("no", "on-failure:5"), name
    docker = (d / "Dockerfile").read_text()
    assert re.search(r"^ARG BASE=\S+@sha256:[0-9a-f]{64}$", docker, re.M) and "USER 10001" in docker and "--frozen" in docker
    gpu = yaml.safe_load((d / "compose.nvidia.yaml").read_text())["services"]["worker"]
    assert "video" in gpu["deploy"]["resources"]["reservations"]["devices"][0]["capabilities"] and "video" in gpu["environment"]["NVIDIA_DRIVER_CAPABILITIES"]
    cfg = Config.load(d / "config.yaml")
    assert not cfg.publishing.enabled and not cfg.operator.commercial_activation


def test_workflow_uses_pinned_official_actions_and_may_only_read():
    for f in (REPO / ".github/workflows").glob("*.yml"):
        w = yaml.safe_load(f.read_text())
        assert w["permissions"] == {"contents": "read"}
        for job in w["jobs"].values():
            assert "permissions" not in job and job["timeout-minutes"]
            for step in job["steps"]:
                assert "uses" not in step or re.fullmatch(r"actions/[\w-]+@[0-9a-f]{40}", step["uses"]), step
        assert "secrets." not in f.read_text() and "pull_request_target" not in f.read_text()


# ------------------------------------------------------------------ care of the database
@pytest.fixture
def cfg(tmp_path):
    return Config.model_validate({"paths": {"data_dir": tmp_path / "d"}, "artifacts": {"min_free_gb": 0}})


def test_care_and_restore(cfg, tmp_path):
    assert "nothing to save" in maintain.care(cfg)[0]
    with Store.open(cfg) as s:
        s.set_setting("a", 1)
    ev = cfg.paths.resolved("events")
    ev.mkdir()
    for age, name in ((1, "events-2026-12-23.jsonl"), (10, "events-2026-12-14.jsonl"), (200, "events-2026-06-01.jsonl.gz")):
        (ev / name).write_text("{}\n")
        os.utime(ev / name, (time.time() - age * 86400,) * 2)
    said = maintain.care(cfg)
    assert "checks out" in said[0] and {f.name for f in ev.iterdir()} == {"events-2026-12-23.jsonl", "events-2026-12-14.jsonl.gz"}
    copy = next(cfg.paths.resolved("backups").glob("clipfactory-*.db"))
    with Store.open(cfg) as s:
        s.set_setting("a", 2)
    fd = worker.lock(cfg)
    with pytest.raises(SystemExit, match="worker is running"):
        maintain.restore(cfg, copy)
    os.close(fd)
    junk = tmp_path / "junk.db"
    junk.write_text("no")
    with pytest.raises(SystemExit, match="not a sound database"):
        maintain.restore(cfg, junk)
    maintain.restore(cfg, copy)
    with Store.open(cfg) as s:
        assert s.get_setting("a") == 1
    assert maintain.main(["restore", str(copy), "--config", str(_file(cfg, tmp_path))]) == 1       # nobody at a terminal said yes


def test_which_copies_stay(cfg):
    with Store.open(cfg) as s:
        s.set_setting("a", 1)
    maintain.care(cfg)
    d = cfg.paths.resolved("backups")
    today = next(d.glob("clipfactory-*.db"))
    for i in range(1, 29):
        old = d / f"clipfactory-202611{i:02d}T052000Z.db"
        shutil.copy(today, old)
        os.utime(old, (time.time() - (60 - i) * 86400,) * 2)
        shutil.copy(today, d / f"weekly-2025W{i:02d}.db")
    said = maintain.care(cfg)
    assert "is from today and checks out" in said[0]     # the worker's own copy counts; no second one is made
    assert len(list(d.glob("clipfactory-*.db"))) == 14 and today.exists() and len(list(d.glob("weekly-*.db"))) == 8
    today.write_text("damaged")
    os.utime(today)
    time.sleep(1.1)
    assert "is damaged" in maintain.care(cfg)[0] and len([f for f in d.glob("clipfactory-*.db") if not maintain.problem(f)]) == 13


def _file(cfg, tmp_path):
    f = tmp_path / "c.json"
    f.write_text(cfg.model_dump_json())
    return f
