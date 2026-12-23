import json
import stat
import sys
import types

import numpy as np
import pytest

from clipfactory.core.models import Source
from clipfactory.media import asr
from clipfactory.media import ffmpeg as ff
from clipfactory.media.asr import AsrConfig, RawPhrase, RawWord
from clipfactory.media.audio import SR, Pcm

R = RawWord


def W(text, start=0.0, step=0.3, prob=0.9):
    return [R(t, start + i * step, start + i * step + step * 0.9, prob) for i, t in enumerate(text.split())]


def source(path, duration=10.0):
    return Source(id="s1", path=str(path), title="t", creator_id="c", acquisition_method="self_made", sha256="0" * 64,
                  duration_s=duration, width=2, height=2, fps=25)


# ------------------------------------------------------------ tokens
def test_tokens_join_into_words_and_punctuation_adds_no_time():
    ws = asr.tokens_to_words([" W", "el", "come", ".", " Hi"], [0.1, 0.2, 0.3, 0.9, 1.5], [0.1] * 5, [-0.1, -0.1, -0.1, -3, 0])
    assert [(w.text, w.start, round(w.end, 2)) for w in ws] == [("Welcome.", 0.1, 0.4), ("Hi", 1.5, 1.6)]
    assert ws[0].prob == pytest.approx(np.exp(-0.1), abs=1e-3)


def test_a_bare_space_token_ends_a_word():
    ws = asr.tokens_to_words([" than", " ", "10", " years"], [0, 0.2, 0.3, 0.6], [0.1] * 4, [0] * 4)
    assert [w.text for w in ws] == ["than", "10", "years"]


def test_sentencepiece_marks_and_missing_durations():
    ws = asr.tokens_to_words(["▁go", "ing", "▁on"], [0.0, 0.2, 1.0], [], [])
    assert [w.text for w in ws] == ["going", "on"] and ws[0].end == pytest.approx(0.6) and ws[0].prob is None


def test_spread_words_covers_the_cue_and_admits_it_guessed():
    ws = asr.spread_words("a much longer cue.", 2, 4)
    assert ws[0].start == 2 and ws[-1].end == pytest.approx(4) and all(w.prob is None for w in ws)
    assert ws[2].end - ws[2].start > ws[0].end - ws[0].start


# ------------------------------------------------------------ chunk plan
def test_chunks_cover_all_speech_within_the_limit_and_do_not_overlap():
    r = np.random.default_rng(1)
    t, speech = 0.0, []
    for _ in range(400):
        t += r.uniform(0.1, 1.5)
        speech.append((t, t + r.uniform(0.2, 20)))
        t = speech[-1][1]
    ch = asr.plan_chunks(speech, 30, total_s=t)
    assert all(b - a <= 30.001 for a, b in ch)
    assert all(b0 <= a1 for (_, b0), (a1, _) in zip(ch, ch[1:], strict=False))
    assert all(any(a - 1e-3 <= s and e <= b + 1e-3 for a, b in ch) for s, e in speech)


def test_chunks_end_at_the_longest_pause():
    speech = [(0, 9), (9.1, 18), (19.4, 24), (24.1, 29), (29.2, 34)]
    assert asr.plan_chunks(speech, 30)[0][1] == pytest.approx(18.25)


def test_speech_longer_than_a_chunk_is_split_and_long_silence_is_skipped():
    ch = asr.plan_chunks([(0, 70), (500, 505)], 30, total_s=600)
    assert len(ch) == 4 and ch[-1] == (499.75, 505.25) and ch[2][1] < 71


def test_no_speech_no_chunks():
    assert asr.plan_chunks([], 30) == []


# ------------------------------------------------------------ guards
SPEECH = [(0.0, 100.0)]


def reasons(phrases, speech=SPEECH):
    kept, dropped = asr.guard(phrases, speech)
    return " ".join(w.text for w in kept), [d["reason"] for d in dropped]


def test_a_decoder_loop_is_collapsed_to_one_copy():
    text, why = reasons([RawPhrase(W("so we went " + "to the store " * 6 + "yesterday"))])
    assert text == "so we went to the store yesterday" and why == ["repeated phrase"]


def test_real_emphasis_survives():
    for said in ("no no no no stop", "very very very good", "ha ha ha ha", "bye bye bye bye bye"):
        assert reasons([RawPhrase(W(said))]) == (said, [])


@pytest.mark.parametrize("phrase,speech,why", [
    (RawPhrase(W("thanks for watching")), [(50, 60)], "no speech there"),
    (RawPhrase(W("you know"), no_speech_prob=0.8, avg_logprob=-1.4), SPEECH, "engine reports no speech"),
    (RawPhrase(W("mumble words here", prob=0.1)), SPEECH, "low probability"),
    (RawPhrase(W("Thanks for watching!", prob=0.4)), SPEECH, "stock phrase over weak speech"),
    (RawPhrase(W("one two three four five six seven", step=0.05)), SPEECH, "impossibly fast"),
    (RawPhrase(W("la di da", prob=0.5), compression_ratio=3.0), SPEECH, "repetitive and uncertain"),
])
def test_each_guard_names_its_reason(phrase, speech, why):
    assert reasons([phrase], speech) == ("", [why])


def test_confident_speech_passes_even_when_it_is_a_stock_phrase():
    assert reasons([RawPhrase(W("Thanks for watching!", prob=0.97), no_speech_prob=0.7, avg_logprob=-0.2)])[1] == []


def test_unknown_probability_is_not_low_probability():
    assert reasons([RawPhrase(W("spread out words", prob=None))])[1] == []


# ------------------------------------------------------------ times and segments
def test_refine_moves_edges_beside_pauses_only():
    x = np.random.default_rng(0).normal(0, 0.0005, 3 * SR).astype(np.float32)
    t = np.arange(3 * SR) / SR
    x[(t > 1.0) & (t < 2.0)] += 0.3 * np.sin(2 * np.pi * 200 * t[(t > 1.0) & (t < 2.0)])
    ws = [R("a", 0.86, 1.5), R("b", 1.5, 1.84)]
    asr.refine_times(ws, x)
    assert ws[0].start == pytest.approx(1.0, abs=0.02) and ws[1].end == pytest.approx(2.0, abs=0.02)
    assert ws[0].end == 1.5 and ws[1].start == 1.5


def test_refine_leaves_constant_noise_alone():
    ws = [R("a", 0.5, 1.0)]
    asr.refine_times(ws, np.random.default_rng(0).normal(0, 0.1, 2 * SR).astype(np.float32))
    assert (ws[0].start, ws[0].end) == (0.5, 1.0)


def test_tidy_gives_ordered_positive_non_overlapping_words():
    r = np.random.default_rng(3)
    ws = asr.tidy([R("w", s, s + r.uniform(-0.2, 1)) for s in r.uniform(0, 20, 200)], 20)
    assert all(a.end <= b.start + 1e-9 for a, b in zip(ws, ws[1:], strict=False)) and all(w.end > w.start for w in ws)


def test_segments_break_at_sentences_speakers_pauses_and_length():
    ws = W("Hello there. Mr. Smith is here") + W("now", 5) + W("me too", 5.4)
    for w in ws[-2:]:
        w.speaker = "B"
    assert [s.text for s in asr.build_segments(ws)] == ["Hello there.", "Mr. Smith is here", "now", "me too"]
    segs = asr.build_segments(ws)
    assert [(s.sentence_id, s.ends_sentence) for s in segs] == [(0, True), (1, False), (1, False), (2, False)]   # a pause splits a sentence, a speaker ends it
    long = asr.build_segments(W("word " * 200))
    assert {s.sentence_id for s in long} == {0}
    assert max(s.end - s.start for s in long) <= 15.4 and sum(len(s.words) for s in long) == 200


# ------------------------------------------------------------ sidecars
def test_srt(tmp_path):
    f = tmp_path / "a.srt"
    f.write_text("\ufeff1\r\n00:00:01,000 --> 00:00:03,000\r\n<i>Hello</i> there &amp; you\r\n\r\n2\r\n00:01:00,500 --> 00:01:01,000\r\nBye\r\n")
    ws, _ = asr.load_sidecar(f)
    assert [w.text for w in ws] == ["Hello", "there", "&", "you", "Bye"]
    assert ws[0].start == 1.0 and ws[3].end == pytest.approx(3.0) and ws[4].start == 60.5


def test_vtt_voices_and_word_stamps():
    ws = asr.parse_subtitles("WEBVTT\n\n00:01.000 --> 00:03.000 align:start\n<v Ann>So <00:01.500>this <00:02.400>works\n")
    assert [(w.text, w.start, w.speaker) for w in ws] == [("So", 1.0, "Ann"), ("this", 1.5, "Ann"), ("works", 2.4, "Ann")]
    assert {w.timing for w in ws} == {"aligned"}
    assert {w.timing for w in asr.parse_subtitles("WEBVTT\n\n00:01.000 --> 00:03.000\nSo this works\n")} == {"interpolated"}


@pytest.mark.parametrize("data", [
    {"language": "en", "segments": [{"start": 0, "end": 1, "text": "hi you", "speaker": "S1", "words": [
        {"word": " hi", "start": 0.1, "end": 0.4, "probability": 0.8}, {"word": " you", "start": 0.5, "end": 0.9, "score": 0.7}]}]},
    {"words": [{"text": "hi", "start": 0.1, "end": 0.4, "prob": 0.8}, {"text": "you", "start": 0.5, "end": 0.9, "prob": 0.7}]},
])
def test_json_shapes(data):
    ws, _ = asr.parse_json_words(data)
    assert [(w.text, w.start, w.prob) for w in ws] == [("hi", 0.1, 0.8), ("you", 0.5, 0.7)]


@pytest.mark.parametrize("name,body", [("a.json", "{oops"), ("a.json", '{"segments": [{"words": [{"start": "x", "end": 1}]}]}'),
                                       ("a.srt", "no cues here")])
def test_unreadable_sidecars_are_typed(tmp_path, name, body):
    (tmp_path / name).write_text(body)
    with pytest.raises(ff.CorruptMedia):
        asr.load_sidecar(tmp_path / name)


def test_transcribe_finds_a_sidecar_beside_the_source_and_round_trips(tmp_path):
    (tmp_path / "talk.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHello there.\n")
    tr = asr.transcribe(source(tmp_path / "talk.mp4"), AsrConfig(engine="sidecar", diarize=False))
    assert tr.engine == "sidecar:srt" and tr.segments[0].text == "Hello there." and tr.speakers == []
    assert {w.timing for w in tr.words} == {"interpolated"}
    (tmp_path / "again.json").write_text(tr.model_dump_json())
    again = asr.transcribe(source(tmp_path / "talk.mp4"), AsrConfig(sidecar=tmp_path / "again.json", diarize=False))
    assert again.words == tr.words


# ------------------------------------------------------------ resuming
class Fake:
    name, chunk_s = "fake:1", 5.0

    def __init__(self, fail_at=None):
        self.calls, self.fail_at, self.langs = 0, fail_at, []

    def transcribe_chunk(self, samples, language):
        if self.calls == self.fail_at:
            raise RuntimeError("crash")
        self.calls += 1
        self.langs.append(language)
        return asr.ChunkResult([RawPhrase([R("hey", 0.3, 1.9, 0.9)])], "de")


@pytest.fixture
def pcm(tmp_path):
    x = np.zeros(20 * SR, np.float32)
    for i in range(5):                                    # 2 s tones with 2 s pauses
        x[i * 4 * SR: (i * 4 + 2) * SR] = 0.3 * np.sin(np.arange(2 * SR) * 0.2)
    return Pcm.from_array(x, tmp_path / "x.s16")


def test_a_crash_costs_one_chunk(pcm, tmp_path):
    cfg = AsrConfig(models_dir=tmp_path, refine_times=False)
    with pytest.raises(RuntimeError):
        asr.transcribe_words(pcm, Fake(fail_at=3), cfg, tmp_path / "c")
    e = Fake()
    words, lang, rep = asr.transcribe_words(pcm, e, cfg, tmp_path / "c")
    assert rep.chunks_reused == 3 and e.calls == rep.chunks - 3 and len(words) == rep.chunks and lang == "de"


def test_a_skipped_phrase_is_offered_again():
    said = [RawPhrase([R("a", 0.2, 1.0), R("b", 6.0, 6.5)])]
    assert asr.unheard(said, [(0, 2), (3, 5), (5.9, 7)], 10) == [(0.85, 6.15)]
    assert asr.unheard(said, [(0, 1.5), (5.9, 7)], 10) == []


def test_language_is_settled_by_the_first_chunk(pcm, tmp_path):
    e = Fake()
    asr.transcribe_words(pcm, e, AsrConfig(models_dir=tmp_path), tmp_path / "c")
    assert e.langs[0] is None and set(e.langs[1:]) == {"de"}


def test_a_damaged_chunk_file_is_redone(pcm, tmp_path):
    cfg = AsrConfig(models_dir=tmp_path)
    asr.transcribe_words(pcm, Fake(), cfg, tmp_path / "c")
    next(p for p in (tmp_path / "c").rglob("*-*.json")).write_text("{")
    e = Fake()
    asr.transcribe_words(pcm, e, cfg, tmp_path / "c")
    assert e.calls == 1


def test_another_engine_does_not_reuse_chunks(pcm, tmp_path):
    cfg = AsrConfig(models_dir=tmp_path)
    asr.transcribe_words(pcm, Fake(), cfg, tmp_path / "c")
    e = Fake()
    e.name = "fake:2"
    assert asr.transcribe_words(pcm, e, cfg, tmp_path / "c")[2].chunks_reused == 0


# ------------------------------------------------------------ engines without their models
def test_faster_whisper_adapter_maps_words_and_doubt_signals():
    seen = {}
    word = types.SimpleNamespace(word=" Hi", start=0.1, end=0.4, probability=0.9)
    seg = types.SimpleNamespace(words=[word], no_speech_prob=0.1, avg_logprob=-0.2, compression_ratio=1.1)

    class Model:
        def __init__(self, name, **kw):
            seen["init"] = (name, kw)

        def transcribe(self, audio, **kw):
            seen["kw"] = kw
            return iter([seg]), types.SimpleNamespace(language="en")

    e = asr.FasterWhisper("large-v3-turbo", "cuda", "float16", factory=Model)
    r = e.transcribe_chunk(np.zeros(SR, np.float32), None)
    assert r.language == "en" and r.phrases[0].words == [R("Hi", 0.1, 0.4, 0.9)] and r.phrases[0].avg_logprob == -0.2
    assert seen["kw"]["word_timestamps"] and seen["kw"]["condition_on_previous_text"] is False
    assert e.name == "faster_whisper:large-v3-turbo"


def test_whisper_cpp_adapter_runs_the_cli(tmp_path):
    out = {"result": {"language": "en"}, "transcription": [{"text": " Hi you.", "offsets": {"from": 0, "to": 900}, "tokens": [
        {"text": "[_BEG_]", "offsets": {"from": 0, "to": 0}, "p": 1, "t_dtw": -1},
        {"text": " Hi", "offsets": {"from": 100, "to": 300}, "p": 0.9, "t_dtw": -1},
        {"text": " you", "offsets": {"from": 300, "to": 800}, "p": 0.8, "t_dtw": 42},
        {"text": ".", "offsets": {"from": 800, "to": 900}, "p": 0.8, "t_dtw": 80}]}]}
    exe, model = tmp_path / "whisper-cli", tmp_path / "ggml.bin"
    model.write_bytes(b"x")
    exe.write_text(f"#!{sys.executable}\nimport sys,json,wave\na=sys.argv\nassert wave.open(a[a.index('-f')+1]).getframerate()==16000\n"
                   f"open(a[a.index('-of')+1]+'.json','w').write(json.dumps({out!r}))\n")
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    r = asr.WhisperCpp(model, str(exe)).transcribe_chunk(np.zeros(SR, np.float32), "en")
    assert [(w.text, w.start, w.end) for w in r.phrases[0].words] == [("Hi", 0.1, 0.3), ("you.", 0.42, 0.8)]


def test_missing_engines_and_models_are_typed(tmp_path):
    for cfg in (AsrConfig(engine="sherpa_onnx", models_dir=tmp_path), AsrConfig(engine="nope"),
                AsrConfig(engine="whisper_cpp", models_dir=tmp_path)):
        with pytest.raises(asr.AsrUnavailable):
            asr.make_transcriber(cfg)


def test_config_sections_and_shared_keys(tmp_path):
    c = asr.load_section({"threads": 3, "work_dir": str(tmp_path), "model": "llm-not-ours", "asr": {"engine": "sidecar"}}, "asr", AsrConfig)
    assert (c.threads, c.work_dir, c.engine, c.model) == (3, tmp_path, "sidecar", None)
    c = asr.load_section(types.SimpleNamespace(media={"threads": 1, "asr": {"language": "en"}}), "asr", AsrConfig)
    assert (c.threads, c.language) == (1, "en")
    assert json.loads(json.dumps(asr.load_section(None, "asr", AsrConfig).engine)) == "auto"
