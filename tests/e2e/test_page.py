import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from api.conftest import PHRASE, drain

HERE = Path(__file__).resolve().parent
JSDOM = Path(os.environ.get("JSDOM_FROM") or HERE)

pytestmark = pytest.mark.skipif(not shutil.which("node") or not (JSDOM / "node_modules" / "jsdom").is_dir(), reason="needs node and jsdom: npm install --prefix tests/e2e")


def walk(name: str, served: str, steps: int) -> None:
    env = os.environ | {"BASE": served, "JSDOM_FROM": str(JSDOM), "PHRASE": PHRASE, "PAGES": str(HERE.parents[1] / "src" / "clipfactory" / "dashboard"), "NO_PROXY": "127.0.0.1"}
    done = subprocess.run(["node", str(HERE / name)], env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.count("ok ") == steps


def test_an_evening_with_the_factory(made, served):
    factory, _ = made
    walk("walk.mjs", served, 9)
    kinds = [e.kind for e in factory.events.tail(kinds=["audit."])]
    for kind in ("sign_in", "approve", "revoke", "reject", "revise", "pause", "resume", "sign_out"):
        assert f"audit.{kind}" in kinds


def test_what_comes_after_a_yes(made, served, monkeypatch):
    monkeypatch.setattr("clipfactory.distribution.gate.container_problem", lambda *_: None)     # the stand-in videos are no real mp4 files
    factory, clips = made
    factory.run(clips[0].use_id, clips=3)
    drain(factory)
    assert len(factory.review()["data"]["to_decide"]) == 3
    walk("after.mjs", served, 7)
    said = {e.kind: e.data for e in factory.events.tail(kinds=["audit."])}
    assert {"audit.posted", "audit.numbers", "audit.received", "audit.prefer"} <= set(said) and all(x["ok"] for x in said.values() if "ok" in x)
    assert json.loads(factory.store.conn.execute("SELECT json FROM metrics").fetchone()[0])["views"] == 1234
