"""A real render passes and planted faults are caught by the right check, on a short piece of one dev fixture.
The full calibration (all styles, all faults, holdout) is in docs/QUALITY.md."""
from __future__ import annotations

import subprocess
import sys
import time
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "unit" / "qa"))
sys.path.append(str(ROOT / "scripts" / "fixtures"))
import planted as PL  # noqa: E402
from loader import MEDIA_DIR, load  # noqa: E402

from clipfactory.core.db import Store  # noqa: E402
from clipfactory.core.ids import sha256_file  # noqa: E402
from clipfactory.core.models import (  # noqa: E402
    Campaign,
    Candidate,
    ClipState,
    Creator,
    Evidence,
    RightsGrant,
    Source,
    SourceUse,
    Transcript,
)
from clipfactory.media.analyse import analyse  # noqa: E402
from clipfactory.media.asr import (  # noqa: E402
    PARAKEET,
    RawWord,
    build_segments,
    default_models_dir,
)
from clipfactory.media.faces import FaceConfig  # noqa: E402
from clipfactory.qa import fix_action, fixes, limit_source, run_qa  # noqa: E402

pytestmark = pytest.mark.slow
VIDEO, MOMENT, PAD = "talk_calendar", "m4", 14.0


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    t = load(VIDEO)
    if not t.media_path(MEDIA_DIR).is_file() or not FaceConfig().path.is_file() or not (default_models_dir() / PARAKEET).is_dir():
        pytest.skip("needs the long fixtures (CLIPFACTORY_MEDIA) and the speech and face models")
    work = tmp_path_factory.mktemp("qa")
    m = next(x for x in t.moments if x.id == MOMENT)
    a, words = m.start - PAD, [w for w in t.words if m.start - PAD + 0.2 < w[1] and w[2] < m.start + 34]
    path = work / "piece.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{a:.3f}", "-t", "48", "-i", str(t.media_path(MEDIA_DIR)), "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-threads", "2",
                    "-c:a", "aac", "-b:a", "192k", str(path)], check=True)
    raw = [RawWord(w, s - a, e - a, 1.0, who) for w, s, e, who in words]
    tr = Transcript(source_id="piece", engine="truth", language="en", segments=build_segments(raw))
    src = Source(id="piece", path=str(path), title="t", creator_id="me", acquisition_method="self_made", sha256=sha256_file(path), duration_s=48.0, width=1920, height=1080, fps=30, fps_num=30, fps_den=1)
    an = analyse(src, {"threads": 2, "work_dir": work}, tr)
    end = next(s.end for s in tr.segments if s.ends_sentence and s.end > PAD + 13)
    cand = Candidate(id="cand", source_id="piece", start=PAD, end=end)
    st = Store(work / "t.db")
    st.migrate()
    ev = [Evidence(kind="contract", verified_on=date.today(), confidence="high", note="made here")]
    st.put(Creator(id="me", name="Me"))
    st.put(Campaign(id="k", name="K", marketplace="direct", creator_id="me", status="active", platforms=["youtube"], budget_remaining_micros=10**9, allows_ai_editing=True, allows_automation=True,
                    operator_accepted_terms=True, disclosure_required=True, evidence=ev, rate_per_1k_micros=1, deadline=date(date.today().year + 1, 12, 31)))
    st.put(RightsGrant(id="g", creator_id="me", permission="campaign_conditional", campaign_id="k", platforms=["*"], allows_editing=True, allows_monetization=True, allows_automation=True,
                       third_party_content="none", evidence=ev, human_confirmed=True))
    use = SourceUse(id="u", source_id="piece", grant_id="g", campaign_id="k")
    for x in (src, use, cand):
        st.put(x)
    case = PL.make_case("base", src, tr, an, cand, "podcast_clean", "shorts", use, work)
    yield case, st, work
    st.close()


def judge(case, store, work):
    t = time.monotonic()
    r = run_qa(*case.args(), {"work_dir": work, "threads": 2}, store=store)
    print(case.name, r.verdict, r.score, f"{time.monotonic() - t:.0f}s for {case.plan.out_duration:.0f}s", [(c.name, c.status, c.value) for c in r.checks if c.status != "pass"])
    return r


def test_a_good_clip_passes_and_every_check_ran(world):
    case, store, work = world
    r = judge(case, store, work)
    assert r.verdict == "pass", r.reasons
    by = {c.name: c for c in r.checks}
    assert abs(by["technical.av_sync"].value) < 40 and by["technical.picture_matches"].value > 0.95 and by["captions.burned"].value > 0.97
    assert by["integrity.disclosure"].value > 10 and all(limit_source(c) for c in r.checks)
    assert "parakeet" in r.scorer


@pytest.mark.parametrize("name", ["captions_shifted", "label_not_drawn", "black_gap", "dropout", "sound_late_120", "low_bitrate"])
def test_a_planted_fault_is_caught_by_its_check(world, name):
    case, store, work = world
    bad = PL.plant(name, case, work)
    r = judge(bad, store, work)
    want = PL.PLANTED[name][1]
    assert r.verdict == "revise" and want in [c.name for c in r.checks if c.status == "fail"], r.reasons
    act = next(a for a in fixes(r) if a["check"] == want)
    assert act["must"]
    if name == "captions_shifted":
        assert -450 < act["by_ms"] < -250
    if name == "sound_late_120":
        assert -160 < act["by_ms"] < -80


def test_the_same_clip_again_is_a_duplicate(world):
    case, store, work = world
    store.put(case.plan)
    store.put(case.render)
    old = case.clip.model_copy(update={"id": "earlier", "candidate_id": "cand", "plan_id": None, "campaign_id": None, "state": ClipState.PLANNED, "render_sha256": None})
    store.put(old)
    store.set_clip_state("earlier", ClipState.RENDERED, render_sha256=case.render.sha256)
    twin = PL.plant("too_quiet", case, work)             # other bytes, another level, the same moment
    r = judge(twin, store, work)
    c = next(c for c in r.checks if c.name == "integrity.duplicate")
    assert r.verdict == "reject" and c.status == "fail" and c.value > 0.9 and fix_action(c)["twin"] == "earlier"
