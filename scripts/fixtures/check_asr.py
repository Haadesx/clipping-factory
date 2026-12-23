#!/usr/bin/env python3
"""Independent check of the truth: recognise the audio with a sherpa-onnx NeMo transducer and compare words and times.

    python scripts/fixtures/check_asr.py --model DIR/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8 [id ...]
Numbers written as digits by the recogniser count as misses, so "matched" is a floor.
"""
from __future__ import annotations

import argparse
import difflib
import re
import wave
from pathlib import Path

import numpy as np
import sherpa_onnx
from loader import MEDIA_DIR, load_all
from scipy.signal import resample_poly

STEP = 24                                                       # seconds per decode


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--media", type=Path, default=MEDIA_DIR)
    a = ap.parse_args()
    f = lambda n: str(a.model / n)  # noqa: E731
    rec = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=f("encoder.int8.onnx"), decoder=f("decoder.int8.onnx"), joiner=f("joiner.int8.onnx"), tokens=f("tokens.txt"),
        model_type="nemo_transducer", num_threads=2)

    def norm(w: str) -> str:
        return re.sub(r"[^a-z']", "", w.lower())

    for t in load_all():
        if a.ids and t.id not in a.ids:
            continue
        with wave.open(str(t.media_path(a.media).with_suffix(".wav"))) as w:
            x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768
        x = resample_poly(x, 2, 3).astype(np.float32)
        heard: list[list] = []
        for s0 in range(0, int(t.duration_s), STEP):
            st = rec.create_stream()
            st.accept_waveform(16000, x[s0 * 16000:(s0 + STEP) * 16000])
            rec.decode_stream(st)
            first = True
            for tok, ts in zip(st.result.tokens, st.result.timestamps, strict=True):
                if tok.startswith(" ") or first:
                    heard.append([tok.strip(), s0 + ts])
                else:
                    heard[-1][0] += tok
                first = False
        ref = sorted(t.words, key=lambda q: q[1])
        m = difflib.SequenceMatcher(None, [norm(q[0]) for q in ref], [norm(h[0]) for h in heard], autojunk=False)
        d = np.array([heard[j + k][1] - ref[i + k][1] for i, j, n in m.get_matching_blocks() for k in range(n)]) * 1000
        lo, hi = np.percentile(d, [25, 75])
        print(f"{t.id}: {len(ref)} words, {len(d) / len(ref):.1%} matched, start offset median {np.median(d):+.0f} ms, IQR {lo:+.0f}..{hi:+.0f} ms", flush=True)


if __name__ == "__main__":
    main()
