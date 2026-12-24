"""``clipfactory serve``: the address it prints is one that answers."""
import json
import os
import signal
import socket
import subprocess
import sys

import httpx
import pytest


@pytest.fixture
def serve(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(f"paths: {{data_dir: {tmp_path / 'data'}}}\nartifacts: {{min_free_gb: 0}}\n")
    running = []

    def go(*args):
        p = subprocess.Popen([sys.executable, "-m", "clipfactory.cli", "--config", str(config), "serve", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=os.environ | {"PYTHONUNBUFFERED": "1"})
        running.append(p)
        return p
    yield go
    for p in running:
        p.kill()
        p.communicate()


def test_it_prints_an_address_that_answers_and_stops_when_told(serve):
    p = serve("--port", "0")
    said = json.loads(p.stdout.readline())
    assert (said["ok"], said["state"]) == (True, "serving") and said["next"] == ["clipfactory operator set-passphrase --name YOUR_NAME"]       # nobody could sign in yet
    r = httpx.get(said["data"]["address"] + "/api/session", trust_env=False, timeout=10)
    assert r.status_code == 200 and r.json()["passphrase_set"] is False
    p.send_signal(signal.SIGTERM)
    assert p.wait(15) in (0, -signal.SIGTERM) and p.stdout.read() == ""


def test_a_port_that_is_taken_is_an_answer(serve):
    with socket.create_server(("127.0.0.1", 0)) as other:
        p = serve("--port", str(other.getsockname()[1]))
        out, _ = p.communicate(timeout=30)
    said = json.loads(out)
    assert p.returncode == 3 and said["state"] == "busy" and "--port" in said["blocked_by"][0]["fix"]
