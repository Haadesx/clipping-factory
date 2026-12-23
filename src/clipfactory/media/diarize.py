"""Who speaks when. sherpa-onnx (pyannote segmentation + speaker embeddings), in windows.

sherpa-onnx wants its whole input in memory, and its clustering is quadratic, so a long file runs in
ten-minute windows. Voices are then matched between windows by their embeddings; two voices
that were told apart inside one window are never merged.
"""
from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .asr import AsrUnavailable, RawWord, _save, _sherpa, default_models_dir, default_work_dir
from .audio import SR, Pcm

log = logging.getLogger(__name__)
Turn = tuple[float, float, str]


@dataclass(frozen=True)
class DiarizeConfig:
    segmentation: str = "sherpa-onnx-pyannote-segmentation-3-0/model.onnx"
    embedding: str = "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"
    num_speakers: int | None = None      # set it when known: the count is what clustering gets wrong
    threshold: float = 0.6               # higher merges more
    link_threshold: float = 0.55         # cosine distance under which voices in two windows are one
    window_s: float = 600.0
    min_on_s: float = 0.3
    min_off_s: float = 0.4
    threads: int = 2
    models_dir: Path = field(default_factory=default_models_dir)
    work_dir: Path = field(default_factory=default_work_dir)

    @property
    def paths(self) -> tuple[Path, Path]:
        return self.models_dir / self.segmentation, self.models_dir / self.embedding


def available(cfg: DiarizeConfig) -> bool:
    import importlib.util
    return importlib.util.find_spec("sherpa_onnx") is not None and all(p.is_file() for p in cfg.paths)


def _embedder(cfg: DiarizeConfig) -> Any:
    so = _sherpa()
    return so.SpeakerEmbeddingExtractor(so.SpeakerEmbeddingExtractorConfig(model=str(cfg.paths[1]), num_threads=cfg.threads))


def _voice(extractor: Any, x: np.ndarray, spans: Sequence[tuple[float, float]], budget_s: float = 30.0) -> np.ndarray | None:
    """One unit vector for a voice, from its longest turns."""
    total, weight = None, 0.0
    for a, b in sorted(spans, key=lambda s: s[0] - s[1]):
        b = min(b, a + 10.0)
        if b - a < 0.4 or weight >= budget_s:
            break
        st = extractor.create_stream()
        st.accept_waveform(SR, x[int(a * SR):int(b * SR)])
        st.input_finished()
        if not extractor.is_ready(st):
            continue
        v = np.asarray(extractor.compute(st), np.float64)
        v = v / (np.linalg.norm(v) + 1e-9) * (b - a)
        total, weight = v if total is None else total + v, weight + b - a
    return None if total is None else total / (np.linalg.norm(total) + 1e-9)


def link_voices(voices: Sequence[tuple[int, np.ndarray | None, float]], threshold: float,
                num_speakers: int | None = None) -> list[int]:
    """Group ``(window, vector, seconds)`` into speakers. Closest pairs join first; same-window pairs never do."""
    groups = [[i] for i, (_, v, _) in enumerate(voices) if v is not None]
    unit = {i: v for i, (_, v, _) in enumerate(voices) if v is not None}

    def dist(a: list[int], b: list[int]) -> float:
        if {voices[i][0] for i in a} & {voices[i][0] for i in b}:
            return 9.0
        return float(np.mean([1 - unit[i] @ unit[j] for i in a for j in b]))

    while len(groups) > 1:
        d, i, j = min((dist(a, b), i, j) for i, a in enumerate(groups) for j, b in enumerate(groups) if i < j)
        if d >= 9.0 or (len(groups) <= num_speakers if num_speakers else d > threshold):
            break
        groups[i] += groups.pop(j)
    label = [-1] * len(voices)
    for g, members in enumerate(groups):
        for i in members:
            label[i] = g
    extra = len(groups)
    for i, (_win, v, _) in enumerate(voices):              # too short to have a vector
        if v is None:
            label[i] = extra
            extra += 1
    return label


def diarize(pcm: Pcm, cfg: DiarizeConfig, on_progress: Callable[[float], None] | None = None) -> list[Turn]:
    """Speaker turns ``(start, end, "S1")``. S1 is whoever speaks first. Turns may overlap."""
    if not available(cfg):
        raise AsrUnavailable("diarisation needs sherpa-onnx and its two models; run scripts/fetch_models.py")
    so = _sherpa()
    seg, emb = cfg.paths
    n_windows = max(1, round(pcm.duration_s / cfg.window_s))
    size = pcm.duration_s / n_windows
    known = cfg.num_speakers if n_windows == 1 and cfg.num_speakers else -1
    engine = so.OfflineSpeakerDiarization(so.OfflineSpeakerDiarizationConfig(
        segmentation=so.OfflineSpeakerSegmentationModelConfig(
            pyannote=so.OfflineSpeakerSegmentationPyannoteModelConfig(model=str(seg)), num_threads=cfg.threads),
        embedding=so.SpeakerEmbeddingExtractorConfig(model=str(emb), num_threads=cfg.threads),
        clustering=so.FastClusteringConfig(num_clusters=known, threshold=cfg.threshold),
        min_duration_on=cfg.min_on_s, min_duration_off=cfg.min_off_s))
    extractor = _embedder(cfg)
    local: list[tuple[int, int, list[tuple[float, float]]]] = []
    voices: list[tuple[int, np.ndarray | None, float]] = []
    for w in range(n_windows):
        x = pcm.read(w * size, (w + 1) * size)
        spans: dict[int, list[tuple[float, float]]] = {}
        if len(x) >= SR // 2 and np.abs(x).max() > 1e-4:
            for s in engine.process(x).sort_by_start_time():
                spans.setdefault(s.speaker, []).append((s.start, s.end))
        for spk, turns in spans.items():
            local.append((w, spk, turns))
            voices.append((w, _voice(extractor, x, turns), sum(b - a for a, b in turns)))
        if on_progress:
            on_progress((w + 1) / n_windows)
    labels = link_voices(voices, cfg.link_threshold, cfg.num_speakers) if n_windows > 1 else list(range(len(voices)))
    turns = sorted((w * size + a, w * size + b, g) for (w, _, spans_), g in zip(local, labels, strict=True) for a, b in spans_)
    order = {g: f"S{i + 1}" for i, g in enumerate(dict.fromkeys(g for _, _, g in turns))}
    return [(round(a, 3), round(b, 3), order[g]) for a, b, g in turns]


def diarize_cached(pcm: Pcm, cfg: DiarizeConfig, cache: Path) -> list[Turn]:
    key = "|".join(str(v) for v in (cfg.segmentation, cfg.embedding, cfg.num_speakers, cfg.threshold, cfg.link_threshold,
                                    cfg.window_s, cfg.min_on_s, cfg.min_off_s, pcm.path.name, "v1"))
    file = Path(cache) / f"turns-{hashlib.sha256(key.encode()).hexdigest()[:12]}.json"
    if file.is_file():
        return [(a, b, s) for a, b, s in json.loads(file.read_text())]
    turns = diarize(pcm, cfg)
    _save(file, turns)
    return turns


def assign_speakers(words: Sequence[RawWord], turns: Sequence[Turn], *, reach_s: float = 0.6) -> None:
    """Label each word with the turn it overlaps most, or the nearest within ``reach_s``; then smooth.

    A word far from every turn keeps ``None``: unknown is not a guess.
    """
    ts = sorted(turns)
    starts = np.array([t[0] for t in ts])
    longest = max((b - a for a, b, _ in ts), default=0.0)
    for w in words:
        i = int(np.searchsorted(starts, w.end + reach_s))
        share: dict[str, float] = {}
        near: tuple[float, str | None] = (reach_s, None)
        while i > 0 and ts[i - 1][0] >= w.start - reach_s - longest:
            a, b, s = ts[i - 1]
            both = min(b, w.end) - max(a, w.start)
            if both > 0:
                share[s] = share.get(s, 0.0) + both
            elif -both < near[0]:
                near = (-both, s)
            i -= 1
        w.speaker = max(share, key=lambda k: share[k]) if share else near[1]
    smooth_speakers(words)


def smooth_speakers(words: Sequence[RawWord]) -> None:
    """Remove flips the words themselves contradict.

    - A one- or two-word island inside another voice's sentence joins that voice. A short answer
      ("Yes.") set off by pauses or sentence ends stays.
    - A change that lands one or two words from a sentence end moves to the sentence end.
    """
    def ends(i: int) -> bool:
        return i < 0 or i >= len(words) - 1 or words[i].text.rstrip("\"')")[-1:] in ".?!" \
            or words[i + 1].start - words[i].end > 0.5

    i = 0
    while i < len(words):
        j = i
        while j + 1 < len(words) and words[j + 1].speaker == words[i].speaker:
            j += 1
        around = words[i - 1].speaker if i else None
        if 0 < i and j + 1 < len(words) and j - i < 2 and around == words[j + 1].speaker and around is not None \
                and not (ends(i - 1) and ends(j)):
            for w in words[i:j + 1]:
                w.speaker = around
        i = j + 1
    for k in range(1, len(words)):
        a, b = words[k - 1].speaker, words[k].speaker
        if a == b or a is None or b is None or ends(k - 1):
            continue
        for step in (1, 2):
            if k - 1 - step >= 0 and ends(k - 1 - step) and all(words[m].speaker == a for m in range(k - step, k)):
                for m in range(k - step, k):
                    words[m].speaker = b
                break
            if ends(k - 1 + step) and k + step <= len(words) and all(words[m].speaker == b for m in range(k, k + step)):
                for m in range(k, k + step):
                    words[m].speaker = a
                break


def error_rate(truth: Sequence[Turn], got: Sequence[Turn], *, collar_s: float = 0.25, step_s: float = 0.01) -> dict[str, float]:
    """Diarisation error rate with the best speaker matching. The collar around true edges is not scored."""
    from scipy.optimize import linear_sum_assignment
    end = max([b for _, b, _ in [*truth, *got]], default=0.0)
    n = int(end / step_s) + 1

    def grid(turns: Sequence[Turn]) -> np.ndarray:
        names = sorted({s for *_, s in turns})
        g = np.zeros((max(1, len(names)), n), bool)
        for a, b, s in turns:
            g[names.index(s), round(a / step_s):round(b / step_s)] = True
        return g

    t, h = grid(truth), grid(got)
    score = np.ones(n, bool)
    for a, b, _ in truth:
        for e in (a, b):
            score[max(0, round((e - collar_s) / step_s)):round((e + collar_s) / step_s)] = False
    t, h = t & score, h & score
    both = t.astype(np.float64) @ h.T.astype(np.float64)
    r, c = linear_sum_assignment(-both)
    speech = max(1, int(t.sum()))
    nt, nh = t.sum(0), h.sum(0)
    miss, false = int(np.maximum(nt - nh, 0).sum()), int(np.maximum(nh - nt, 0).sum())
    confused = int(np.minimum(nt, nh).sum()) - int(both[r, c].sum())
    return {"der": (miss + false + confused) / speech, "miss": miss / speech, "false_alarm": false / speech,
            "confusion": confused / speech}
