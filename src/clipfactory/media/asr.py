"""Speech to words with times, behind one interface.

``transcribe(source, cfg) -> Transcript`` decodes the audio once, finds speech, sends it to an engine
in chunks, and saves each finished chunk, so a crash four hours in costs one chunk.

How each engine gives word times:
- faster_whisper: ``word_timestamps=True`` (cross-attention alignment). Production route on CUDA.
- sherpa_onnx transducer (Parakeet TDT): the model emits a time and length with each token.
- sherpa_onnx Whisper: tokens only if the export has attention outputs, which the published ones lack.
  Then words are spread over Whisper's segment times and carry ``prob=None`` to show they are estimates.
- whisper_cpp: per-token offsets from ``-ojf``, or DTW times when the build provides them.
- sidecar: times from the file; words inside a plain subtitle cue are spread over it.
"""
from __future__ import annotations

import hashlib
import html
import importlib.util
import json
import logging
import math
import os
import re
import shutil
import tempfile
import time
import wave
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from ..core.ids import Stage
from ..core.models import DroppedText, Segment, Source, Transcript, Word
from . import ffmpeg as ff
from .audio import SR, Pcm, extract_pcm

log = logging.getLogger(__name__)
STAGE = Stage("transcribe", 2, tuple(f"stages.asr.{k}" for k in (
    "engine", "model", "language", "compute_type", "beam_size", "chunk_s", "drop_below_prob", "refine_times", "diarize")) + tuple(f"stages.diarize.{k}" for k in (
    "segmentation", "embedding", "num_speakers", "threshold", "link_threshold", "window_s", "min_on_s", "min_off_s")))   # a sidecar file is an input
PARAKEET = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
SILERO = "silero_vad.onnx"


class AsrUnavailable(ff.MediaError):
    """The chosen engine, its package or its model is not installed."""


def default_models_dir() -> Path:
    env = os.environ.get("CLIPFACTORY_MODELS")
    return Path(env) if env else Path(__file__).resolve().parents[3] / "models"


def default_work_dir() -> Path:
    return Path(os.environ.get("CLIPFACTORY_WORK") or Path(tempfile.gettempdir()) / "clipfactory-work")


@dataclass(frozen=True)
class AsrConfig:
    engine: str = "auto"                 # auto | faster_whisper | sherpa_onnx | whisper_cpp | sidecar
    model: str | None = None             # engine default when None; a name or a directory
    language: str | None = None          # None lets a multilingual engine decide once, from the first chunk
    device: str = "auto"
    compute_type: str = "default"
    threads: int = 2
    beam_size: int = 5
    chunk_s: float | None = None         # None: the engine's own best length
    sidecar: Path | None = None
    drop_below_prob: float = 0.25        # mean word probability of a phrase
    refine_times: bool = True
    diarize: bool = True
    models_dir: Path = field(default_factory=default_models_dir)
    work_dir: Path = field(default_factory=default_work_dir)


def load_section(cfg: Any, name: str, cls: type) -> Any:
    """Build ``cls`` from None, an instance, or an application config (mapping or object).

    Reads ``<name>`` and ``media.<name>``, plus the shared keys threads, models_dir and work_dir from
    the levels above, so a stage can take the whole config without this package importing it.
    """
    if isinstance(cfg, cls):
        return cfg

    def get(scope: Any, key: str) -> Any:
        return scope.get(key) if isinstance(scope, Mapping) else getattr(scope, key, None)

    media = get(cfg, "media")
    values: dict[str, Any] = {}
    for scope in (cfg, media):
        values |= {k: v for k in ("threads", "models_dir", "work_dir") if (v := get(scope, k)) is not None}
    for scope in (get(media, name), get(cfg, name)):
        if isinstance(scope, cls):
            return scope
        values |= {f.name: v for f in fields(cls) if (v := get(scope, f.name)) is not None}
    known = {f.name: str(f.type) for f in fields(cls)}
    return cls(**{k: Path(v) if "Path" in known[k] else v for k, v in values.items() if k in known})


# ---------------------------------------------------------------- engine interface
@dataclass
class RawWord:
    text: str
    start: float
    end: float
    prob: float | None = None
    speaker: str | None = None
    timing: str = "aligned"              # or "interpolated"; see core.models.Word


@dataclass
class RawPhrase:
    """A run of words from one engine, with whatever doubt signals the engine offers."""
    words: list[RawWord]
    no_speech_prob: float | None = None
    avg_logprob: float | None = None
    compression_ratio: float | None = None


@dataclass
class ChunkResult:
    phrases: list[RawPhrase]
    language: str | None = None


class Transcriber(Protocol):
    name: str                            # recorded in Transcript.engine: what really ran
    chunk_s: float

    def transcribe_chunk(self, samples: np.ndarray, language: str | None) -> ChunkResult:
        """Words with times relative to the first sample. ``samples`` is mono float32 at 16 kHz."""
        ...


def tokens_to_words(tokens: Sequence[str], starts: Sequence[float], durations: Sequence[float],
                    logprobs: Sequence[float]) -> list[RawWord]:
    """Join sub-word tokens. A leading space or U+2581 begins a word; punctuation never extends one."""
    words: list[RawWord] = []
    lps: list[list[float]] = []
    space = False
    for i, tok in enumerate(tokens):
        text = tok.replace("\u2581", " ")
        if not text.strip():                              # a bare space still ends the word before it
            space = True
            continue
        t0 = float(starts[i])
        nxt = float(starts[i + 1]) if i + 1 < len(starts) else t0 + 0.2
        t1 = t0 + float(durations[i]) if i < len(durations) else min(nxt, t0 + 0.4)
        spoken = any(ch.isalnum() for ch in text)
        lp = float(logprobs[i]) if i < len(logprobs) else None
        if text[0] == " " or not words or (space and spoken):
            words.append(RawWord(text.strip(), t0, t1))
            lps.append([])
        else:
            words[-1].text += text
            if spoken:
                words[-1].end = max(words[-1].end, t1)
        space = False
        if spoken and lp is not None:
            lps[-1].append(lp)
    for w, lp in zip(words, lps, strict=True):
        w.prob = round(min(1.0, math.exp(sum(lp) / len(lp))), 4) if lp else None
    return words


def spread_words(text: str, start: float, end: float) -> list[RawWord]:
    """Estimate word times inside a cue in proportion to length. ``prob`` stays None: not measured."""
    parts = text.split()
    if not parts:
        return []
    size = [len(re.sub(r"\W", "", p)) + 1.5 + (1.5 if p[-1] in ".,;:!?" else 0) for p in parts]
    at = start + (end - start) * np.concatenate([[0], np.cumsum(size)]) / sum(size)
    return [RawWord(p, float(at[i]), float(at[i + 1]), timing="interpolated") for i, p in enumerate(parts)]


# ---------------------------------------------------------------- engines
class SherpaTransducer:
    """NeMo Parakeet TDT and other offline transducers exported for sherpa-onnx."""
    chunk_s = 30.0

    def __init__(self, model_dir: Path, threads: int = 2, provider: str = "cpu"):
        so = _sherpa()

        def part(kind: str) -> str:
            found = sorted(model_dir.glob(f"{kind}*.int8.onnx")) or sorted(model_dir.glob(f"{kind}*.onnx"))
            if not found:
                raise AsrUnavailable(f"no {kind} model in {model_dir}; run scripts/fetch_models.py")
            return str(found[0])

        nemo = "nemo" in model_dir.name
        self._rec = so.OfflineRecognizer.from_transducer(
            part("encoder"), part("decoder"), part("joiner"), str(model_dir / "tokens.txt"), num_threads=threads,
            provider=provider, model_type="nemo_transducer" if nemo else "transducer")
        self.name = f"sherpa_onnx:{model_dir.name}"
        self._only = "en" if "v2" in model_dir.name or "-en" in model_dir.name else None

    def transcribe_chunk(self, samples: np.ndarray, language: str | None) -> ChunkResult:
        if self._only and language and language != self._only:
            raise AsrUnavailable(f"{self.name} only transcribes {self._only}, not {language}")
        st = self._rec.create_stream()
        st.accept_waveform(SR, np.concatenate([samples, np.zeros(SR // 4, np.float32)]))
        self._rec.decode_stream(st)
        r = st.result
        words = tokens_to_words(r.tokens, r.timestamps, r.durations, r.ys_log_probs)
        return ChunkResult([RawPhrase(words)] if words else [], self._only or language)


class SherpaWhisper:
    """Whisper through sherpa-onnx. Limited to 30 s a chunk, with estimated word times (see module doc)."""
    chunk_s = 28.0

    def __init__(self, model_dir: Path, threads: int = 2, provider: str = "cpu", language: str | None = None):
        so = _sherpa()
        enc = sorted(model_dir.glob("*encoder.int8.onnx")) or sorted(model_dir.glob("*encoder.onnx"))
        dec = sorted(model_dir.glob("*decoder.int8.onnx")) or sorted(model_dir.glob("*decoder.onnx"))
        tok = sorted(model_dir.glob("*tokens.txt"))
        if not (enc and dec and tok):
            raise AsrUnavailable(f"no Whisper model in {model_dir}")
        self._only = "en" if ".en" in model_dir.name else None
        attention = "attention" in dec[0].name
        self._rec = so.OfflineRecognizer.from_whisper(
            str(enc[0]), str(dec[0]), str(tok[0]), language=self._only or language or "", num_threads=threads,
            provider=provider, enable_segment_timestamps=True, enable_token_timestamps=attention)
        self.name = f"sherpa_onnx:{model_dir.name}"

    def transcribe_chunk(self, samples: np.ndarray, language: str | None) -> ChunkResult:
        st = self._rec.create_stream()
        st.accept_waveform(SR, samples)
        self._rec.decode_stream(st)
        r = st.result
        total = len(samples) / SR
        if len(r.timestamps) == len(r.tokens) and r.tokens:
            phrases = [RawPhrase(tokens_to_words(r.tokens, r.timestamps, r.durations, r.ys_log_probs))]
        else:
            phrases = [RawPhrase(spread_words(t, min(s, total), min(s + d, total))) for t, s, d in
                       zip(r.segment_texts, r.segment_timestamps, r.segment_durations, strict=False)]
            if not phrases and r.text.strip():
                phrases = [RawPhrase(spread_words(r.text, 0, total))]
        return ChunkResult([p for p in phrases if p.words], self._only or r.lang.strip("<|>") or language)


class FasterWhisper:
    """CTranslate2 Whisper. The production engine on the RTX 5090."""
    chunk_s = 300.0

    def __init__(self, model: str = "large-v3-turbo", device: str = "auto", compute_type: str = "default",
                 threads: int = 2, beam_size: int = 5, factory: Callable[..., Any] | None = None):
        if factory is None:
            try:
                from faster_whisper import WhisperModel as factory  # type: ignore[no-redef]
            except ImportError as e:
                raise AsrUnavailable("faster-whisper is not installed (extra: asr)") from e
        self._model = factory(model, device=device, compute_type=compute_type, cpu_threads=threads)
        self._beam = beam_size
        self.name = f"faster_whisper:{Path(model).name}"

    def transcribe_chunk(self, samples: np.ndarray, language: str | None) -> ChunkResult:
        segments, info = self._model.transcribe(
            samples, language=language, beam_size=self._beam, word_timestamps=True, vad_filter=False,
            condition_on_previous_text=False,             # stops one bad phrase from seeding the next
            hallucination_silence_threshold=2.0)
        phrases = [RawPhrase([RawWord(w.word.strip(), float(w.start), float(w.end), float(w.probability))
                              for w in s.words or [] if w.word.strip()],
                             s.no_speech_prob, s.avg_logprob, s.compression_ratio) for s in segments]
        return ChunkResult([p for p in phrases if p.words], info.language)


class WhisperCpp:
    """The whisper.cpp command line tool. Loads its model on each call, so chunks are long."""
    chunk_s = 600.0

    def __init__(self, model: Path, binary: str | None = None, threads: int = 2):
        self._bin = binary or os.environ.get("CLIPFACTORY_WHISPER_CPP") or shutil.which("whisper-cli") or ""
        if not self._bin:
            raise AsrUnavailable("whisper-cli not found on PATH")
        if not model.is_file():
            raise AsrUnavailable(f"whisper.cpp model not found: {model}")
        self._model, self._threads = model, threads
        self.name = f"whisper_cpp:{model.name}"

    def transcribe_chunk(self, samples: np.ndarray, language: str | None) -> ChunkResult:
        with tempfile.TemporaryDirectory(prefix="cf-wcpp-") as d:
            wav = Path(d) / "a.wav"
            write_wav(wav, samples)
            ff.run_cmd([self._bin, "-m", str(self._model), "-f", str(wav), "-ojf", "-of", str(Path(d) / "out"),
                        "-l", language or "auto", "-t", str(self._threads), "-np"],
                       timeout=60 + 20 * len(samples) / SR, what="whisper.cpp")
            data = json.loads((Path(d) / "out.json").read_text("utf-8", "replace"))
        return parse_whisper_cpp(data)


def parse_whisper_cpp(data: Mapping[str, Any]) -> ChunkResult:
    phrases = []
    for seg in data.get("transcription", []):
        toks = [t for t in seg.get("tokens", []) if not re.fullmatch(r"\s*(\[_.*\]|<\|.*\|>)\s*", t["text"])]
        if toks:
            # t_dtw is in 10 ms units and is -1 when the build or model has no DTW heads.
            starts = [t["t_dtw"] / 100 if t.get("t_dtw", -1) >= 0 else t["offsets"]["from"] / 1000 for t in toks]
            ends = [t["offsets"]["to"] / 1000 for t in toks]
            words = tokens_to_words([t["text"] for t in toks], starts, [max(0.02, e - s) for s, e in zip(starts, ends, strict=True)],
                                    [math.log(max(t.get("p", 1.0), 1e-6)) for t in toks])
            if not all(t.get("t_dtw", -1) >= 0 for t in toks):   # without DTW whisper.cpp estimates token times
                for w in words:
                    w.timing = "interpolated"
        else:
            words = spread_words(seg.get("text", ""), seg["offsets"]["from"] / 1000, seg["offsets"]["to"] / 1000)
        if words:
            phrases.append(RawPhrase(words))
    return ChunkResult(phrases, data.get("result", {}).get("language"))


def write_wav(path: Path, samples: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())


def _sherpa() -> Any:
    try:
        import sherpa_onnx
    except ImportError as e:
        raise AsrUnavailable("sherpa-onnx is not installed (extra: asr-onnx)") from e
    return sherpa_onnx


def _cuda_ready() -> bool:
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:                                     # a broken driver must not stop the CPU route
        return False


def make_transcriber(cfg: AsrConfig) -> Transcriber:
    """Pick the engine. ``auto`` takes faster-whisper on CUDA, then sherpa-onnx, then what is installed."""
    engine = cfg.engine
    have_fw = importlib.util.find_spec("faster_whisper") is not None
    if engine == "auto":
        if have_fw and _cuda_ready():
            engine = "faster_whisper"
        elif importlib.util.find_spec("sherpa_onnx") and (cfg.models_dir / PARAKEET).is_dir() \
                and cfg.language in (None, "en"):
            engine = "sherpa_onnx"
        elif have_fw:
            engine = "faster_whisper"
        else:
            raise AsrUnavailable("no speech engine is ready: install faster-whisper, or run scripts/fetch_models.py")
        if cfg.model and engine == "sherpa_onnx" and not _model_dir(cfg).is_dir():
            raise AsrUnavailable(f"model {cfg.model} is not available to {engine}")
    if engine == "faster_whisper":
        return FasterWhisper(cfg.model or "large-v3-turbo", cfg.device, cfg.compute_type, cfg.threads, cfg.beam_size)
    if engine == "sherpa_onnx":
        d = _model_dir(cfg)
        if not d.is_dir():
            raise AsrUnavailable(f"model folder missing: {d}; run scripts/fetch_models.py")
        provider = cfg.device if cfg.device != "auto" else "cpu"
        if "whisper" in d.name:
            return SherpaWhisper(d, cfg.threads, provider, cfg.language)
        return SherpaTransducer(d, cfg.threads, provider)
    if engine == "whisper_cpp":
        m = Path(cfg.model or cfg.models_dir / "ggml-large-v3-turbo.bin")
        return WhisperCpp(m if m.is_absolute() or m.is_file() else cfg.models_dir / m, threads=cfg.threads)
    raise AsrUnavailable(f"unknown speech engine: {engine}")


def _model_dir(cfg: AsrConfig) -> Path:
    m = Path(cfg.model or PARAKEET)
    return m if m.is_dir() else cfg.models_dir / m


# ---------------------------------------------------------------- finding speech and planning chunks
def speech_spans(pcm: Pcm, models_dir: Path, *, threshold: float = 0.4) -> list[tuple[float, float]]:
    """Speech from Silero VAD; without its model, everything that is not near-silence."""
    model = models_dir / SILERO
    if model.is_file() and importlib.util.find_spec("sherpa_onnx"):
        so = _sherpa()
        cfg = so.VadModelConfig(
            silero_vad=so.SileroVadModelConfig(model=str(model), threshold=threshold, min_silence_duration=0.25,
                                               min_speech_duration=0.1, window_size=512, max_speech_duration=25),
            sample_rate=SR, num_threads=1)
        vad = so.VoiceActivityDetector(cfg, buffer_size_in_seconds=300)
        out: list[tuple[float, float]] = []

        def drain() -> None:
            while not vad.empty():
                s = vad.front
                out.append((s.start / SR, (s.start + len(s.samples)) / SR))
                vad.pop()

        for _, block in pcm.blocks(60.0):
            # One window at a time: larger writes make sherpa-onnx 2.0 merge all speech into one span.
            for i in range(0, len(block), 512):
                vad.accept_waveform(block[i:i + 512])
                if not vad.empty():
                    drain()
        vad.flush()
        drain()
        return out
    log.warning("Silero VAD model missing; using an energy gate, which also passes music and noise")
    from .audio import features
    from .silence import runs, threshold_db
    f = features(pcm)
    loud = f.rms_db >= threshold_db(f.rms_db)
    for a, b in runs(~loud):
        if b - a < 13:                                    # 0.25 s
            loud[a:b] = True
    return [(a * 0.02, b * 0.02) for a, b in runs(loud) if b - a >= 5]


def plan_chunks(speech: Sequence[tuple[float, float]], max_s: float, *, pad_s: float = 0.25,
                total_s: float | None = None) -> list[tuple[float, float]]:
    """Group speech into chunks of at most ``max_s``, cut in the longest pause near the limit."""
    end_limit = total_s if total_s is not None else (speech[-1][1] + pad_s if speech else 0)
    pieces: list[tuple[float, float]] = []
    for a, b in speech:                                   # a span longer than a chunk has no pause to use
        n = max(1, math.ceil((b - a) / (max_s - 2 * pad_s)))
        pieces += [(a + (b - a) * i / n, a + (b - a) * (i + 1) / n) for i in range(n)]
    chunks: list[tuple[float, float]] = []
    i = 0
    while i < len(pieces):
        j = i
        while j + 1 < len(pieces) and pieces[j + 1][1] - pieces[i][0] <= max_s - 2 * pad_s \
                and pieces[j + 1][0] - pieces[j][1] < 8.0:
            j += 1
        full = j + 1 < len(pieces) and pieces[j + 1][0] - pieces[j][1] < 8.0
        if full and j > i:                                # look back for a better place to stop
            options = [k for k in range(i, j + 1) if pieces[k][1] - pieces[i][0] >= 0.5 * max_s] or [j]
            j = max(options, key=lambda k: (round(min(1.5, pieces[k + 1][0] - pieces[k][1]), 1), k))
        a, b = pieces[i][0], pieces[j][1]
        left = pieces[i - 1][1] if i else 0.0
        right = pieces[j + 1][0] if j + 1 < len(pieces) else end_limit
        chunks.append((round(max(a - pad_s, (left + a) / 2, 0.0), 3), round(min(b + pad_s, (b + right) / 2, end_limit), 3)))
        i = j + 1
    return chunks


# ---------------------------------------------------------------- guards against invented text
PHANTOMS = re.compile(
    r"^(thanks? (you )?(so much )?for (watching|listening)|please subscribe|(like|subscribe) (and|to)|"
    r"subtitles? by|transcri(bed|ption) by|see you (in the )?next|amara\.org|www\.)", re.I)


def _norm(w: str) -> str:
    return re.sub(r"[^\w']", "", w).lower()


def collapse_loops(words: list[RawWord]) -> tuple[list[RawWord], list[RawWord]]:
    """Keep one copy of a phrase the decoder got stuck on. Real emphasis ("no, no, no") survives."""
    keep, cut, i = [], [], 0
    keys = [_norm(w.text) for w in words]
    while i < len(words):
        best = (0, 0)
        for n in range(1, 13):
            reps = 1
            while keys[i + reps * n: i + (reps + 1) * n] == keys[i: i + n] and i + (reps + 1) * n <= len(words):
                reps += 1
            if reps >= (7 if n == 1 else 5 if n == 2 else 4) and reps * n > best[0] * best[1]:
                best = (n, reps)
        n, reps = best
        if n:
            keep += words[i:i + n]
            cut += words[i + n: i + n * reps]
            i += n * reps
        else:
            keep.append(words[i])
            i += 1
    return keep, cut


def guard(phrases: Iterable[RawPhrase], speech: Sequence[tuple[float, float]], *,
          drop_below_prob: float = 0.25) -> tuple[list[RawWord], list[dict[str, Any]]]:
    """Split engine output into words to keep and phrases dropped, each with its reason.

    ``speech`` is on the same clock as the words. One weak signal alone never drops text.
    """
    kept: list[RawWord] = []
    dropped: list[dict[str, Any]] = []

    def drop(ws: list[RawWord], why: str) -> None:
        if ws:
            dropped.append({"reason": why, "start": round(ws[0].start, 2), "end": round(ws[-1].end, 2),
                            "text": " ".join(w.text for w in ws)})

    for p in phrases:
        ws, looped = collapse_loops(p.words)
        drop(looped, "repeated phrase")
        if not ws:
            continue
        a, b = ws[0].start, max(ws[-1].end, ws[0].start + 0.05)
        covered = sum(max(0.0, min(b, e) - max(a, s)) for s, e in speech) / (b - a)
        probs = [w.prob for w in ws if w.prob is not None]
        mean = sum(probs) / len(probs) if probs else None
        text = " ".join(w.text for w in ws)
        rate = len(ws) / (b - a)
        why = None
        if covered < 0.05:
            why = "no speech there"
        elif (p.no_speech_prob or 0) > 0.6 and (p.avg_logprob if p.avg_logprob is not None else 0) < -1.0:
            why = "engine reports no speech"
        elif mean is not None and mean < drop_below_prob:
            why = "low probability"
        elif (p.compression_ratio or 0) > 2.4 and (mean if mean is not None else 1) < 0.6:
            why = "repetitive and uncertain"
        elif PHANTOMS.search(text) and len(ws) < 12 and (covered < 0.5 or (mean or 1) < 0.5):
            why = "stock phrase over weak speech"
        elif len(ws) >= 6 and rate > 9:
            why = "impossibly fast"
        if why:
            drop(ws, why)
        else:
            kept += ws
    return kept, dropped


# ---------------------------------------------------------------- word times
PULLBACK_DB = 32.0


def refine_times(words: list[RawWord], samples: np.ndarray, offset_s: float = 0.0) -> None:
    """Move word edges beside a pause to where the sound starts and stops. Edits in place.

    Engines quantise to 40-80 ms and tend to start the first word after a pause early. Edges between
    joined words are left alone: energy says nothing about them.
    """
    hop = SR // 100
    n = len(samples) // hop
    if not words or n < 10:
        return
    db = 10 * np.log10(np.mean(samples[: n * hop].reshape(n, hop) ** 2, axis=1) + 1e-9)
    floor, top = np.percentile(db, [5, 95])
    if top - floor < 15:                                  # music or noise under the voice
        return
    loud = db > floor + 0.30 * (top - floor)
    # Over audible noise a word's tail sinks out of sight before it ends, so trust the engine's end more.
    back = 25 if top - floor > PULLBACK_DB else 6
    for a, b in _short_runs(~loud, 3):                    # a stop consonant's closure is not a pause
        loud[a:b] = True
    for i, w in enumerate(words):
        first = max(0, math.ceil((words[i - 1].end - offset_s) * 100)) if i else 0
        last = min(n, math.floor((words[i + 1].start - offset_s) * 100)) if i + 1 < len(words) else n
        s, e = round((w.start - offset_s) * 100), round((w.end - offset_s) * 100)
        if not 0 <= s < e <= n:
            continue
        if not loud[s]:                                   # starts in silence: move up to the sound
            up = np.flatnonzero(loud[s:min(s + 25, e - 3)])
            new_s = s + int(up[0]) if len(up) else s
        else:                                             # starts inside the sound: back to its edge
            down = np.flatnonzero(~loud[max(first, s - 15):s])
            new_s = max(first, s - 15) + int(down[-1]) + 1 if len(down) else s
        if not loud[e - 1]:
            low = max(new_s + 5, e - back)
            down = np.flatnonzero(loud[low:e])
            new_e = low + int(down[-1]) + 1 if len(down) else (low if back < 25 else e)
        else:
            up = np.flatnonzero(~loud[e:min(last, e + 20)])
            new_e = e + int(up[0]) if len(up) else e
        if new_s != s:
            w.start = offset_s + new_s / 100
        if new_e != e and new_e > new_s:
            w.end = offset_s + new_e / 100


def _short_runs(mask: np.ndarray, longest: int) -> list[tuple[int, int]]:
    from .silence import runs
    return [(a, b) for a, b in runs(mask) if b - a <= longest and a > 0 and b < len(mask)]


def tidy(words: list[RawWord], total_s: float | None = None) -> list[RawWord]:
    """Ordered, non-overlapping, never empty; the invariants captions and cuts rely on."""
    words = sorted((w for w in words if w.text.strip()), key=lambda w: (w.start, w.end))
    limit = total_s if total_s is not None else float("inf")
    for i, w in enumerate(words):
        w.start = max(0.0, min(w.start, limit), words[i - 1].end if i else 0.0)
        w.end = max(w.start + 0.03, min(w.end, w.start + 3.0))
        if i + 1 < len(words) and words[i + 1].start < w.end:
            w.end = max(w.start + 0.03, words[i + 1].start)
    return words


def _ends_sentence(word: str) -> bool:
    return bool(re.search(r"[.!?\u3002\uff01\uff1f][\"')\]\u201d]*$", word)) and not re.search(r"\b(mr|mrs|ms|dr|st|vs|e\.g|i\.e)\.$", word, re.I)


def build_segments(words: Sequence[RawWord], *, max_s: float = 15.0, gap_s: float = 0.9) -> list[Segment]:
    """Sentences, broken early at a speaker change or a long pause."""
    out: list[Segment] = []
    run: list[RawWord] = []
    sentence = 0

    def flush() -> None:
        nonlocal sentence
        if run:
            if out and out[-1].speaker != run[0].speaker and not out[-1].ends_sentence:
                sentence += 1                            # nobody finishes the other person's sentence
            ends = _ends_sentence(run[-1].text)
            out.append(Segment(id=len(out), start=round(run[0].start, 3), end=round(run[-1].end, 3),
                               text=" ".join(w.text for w in run), speaker=run[0].speaker, sentence_id=sentence, ends_sentence=ends,
                               words=[Word(text=w.text, start=round(w.start, 3), end=round(w.end, 3), prob=w.prob,
                                           speaker=w.speaker, timing=w.timing) for w in run]))
            sentence += ends
            run.clear()

    for w in words:
        if run:
            last = run[-1]
            length = last.end - run[0].start
            if _ends_sentence(last.text) or w.start - last.end > gap_s or w.speaker != last.speaker or length > max_s \
                    or (length > 0.6 * max_s and last.text[-1] in ",;:"):
                flush()
        run.append(w)
    flush()
    return out


# ---------------------------------------------------------------- sidecar files
_CUE = re.compile(r"((?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})\s*-->\s*((?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})")


def _stamp(t: str) -> float:
    secs = 0.0
    for part in t.replace(",", ".").split(":"):
        secs = secs * 60 + float(part)
    return secs


def parse_subtitles(text: str) -> list[RawWord]:
    """SRT or WebVTT, with ``<v Name>`` voices and ``<00:00:01.000>`` word stamps when present."""
    words: list[RawWord] = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")):
        lines = block.strip().split("\n")
        at = next((i for i, ln in enumerate(lines) if _CUE.search(ln)), None)
        if at is None:
            continue
        m = _CUE.search(lines[at])
        start, end = _stamp(m[1]), _stamp(m[2])           # type: ignore[index]
        body = " ".join(lines[at + 1:])
        voice = re.search(r"<v(?:\.[^ >]*)?\s+([^>]+)>", body)
        speaker = html.unescape(voice[1]).strip() if voice else None
        body = re.sub(r"</?(?!\d)[^>]*>|\{\\[^}]*\}", "", body)
        if end <= start:
            continue
        parts = re.split(r"<((?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})>", body)
        times = [start, *(_stamp(t) for t in parts[1::2]), end]
        for i, piece in enumerate(parts[0::2]):
            new = spread_words(html.unescape(piece), times[i], max(times[i], times[i + 1]))
            for w in new:
                w.speaker = speaker
                w.timing = "aligned" if len(new) == 1 and len(parts) > 1 else "interpolated"   # a stamp on every word
            words += new
    return words


def parse_json_words(data: Any) -> tuple[list[RawWord], str | None]:
    """Our own Transcript, or the segments/words shape Whisper, faster-whisper and WhisperX write."""
    if not isinstance(data, Mapping):
        data = {"segments": data}
    words: list[RawWord] = []
    for seg in data.get("segments") or [{"words": data.get("words", [])}]:
        listed = seg.get("words") or []
        timed = [w for w in listed if w.get("start") is not None and w.get("end") is not None]
        if timed and len(timed) == len(listed):
            words += [RawWord(str(w.get("text", w.get("word", ""))).strip(), float(w["start"]), float(w["end"]),
                              next((float(w[k]) for k in ("prob", "probability", "score") if w.get(k) is not None), None),
                              w.get("speaker") or seg.get("speaker"), w.get("timing") or "aligned") for w in timed]
        elif seg.get("text") and seg.get("start") is not None:
            new = spread_words(seg["text"], float(seg["start"]), float(seg["end"]))
            for w in new:
                w.speaker = seg.get("speaker")
            words += new
    return words, data.get("language")


def load_sidecar(path: Path) -> tuple[list[RawWord], str | None]:
    if not path.is_file():
        raise ff.MediaNotFound(f"sidecar transcript not found: {path}")
    text = path.read_text("utf-8-sig", "replace")
    try:
        words, lang = parse_json_words(json.loads(text)) if path.suffix.lower() == ".json" else (parse_subtitles(text), None)
    except (json.JSONDecodeError, KeyError, TypeError, ValueError, AttributeError) as e:
        raise ff.CorruptMedia(f"cannot read transcript {path.name}: {e}") from e
    if not words:
        raise ff.CorruptMedia(f"no timed text in {path.name}")
    return words, lang


# ---------------------------------------------------------------- the stage
@dataclass
class AsrReport:
    """How the run went. ``dropped`` is also on the Transcript."""
    engine: str
    audio_s: float
    speech_s: float
    chunks: int
    chunks_reused: int
    wall_s: float
    dropped: list[dict[str, Any]]


def _save(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.part")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, path)


def unheard(phrases: Sequence[RawPhrase], speech: Sequence[tuple[float, float]], total_s: float,
            min_s: float = 1.0) -> list[tuple[float, float]]:
    """Gaps between words that hold at least ``min_s`` of detected speech. Times are chunk-relative."""
    ws = sorted((w.start, w.end) for p in phrases for w in p.words)
    out, at = [], 0.0
    for a, b in [*ws, (total_s, total_s)]:
        inside = [(max(at, s), min(a, e)) for s, e in speech if min(a, e) > max(at, s)]
        if sum(e - s for s, e in inside) >= min_s:
            out.append((max(0.0, inside[0][0] - 0.15), min(total_s, inside[-1][1] + 0.15)))
        at = max(at, b)
    return out


def transcribe_words(pcm: Pcm, engine: Transcriber, cfg: AsrConfig, cache: Path,
                     on_progress: Callable[[float], None] | None = None) -> tuple[list[RawWord], str | None, AsrReport]:
    t0 = time.monotonic()
    spans_file = cache / ("speech_silero.json" if (cfg.models_dir / SILERO).is_file() else "speech_energy.json")
    if spans_file.is_file():
        speech = [tuple(s) for s in json.loads(spans_file.read_text())]
    else:
        speech = speech_spans(pcm, cfg.models_dir)
        _save(spans_file, speech)
    chunks = plan_chunks(speech, cfg.chunk_s or engine.chunk_s, total_s=pcm.duration_s)
    tag = hashlib.sha256(f"{engine.name}|{cfg.beam_size}|{cfg.compute_type}|{cfg.language}|v5".encode()).hexdigest()[:12]
    words: list[RawWord] = []
    dropped: list[dict[str, Any]] = []
    language, reused = cfg.language, 0
    for i, (a, b) in enumerate(chunks):
        file = cache / tag / f"{a:.3f}-{b:.3f}.json"
        samples = pcm.read(a, b)
        raw = None
        if file.is_file():
            try:
                d = json.loads(file.read_text())
                raw = ChunkResult([RawPhrase([RawWord(**w) for w in p.pop("words")], **p) for p in d["phrases"]], d["language"])
                reused += 1
            except (json.JSONDecodeError, KeyError, TypeError):
                log.warning("unreadable chunk cache %s; transcribing it again", file.name)
        if raw is None:
            raw = engine.transcribe_chunk(samples, language)
            # Engines sometimes skip a whole phrase. Offer each skipped stretch once more, on its own.
            for s, e in unheard(raw.phrases, [(x - a, y - a) for x, y in speech if y > a and x < b], b - a)[:4]:
                again = engine.transcribe_chunk(samples[int(s * SR):int(e * SR)], language or raw.language)
                for w in (w for p in again.phrases for w in p.words):
                    w.start, w.end = w.start + s, min(e, w.end + s)
                raw.phrases += again.phrases
            _save(file, asdict(raw))
        language = language or raw.language               # settle it once, or chunks disagree
        for p in raw.phrases:
            for w in p.words:
                w.start, w.end = a + w.start, min(b, a + w.end)
        kept, bad = guard(raw.phrases, speech, drop_below_prob=cfg.drop_below_prob)
        if cfg.refine_times:
            refine_times(kept, samples, a)
        words += kept
        dropped += bad
        if on_progress:
            on_progress((i + 1) / len(chunks))
    for d in dropped:
        log.info("dropped %.1f-%.1f (%s): %s", d["start"], d["end"], d["reason"], d["text"][:80])
    report = AsrReport(engine.name, pcm.duration_s, sum(b - a for a, b in speech), len(chunks), reused,
                       time.monotonic() - t0, dropped)
    return tidy(words, pcm.duration_s), language, report


def transcribe_detailed(source: Source, cfg: Any = None, *, engine: Transcriber | None = None,
                        on_progress: Callable[[float], None] | None = None) -> tuple[Transcript, AsrReport]:
    c: AsrConfig = load_section(cfg, "asr", AsrConfig)
    pcm: Pcm | None = None
    if engine is None and (c.engine == "sidecar" or c.sidecar):
        t0 = time.monotonic()
        path = c.sidecar or next((p for ext in (".json", ".vtt", ".srt")
                                  if (p := Path(source.path).with_suffix(ext)).is_file()), None)
        if path is None:
            raise ff.MediaNotFound(f"no .json, .vtt or .srt beside {Path(source.path).name}")
        words, language = load_sidecar(path)
        words = tidy(words, source.duration_s)
        report = AsrReport(f"sidecar:{path.suffix[1:].lower()}", source.duration_s, 0, 0, 0, time.monotonic() - t0, [])
        language = language or c.language
    else:
        pcm = extract_pcm(source.path, c.work_dir / source.id, threads=c.threads, duration_s=source.duration_s)
        engine = engine or make_transcriber(c)
        words, language, report = transcribe_words(pcm, engine, c, c.work_dir / source.id / "asr", on_progress)
    if c.diarize and words and not any(w.speaker for w in words) and source.has_audio:
        from . import diarize as di
        dc = load_section(cfg if not isinstance(cfg, AsrConfig) else
                          {"threads": c.threads, "models_dir": c.models_dir, "work_dir": c.work_dir}, "diarize", di.DiarizeConfig)
        if di.available(dc):
            pcm = pcm or extract_pcm(source.path, c.work_dir / source.id, threads=c.threads)
            di.assign_speakers(words, di.diarize_cached(pcm, dc, c.work_dir / source.id))
        else:
            log.warning("diarisation models missing; speakers stay unknown")
    segments = build_segments(words)
    speakers = list(dict.fromkeys(w.speaker for w in words if w.speaker))
    return Transcript(source_id=source.id, engine=report.engine, language=language, segments=segments,
                      speakers=speakers, dropped=[DroppedText(**d) for d in report.dropped]), report


def transcribe(source: Source, cfg: Any = None) -> Transcript:
    """The ``transcribe`` stage. ``cfg`` is None, an AsrConfig, or the application config."""
    return transcribe_detailed(source, cfg)[0]
