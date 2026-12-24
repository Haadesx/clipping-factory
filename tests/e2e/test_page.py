import os
import shutil
import subprocess
from pathlib import Path

import pytest
from api.conftest import PHRASE

HERE = Path(__file__).resolve().parent
JSDOM = Path(os.environ.get("JSDOM_FROM") or HERE)

pytestmark = pytest.mark.skipif(not shutil.which("node") or not (JSDOM / "node_modules" / "jsdom").is_dir(), reason="needs node and jsdom: npm install --prefix tests/e2e")


def test_an_evening_with_the_factory(made, served):
    factory, _ = made
    env = os.environ | {"BASE": served, "JSDOM_FROM": str(JSDOM), "PHRASE": PHRASE, "PAGES": str(HERE.parents[1] / "src" / "clipfactory" / "dashboard"), "NO_PROXY": "127.0.0.1"}
    done = subprocess.run(["node", str(HERE / "walk.mjs")], env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.count("ok ") == 9
    kinds = [e.kind for e in factory.events.tail(kinds=["audit."])]
    for kind in ("sign_in", "approve", "revoke", "reject", "revise", "pause", "resume", "sign_out"):
        assert f"audit.{kind}" in kinds
