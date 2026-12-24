"""The ``analyse`` stage: one pass over the audio, one over the video, then join the two.

``analyse(source, cfg) -> Analysis``. Memory does not grow with resolution, and only slowly with
length: frames are dropped as soon as they are read, and audio stays on disk.

Signals are all on ``hop_s`` (0.25 s) from time zero and mean what ``core.models.SIGNALS`` says. ``speech_rate``
needs a transcript. A signal that could not be computed is absent, never zero.

Cut kinds, shots and regions come from ``shots.py``. Without the face model cuts have no kind and there are no shots.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from scipy.ndimage import uniform_filter1d

from ..core.ids import Stage
from ..core.models import (
    Analysis,
    Box,
    SceneCut,
    Source,
    SpeakerTurn,
    Track,
    TrackPoint,
    Transcript,
    Word,
)
from . import diarize as di
from . import ffmpeg as ff
from .asr import STAGE as ASR_STAGE
from .asr import default_models_dir, default_work_dir, load_section, speech_spans
from .audio import excitement, extract_pcm, features, scale01, series, to_hop
from .faces import (
    FaceConfig,
    FaceModelMissing,
    FaceScanner,
    FaceTrack,
    analysis_size,
    build_tracks,
)
from .fingerprint import VideoHasher, audio_fingerprint
from .laughter import laughter_score
from .probe import probe
from .scenes import SceneConfig, SceneDetector
from .shots import LayoutConfig, LayoutScanner
from .silence import find_silences
from .speaker import STEP, FaceSpeaker, SpeakerConfig, map_speakers, turns_from_words

log = logging.getLogger(__name__)
STAGE = Stage("analyse", 4, (                             # inputs: Source, and the Transcript when there is one
    *(f"stages.analyse.{k}" for k in ("hop_s", "long_side", "max_fps", "faces", "diarize", "min_silence_s")),
    *(f"stages.faces.{k}" for k in ("model", "slow_s", "fast_s", "keep_conf", "start_conf", "min_face_px", "max_gap_s", "min_track_s",
                                    "mouth_min_px", "max_faces")),
    *(k for k in ASR_STAGE.config if k.startswith("stages.diarize.")), "stages.speaker", "stages.layout"))


@dataclass(frozen=True)
class AnalysisConfig:
    hop_s: float = 0.25
    long_side: int = 640
    max_fps: float = 60.0                # cuts are exact to one frame up to this rate
    faces: bool = True
    diarize: bool = True
    min_silence_s: float = 0.30
    hwaccel: str | None = None           # "cuda" on the rig
    threads: int = 2
    models_dir: Path = field(default_factory=default_models_dir)
    work_dir: Path = field(default_factory=default_work_dir)


@dataclass
class AnalysisReport:
    """What Analysis has no field for."""
    face_speakers: list[FaceSpeaker]
    audio_fingerprint: str | None
    video_hash: str | None               # belongs on the Source, like the audio fingerprint
    integrated_lufs: float | None
    skipped: list[str]                   # parts that did not run, and why
    seconds: dict[str, float]


def syllables(word: str) -> int:
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 1 if any(c.isalnum() for c in word) else 0
    return max(1, len(re.findall(r"[aeiouy]+", w)) - (w.endswith("e") and not w.endswith("le")))


def speech_rate(words: Sequence[Word], hops: int, hop_s: float, window_s: float = 3.0) -> np.ndarray:
    """Syllables per second of window; pauses count, so a slow or halting speaker scores low."""
    out = np.zeros(hops)
    for w in words:
        i = int((w.start + w.end) / 2 / hop_s)
        if i < hops:
            out[i] += syllables(w.text)
    return uniform_filter1d(out, max(1, round(window_s / hop_s)), mode="constant") / hop_s


def cover(spans: Sequence[tuple[float, float]], hops: int, hop_s: float) -> np.ndarray:
    """Share of each hop inside ``spans``."""
    fine = np.zeros(hops * 10, np.float32)
    for a, b in spans:
        fine[max(0, round(a / hop_s * 10)):round(b / hop_s * 10)] = 1
    return fine.reshape(hops, 10).mean(axis=1)


def to_model_track(t: FaceTrack, size: tuple[int, int], who: FaceSpeaker, talking: np.ndarray | None) -> Track:
    """Normalise, remove one-frame jitter, and drop points a straight line already predicts."""
    w, h = size
    g = np.array([(d.x, d.y, d.w, d.h) for d in t.points], float)
    if len(g) >= 3:
        inner = np.median(np.stack([g[:-2], g[1:-1], g[2:]]), axis=0)
        g[1:-1] = inner

    def score(at: float) -> float | None:
        if talking is None:
            return None
        v = talking[min(len(talking) - 1, int(at / STEP))]
        return None if np.isnan(v) else round(float(v), 2)

    keep = [0]
    marks = [score(d.t) for d in t.points]
    for i in range(1, len(g)):
        k = keep[-1]
        moved = np.abs(g[i] - g[k]).max() > max(1.5, 0.06 * g[k][2])
        changed = (marks[i] is None) != (marks[k] is None) or abs((marks[i] or 0) - (marks[k] or 0)) > 0.25
        if moved or changed or t.points[i].t - t.points[k].t >= 0.8 or i == len(g) - 1:
            if i - 1 > k and (moved or changed):          # so the change starts when it really did
                keep.append(i - 1)
            keep.append(i)
    points = []
    for i in keep:
        x, y, bw, bh = g[i]
        points.append(TrackPoint(t=round(t.points[i].t, 3), conf=round(t.points[i].conf, 2), speaking=marks[i],
                                 box=Box(x=round(x / w, 4), y=round(y / h, 4), w=round(bw / w, 4), h=round(bh / h, 4))))
    return Track(id=t.id, kind="face", speaker=who.speaker, speaker_conf=who.confidence, points=points)


def analyse_detailed(source: Source, cfg: Any = None, transcript: Transcript | None = None, *,
                     cancel: threading.Event | None = None,
                     on_progress: Callable[[float], None] | None = None) -> tuple[Analysis, AnalysisReport]:
    c: AnalysisConfig = load_section(cfg, "analyse", AnalysisConfig)
    shared = {"threads": c.threads, "models_dir": c.models_dir, "work_dir": c.work_dir}
    whole = shared if cfg is None or isinstance(cfg, AnalysisConfig) else cfg
    part = lambda name, cls: load_section(whole, name, cls)  # noqa: E731
    info = probe(source.path)
    work = c.work_dir / source.id
    hops = max(1, int(np.ceil(info.duration_s / c.hop_s)))
    skipped: list[str] = []
    clock: dict[str, float] = {}
    out = Analysis(source_id=source.id)
    report = AnalysisReport([], None, None, None, skipped, clock)

    # ------------------------------------------------ audio
    turns: list[tuple[float, float, str]] = []
    t0 = time.monotonic()
    if info.audio:
        pcm = extract_pcm(source.path, work, threads=c.threads, duration_s=info.duration_s, cancel=cancel)
        f = features(pcm)
        fit = lambda x: np.pad(x[:hops], (0, max(0, hops - len(x))), mode="edge") if len(x) else np.zeros(hops)  # noqa: E731
        loud = fit(to_hop(f.loudness, c.hop_s))
        speech = speech_spans(pcm, c.models_dir)
        out.silences = find_silences(f, min_s=c.min_silence_s)
        out.signals += [series("loudness", c.hop_s, loud, 1, "BS.1770 momentary, mono 16 kHz"),
                        series("energy", c.hop_s, scale01(loud), method="10th to 95th percentile of loudness"),
                        series("excitement", c.hop_s, fit(excitement(f, c.hop_s)), method="heuristic: loudness over the last minute, and spectral flux"),
                        series("laughter", c.hop_s, fit(laughter_score(f, c.hop_s)), method="heuristic: spectral shape, see laughter.py"),
                        series("speech", c.hop_s, cover(speech, hops, c.hop_s), 2, "voice activity detection")]
        report.audio_fingerprint, report.integrated_lufs = audio_fingerprint(pcm), f.integrated_lufs
        clock["audio"] = time.monotonic() - t0
        t0 = time.monotonic()
        if transcript and any(w.speaker for w in transcript.words):
            turns = turns_from_words(transcript.words)
        elif c.diarize:
            dc = part("diarize", di.DiarizeConfig)
            if di.available(dc):
                turns = di.diarize_cached(pcm, dc, work)
            else:
                skipped.append("diarisation: models or sherpa-onnx missing")
        out.turns = [SpeakerTurn(start=round(a, 3), end=round(b, 3), speaker=s) for a, b, s in sorted(turns) if round(b, 3) > round(a, 3)]
        clock["diarize"] = time.monotonic() - t0
    else:
        skipped.append("audio: the file has none")
    if transcript:
        out.signals.append(series("speech_rate", c.hop_s, speech_rate(transcript.words, hops, c.hop_s), 2, "syllables in the transcript, 3 s window"))

    # ------------------------------------------------ video
    if info.video:
        t0 = time.monotonic()
        v = info.video                                    # joins and short tails skew the average rate slightly
        steady = not v.vfr and abs(v.fps - v.nominal_fps) < 0.02 * v.nominal_fps
        fps = min(v.nominal_fps if steady else v.fps, c.max_fps)
        size = analysis_size(info.video.width, info.video.height, c.long_side)
        scenes, hasher = SceneDetector(fps, SceneConfig()), VideoHasher()
        scanner = layout = None
        fc = part("faces", FaceConfig)
        if c.faces:
            try:
                scanner, layout = FaceScanner(fps, fc), LayoutScanner(*size, part("layout", LayoutConfig))
            except FaceModelMissing as e:
                skipped.append(f"faces: {e}")
        n = 0
        for t, frame in ff.video_frames(source.path, width=size[0], height=size[1], fps=fps, threads=c.threads,
                                        hwaccel=c.hwaccel, cancel=cancel):
            change = scenes.push(t, frame)
            hasher.push(t, frame)
            if scanner and layout:
                layout.push(t, frame, scanner.push(t, frame, change))
            n += 1
            if on_progress and n % 250 == 0:
                on_progress(min(1.0, t / info.duration_s))
        if n == 0:
            raise ff.CorruptMedia(f"no video frame could be decoded from {Path(source.path).name}")
        end = (n - 1) / fps
        if end < info.duration_s - max(2.0, 0.02 * info.duration_s) and (info.video.duration_s or info.duration_s) > end + 2:
            skipped.append(f"video: decoding stopped at {end:.1f}s of {info.duration_s:.1f}s")
        cuts = scenes.finish()
        out.cuts = [SceneCut(t=t) for t in cuts]
        motion = scenes.motion(c.hop_s, cuts)
        out.signals.append(series("motion", c.hop_s, np.pad(motion[:hops], (0, max(0, hops - len(motion)))), method="mean luma change"))
        report.video_hash = hasher.result()
        clock["video"] = time.monotonic() - t0
        if scanner and layout:
            t0 = time.monotonic()
            tracks: list[FaceTrack] = []

            def track(camera_cuts: Sequence[float]) -> list[FaceTrack]:
                tracks.extend(build_tracks(scanner.detections, scanner.scan_times, camera_cuts, fc))
                return tracks

            found = layout.finish(cuts, scenes.step, min(end + 1 / fps, info.duration_s), track)
            out.cuts, out.shots, out.regions = found.cuts, found.shots, found.regions
            report.face_speakers, talking = map_speakers(tracks, turns, info.duration_s, part("speaker", SpeakerConfig))
            who = {d.track_id: d for d in report.face_speakers}
            out.tracks = [to_model_track(t, size, who[t.id], talking.get(t.id)) for t in tracks]
            count = np.zeros(hops)
            for t in tracks:
                count[int(t.start / c.hop_s):int(t.end / c.hop_s) + 1] += 1
            out.signals.append(series("faces", c.hop_s, count, 0, "tracks from " + fc.model))
            clock["join"] = time.monotonic() - t0
    else:
        skipped.append("video: the file has none")
    for s in skipped:
        log.warning("%s: %s", source.id, s)
    if on_progress:
        on_progress(1.0)
    return out, report


def analyse(source: Source, cfg: Any = None, transcript: Transcript | None = None) -> Analysis:
    """The ``analyse`` stage. ``cfg`` is None, an AnalysisConfig, or the application config.

    Pass the transcript when there is one: it adds ``speech_rate`` and keeps speaker names the same.
    """
    return analyse_detailed(source, cfg, transcript)[0]
