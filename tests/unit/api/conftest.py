"""A real factory with fake media work, behind the real app."""
import contextlib
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "orchestrator"))
import orch_fakes as fk  # noqa: E402

from clipfactory.api import create_app  # noqa: E402
from clipfactory.core.models import Clip  # noqa: E402
from clipfactory.orchestrator.pipeline import Pipeline  # noqa: E402
from clipfactory.service import Factory  # noqa: E402

PHRASE = "a sentence for tests"
HOME = "http://127.0.0.1:8710"


def drain(f) -> None:
    """Do everything that is queued, here and now."""
    while job := f.store.claim("test", ("ingest", "source", "clip", "package")):
        out = Pipeline(f.cfg, f.store, f.artifacts, f.events, tools=fk.FakeTools(f.cfg, store=f.store)).execute(job)
        f.store.complete_job(job, out)


@pytest.fixture(scope="session")
def talk(tmp_path_factory) -> Path:
    return fk.video(tmp_path_factory.mktemp("media") / "talk.mp4", 150)


@pytest.fixture
def factory(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    with Factory(fk.config(tmp_path / "data", stages={"api": {"agent_folders": [str(inbox)]}})) as f:
        f.authority.set_passphrase("Test Person", PHRASE)
        yield f


@pytest.fixture
def made(factory, talk):
    """Two clips that wait for an answer."""
    fk.allow(factory)
    use = factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"]
    factory.run(use, clips=2)
    drain(factory)
    return factory, factory.store.list(Clip, order="id")


class Browser:
    """What a page does: cookie, origin and the session's own secret with every change."""

    def __init__(self, app) -> None:
        from starlette.testclient import TestClient
        self.app = app
        self.http = TestClient(app, base_url=HOME, raise_server_exceptions=False)
        self.csrf = ""

    def sign_in(self, phrase: str = PHRASE):
        r = self.http.post("/api/session", json={"passphrase": phrase}, headers={"origin": HOME})
        if r.status_code == 200:
            self.csrf = r.json()["csrf"]
        return r

    def get(self, path, **k):
        return self.http.get(path, **k)

    def post(self, path, body=None, **headers):
        return self.http.post(path, json=body or {}, headers={"origin": HOME, "x-csrf": self.csrf} | {k.replace("_", "-"): v for k, v in headers.items()})


@pytest.fixture
def app(factory):
    return create_app(factory.cfg, factory=factory)


@pytest.fixture
def anyone(app):
    return Browser(app)


@pytest.fixture
def person(app):
    b = Browser(app)
    assert b.sign_in().status_code == 200
    return b


@pytest.fixture
def agent(app):
    from starlette.testclient import TestClient
    return TestClient(app, base_url=HOME, raise_server_exceptions=False, headers={"authorization": f"Bearer {app.state.agent.make()}"})


@pytest.fixture
def served(app):
    """The app behind a real server, for what a test client cannot show: streams that do not end."""
    import uvicorn
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error", timeout_graceful_shutdown=1))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    end = time.monotonic() + 10
    while not server.started and time.monotonic() < end:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    with contextlib.suppress(RuntimeError):
        t.join(10)
