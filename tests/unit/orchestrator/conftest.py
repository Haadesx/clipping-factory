import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import orch_fakes as fk
import pytest

from clipfactory.service import Factory


class Clock:
    """Real time that a test can move."""

    def __init__(self) -> None:
        self.shift = 0.0

    def __call__(self) -> float:
        return datetime(2026, 12, 23, 12, tzinfo=UTC).timestamp() + self.shift

    def days(self, n: float) -> None:
        self.shift += n * 86400


@pytest.fixture(scope="session")
def talk(tmp_path_factory) -> Path:
    return fk.video(tmp_path_factory.mktemp("media") / "talk.mp4", 150)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def factory(tmp_path, clock):
    with Factory(fk.config(tmp_path / "data"), clock=clock) as f:
        yield f


class Rig:
    """A factory whose worker is a real process with fake media work."""

    def __init__(self, tmp: Path, **more) -> None:
        self.tmp, self.cfg = tmp, fk.config(tmp / "data", **more)
        self.calls_file, self.mark = tmp / "calls", tmp / "mark"
        self.config_file = tmp / "config.json"
        self.config_file.write_text(self.cfg.model_dump_json())
        self.f = Factory(self.cfg)

    def worker(self, fake: str = "", *flags: str) -> subprocess.Popen:
        env = os.environ | {"ORCH_WORKER": "1", "ORCH_FAKE": fake, "ORCH_CALLS": str(self.calls_file), "ORCH_MARK": str(self.mark)}
        with open(self.tmp / "worker.log", "ab") as log:
            return subprocess.Popen([sys.executable, fk.__file__, str(self.config_file), *flags], env=env, stdout=log, stderr=log)

    def finish(self, fake: str = "", timeout: float = 90) -> int:
        return self.worker(fake).wait(timeout)

    @property
    def calls(self) -> list[str]:
        return self.calls_file.read_text().split("\n")[:-1] if self.calls_file.exists() else []

    def logs(self) -> str:
        return "\n".join(p.read_text() for p in [self.tmp / "worker.log", *(self.tmp / "data" / "run" / "logs").glob("*.log")] if p.exists())

    def start(self, media: Path, clips: int = 2) -> tuple[str, str]:
        added = self.f.add(media, creator_id="c1", grant_id="g1")
        assert added["ok"], json.dumps(added)
        return added["data"]["use_id"], self.f.run(added["data"]["use_id"], clips=clips)["data"]["job_id"]


def until(condition, timeout: float = 30.0, what: str = "it"):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if got := condition():
            return got
        time.sleep(0.03)
    raise AssertionError(f"{what} did not happen within {timeout} s")


@pytest.fixture
def rig(tmp_path):
    made = []

    def make(**more) -> Rig:
        r = Rig(tmp_path, **more)
        fk.allow(r.f)
        made.append(r)
        return r

    yield make
    for r in made:
        r.f.close()
