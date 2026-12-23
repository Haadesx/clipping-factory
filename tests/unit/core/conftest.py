from datetime import date

import pytest

from clipfactory.core import models as m
from clipfactory.core.db import Store
from clipfactory.core.models import Clip


class Clock:
    def __init__(self) -> None:
        self.t = 1_766_500_000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(tmp_path, clock):
    with Store(tmp_path / "s.db", clock=clock, lease_s=60, backoff_base_s=10) as s:
        yield s


def seed(store: Store, clip_id: str = "clip1", sha: str = "a" * 64) -> Clip:
    """The whole chain a clip hangs from."""
    store.put(m.Creator(id="cr", name="C"))
    store.put(m.RightsGrant(id="g", creator_id="cr", permission=m.PermissionClass.OWNED, expires_on=date(2027, 1, 1)))
    store.put(m.Source(id="src", path="/x", title="t", creator_id="cr", acquisition_method="self_made", sha256="f" * 64,
                       duration_s=9, width=1, height=1, fps=30))
    store.put(m.SourceUse(id="use", source_id="src", grant_id="g"))
    store.put(m.Candidate(id="cand", source_id="src", start=1, end=5, score=0.5))
    store.put(m.EditPlan(id="plan", candidate_id="cand", source_id="src", style="s", profile="p", out_width=1, out_height=1, fps=30,
                         cuts=[m.Cut(start=1, end=5)], layouts=[]))
    return store.put(Clip(id=clip_id, candidate_id="cand", source_id="src", use_id="use", plan_id="plan"))
