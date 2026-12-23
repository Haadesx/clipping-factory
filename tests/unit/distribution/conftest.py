import hashlib
import shutil
import subprocess
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
import yaml

from clipfactory.core import models as m
from clipfactory.core.config import Config
from clipfactory.core.db import Store
from clipfactory.core.events import Events
from clipfactory.rights import RuleEngine

REPO = Path(__file__).parents[3]
NOW = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)
PERSON = m.Actor(name="operator", kind="human")
AGENT = m.Actor(name="hermes", kind="agent")
WORDS = "I paid for the same train ticket twice. The machine took my card and printed nothing. So I bought another one."


class Clock:
    def __init__(self):
        self.t = NOW.timestamp()

    def __call__(self):
        return self.t


def config(tmp_path, **sections):
    """A config file on disk, because the switches only count there."""
    path = tmp_path / "clipfactory.yaml"
    path.write_text(yaml.safe_dump({"paths": {"data_dir": str(tmp_path / "var")}} | sections))
    return Config.load(path, env={})


@pytest.fixture(scope="session")
def video(tmp_path_factory):
    """A real, small vertical mp4 with sound, a thumbnail and captions."""
    d = tmp_path_factory.mktemp("video")
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", "testsrc2=s=180x320:r=30:d=2", "-f", "lavfi", "-i", "sine=440:d=2",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(d / "v.mp4")], check=True)
    (d / "v.jpg").write_bytes(b"\xff\xd8\xff\xe0 thumbnail \xff\xd9")
    (d / "v.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n")
    return d / "v.mp4"


class World:
    """A whole factory in a temp folder with one clip that is ready to go; tests break one thing at a time."""

    def __init__(self, tmp_path, video):
        self.tmp, self.clock = tmp_path, Clock()
        self.store = Store(tmp_path / "s.db", clock=self.clock)
        self.events = Events(self.store)
        self.engine = RuleEngine.load(REPO / "config" / "rules")
        self.file = tmp_path / "render.mp4"
        shutil.copy(video, self.file)
        for ext in (".jpg", ".srt"):
            shutil.copy(video.with_suffix(ext), self.file.with_suffix(ext))
        self.sha = hashlib.sha256(self.file.read_bytes()).hexdigest()
        self.cfg = self.switches()
        put = self.store.put
        self.creator = put(m.Creator(id="cr", name="Ada Example"))
        self.grant = put(m.RightsGrant(id="g", creator_id="cr", permission=m.PermissionClass.OWNED, third_party_content="none", human_confirmed=True))
        self.source = put(m.Source(id="src", path="/x", title="Station stories", creator_id="cr", acquisition_method="self_made", sha256="f" * 64,
                                   duration_s=99, width=1920, height=1080, fps=30))
        self.use = put(m.SourceUse(id="use", source_id="src", grant_id="g"))
        self.add_clip("clip1", self.sha)

    def switches(self, publishing=True, activation=True, **distribution):
        d = {"privacy": "private", "youtube": {"enabled": True, "account": "demo", "made_for_kids": False}} | distribution
        return config(self.tmp, publishing={"enabled": publishing}, operator={"commercial_activation": activation}, stages={"distribution": d})

    def label(self, use):
        """What the editor burns in when money is involved."""
        box = m.Box(x=0.1, y=0.1, w=0.5, h=0.05)
        return [m.Overlay(kind="disclosure", out_start=0, out_end=2, box=box, text="Ad")] if use.campaign_id or use.disclosure else []

    def add_clip(self, clip_id, sha, *, use=None, ready=True):
        n, use = clip_id, use or self.use
        put = self.store.put
        self.candidate = put(m.Candidate(id=f"cand-{n}", source_id="src", start=10, end=12, score=0.5, transcript_text=WORDS, hook_start=10, hook_end=11))
        words = [m.CaptionWord(text="hello", out_start=0, out_end=1)]
        self.plan = put(m.EditPlan(id=f"plan-{n}", candidate_id=f"cand-{n}", source_id="src", style="podcast_clean", profile="shorts", out_width=180,
                                   out_height=320, fps=30, cuts=[m.Cut(start=10, end=12)], layouts=[], overlays=self.label(use),
                                   captions=[m.CaptionPage(out_start=0, out_end=1, lines=[words])]))
        clip = put(m.Clip(id=n, candidate_id=f"cand-{n}", source_id="src", use_id=use.id, plan_id=f"plan-{n}", campaign_id=use.campaign_id))
        self.render = put(m.RenderResult(plan_id=f"plan-{n}", path=str(self.file), sha256=sha, encoder="libx264", duration_s=2, width=180, height=320, fps=30,
                                         size_bytes=self.file.stat().st_size, wall_s=3, thumbnail_path=str(self.file.with_suffix(".jpg")),
                                         captions_path=str(self.file.with_suffix(".srt"))))
        self.store.set_clip_state(n, m.ClipState.RENDERED, render_sha256=sha)
        if ready:
            self.qa(n, sha)
            self.store.set_clip_state(n, m.ClipState.AWAITING_APPROVAL)
        return clip

    def qa(self, clip_id, sha, verdict="pass", revision=0):
        self.store.put(m.QAReport(clip_id=clip_id, render_sha256=sha, scorer="test 1", checks=[m.Check(name="x", status="pass")], score=90,
                                  verdict=verdict, revision=revision))

    def package(self, clip_id="clip1", **kw):
        from clipfactory.distribution import build_package
        s = self.store
        clip = s.get(m.Clip, clip_id)
        use = s.get(m.SourceUse, clip.use_id)
        p = build_package(clip, s.get(m.Candidate, clip.candidate_id), use, s.get(m.Campaign, use.campaign_id) if use.campaign_id else None,
                          kw.pop("platform", "youtube"), self.cfg, grant=s.get(m.RightsGrant, use.grant_id), creator=self.creator, source=self.source,
                          plan=s.get(m.EditPlan, clip.plan_id), realistic_ai=kw.pop("realistic_ai", False), now=NOW)
        return s.put(p.model_copy(update=kw))

    def approve(self, clip_id="clip1", **kw):
        from clipfactory.distribution.review import decide
        clip = self.store.get(m.Clip, clip_id)
        return decide(self.store, clip_id, "approve", render_sha256=clip.render_sha256, **({"actor": PERSON, "method": "web_session"} | kw))

    def campaign(self, **kw):
        return self.store.put(m.Campaign(**(dict(
            id="k", name="Demo", marketplace="Content Rewards", creator_id="cr", status="active", rate_per_1k_micros=1_000_000, budget_remaining_micros=10**9,
            platforms=["youtube", "tiktok"], deadline=date(2027, 2, 1), allows_ai_editing=True, allows_automation=True, allows_multi_platform=True,
            operator_accepted_terms=True, required_hashtags=["DemoClips"], required_mentions=["@demo"]) | kw)))


@pytest.fixture
def world(tmp_path, video):
    w = World(tmp_path, video)
    yield w
    w.store.close()


@pytest.fixture
def ready(world):
    """Text written and the clip approved by a person."""
    world.package()
    world.approve()
    return world
