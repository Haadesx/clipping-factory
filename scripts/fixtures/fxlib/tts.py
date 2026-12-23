"""Kokoro v1.0 speech with the model's own phoneme durations, so word times are known, not estimated.

The model file, voices and US/GB pronunciation lexicons come from the k2-fsa/sherpa-onnx GitHub release
``kokoro-multi-lang-v1_0`` (Apache-2.0). sherpa-onnx's Python API returns only samples, so the same ONNX file is
run through onnxruntime with one extra graph output: the per-token duration tensor (unit: 600 samples = 25 ms).
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import numpy as np

SR = 24000
FRAME = 600                       # samples per duration unit: 25 ms
MODEL_REV = "kokoro-multi-lang-v1_0/raw1"
LEAD = 0.050                       # the waveform runs this far ahead of the duration grid (measured, docs/FIXTURES.md)
DUR_NODE = "/Clip_output_0"
PUNCT = set(";:,.!?—…")
VOWELS = set("AIOQWYaeiouæɑɐɒɔəɚɛɜɪʊʌᵻ")

# Words the release lexicons lack or get wrong in running speech. "a" is listed there as the letter name.
EXTRA = {
    "a": "ɐ", "osk": "ˈɑsk", "brandt": "bɹˈænt", "dez": "dˈɛz", "imogen": "ˈɪməʤən", "ines": "ˈinɛs",
    "tamsin": "tˈæmzɪn", "rafe": "ɹˈAf", "maren": "mˈɛɹən", "joss": "ʤˈɑs", "theo": "θˈiO", "bea": "bˈi",
    "pim": "pˈɪm", "marlow": "mˈɑɹlO", "café": "kæfˈA", "kilometres": "kɪlˈɑməɾəɹz", "towards": "təwˈɔɹdz",
    "calloway": "kˈæləwˌA",
}
LETTERS = {"a": "ˈA", "m": "ˈɛm", "r": "ˈɑɹ", "c": "sˈi", "h": "ˈAʧ"}


def split_words(text: str) -> list[tuple[str, str]]:
    """[(display text with its punctuation, bare word)]"""
    out = []
    for tok in text.replace("’", "'").split():
        for part in re.split(r"(?<=\w)-(?=\w)", tok):
            bare = re.sub(r"[^\w']", "", part).strip("'")
            if bare:
                out.append((part, bare))
    return out


def inflect(w: str, d: dict[str, str]) -> str | None:
    """Plural, possessive and past-tense forms that the release lexicon leaves out."""
    def plural(ph: str) -> str:
        return ph + ("s" if ph[-1] in "ptkfθ" else "ᵻz" if ph[-1] in "szʃʒʧʤ" else "z")

    def past(ph: str) -> str:
        return ph + ("ᵻd" if ph[-1] in "td" else "t" if ph[-1] in "pkfθsʃʧ" else "d")

    if w.endswith("'s") and w[:-2] in d:
        return plural(d[w[:-2]])
    if w.endswith("ies") and w[:-3] + "y" in d:
        return plural(d[w[:-3] + "y"])
    if w.endswith("ied") and w[:-3] + "y" in d:
        return past(d[w[:-3] + "y"])
    if w.endswith("ying") and w[:-3] in d:
        return d[w[:-3]] + "ɪŋ"
    if w.endswith("s") and w[:-1] in d:
        return plural(d[w[:-1]])
    if w.endswith("es") and w[:-2] in d:
        return plural(d[w[:-2]])
    if w.endswith("ed"):
        for base in (w[:-1], w[:-2]):
            if base in d:
                return past(d[base])
    return None


def snap(audio: np.ndarray, times: list[list[float]], stops: list[int]) -> list[list[float]]:
    """Move word edges that border silence onto the audible edge. Edges inside running speech keep the model's time."""
    hop = 120                                                   # 5 ms
    e = np.sqrt((audio[: len(audio) // hop * hop].reshape(-1, hop) ** 2).mean(1))
    loud = e > 0.02 * np.percentile(e, 98)
    f = lambda t: int(np.clip(t * SR / hop, 0, len(e) - 1))  # noqa: E731
    out = [list(t) for t in times]
    mid = [(a + b) / 2 for a, b in times]
    i = np.flatnonzero(loud[: f(mid[0]) + 1])                   # first audible frame, walking back from the word's middle
    j = f(mid[0])
    quiet = 0
    while j > 0 and quiet < 12:                                 # allow short dips such as a stop closure
        quiet = 0 if loud[j] else quiet + 1
        j -= 1
    lead = i[i > j] if len(i) else i
    if len(lead):
        out[0][0] = lead[0] * hop / SR
    for k in stops:                                             # longest silent run between two punctuated words
        a, b = f(mid[k]), f(mid[k + 1])
        best, run = (0, 0), None
        for q in range(a, b + 1):
            if not loud[q]:
                run = q if run is None else run
                if q + 1 - run > best[1] - best[0]:
                    best = (run, q + 1)
            else:
                run = None
        if best[1] - best[0] >= 12:
            out[k][1], out[k + 1][0] = best[0] * hop / SR, best[1] * hop / SR
    tail = np.flatnonzero(loud[f(mid[-1]):])
    if len(tail):
        out[-1][1] = (f(mid[-1]) + tail[-1] + 1) * hop / SR
    return out


class Kokoro:
    def __init__(self, model_dir: str | Path, cache_dir: str | Path, threads: int = 2):
        self.dir, self.cache, self.threads = Path(model_dir), Path(cache_dir), threads
        self.cache.mkdir(parents=True, exist_ok=True)
        self.tok: dict[str, int] = {}
        for ln in (self.dir / "tokens.txt").read_text(encoding="utf-8").splitlines():
            sym, num = ln.rsplit(" ", 1)
            self.tok[sym or " "] = int(num)
        self.lex = {}
        for acc, fn in (("a", "lexicon-us-en.txt"), ("b", "lexicon-gb-en.txt")):
            d = {}
            for ln in (self.dir / fn).read_text(encoding="utf-8").splitlines():
                w, _, ph = ln.partition(" ")
                d.setdefault(w, ph.replace(" ", ""))
            self.lex[acc] = d
        self._sess = None
        self._voices = None

    # ---- text to phonemes
    def phonemes(self, word: str, accent: str, nxt: str | None, spelled: bool) -> str:
        w = word.lower()
        if spelled and w in LETTERS:
            return LETTERS[w]
        if w == "the":
            return "ði" if nxt and self._starts_vowel(nxt, accent) else "ðə"
        if w == "to":
            return "tu" if nxt is None or self._starts_vowel(nxt, accent) else "tə"
        if w in EXTRA:
            return EXTRA[w]
        for d in (self.lex[accent], self.lex["a"]):
            if w in d:
                return d[w]
        for d in (EXTRA, self.lex[accent], self.lex["a"]):
            got = inflect(w, d)
            if got:
                return got
        raise KeyError(f"no pronunciation for {word!r}")

    def _starts_vowel(self, w: str, accent: str) -> bool:
        ph = EXTRA.get(w.lower()) or self.lex[accent].get(w.lower()) or self.lex["a"].get(w.lower()) or "x"
        return next((c for c in ph if c not in "ˈˌ"), "x") in VOWELS

    def missing(self, text: str, voice: str) -> list[str]:
        bad = []
        for _, w in split_words(text):
            try:
                self.phonemes(w, voice[0], None, False)
            except KeyError:
                bad.append(w)
        return bad

    # ---- synthesis
    def _session(self):
        if self._sess is None:
            import onnxruntime as ort
            patched = self.dir / "model.dur.onnx"
            if not patched.exists():
                import onnx
                m = onnx.load(str(self.dir / "model.onnx"))
                m.graph.output.append(onnx.helper.make_tensor_value_info(DUR_NODE, onnx.TensorProto.FLOAT, None))
                onnx.save(m, str(patched))
            so = ort.SessionOptions()
            so.intra_op_num_threads = self.threads
            self._sess = ort.InferenceSession(str(patched), so, providers=["CPUExecutionProvider"])
            meta = self._sess.get_modelmeta().custom_metadata_map
            self._voices = {k: int(v) for k, v in (p.split("->") for p in meta["speaker2id"].split(","))}
            self._styles = np.fromfile(self.dir / "voices.bin", dtype=np.float32).reshape(-1, 510, 1, 256)
        return self._sess

    def say(self, text: str, voice: str, speed: float) -> tuple[np.ndarray, list[tuple[str, float, float]]]:
        """Audio at 24 kHz and [(word, start, end)], with t=0 at the first audible sample."""
        chunks, cur = [], []
        for sent in re.findall(r"[^.!?]+[.!?]*\s*", text):
            if cur and sum(map(len, cur)) + len(sent) > 260:
                chunks.append("".join(cur))
                cur = []
            cur.append(sent)
        chunks.append("".join(cur))
        parts, words, at = [], [], 0.0
        for ch in chunks:
            a, w = self._chunk(ch.strip(), voice, speed)
            if parts:
                gap = np.zeros(int(0.22 * SR), np.float32)
                parts.append(gap)
                at += len(gap) / SR
            words += [(t, s + at, e + at) for t, s, e in w]
            parts.append(a)
            at += len(a) / SR
        return np.concatenate(parts), words

    def _chunk(self, text: str, voice: str, speed: float):
        ws = split_words(text)
        spelled = bool(re.search(r"\b[A-Z], [A-Z], [A-Z]\b", text))
        ids, spans = [0], []
        for i, (disp, bare) in enumerate(ws):
            nxt = ws[i + 1][1] if i + 1 < len(ws) else None
            sp = spelled and len(bare) == 1 and bare.isupper() and bare != "I"
            ph = self.phonemes(bare, voice[0], nxt, sp)
            a = len(ids)
            ids += [self.tok[c] for c in ph if c in self.tok]
            spans.append((disp, a, len(ids)))
            tail = re.search(r"[;:,.!?—…]+$", disp)
            if tail:
                ids.append(self.tok[tail[0][-1]])
            if nxt:
                ids.append(self.tok[" "])
        ids.append(0)
        if len(ids) > 505:
            raise ValueError(f"chunk too long: {len(ids)} tokens")
        audio, dur = self._infer(ids, voice, speed)
        edge = np.concatenate([[0], np.cumsum(dur)]) * FRAME / SR - LEAD
        stops = [i for i, (d, _, _) in enumerate(spans[:-1]) if d[-1] in PUNCT]
        times = snap(audio, [[edge[a], edge[b]] for _, a, b in spans], stops)
        t0, t1 = times[0][0], times[-1][1]
        clip = audio[max(0, int(t0 * SR)):int((t1 + 0.08) * SR)].copy()
        n = int(0.03 * SR)
        clip[-n:] *= np.linspace(1, 0, n)
        clip[:72] *= np.linspace(0, 1, 72)
        return clip, [(d, a - t0, b - t0) for (d, _, _), (a, b) in zip(spans, times, strict=True)]

    def _infer(self, ids: list[int], voice: str, speed: float) -> tuple[np.ndarray, np.ndarray]:
        """Raw model output, cached on disk so that placement rules can change without re-synthesis."""
        key = hashlib.sha256(f"{MODEL_REV}|{voice}|{speed:.3f}|{ids}".encode()).hexdigest()[:24]
        fp = self.cache / f"{key}.npz"
        if fp.exists():
            z = np.load(fp, allow_pickle=False)
            return z["audio"].astype(np.float32) / 32767, z["dur"]
        sess = self._session()
        style = self._styles[self._voices[voice], len(ids) - 2]
        out = sess.run(["audio", DUR_NODE], {"tokens": np.array([ids], np.int64), "style": style,
                                             "speed": np.array([speed], np.float32)})
        audio, dur = out[0].ravel(), out[1].ravel()
        assert abs(dur.sum() * FRAME - audio.size) < FRAME, (dur.sum(), audio.size)
        np.savez_compressed(fp, audio=(np.clip(audio, -1, 1) * 32767).astype(np.int16), dur=dur)
        return audio, dur
