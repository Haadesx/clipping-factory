from datetime import timedelta

import pytest
from distribution.conftest import NOW, PERSON, World, video  # noqa: F401

from clipfactory.core import models as m
from clipfactory.distribution import publications as pubs


@pytest.fixture
def world(tmp_path, video):  # noqa: F811
    w = World(tmp_path, video)
    yield w
    w.store.close()


def post(w, clip_id="clip1", *, platform="youtube", age_days=0.0, remote=None, privacy="public", **kw):
    """A post on record, without going through an upload."""
    return pubs.save(w.store, pubs.Publication(**(dict(
        id=pubs.publication_id(clip_id, platform, ""), clip_id=clip_id, platform=platform, account="", adapter="by_hand", render_sha256=w.sha, package_hash="", state="posted",
        remote_id=remote or f"vid{clip_id}", url=f"https://www.youtube.com/watch?v=vid{clip_id}", posted_at=NOW - timedelta(days=age_days), privacy=privacy) | kw)))


def lean_clip(w, clip_id, *, source="src", style="podcast_clean", words="I did it. Then I left.", seconds=30.0):
    """Only the rows that learning reads; no files, no checks."""
    put = w.store.put
    if w.store.get(m.Source, source) is None:
        put(w.source.model_copy(update={"id": source}))
    put(m.Candidate(id=f"cand-{clip_id}", source_id=source, start=0, end=seconds, transcript_text=words))
    put(m.EditPlan(id=f"plan-{clip_id}", candidate_id=f"cand-{clip_id}", source_id=source, style=style, profile="shorts", out_width=1, out_height=1, fps=30,
                   cuts=[m.Cut(start=0, end=seconds)], layouts=[]))
    return put(m.Clip(id=clip_id, candidate_id=f"cand-{clip_id}", source_id=source, plan_id=f"plan-{clip_id}"))


def snap(w, clip_id="clip1", *, age_days=0.0, platform="youtube", source="manual", **kw):
    w.store.add_metrics(m.MetricsSnapshot(clip_id=clip_id, platform=platform, captured_at=NOW - timedelta(days=age_days), source=source, **kw))


OPERATOR = PERSON
