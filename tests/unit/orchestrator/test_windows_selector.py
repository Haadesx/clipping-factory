import orch_fakes as fk

from clipfactory.core.models import Analysis, SceneCut, Source, Transcript
from clipfactory.orchestrator import windows


def src(seconds, **kw):
    return Source(id="s", path="/x", title="t", creator_id="c", acquisition_method="self_made", sha256="0" * 64, duration_s=seconds, width=1920, height=1080, fps=30, **kw)


def test_windows_are_whole_sentences():
    t = fk.transcript("s", 400)
    got = windows.select(t, Analysis(source_id="s"), src(400), 5)
    rows = windows.sentences(t)
    assert len(got) == 5
    for c in got:
        assert windows.MIN_S <= c.duration <= windows.MAX_S + 0.5
        assert any(abs(c.start + 0.05 - r.start) < 0.01 for r in rows) and any(abs(c.end - 0.25 - r.end) < 0.01 for r in rows)
        assert c.transcript_text and c.degraded == [windows.WHY] and c.ranks
    assert all(a.end <= b.start or b.end <= a.start for i, a in enumerate(got) for b in got[i + 1:])
    assert [c.score for c in got] == sorted((c.score for c in got), reverse=True)
    assert got == windows.select(t, Analysis(source_id="s"), src(400), 5)


def test_no_speech_still_gives_clips():
    empty = Transcript(source_id="s", engine="none", segments=[])
    a = Analysis(source_id="s", cuts=[SceneCut(t=31.5, kind="camera")])
    got = windows.select(empty, a, src(100, has_audio=False), 3)
    assert len(got) == 3 and 31.5 in [c.start for c in got]
    short = windows.select(empty, Analysis(source_id="s"), src(8, has_audio=False), 3)
    assert [(c.start, c.end) for c in short] == [(0.0, 8.0)]


def test_nothing_measured_is_not_zero():
    got = windows.select(fk.transcript("s", 100), Analysis(source_id="s"), src(100), 1)[0]
    parts = {p.name: p.value for p in got.parts}
    assert parts["energy"] is None and parts["laughter"] is None and got.score > 0
