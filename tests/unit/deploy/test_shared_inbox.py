"""Manifests from another factory: what comes through, what does not, and that nothing on their side is touched."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "tests/unit/orchestrator"))
import orch_fakes as fk  # noqa: E402

from clipfactory.sdk import Client  # noqa: E402
from clipfactory.service import Factory  # noqa: E402

spec = importlib.util.spec_from_file_location("shared_inbox", REPO / "scripts/shared_inbox.py")
box = sys.modules["shared_inbox"] = importlib.util.module_from_spec(spec)
spec.loader.exec_module(box)


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    return fk.video(tmp_path_factory.mktemp("m") / "long.mp4", 40)


@pytest.fixture
def site(tmp_path, media):
    """Their folder, our real service."""
    theirs = tmp_path / "theirs"
    theirs.mkdir()
    cfg = fk.config(tmp_path / "data")
    (tmp_path / "cfg.json").write_text(cfg.model_dump_json())
    with Factory(cfg) as f:
        fk.allow(f, fk.grant("channel", creator_id="self"))

    class Site:
        folder, config, home, data = theirs, tmp_path / "cfg.json", tmp_path / "data" / "inbox", tmp_path / "data"

        def video(self, name="ep1.mp4", extra=b""):
            p = theirs / name
            p.write_bytes(media.read_bytes() + extra)
            return p

        def inbox(self, now=lambda: 1_800_000_000.0, client=None, **rules):
            return box.Inbox(box.Rules(folder=theirs, creator="self", grant="channel", **rules), self.home, client or Client.local(self.config), now=now)

        def jobs(self):
            with Factory(cfg) as f:
                return [j.payload for j in f.store.jobs(kind="source")]
    return Site()


def test_a_manifest_becomes_one_run_and_only_one(site):
    v = site.video()
    box.write_manifest(v, title="Episode 1", clips=2, made_by="longform")
    before = {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in site.folder.iterdir()}
    first = site.inbox().look()
    assert [r["result"] for r in first] == ["started"] and first[0]["id"] == "ep1" and first[0]["clips"] == 2
    assert site.inbox().look() == [] and len(site.jobs()) == 1
    assert {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in site.folder.iterdir()} == before      # we only read there
    assert Client.local(site.config).status(first[0]["job_id"])["state"] == "queued"
    assert Client.local(site.config).status(first[0]["use_id"])["data"]["title"] == "Episode 1"


def test_a_bad_manifest_does_not_hold_up_a_good_one(site, tmp_path):
    good = box.write_manifest(site.video("zz.mp4"), title="Good")
    base = json.loads(good.read_text())
    outside = tmp_path / "secret.mp4"
    outside.write_bytes(b"x")
    (site.folder / "link.mp4").symlink_to(outside)
    cases = {
        "a-garbage": "{", "b-list": "[]", "c-huge": json.dumps(base | {"title": "x" * 70_000}), "d-outside": json.dumps(base | {"video": "../secret.mp4"}), "e-absolute": json.dumps(base | {"video": str(outside)}),
        "f-link": json.dumps(base | {"video": "link.mp4"}), "g-missing": json.dumps(base | {"video": "none.mp4"}), "h-other-bytes": json.dumps(base | {"sha256": "0" * 64}),
        "i-grant": json.dumps(base | {"grant": "everything"}), "j-music": json.dumps(base | {"third_party_content": "some"}), "k-format": json.dumps(base | {"format": "clipfactory.manifest/2"}),
        "l-silent": json.dumps({k: v for k, v in base.items() if k != "third_party_content"}), "m-folder": json.dumps(base | {"video": "."}), "n-id": json.dumps(base | {"id": "../../x"}),
    }
    for name, text in cases.items():
        (site.folder / f"{name}{box.SUFFIX}").write_text(text)
    rows = {r["manifest"].removesuffix(box.SUFFIX): r for r in site.inbox().look()}
    assert rows.pop("zz")["result"] == "started"
    assert set(rows) == set(cases) and all(r["result"] == "refused" and r["why"] for r in rows.values()), rows
    assert "not a known setting" in rows["i-grant"]["why"]       # a manifest cannot choose its permission
    assert "outside" in rows["d-outside"]["why"] and "outside" in rows["f-link"]["why"]
    assert site.inbox().look() == [] and len(site.jobs()) == 1


def test_a_corrected_manifest_counts_as_new(site):
    v = site.video()
    m = box.write_manifest(v, title="T")
    m.write_text(json.dumps(json.loads(m.read_text()) | {"sha256": "0" * 64}))
    assert site.inbox().look()[0]["result"] == "refused"
    box.write_manifest(v, title="T")
    assert site.inbox().look()[0]["result"] == "started"


def test_a_permission_that_is_missing_now_may_come_later(site):
    box.write_manifest(site.video(), title="T")
    late = box.Inbox(box.Rules(folder=site.folder, creator="self", grant="later"), site.home, Client.local(site.config))
    assert late.look()[0]["result"] == "waiting" and late.look() == []       # said once
    with Factory(fk.config(site.data)) as f:
        fk.allow(f, fk.grant("later", creator_id="self"))
    assert late.look()[0]["result"] == "started"


def test_no_more_runs_than_allowed_in_a_day(site):
    clock = [1_800_000_000.0]
    for i in range(3):
        box.write_manifest(site.video(f"ep{i}.mp4", b"\0" * (i + 1)), title=f"E{i}", clips=30)
    rows = site.inbox(lambda: clock[0], runs_per_day=2, most_clips=4).look()
    assert [r["result"] for r in rows] == ["started", "started", "waiting"] and rows[0]["clips"] == 4
    assert site.inbox(lambda: clock[0], runs_per_day=2).look() == []
    clock[0] += 86400
    again = site.inbox(lambda: clock[0], runs_per_day=2).look()
    assert [r["result"] for r in again] == ["started"] and again[0]["use_id"] == rows[2]["use_id"]


def test_a_crash_between_add_and_run_does_no_harm(site):
    box.write_manifest(site.video(), title="T")
    real = Client.local(site.config)

    class Dies(Client):
        def __init__(self): ...
        def add(self, *a, **k): return real.add(*a, **k)
        def run(self, *a, **k): raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        site.inbox(client=Dies()).look()
    row = site.inbox().look()[0]
    assert row["result"] == "started" and len(site.jobs()) == 1


def test_the_command(site, tmp_path, capsys):
    rules = tmp_path / "inbox.yaml"
    rules.write_text(f"folder: {site.folder}\ncreator: self\ngrant: channel\n")
    assert box.main(["write", str(site.video()), "--title", "By hand", "--third-party-content", "none"]) == 0
    assert box.main(["--rules", str(rules), "--config", str(site.config)]) == 0
    assert '"result": "started"' in capsys.readouterr().out
    rules.write_text("folder: relative\ncreator: self\ngrant: channel\npermission: all\n")
    assert box.main(["--rules", str(rules), "--config", str(site.config)]) == 2
    rules.write_text(f"folder: {tmp_path / 'gone'}\ncreator: self\ngrant: channel\n")
    assert box.main(["--rules", str(rules), "--config", str(site.config)]) == 0      # the other side is away: not our failure
    both = tmp_path / "both.json"
    both.write_text(json.dumps(json.loads(site.config.read_text()) | {"pipeline": {"watch": [{"path": str(site.folder), "creator_id": "self", "grant_id": "channel"}]}}))
    rules.write_text(f"folder: {site.folder}\ncreator: self\ngrant: channel\n")
    assert box.main(["--rules", str(rules), "--config", str(both)]) == 2
