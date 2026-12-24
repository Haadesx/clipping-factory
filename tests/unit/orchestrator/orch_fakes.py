"""Stand-ins for speech, vision and rendering, so that the machinery around them can be tested in seconds.

Run as a script it is the worker's child process. ``ORCH_FAKE`` then says what goes wrong, once or always:
``kill:before:render`` kills the worker with SIGKILL at that boundary, once; ``crash:<clip number>`` dies each time;
``hang:<stage>`` stands still once; ``spin`` ignores SIGTERM.
"""
from __future__ import annotations

import ctypes
import json
import os
import signal
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

from clipfactory.core.config import Config
from clipfactory.core.ids import sha256_file
from clipfactory.core.models import (
    Analysis,
    Check,
    Creator,
    Evidence,
    PermissionClass,
    PublishPackage,
    QAReport,
    RenderResult,
    RightsGrant,
    Segment,
    SignalSeries,
    Transcript,
    Word,
)
from clipfactory.orchestrator import child, stages
from clipfactory.orchestrator.tools import Tools
from clipfactory.rights import Actor

ME = Actor(name="Test Person", kind="human")
TEXT = ("Why does nobody talk about the first mistake? It cost us three weeks and a customer. We shipped on a Friday evening without a test. "
        "On Saturday the phone rang at six in the morning. The fix took one line of code. Finding that line took nine people the whole weekend.")


def transcript(source_id: str, seconds: float) -> Transcript:
    segs, t, n = [], 0.5, 0
    while t < seconds - 3:
        for sentence in TEXT.replace("? ", "?|").replace(". ", ".|").split("|"):
            words = []
            for w in sentence.split():
                words.append(Word(text=w, start=round(t, 2), end=round(t + 0.3, 2), prob=0.9))
                t += 0.38
            t += 0.5
            if words[-1].end < seconds - 0.5:
                segs.append(Segment(id=n, start=words[0].start, end=words[-1].end, text=sentence, words=words, sentence_id=n, ends_sentence=True))
                n += 1
    return Transcript(source_id=source_id, engine="fake", language="en", segments=segs)


class FakeTools(Tools):
    calls: list[str] = []

    def _note(self, what: str) -> None:
        type(self).calls.append(what)
        if path := os.environ.get("ORCH_CALLS"):
            with open(path, "a") as f:
                f.write(what + "\n")

    def prepare(self, source, report):
        self._note("prepare")
        return None, []

    def transcribe(self, source, report):
        self._note("transcribe")
        report(0.5)
        return transcript(source.id, source.duration_s), None

    def analyse(self, source, transcript, report):
        self._note("analyse")
        n = int(source.duration_s * 4)
        return Analysis(source_id=source.id, signals=[SignalSeries(name="energy", hop_s=0.25, values=[(i % 97) / 97 for i in range(n)])]), {"missing": None}

    def select_stage(self, selector):
        return super().select_stage("windows")

    def select(self, transcript, analysis, source, k, selector):
        self._note("select")
        return super().select(transcript, analysis, source, k, "windows")

    def render(self, plan, source, out_dir, report):
        self._note(f"render {plan.id}")
        out_dir.mkdir(parents=True)
        path = out_dir / f"{plan.id}.mp4"
        path.write_bytes(b"half")                        # what a killed render leaves behind
        if os.environ.get("ORCH_FAKE") == "kill:mid:render":
            once_kill("mid:render")
        report(0.5)
        misbehave("render")
        path.write_bytes(b"finished " + plan.id.encode())
        return RenderResult(plan_id=plan.id, path=str(path), sha256=sha256_file(path), encoder="fake", duration_s=plan.out_duration, width=plan.out_width, height=plan.out_height,
                            fps=plan.fps, size_bytes=path.stat().st_size, wall_s=0.1)

    def qa_stage(self):
        from clipfactory.core.ids import Stage
        return Stage("qa", 1), "fake"

    def qa(self, clip, render, plan, transcript, analysis, source, use):
        self._note(f"qa {clip.id}")
        assert Path(render.path).read_bytes().startswith(b"finished")
        return QAReport(clip_id=clip.id, render_sha256=render.sha256, scorer="fake-1", checks=[Check(name="fine", status="pass")], score=1.0, verdict="pass"), None

    def package(self, clip, candidate, use, campaign, platform, **facts):
        self._note(f"package {clip.id}")
        return PublishPackage(clip_id=clip.id, platform=platform, title="A title", description="Text", paid_label=campaign is not None), None


def once_kill(where: str) -> None:
    mark = Path(os.environ["ORCH_MARK"])
    if not mark.exists():
        mark.write_text(where)
        os.kill(int(os.environ["CLIPFACTORY_PARENT"]), signal.SIGKILL)
        time.sleep(30)                                   # the kernel ends us when the parent is gone


def misbehave(stage: str) -> None:
    how, _, what = os.environ.get("ORCH_FAKE", "").partition(":")
    mark = Path(os.environ.get("ORCH_MARK", "/nonexistent/x"))
    if how == "crash" and stage == "render":
        clips = Path(os.environ["ORCH_MARK"])
        if sys.argv[1] == clips.read_text().strip():
            ctypes.string_at(0)                          # a real segmentation fault
    if how == "hang" and what == stage and not mark.exists():
        helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], start_new_session=True)
        mark.write_text(str(helper.pid))
        time.sleep(600)
    if how == "spin":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        mark.write_text("spinning")
        time.sleep(600)


def boundary(when: str, stage: str) -> None:
    if os.environ.get("ORCH_FAKE") == f"kill:{when}:{stage}":
        once_kill(f"{when}:{stage}")


# -------------------------------------------------------------- building a factory
def config(home: Path, **more) -> Config:
    base = {"paths": {"data_dir": str(home)}, "artifacts": {"min_free_gb": 0}, "resources": {"threads": 1, "gpu": "off", "cpu_max_busy": 100, "ram_free_mb": 0},
            "queue": {"backoff_base_s": 0.05, "backoff_max_s": 0.1}, "pipeline": {"settle_s": 0}}
    for k, v in more.items():
        base[k] = {**base.get(k, {}), **v}
    return Config.model_validate(base)


def grant(gid: str = "g1", **kw) -> RightsGrant:
    base = {"id": gid, "creator_id": "c1", "permission": PermissionClass.OWNED, "third_party_content": "none"}
    return RightsGrant(**(base | kw))


def licence(gid: str = "g1", on: date = date(2026, 12, 23), **kw) -> RightsGrant:
    return grant(gid, **{"permission": PermissionClass.COMMERCIAL_AUTHORIZED, "platforms": ["youtube"], "allows_monetization": True, "allows_automation": True, "allows_editing": True,
                         "evidence": [Evidence(url="https://example.com/licence", kind="contract", confidence="high", verified_on=on)]} | kw)


def allow(factory, *grants: RightsGrant, confirmed: bool = True) -> None:
    registry = factory.gate.registry
    for g in grants or (grant(),):
        if registry.repo.get_creator(g.creator_id) is None:
            registry.add_creator(Creator(id=g.creator_id, name=g.creator_id), ME)
        registry.add_grant(g, ME)
        if confirmed:
            registry.confirm_grant(g.id, ME, "read it")


def video(dest: Path, seconds: float = 60, *, sound: bool = True, picture: bool = True, hz: int = 220) -> Path:
    args = ["ffmpeg", "-v", "error", "-y"]
    if picture:
        args += ["-f", "lavfi", "-i", f"testsrc2=s=640x360:r=25:d={seconds}"]
    if sound:
        args += ["-f", "lavfi", "-i", f"sine=f={hz}:d={seconds}"]
    args += ["-c:v", "libx264", "-preset", "ultrafast", "-threads", "1"] if picture else []
    subprocess.run([*args, "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(dest)], check=True)
    return dest


def until(condition, timeout: float = 30.0, what: str = "it"):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if got := condition():
            return got
        time.sleep(0.03)
    raise AssertionError(f"{what} did not happen within {timeout} s")


CHILD = (sys.executable, str(Path(__file__).resolve()))

if __name__ == "__main__":
    stages.boundary = boundary
    if os.environ.get("ORCH_WORKER"):                    # the worker itself, as its own process
        from clipfactory.orchestrator.worker import Worker
        w = Worker(Config.model_validate(json.loads(Path(sys.argv[1]).read_text())), child=("env", "-u", "ORCH_WORKER", *CHILD), poll_s=0.02, grace_s=1.0)
        w.run(until_idle="--forever" not in sys.argv)
        raise SystemExit(0)
    raise SystemExit(child.main(tools=FakeTools))
