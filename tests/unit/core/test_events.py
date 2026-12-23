import json
import threading

from clipfactory.core.events import Events, to_sse


def test_events_are_ordered_filtered_and_copied_to_jsonl(store, tmp_path):
    ev = Events(store, tmp_path / "ev")
    a = ev.emit("stage.done", "clip1", wall_s=1.5)
    b = ev.emit("llm.mismatch", level="warning", path=tmp_path)
    assert [e.id for e in ev.tail()] == [a.id, b.id]
    assert ev.tail(a.id) == [b]
    assert ev.tail(kinds=["stage."]) == [a] and ev.tail(kinds=["llm*"]) == [b] and ev.tail(kinds=["stage"]) == []
    assert ev.tail(subject="clip1") == [a]
    files = list((tmp_path / "ev").iterdir())
    assert len(files) == 1 and [json.loads(x)["id"] for x in files[0].read_text().splitlines()] == [a.id, b.id]


def test_secrets_are_masked(store):
    key = "sk-" + "a1B2" * 8
    ev = Events(store)
    ev.emit("x", headers={"auth": [f"Bearer {key}"]})
    assert key not in json.dumps(ev.tail()[0].data)


def test_a_rolled_back_event_is_nowhere(store, tmp_path):
    ev = Events(store, tmp_path / "ev")
    try:
        with store.tx():
            ev.emit("x")
            raise RuntimeError
    except RuntimeError:
        pass
    assert ev.tail() == [] and not list((tmp_path / "ev").iterdir())


def test_a_jsonl_failure_does_not_fail_the_work(store, tmp_path):
    ev = Events(store, tmp_path / "ev")
    (tmp_path / "ev").rmdir()
    ev.emit("x")
    assert len(ev.tail()) == 1


def test_subscribe_sees_everything_then_heartbeats_then_stops(store):
    ev, stop = Events(store), threading.Event()
    ev.emit("before")
    sub = ev.subscribe(0, poll_s=0.01, heartbeat_s=0.05, stop=stop)
    assert next(sub).kind == "before"
    threading.Timer(0.02, lambda: ev.emit("live", n=1)).start()
    seen = next(sub)
    while seen is None:
        seen = next(sub)
    assert seen.kind == "live"
    assert next(sub) is None
    stop.set()
    assert list(sub) == []


def test_subscribe_from_now_skips_history(store):
    ev = Events(store)
    ev.emit("old")
    sub = ev.subscribe(poll_s=0.01, heartbeat_s=0.02)
    assert next(sub) is None
    ev.emit("new")
    assert next(e for e in sub if e).kind == "new"


def test_sse_framing(store):
    e = Events(store).emit("k", text="line1\nline2")
    lines = to_sse(e).split("\n")
    assert lines[0] == f"id: {e.id}" and lines[1] == "event: k" and json.loads(lines[2][6:])["data"]["text"] == "line1\nline2"
    assert lines[3:] == ["", ""] and to_sse(None).startswith(":")
