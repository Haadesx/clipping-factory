import threading

import pytest

from clipfactory.core.config import Config
from clipfactory.core.db import Store
from clipfactory.core.events import Events
from clipfactory.core.ids import Stage
from clipfactory.orchestrator.stages import Busy, Runner, Stopped

STAGE = Stage("s", 1)


@pytest.fixture
def make(tmp_path):
    store = Store(tmp_path / "x.db")
    cfg = Config.model_validate({"pipeline": {"watts": 1000}, "llm": {"electricity_usd_per_kwh": "3600"}})
    yield lambda **kw: Runner(cfg, store, Events(store), "job", **kw)
    store.close()


def test_once_per_key(make):
    n = []
    work = lambda: (n.append(1) or {"n": len(n)}, None)  # noqa: E731
    a, b, c = make().run(STAGE, "k", "x", work), make().run(STAGE, "k", "x", work), make().run(STAGE, "other", "x", work)
    assert (a.output, a.reused, b.output, b.reused, c.output) == ({"n": 1}, False, {"n": 1}, True, {"n": 2})


def test_failure_is_recorded_and_tried_again(make):
    def bad():
        raise ValueError("no")
    with pytest.raises(ValueError):
        make().run(STAGE, "k", "x", bad)
    assert make().store.stage_runs()[0].error == "ValueError: no"
    assert make().run(STAGE, "k", "x", lambda: (1, None)).output == 1


def test_degraded_results_are_used_and_upgraded_on_request(make):
    assert make().run(STAGE, "k", "x", lambda: ("poor", "no model")).degraded == "no model"
    assert make().run(STAGE, "k", "x", lambda: ("never", None)).output == "poor"

    def down():
        raise OSError("still down")
    kept = make(upgrade=True).run(STAGE, "k", "x", down)
    assert (kept.output, kept.degraded, kept.reused) == ("poor", "no model", True)
    better = make(upgrade=True).run(STAGE, "k", "x", lambda: ("good", None))
    assert (better.output, better.degraded) == ("good", None)
    assert make(upgrade=True).run(STAGE, "k", "x", lambda: ("never", None)).output == "good"


def test_a_result_whose_files_are_gone_is_made_again(make):
    there = {"a"}
    make().run(STAGE, "k", "x", lambda: ("a", None))
    there.clear()
    again = make().run(STAGE, "k", "x", lambda: (there.add("b") or "b", None), usable=lambda o: o in there)
    assert again.output == "b"
    assert make().run(STAGE, "k", "x", lambda: ("c", None), usable=lambda o: o in there).output == "b"


def test_busy_and_stopped(make):
    inside, go = threading.Event(), threading.Event()

    def slow():
        inside.set()
        go.wait(5)
        return 1, None
    t = threading.Thread(target=lambda: make().run(STAGE, "k", "x", slow))
    t.start()
    inside.wait(5)
    with pytest.raises(Busy):
        make().run(STAGE, "k", "x", slow)
    go.set()
    t.join()
    stop = threading.Event()
    stop.set()
    with pytest.raises(Stopped):
        make(cancel=stop).run(STAGE, "k2", "x", slow)


def test_electricity_is_only_booked_when_it_was_measured(make, tmp_path):
    import time
    make(clip_id="c").run(STAGE, "k", "x", lambda: (time.sleep(0.05), None))
    entry = make().store.ledger()[0]
    assert entry.source == "electricity" and entry.clip_id == "c" and entry.amount_micros >= 50_000   # 1 kW at 3600 $/kWh is 1 $ a second
    with Store(tmp_path / "y.db") as s:
        Runner(Config(), s, Events(s)).run(STAGE, "k", "x", lambda: (1, None))
        assert s.ledger() == []
