"""The live line: what comes over it, going on after a break, and when it ends."""
import json
import threading
import time

import httpx
import pytest

from clipfactory.api import app as module

from .conftest import PHRASE


@pytest.fixture
def line(served):
    http = httpx.Client(base_url=served, timeout=10, trust_env=False)
    csrf = http.post("/api/session", json={"passphrase": PHRASE}).json()["csrf"]
    yield http, csrf
    http.close()


def read(http, enough, path="/api/events", **headers):
    """Events until ``enough`` says so: [(id, type, data)]."""
    out = []
    with http.stream("GET", path, headers={k.replace("_", "-"): v for k, v in headers.items()}) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        block = {}
        for text in r.iter_lines():
            if text:
                k, _, v = text.partition(": ")
                block[k] = v
                continue
            if "event" in block:
                out.append((int(block["id"]) if "id" in block else None, block["event"], json.loads(block["data"])))
                if enough(out):
                    return out
            block = {}
    return out


def test_what_happens_arrives_in_order_and_without_details(line, factory):
    http, _ = line
    before = factory.events.last_id()
    threading.Timer(0.5, lambda: [factory.events.emit("clip.judged", "clip_1", secret="not for the page"), factory.events.emit("provenance.record", "x"), factory.events.emit("job.done", "job_1")]).start()
    got = [x for x in read(http, lambda o: sum(t == "happened" for _, t, _ in o) == 2) if x[1] == "happened"]
    assert [(i, d["kind"]) for i, _, d in got] == [(before + 1, "clip.judged"), (before + 3, "job.done")]
    assert "not for the page" not in json.dumps(got)


def test_a_new_line_goes_on_where_the_old_one_broke(line, factory):
    http, _ = line
    ids = [factory.events.emit("job.done", f"job_{i}").id for i in range(3)]
    two = lambda o: sum(t == "happened" for _, t, _ in o) == 2  # noqa: E731
    assert [i for i, t, _ in read(http, two, last_event_id=str(ids[0])) if t == "happened"] == ids[1:]
    assert [i for i, t, _ in read(http, two, path=f"/api/events?after={ids[0]}") if t == "happened"] == ids[1:]


def test_a_sign_of_life_comes_at_once(line):
    http, _ = line
    t0 = time.monotonic()
    (_, kind, data), = read(http, lambda o: True)
    assert kind == "pulse" and data["running"] is False and time.monotonic() - t0 < 3


def test_the_line_ends_with_the_session(line):
    http, csrf = line
    other = httpx.Client(base_url=http.base_url, cookies=http.cookies, trust_env=False)
    threading.Timer(0.5, lambda: other.request("DELETE", "/api/session", json={}, headers={"x-csrf": csrf})).start()
    got = read(http, lambda o: False)
    assert got[-1][1] == "signed-out"


def test_too_many_lines_are_refused_and_freed_again(line, monkeypatch):
    http, _ = line
    held, stop = [], threading.Event()

    def hold():
        c = httpx.Client(base_url=http.base_url, cookies=http.cookies, timeout=20, trust_env=False)
        with c.stream("GET", "/api/events") as r:
            held.append(r.status_code)
            for _ in r.iter_lines():
                if stop.is_set():
                    return

    threads = [threading.Thread(target=hold) for _ in range(module.MAX_STREAMS)]
    for t in threads:
        t.start()
    end = time.monotonic() + 15
    while len(held) < module.MAX_STREAMS and time.monotonic() < end:
        time.sleep(0.05)
    assert held == [200] * module.MAX_STREAMS
    assert http.get("/api/events").status_code == 503 and http.get("/api/status").status_code == 200
    stop.set()
    for t in threads:
        t.join(15)
    end = time.monotonic() + 10
    while time.monotonic() < end:
        try:
            assert read(http, lambda o: True)
            return
        except AssertionError:
            time.sleep(0.3)
    raise AssertionError("closed lines were not given back")
