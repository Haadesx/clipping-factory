#!/usr/bin/env python3
"""Does OpenCV YuNet find the drawn people? Samples frames and compares with the faces known to be in shot.

    python scripts/fixtures/check_faces.py --yunet face_detection_yunet_2023mar.onnx [--media DIR] [--every 7.3]
"""
from __future__ import annotations

import argparse
from pathlib import Path

import cv2
from loader import MEDIA_DIR, load_all


def expected(t, sec: float) -> list[tuple[str, tuple[float, float]]]:
    """(who, approximate face centre as a fraction of the frame)."""
    lay, on = t.raw["layout"], [s["id"] for s in t.raw["speakers"] if s["on_camera"]]
    now = [c for c in t.scene_cuts if c["t"] <= sec]
    if lay["kind"].startswith("two_shot"):
        shot = next((c["to"] for c in reversed(now)), "wide")
        return [(k, (b[0] + b[2] / 2, b[1] + b[3] / 2)) for k, b in lay["shots"][shot].items()]
    if lay["kind"] == "slides_with_inset":
        shot = next((c["to"] for c in reversed(now)), "speaker_full")
        if shot == "speaker_full":
            return [(on[0], (0.5, 0.42))]
        extra = [("photo_on_slide", (0.2, 0.28))] if shot == "slide_9" else []
    else:
        extra = []
    b = lay["speaker_box"]
    return [(on[0], (b[0] + b[2] / 2, b[1] + b[3] * 0.47)), *extra]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--yunet", required=True)
    ap.add_argument("--media", type=Path, default=MEDIA_DIR)
    ap.add_argument("--every", type=float, default=7.3)
    ap.add_argument("--score", type=float, default=0.6)
    a = ap.parse_args()
    det = cv2.FaceDetectorYN.create(a.yunet, "", (960, 540), a.score)
    for t in load_all():
        cap = cv2.VideoCapture(str(t.media_path(a.media)))
        want, hit, extra, conf = {}, {}, 0, []
        sec, frames = 2.0, 0
        while sec < t.duration_s - 1:
            cap.set(cv2.CAP_PROP_POS_MSEC, sec * 1000)
            ok, f = cap.read()
            if not ok:
                break
            frames += 1
            faces = det.detect(cv2.resize(f, (960, 540), interpolation=cv2.INTER_AREA))[1]
            boxes = [] if faces is None else [((x[0] + x[2] / 2) / 960, (x[1] + x[3] / 2) / 540, float(x[-1])) for x in faces]
            for who, (cx, cy) in expected(t, sec):
                want[who] = want.get(who, 0) + 1
                near = [b for b in boxes if abs(b[0] - cx) < 0.09 and abs(b[1] - cy) < 0.17]
                if near:
                    hit[who] = hit.get(who, 0) + 1
                    conf.append(max(b[2] for b in near))
                    boxes.remove(max(near, key=lambda b: b[2]))
            extra += len(boxes)
            sec += a.every
        rate = ", ".join(f"{w} {hit.get(w, 0)}/{n}" for w, n in want.items())
        print(f"{t.id}: {frames} frames; {rate}; false faces {extra}; mean score {sum(conf) / max(1, len(conf)):.2f}")


if __name__ == "__main__":
    main()
