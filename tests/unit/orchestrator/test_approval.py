import json
import os
import pty
import stat
import subprocess
import sys

import pytest

from clipfactory.core.models import Actor, Clip, ClipState
from clipfactory.orchestrator.approval import NotAuthorised

WORDS = "a quiet test phrase"


def test_passphrase_file(factory):
    a = factory.authority
    with pytest.raises(NotAuthorised, match="no approval passphrase"):
        a.check(WORDS)
    path = a.set_passphrase("Ada", WORDS)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    text = path.read_text()
    assert WORDS not in text and json.loads(text)["n"] >= 2 ** 15
    assert a.check(WORDS) == Actor(name="Ada", kind="human")
    with pytest.raises(NotAuthorised, match="wrong"):
        a.check("something else")
    with pytest.raises(NotAuthorised):                   # a change needs the old one
        a.set_passphrase("Mallory", "another long phrase", "not it")
    a.set_passphrase("Ada", "another long phrase", WORDS)
    with pytest.raises(NotAuthorised):
        a.check(WORDS)
    with pytest.raises(NotAuthorised, match="at least"):
        a.set_passphrase("Ada", "short", "another long phrase")


def test_guessing_gets_slow(factory, clock):
    a = factory.authority
    a.set_passphrase("Ada", WORDS)
    for _ in range(5):
        with pytest.raises(NotAuthorised, match="wrong"):
            a.check("guess")
    with pytest.raises(NotAuthorised, match="too many"):  # even the right one has to wait now
        a.check(WORDS)
    clock.shift += 31
    assert a.check(WORDS).name == "Ada"


def test_sessions(factory, clock):
    a = factory.authority
    a.set_passphrase("Ada", WORDS)
    token = a.token(WORDS)
    assert a.person(token) == (Actor(name="Ada", kind="human"), "web_session")
    head, body, sig = token.split(".")
    for bad in (f"{head}.{body}.{'0' * 64}", f"{head}.{body[:-2]}AA.{sig}", "cfs.x", "cfs..", "cfs.a.b.c"):
        with pytest.raises(NotAuthorised, match="not valid"):
            a.person(bad)
    clock.shift += 3601
    with pytest.raises(NotAuthorised, match="ended"):
        a.person(token)
    fresh = a.token(WORDS)
    a.set_passphrase("Ada", "another long phrase", WORDS)
    with pytest.raises(NotAuthorised, match="not valid"):  # a new passphrase ends every session
        a.person(fresh)


def test_weaknesses_are_named(factory):
    a = factory.authority
    assert a.weaknesses() == ["no passphrase is set"]
    a.set_passphrase("Ada", WORDS)
    assert any("only stops mistakes" in w for w in a.weaknesses())
    a.path.chmod(0o666)
    assert "other accounts can change the approval file" in a.weaknesses()


@pytest.fixture
def ready(rig, talk):
    r = rig()
    use_id, _ = r.start(talk, clips=2)
    assert r.finish() == 0, r.logs()[-2000:]
    r.f.authority.set_passphrase("Ada", WORDS)
    return r, r.f.store.list(Clip, use_id=use_id)


def test_decide(ready):
    r, (one, two) = ready
    f = r.f
    for kw in ({}, {"actor": Actor(name="Ada", kind="human")}, {"credential": "wrong words here"}, {"actor": Actor(name="hermes", kind="agent"), "credential": WORDS}):
        no = f.decide(one.id, "approve", **kw)
        assert (no["ok"], no["state"]) == (False, "needs_person"), kw
    assert f.store.approval(one.id) is None
    assert f.store.get(Clip, one.id).state is ClipState.AWAITING_APPROVAL
    stale = f.decide(one.id, "approve", credential=WORDS, render_sha256="0" * 64)
    assert stale["state"] == "changed" and "render changed" in stale["blocked_by"][0]["why"]
    yes = f.decide(one.id, "approve", credential=WORDS, render_sha256=one.render_sha256, note="good")
    assert yes["ok"] and yes["data"]["by"] == "Ada"
    a = f.store.approval(one.id)
    assert (a.render_sha256, a.actor.kind, a.method, a.note) == (one.render_sha256, "human", "cli", "good")
    assert f.decide(one.id, "approve", credential=WORDS)["state"] == "changed"
    assert f.decide(two.id, "reject", credential=f.authority.token(WORDS), reasons=["dull"])["state"] == "rejected"
    assert f.decide("clip_x", "approve", credential=WORDS)["state"] == "not_found"
    assert f.decide(two.id, "maybe", credential=WORDS)["state"] == "usage"


def test_an_approval_is_for_exact_bytes(ready):
    r, (one, _) = ready
    f = r.f
    f.decide(one.id, "approve", credential=WORDS)
    old = one.render_sha256
    done = f.revise(one.id, {"style": "documentary_subtle"})
    assert done["ok"], done
    assert f.store.approval(one.id).outcome == "revoked"
    assert r.finish() == 0
    now = f.store.get(Clip, one.id)
    assert now.state is ClipState.AWAITING_APPROVAL and now.render_sha256 != old
    assert f.artifacts.get(old, verify=True)             # what a person approved is kept
    assert f.decide(one.id, "approve", credential=WORDS, render_sha256=old)["state"] == "changed"


def test_a_file_that_was_swapped_cannot_be_approved(ready):
    r, (one, _) = ready
    path = r.f.artifacts.get(one.render_sha256)
    data = path.read_bytes()
    path.chmod(0o644)
    path.write_bytes(b"X" + data[1:])                    # same length, other content
    no = r.f.decide(one.id, "approve", credential=WORDS)
    assert no["state"] == "changed" and "changed after it was made" in no["blocked_by"][0]["why"]
    assert r.f.retry(one.id)["ok"]                       # and it can be made again
    assert r.finish() == 0
    assert r.f.artifacts.get(r.f.store.get(Clip, one.id).render_sha256, verify=True)


# -------------------------------------------------------------- at a terminal
def terminal(args: list[str], answers: list[str], env: dict[str, str]) -> tuple[int, str]:
    pid, fd = pty.fork()
    if pid == 0:
        os.execvpe(sys.executable, [sys.executable, "-m", "clipfactory.cli", *args], env)
    seen, since = "", ""
    while True:
        try:
            chunk = os.read(fd, 4096).decode(errors="replace")
        except OSError:
            break
        if not chunk:
            break
        seen, since = seen + chunk, since + chunk
        if answers and any(since.rstrip().endswith(x) for x in ("phrase:", "Again:")):
            os.write(fd, (answers.pop(0) + "\n").encode())
            since = ""
    os.close(fd)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), seen


def test_cli_needs_a_terminal(rig):
    r = rig()
    env = os.environ | {"CLIPFACTORY_CONFIG": str(r.config_file)}   # JSON is YAML
    piped = subprocess.run([sys.executable, "-m", "clipfactory.cli", "operator", "set-passphrase", "--name", "Bot"], input=f"{WORDS}\n{WORDS}\n", capture_output=True, text=True, env=env)
    assert piped.returncode == 3 and json.loads(piped.stdout)["state"] == "needs_person"
    assert not r.f.authority.is_set
    code, out = terminal(["operator", "set-passphrase", "--name", "Ada"], [WORDS, WORDS], env)
    assert code == 0 and WORDS not in out, out
    assert r.f.authority.check(WORDS).name == "Ada"
    code, out = terminal(["operator", "set-passphrase", "--name", "Eve"], ["wrong old one", "new phrase of hers", "new phrase of hers"], env)
    assert code == 3 and r.f.authority.check(WORDS).name == "Ada"


def test_cli_decide(ready):
    r, (one, _) = ready
    env = os.environ | {"CLIPFACTORY_CONFIG": str(r.config_file)}
    piped = subprocess.run([sys.executable, "-m", "clipfactory.cli", "decide", one.id, "approve"], input=WORDS + "\n", capture_output=True, text=True, env=env)
    assert piped.returncode == 3 and json.loads(piped.stdout)["state"] == "needs_person"
    code, out = terminal(["decide", one.id, "approve", "--note", "watched it"], [WORDS], env)
    assert code == 0 and WORDS not in out, out
    assert r.f.store.get(Clip, one.id).state is ClipState.APPROVED




@pytest.mark.skipif(os.geteuid() != 0, reason="needs root to act as another account")
def test_another_account_can_neither_read_nor_replace_the_file(factory, tmp_path):
    """The file rights behind the two-account set-up in docs/OPERATIONS.md. The sudo rules there are not tested."""
    path = factory.authority.set_passphrase("Ada", WORDS)
    top = path.parent
    while top != top.parent and top != type(top)("/tmp"):   # let the other account walk down to the folder
        top.chmod(0o711)
        top = top.parent
    path.parent.chmod(0o700)
    tries = ("open(p).read()", "open(p, 'w')", "os.unlink(p)", "os.replace('/etc/hostname', p)", "open(os.path.dirname(p) + '/x', 'w')")
    code = f"import os, sys\nos.setgid(65534); os.setuid(65534)\np = sys.argv[1]\nfor t in {tries!r}:\n    try:\n        eval(t)\n        print('did', t)\n    except OSError as e:\n        print(type(e).__name__)\n"
    out = subprocess.run([sys.executable, "-c", code, str(path)], capture_output=True, text=True, check=True).stdout.split("\n")[:-1]
    assert out == ["PermissionError"] * len(tries)
    assert factory.authority.check(WORDS).name == "Ada"
