import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from clipfactory.core.config import Config
from clipfactory.core.db import Store
from clipfactory.core.events import Events
from clipfactory.providers import LLM

GOOD = {"category": "sport", "risks": [], "reason": "a match"}
VARS = {"transcript": "he scored", "categories": ["sport", "news"]}


def reply(content, model=None, finish="stop", usage=(100, 10), **message):
    """A chat completion. ``model=None`` echoes the model that was asked for."""
    if not isinstance(content, str):
        content = json.dumps(content)

    def make(body):
        out = {"model": model or body["model"], "choices": [{"finish_reason": finish, "message": {"role": "assistant", "content": content, **message}}]}
        if usage:
            out["usage"] = {"prompt_tokens": usage[0], "completion_tokens": usage[1]}
        return 200, {}, out
    return make


def status(code, body=None, **headers):
    return lambda _: (code, {k.replace("_", "-"): str(v) for k, v in headers.items()}, body or {"error": {"message": "no"}})


class FakeServer:
    """Answers from a script: a list of makers used in order (the last one repeats), or one function of the body."""

    def __init__(self):
        self.script = [reply(GOOD)]
        self.requests, self.headers = [], []
        self.active, self.peak, self.overlaps = {}, 0, []
        self._lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                with fake._lock:
                    n = len(fake.requests)
                    fake.requests.append(body)
                    fake.headers.append(dict(self.headers))
                    fake.active[body["model"]] = fake.active.get(body["model"], 0) + 1
                    live = [m for m, c in fake.active.items() if c]
                    fake.peak = max(fake.peak, sum(fake.active.values()))
                    if len(live) > 1:
                        fake.overlaps.append(live)
                try:
                    maker = fake.script if callable(fake.script) else fake.script[min(n, len(fake.script) - 1)]
                    got = maker(body)
                    if got is None:                      # hang up without a word
                        self.close_connection = True
                        return
                    code, headers, payload = got
                finally:
                    with fake._lock:
                        fake.active[body["model"]] -= 1
                raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.send_response(code)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except OSError:
                    pass

            def log_message(self, *a):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.http.server_port}/v1"
        threading.Thread(target=self.http.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()


@pytest.fixture
def server():
    s = FakeServer()
    yield s
    s.close()


@pytest.fixture
def other():
    s = FakeServer()
    yield s
    s.close()


class Clock:
    t = 1_766_460_000.0                                  # Tuesday 2025-12-23 03:20 UTC

    def __call__(self):
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(tmp_path, clock):
    with Store(tmp_path / "s.db", clock=clock) as s:
        yield s


@pytest.fixture
def build(tmp_path, store):
    """An LLM from a plain dict, loaded through the real config path."""
    made = []

    def make(providers, models, routes=None, *, tasks=None, env=None, **llm):
        full = {name: {"context": 100_000, "billing": "subscription", "model": name, **m} for name, m in models.items()}
        for p in providers.values():
            if p["kind"] == "openai_compat":
                p.setdefault("trust_env", False)
        data = {"llm": {"providers": providers, "models": full, "routes": routes or {"default": [*models, "none"]}, **llm}}
        (tmp_path / "c.yaml").write_text(yaml.safe_dump(data))
        shipped = yaml.safe_load((Path(__file__).resolve().parents[3] / "config" / "tasks.yaml").read_text())
        for name, change in (tasks or {}).items():
            shipped["tasks"][name] |= change
        (tmp_path / "tasks.yaml").write_text(yaml.safe_dump(shipped))
        out = LLM(Config.load(tmp_path / "c.yaml", env={}), store, events=Events(store), env=env or {}, sleep=lambda s: time.sleep(min(s, 0.01)))
        made.append(out)
        return out
    yield make
    for x in made:
        x.close()


def http(server, **kw):
    return {"kind": "openai_compat", "base_url": server.url, **kw}
