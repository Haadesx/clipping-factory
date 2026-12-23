"""When is work repeated? Only when something that decides its result changed."""
from datetime import UTC, datetime
from pathlib import Path

import pytest

from clipfactory.core import models as m
from clipfactory.core.config import Config
from clipfactory.core.ids import Stage, meaning_hash
from clipfactory.editing.plan import STAGE as PLAN
from clipfactory.editing.styles import load_style
from clipfactory.media.analyse import STAGE as ANALYSE
from clipfactory.media.asr import STAGE as TRANSCRIBE
from clipfactory.media.render import STAGE as RENDER


def source(**kw):
    return m.Source(**({"id": "s", "path": "/a.mp4", "title": "t", "creator_id": "c", "acquisition_method": "local_file", "sha256": "a" * 64,
                        "duration_s": 9, "width": 2, "height": 2, "fps": 30} | kw))


def config(tmp_path, stages="{}"):
    f = tmp_path / "c.yaml"
    f.write_text(f"stages: {stages}\n")
    return Config.load(f, env={})


def test_the_same_file_acquired_twice_has_the_same_key(tmp_path):
    cfg = config(tmp_path)
    again = source(path="/inbox/b.mov", title="other", url="https://example.com/x", acquisition_method="creator_delivery",
                   acquired_at=datetime(2020, 1, 1, tzinfo=UTC), audio_fingerprint="cfa1:x", video_hash="cfv1:y", rotation=90, meta={"note": "x"})
    for stage in (TRANSCRIBE, ANALYSE):
        assert stage.key({"source": source()}, cfg) == stage.key({"source": again}, cfg)
        assert stage.key({"source": source()}, cfg) != stage.key({"source": source(sha256="b" * 64)}, cfg)


def test_a_caption_colour_repeats_the_plan_and_the_render_and_nothing_before_them(tmp_path):
    """The colour lives in the style, which transcribing and analysing never see; a style setting in the config does not reach them either."""
    plain = load_style("podcast_clean")
    red = plain.model_copy(update={"palette": plain.palette | {"accent": "#FF0000"}})
    before, after = config(tmp_path), config(tmp_path, "{plan: {accent: '#FF0000'}, render: {quality: 20}}")
    for stage in (TRANSCRIBE, ANALYSE):
        assert stage.key({"source": source()}, before) == stage.key({"source": source()}, after)
    assert PLAN.key({"style": plain}) != PLAN.key({"style": red})
    assert RENDER.key({"style": plain}, before) != RENDER.key({"style": red}, before)


def test_only_declared_settings_count(tmp_path):
    base = config(tmp_path)
    same = config(tmp_path, "{asr: {threads: 8, work_dir: /elsewhere, device: cpu}, analyse: {threads: 9, hwaccel: cuda}, render: {threads: 3}}")
    for stage in (TRANSCRIBE, ANALYSE, RENDER):
        assert stage.key({"source": source()}, base) == stage.key({"source": source()}, same), stage.name
    other = config(tmp_path, "{asr: {model: large}, faces: {start_conf: 0.8}, render: {quality: 20}}")
    for stage in (TRANSCRIBE, ANALYSE, RENDER):
        assert stage.key({"source": source()}, base) != stage.key({"source": source()}, other), stage.name


def test_every_declared_setting_exists():
    from clipfactory.media import analyse, asr, diarize, faces, render, shots, speaker
    owners = {"asr": asr.AsrConfig, "diarize": diarize.DiarizeConfig, "analyse": analyse.AnalysisConfig, "faces": faces.FaceConfig, "speaker": speaker.SpeakerConfig,
              "layout": shots.LayoutConfig, "render": render.RenderConfig}
    for stage in (TRANSCRIBE, ANALYSE, RENDER):
        for path in stage.config:
            _, section, *name = path.split(".")
            assert not name or name[0] in owners[section].__dataclass_fields__, path


def test_version_name_model_and_inputs_all_count():
    a = Stage("score", 1)
    keys = {a.key({"x": 1}), a.key({"x": 2}), a.key({"x": 1}, model="m1"), a.key({"x": 1}, model="m2"), Stage("score", 2).key({"x": 1}), Stage("rank", 1).key({"x": 1})}
    assert len(keys) == 6
    with pytest.raises(ValueError, match="pass the config"):
        TRANSCRIBE.key({"source": source()})


def test_times_and_paths_cannot_slip_into_a_key():
    for bad in (Path("/x"), datetime.now(UTC), {"deep": [Path("/x")]}, m.MetricsSnapshot(clip_id="c", platform="p")):
        with pytest.raises(TypeError, match="stage key"):
            Stage("x", 1).key({"in": bad})


def test_a_render_is_its_bytes_and_a_use_is_what_the_viewer_sees():
    r = {"plan_id": "p", "sha256": "a" * 64, "encoder": "x264", "duration_s": 1, "width": 1, "height": 1, "fps": 30, "size_bytes": 1}
    assert meaning_hash(m.RenderResult(path="/a", wall_s=1, **r)) == meaning_hash(m.RenderResult(path="/b", wall_s=9, **r))
    one, two = m.SourceUse(id="u1", source_id="s", campaign_id="k"), m.SourceUse(id="u2", source_id="s", campaign_id="k")
    assert meaning_hash(one) == meaning_hash(two) != meaning_hash(m.SourceUse(id="u1", source_id="s"))


def test_an_unset_field_or_a_minor_version_repeats_nothing():
    seg = m.Segment(id=0, start=0, end=1, text="x")
    tr = m.Transcript(source_id="s", engine="e", segments=[seg])
    before = meaning_hash(tr)
    assert before == meaning_hash(tr.model_copy(update={"schema_version": "2.7"}))
    assert before != meaning_hash(tr.model_copy(update={"segments": [seg.model_copy(update={"sentence_id": 0})]}))
