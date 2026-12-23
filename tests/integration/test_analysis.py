"""The transcribe and analyse stages on self-made films with known truth. Needs scripts/fetch_models.py --group test."""
import hashlib
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit" / "media"))
from drawn_face import draw_face, paste  # noqa: E402
from media_fixtures import (  # noqa: E402
    DIALOGUE,
    FEMALE,
    KOKORO,
    MALE,
    SR,
    backdrop,
    encode,
    models_dir,
    mouth_track,
    splice,
    wer,
)

from clipfactory.core.models import SIGNALS, Source  # noqa: E402
from clipfactory.media import analyse as an  # noqa: E402
from clipfactory.media import asr  # noqa: E402
from clipfactory.media.asr import PARAKEET, AsrConfig  # noqa: E402
from clipfactory.media.audio import Pcm  # noqa: E402
from clipfactory.media.diarize import error_rate  # noqa: E402
from clipfactory.media.probe import probe, source_facts  # noqa: E402

MODELS = models_dir()
YUNET = MODELS / "face_detection_yunet_2023mar.onnx"
needs_speech = pytest.mark.skipif(not all((MODELS / m).is_dir() for m in (PARAKEET, KOKORO)),
                                  reason="models missing: scripts/fetch_models.py --group test")
needs_faces = pytest.mark.skipif(not YUNET.is_file(), reason="models missing: scripts/fetch_models.py")
pytestmark = [pytest.mark.slow, pytest.mark.timeout(900)]     # the first run also synthesises speech
FPS = 25


def source(path, sid):
    i = probe(path)
    return Source(id=sid, path=str(path), title=sid, creator_id="self", acquisition_method="self_made", sha256=hashlib.sha256(sid.encode()).hexdigest(),
                  **source_facts(i))


def iou(a, b):
    ix = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    return ix * iy / (a[2] * a[3] + b[2] * b[3] - ix * iy + 1e-9)


# ------------------------------------------------------------ a two-person interview in four shots
LOOKS = {FEMALE: dict(skin=(150, 180, 224), hair=(40, 50, 70)), MALE: dict(skin=(90, 120, 170), hair=(20, 20, 25))}


@pytest.fixture(scope="module")
def interview(tmp_path_factory):
    """Wide on both, close on the woman, close on the man, wide again. Mouths follow each voice."""
    d = tmp_path_factory.mktemp("interview")
    x, truth = splice(DIALOGUE)
    n = int(len(x) / SR * FPS)
    mouths = {v: mouth_track(x, [(a, b) for a, b, w, _ in truth if w == v], FPS, n) for v in (FEMALE, MALE)}
    # Cut a little before the line starts, as an editor would.
    cuts = [round((truth[i][0] - 0.1) * FPS) for i in (4, 5, 6)]
    faces = {}

    def face(v, size, m):
        k = (v, size, round(m * 8))
        if k not in faces:
            faces[k] = draw_face(size, k[2] / 8, **LOOKS[v])
        return faces[k]

    rooms = [backdrop(1), backdrop(2), backdrop(3)]
    r = np.random.default_rng(0)
    grain = [r.integers(-4, 5, (720, 1280, 1), np.int16) for _ in range(5)]

    def frames():
        for i in range(n):
            shot = sum(i >= c for c in cuts)
            sway = 5 * np.sin(i / 17), 3 * np.sin(i / 11)
            f = rooms[[0, 1, 2, 0][shot]].copy()
            if shot in (0, 3):
                paste(f, face(FEMALE, 230, mouths[FEMALE][i]), 250 + sway[0], 190 + sway[1])
                paste(f, face(MALE, 230, mouths[MALE][i]), 800 - sway[0], 200 + sway[1])
            else:
                v = FEMALE if shot == 1 else MALE
                paste(f, face(v, 420, mouths[v][i]), 420 + sway[0], 120 + sway[1])
            yield np.clip(f.astype(np.int16) + grain[i % 5], 0, 255).astype(np.uint8)

    path = encode(d / "interview.mp4", frames(), FPS, x)
    return dict(path=path, truth=truth, cuts=[c / FPS for c in cuts], dir=d)


@pytest.fixture(scope="module")
def result(interview):
    src = source(interview["path"], "interview")
    cfg = {"threads": 2, "models_dir": MODELS, "work_dir": interview["dir"] / "work"}
    tr, asr_report = asr.transcribe_detailed(src, cfg)
    a, report = an.analyse_detailed(src, cfg, tr)
    return dict(tr=tr, a=a, asr=asr_report, report=report, cfg=cfg, src=src)


@needs_speech
def test_transcript_words_speakers_and_sentence_times(interview, result):
    tr, truth = result["tr"], interview["truth"]
    assert wer(" ".join(t for *_, t in truth), " ".join(s.text for s in tr.segments)) <= 0.03
    assert tr.engine == f"sherpa_onnx:{PARAKEET}" and tr.language == "en" and len(tr.speakers) == 2
    voice = {}
    wrong = total = 0
    for w in tr.words:
        v = next((v for a, b, v, _ in truth if a - 0.15 <= (w.start + w.end) / 2 <= b + 0.15), None)
        assert v is not None, f"a word where nobody speaks: {w}"
        voice.setdefault(v, w.speaker)
        total, wrong = total + 1, wrong + (w.speaker != voice[v])
    assert wrong <= 0.02 * total
    starts = [min(abs(w.start - a) for w in tr.words) for a, *_ in truth]
    ends = [min(abs(w.end - b) for w in tr.words) for _, b, *_ in truth]
    print(f"measured: speaker label errors {wrong}/{total}, sentence start {np.mean(starts):.3f}s, end {np.mean(ends):.3f}s")
    assert np.mean(starts) < 0.05 and np.mean(ends) < 0.08


@needs_speech
def test_second_run_reuses_every_chunk(result):
    tr, rep = asr.transcribe_detailed(result["src"], result["cfg"])
    assert rep.chunks_reused == rep.chunks and tr == result["tr"]


@needs_speech
@needs_faces
def test_cuts_are_frame_exact(interview, result):
    assert result["a"].scene_cuts == pytest.approx(interview["cuts"], abs=0.5 / FPS)


@needs_speech
@needs_faces
def test_every_face_gets_the_right_voice(interview, result):
    tr, a, truth = result["tr"], result["a"], interview["truth"]
    label = {v: next(w.speaker for w in tr.words if s <= w.start <= e) for s, e, v, _ in truth}
    faces = [t for t in a.tracks if t.kind == "face"]
    assert len(faces) == 6, [(t.id, t.points[0].t, t.points[-1].t) for t in faces]
    for t in faces:
        wide = t.points[0].box.w < 0.12
        left = t.points[0].box.x < 0.45
        shot = sum(t.points[0].t >= c - 0.01 for c in interview["cuts"])
        who = (FEMALE if left else MALE) if wide else (FEMALE if shot == 1 else MALE)
        assert t.speaker == label[who], (t.id, shot, result["report"].face_speakers)
    # While a person talks, the face marked as speaking is theirs.
    good = seen = 0
    for s, e, v, _ in truth:
        for at in np.arange(s + 0.3, e - 0.3, 0.25):
            now = [(max((p for p in t.points if p.t <= at), key=lambda p: p.t).speaking or 0, t.speaker) for t in faces
                   if t.points[0].t <= at <= t.points[-1].t + 0.4]
            seen, good = seen + 1, good + (max(now)[1] == label[v])
    print(f"measured: talking face right at {good}/{seen} instants")
    assert good / seen > 0.95


@needs_speech
@needs_faces
def test_signals_share_a_clock_and_a_length(result):
    a = result["a"]
    assert {s.name for s in a.signals} == {"loudness", "energy", "excitement", "laughter", "speech", "speech_rate", "motion", "faces"}
    assert len({len(s.values) for s in a.signals}) == 1 and {s.hop_s for s in a.signals} == {0.25}
    assert max(a.signal("laughter").values) < 0.3 and all(s.method and s.name in SIGNALS for s in a.signals)
    assert not a.regions and {s.kind for s in a.shots} <= {"talking_head", "two_shot", "wide"} and {t.speaker for t in a.turns} == set(result["tr"].speakers)
    assert 2 < np.median([v for v in a.signal("speech_rate").values if v]) < 8
    assert result["report"].skipped == [] and result["report"].audio_fingerprint.startswith("cfa1:")


@needs_speech
def test_silences_are_the_gaps_between_lines(interview, result):
    truth = interview["truth"]
    gaps = [(b0, a1) for (_, b0, *_), (a1, *_) in zip(truth, truth[1:], strict=False)]
    got = result["a"].silences
    assert sum(any(abs(a - s) < 0.1 and abs(b - e) < 0.1 for s, e in got) for a, b in gaps) >= len(gaps) - 1


@needs_speech
def test_diarisation_error(interview, result):
    from clipfactory.media.diarize import DiarizeConfig, diarize_cached
    pcm = Pcm(next((interview["dir"] / "work").rglob("*.s16")))
    turns = diarize_cached(pcm, DiarizeConfig(models_dir=MODELS), interview["dir"] / "work" / "interview")
    assert error_rate([(a, b, str(v)) for a, b, v, _ in interview["truth"]], turns)["der"] < 0.05


# ------------------------------------------------------------ word times against splice truth
WORDS = "yellow window banana river mountain coffee simple garden travel purple number seven".split()


@needs_speech
def test_word_times_against_spliced_words(tmp_path):
    x, truth = splice([(FEMALE if i % 2 else MALE, w) for i, w in enumerate(WORDS)], gap_s=0.15)
    cfg = AsrConfig(models_dir=MODELS, threads=2, diarize=False)
    words, _, _ = asr.transcribe_words(Pcm.from_array(x, tmp_path / "w.s16"), asr.make_transcriber(cfg), cfg, tmp_path)
    said = {t: (a, b) for a, b, _, t in truth}
    hit = [(w, said[k]) for w in words if (k := w.text.lower().strip(".,")) in said]
    assert len(hit) >= len(WORDS) - 1
    print(f"measured: word start {np.mean([abs(w.start - t[0]) for w, t in hit]):.3f}s, end {np.mean([abs(w.end - t[1]) for w, t in hit]):.3f}s, n={len(hit)}")
    assert np.mean([abs(w.start - t[0]) for w, t in hit]) < 0.03
    assert np.mean([abs(w.end - t[1]) for w, t in hit]) < 0.06


@needs_speech
@pytest.mark.parametrize("kind", ["silence", "noise", "tone"])
def test_nothing_is_heard_where_nobody_speaks(tmp_path, kind):
    t = np.arange(20 * SR) / SR
    x = {"silence": t * 0, "noise": np.random.default_rng(0).normal(0, 0.05, len(t)), "tone": 0.2 * np.sin(2 * np.pi * 330 * t)}[kind]
    cfg = AsrConfig(models_dir=MODELS, threads=2, diarize=False)
    words, _, _ = asr.transcribe_words(Pcm.from_array(x, tmp_path / "w.s16"), asr.make_transcriber(cfg), cfg, tmp_path)
    assert words == []


# ------------------------------------------------------------ a moving photograph
PHOTO = Path(__file__).resolve().parents[1] / "unit" / "media" / "assets" / "nasa_eileen_collins.jpg"
FACE_IN_PHOTO = (0.352, 0.119, 0.179, 0.227)              # x, y, w, h of her face, as fractions of the photo


@needs_faces
def test_moving_face_is_followed_with_one_id(tmp_path):
    """The whole photo slides, grows and shrinks; it hides for 0.8 s; there is no cut."""
    photo, bg, n = cv2.imread(str(PHOTO)), backdrop(4), 12 * FPS
    truth: list[tuple | None] = []

    def frames():
        for i in range(n):
            f = bg.copy()
            size = int(420 + 160 * np.sin(i / 40))
            x, y = 380 + 330 * np.sin(i / 32), 120 + 60 * np.sin(i / 21)
            if 150 <= i < 170:
                truth.append(None)
            else:
                paste(f, np.dstack([cv2.resize(photo, (size, size), interpolation=cv2.INTER_AREA), np.full((size, size), 255, np.uint8)]), x, y)
                fx, fy, fw, fh = FACE_IN_PHOTO
                truth.append(((x + fx * size) / 1280, (y + fy * size) / 720, fw * size / 1280, fh * size / 720))
            yield f

    path = encode(tmp_path / "move.mp4", frames(), FPS)
    a, _ = an.analyse_detailed(source(path, "move"), {"threads": 2, "models_dir": MODELS, "work_dir": tmp_path})
    tracks = [t for t in a.tracks if t.kind == "face"]
    # Hiding and showing the photo is a real picture change, so those frames may read as cuts.
    assert len(tracks) <= 1 + len(a.scene_cuts)
    hit = total = 0
    for i, box in enumerate(truth):
        if box is None:
            continue
        at, total = i / FPS, total + 1
        for t in tracks:
            if t.points[0].t - 1e-6 <= at <= t.points[-1].t + 1e-6:
                ts = [p.t for p in t.points]
                got = [np.interp(at, ts, [getattr(p.box, k) for p in t.points]) for k in "xywh"]
                hit += iou(got, box) > 0.5
                break
    print(f"measured: face recall at IoU 0.5 {hit}/{total}, tracks {len(tracks)}, cuts {a.scene_cuts}")
    assert hit / total > 0.93


# ------------------------------------------------------------ facecam over gameplay
@needs_faces
def test_facecam_over_gameplay(tmp_path):
    cam = (40, 440, 400, 240)                             # x, y, w, h in 1280x720
    r = np.random.default_rng(0)
    level = cv2.resize(r.integers(0, 255, (40, 260, 3), np.uint8), (6400, 720), interpolation=cv2.INTER_CUBIC)
    faces = [draw_face(170, m / 4) for m in range(5)]

    def frames():
        for i in range(12 * FPS):
            k = int(2500 + 2400 * np.sin(i / 60))
            f = level[:, k:k + 1280].copy()
            x, y, w, h = cam
            f[y:y + h, x:x + w] = (88, 96, 84)
            paste(f, faces[(i // 3) % 5], x + 110 + 3 * np.sin(i / 9), y + 50)
            yield f

    path = encode(tmp_path / "game.mp4", frames(), FPS)
    a, rep = an.analyse_detailed(source(path, "game"), {"threads": 2, "models_dir": MODELS, "work_dir": tmp_path})
    assert rep.skipped == ["audio: the file has none"]
    window = [x for x in a.regions if x.kind == "facecam"]
    assert len(window) == 1 and window[0].conf >= 0.7 and [x.kind for x in a.shots] == ["gameplay_facecam"]
    b = window[0].box
    print(f"measured: facecam window IoU {iou((b.x, b.y, b.w, b.h), (cam[0] / 1280, cam[1] / 720, cam[2] / 1280, cam[3] / 720)):.3f}")
    assert iou((b.x, b.y, b.w, b.h), (cam[0] / 1280, cam[1] / 720, cam[2] / 1280, cam[3] / 720)) > 0.85
    assert len([t for t in a.tracks if t.kind == "face"]) == 1
