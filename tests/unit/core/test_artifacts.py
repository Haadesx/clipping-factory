import os
import signal
import subprocess
import sys
import threading

import pytest

from clipfactory.core import models as m
from clipfactory.core.artifacts import ArtifactError, Artifacts, QuotaExceeded, atomic_write, atomic_writer
from clipfactory.core.db import Store

from .conftest import seed

S = m.ClipState
HADES = m.Actor(name="hades", kind="human")


@pytest.fixture
def art(tmp_path, store):
    return Artifacts(tmp_path / "art", store, quota_bytes=1000, grace_s=0)


def test_same_bytes_are_stored_once(art, tmp_path):
    f = tmp_path / "x.MP4"
    f.write_bytes(b"hello")
    a = art.put(f, kind="render")
    b = art.put(b"hello", ext=".bin")
    assert a == b and a.media_type == "video/mp4" and f.exists()
    path = art.get(a, verify=True)
    assert path.read_bytes() == b"hello" and not path.stat().st_mode & 0o222
    assert art.usage()["bytes"] == 5 and art.usage()["by_kind"] == {"render": {"files": 1, "bytes": 5}}
    assert list(art.tmp.iterdir()) == []


def test_move_gives_the_file_away_or_hands_it_back(art, tmp_path):
    f = tmp_path / "x.mp4"
    f.write_bytes(b"abc")
    art.put(f, move=True)
    assert not f.exists()
    f.write_bytes(b"z" * 2000)
    with pytest.raises(QuotaExceeded):
        art.put(f, move=True)
    assert f.stat().st_size == 2000


def test_gc_never_touches_what_is_referenced_or_approved(art, store, clock):
    render = art.put(b"render", owner=None)
    rejected = art.put(b"rejected")
    owned = art.put(b"owned", owner="clip9", role="thumb")
    pinned = art.put(b"pinned")
    art.pin(pinned.sha256)
    loose = art.put(b"loose")
    seed(store)
    source = art.put(b"source")
    store.put(m.Source(id="s2", path="/", title="t", creator_id="cr", acquisition_method="self_made", sha256=source.sha256,
                       duration_s=1, width=1, height=1, fps=1))
    from clipfactory.core.models import Clip
    store.put(Clip(id="bad", candidate_id="cand", source_id="src", plan_id="plan"))
    store.set_clip_state("bad", S.RENDERED, render_sha256=rejected.sha256)
    store.set_clip_state("bad", S.REJECTED)
    store.set_clip_state("clip1", S.RENDERED, render_sha256=render.sha256)
    store.set_clip_state("clip1", S.AWAITING_APPROVAL)
    store.approve("clip1", actor=HADES, method="cli", render_sha256=render.sha256)
    store.set_clip_state("clip1", S.RETIRED)             # approved once: kept even after retirement
    clock.t += 10
    assert set(art.gc(dry_run=True).deleted) == {loose.sha256, rejected.sha256} and art.get(loose)
    assert set(art.gc().deleted) == {loose.sha256, rejected.sha256}
    for ref in (render, owned, pinned, source):
        assert art.get(ref).exists()
    assert art.refs("clip9")["thumb"] == owned
    assert art.unref("clip9") == 1 and art.gc().deleted == [owned.sha256]


def test_quota_frees_oldest_first_and_otherwise_refuses(art, clock):
    old = art.put(b"a" * 400)
    clock.t += 1
    new = art.put(b"b" * 400)
    clock.t += 1
    art.put(b"c" * 400, owner="x")
    assert art.find(old.sha256) is None and art.get(new)
    art.ref(new.sha256, "y")
    with pytest.raises(QuotaExceeded, match="quota"):
        art.put(b"d" * 400)
    assert art.total_bytes() == 800


def test_grace_period_protects_fresh_files(art, clock):
    a = art.put(b"a")
    assert art.gc(grace_s=60).deleted == []
    clock.t += 61
    assert art.gc(grace_s=60).deleted == [a.sha256]


def test_the_rest_of_the_machine_keeps_its_disk(tmp_path, store):
    art = Artifacts(tmp_path / "a", store, min_free_bytes=1 << 60)
    with pytest.raises(QuotaExceeded, match="rest of this machine"):
        art.put(b"x")


def test_damage_is_found_and_repaired_by_storing_again(art):
    ref = art.put(b"abc")
    path = art.get(ref)
    os.chmod(path, 0o644)
    path.write_bytes(b"abX")
    assert art.check() == [] and art.check(verify=True) == [ref.sha256]
    with pytest.raises(ArtifactError, match="damaged"):
        art.get(ref, verify=True)
    path.unlink()
    assert art.check() == [ref.sha256]
    with pytest.raises(ArtifactError, match="not in the store"):
        art.get(ref)
    art.put(b"abc")
    assert art.get(ref, verify=True)


@pytest.mark.parametrize("ext", ["/../../x", ".a/b", "mp4"])
def test_bad_extension(art, ext):
    with pytest.raises(ArtifactError):
        art.put(b"x", ext=ext)


def test_bad_hash_cannot_become_a_path(art):
    with pytest.raises(ArtifactError):
        art.get("../../etc/passwd")


def test_atomic_writer_leaves_the_old_file_on_failure(tmp_path):
    p = atomic_write(tmp_path / "d" / "f.txt", "old")
    with pytest.raises(RuntimeError), atomic_writer(p) as f:
        f.write(b"half")
        raise RuntimeError
    assert p.read_text() == "old" and [x.name for x in p.parent.iterdir()] == ["f.txt"]


CHILD = """
import sys, os
from clipfactory.core.db import Store
from clipfactory.core.artifacts import Artifacts
a = Artifacts(sys.argv[1], Store(sys.argv[2]))
print("go", flush=True)
n = 0
while True:
    a.put(os.urandom(300_000)); n += 1
"""


def test_kill_9_leaves_no_half_written_artifact(tmp_path):
    db, root = tmp_path / "s.db", tmp_path / "art"
    p = subprocess.Popen([sys.executable, "-c", CHILD, str(root), str(db)], stdout=subprocess.PIPE,
                         env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)})
    p.stdout.readline()
    threading.Event().wait(0.5)
    p.send_signal(signal.SIGKILL)
    p.wait()
    p.stdout.close()
    with Store(db) as store:
        art = Artifacts(root, store)
        assert art.usage()["bytes"] > 0 and art.check(verify=True) == []
        art.sweep(older_than_s=-5)
        assert list(art.tmp.iterdir()) == []
        assert len(list(art.objects.glob("??/*"))) == art.usage()["by_kind"]["file"]["files"]


def test_gc_racing_put_never_loses_a_stored_file(tmp_path):
    with Store(tmp_path / "s.db") as store:
        art, stop, lost = Artifacts(tmp_path / "a", store, grace_s=0), threading.Event(), []

        def collect():
            while not stop.is_set():
                art.gc()

        t = threading.Thread(target=collect)
        t.start()
        for _ in range(150):
            ref = art.put(b"same bytes", owner="me")
            if not art.get(ref).exists():
                lost.append(ref)
            art.unref("me")
        stop.set()
        t.join()
        assert lost == [] and art.check(verify=True) == []
