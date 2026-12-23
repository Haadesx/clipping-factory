"""Self-made footage: drawn hosts, a drawn game and a drawn screen share. No third-party material."""
from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from clipfactory.core.models import (
    Analysis,
    Box,
    Segment,
    SignalSeries,
    Source,
    Track,
    TrackPoint,
    Transcript,
    Word,
)

W, H, FPS, SR = 1920, 1080, 30, 48000
SS = 2


def _host(skin, hair, top, style, mouth: float, blink: bool) -> np.ndarray:
    """A head-and-shoulders figure, 760x1300, drawn at 2x and reduced. Returns premultiplied RGBA float."""
    im = Image.new("RGBA", (760 * SS, 1300 * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    e = lambda x0, y0, x1, y1, c: d.ellipse([v * SS for v in (x0, y0, x1, y1)], fill=c)  # noqa: E731
    dark = tuple(int(v * 0.82) for v in skin)
    if style == "long":
        d.rounded_rectangle([v * SS for v in (212, 150, 548, 640)], 150 * SS, fill=tuple(int(v * 0.85) for v in hair))
    d.rounded_rectangle([v * SS for v in (60, 640, 700, 1600)], 190 * SS, fill=top)
    d.polygon([(v[0] * SS, v[1] * SS) for v in ((300, 640), (460, 640), (380, 740))], fill=tuple(int(v * 0.7) for v in top))
    d.rounded_rectangle([v * SS for v in (322, 520, 438, 690)], 50 * SS, fill=dark)
    e(236, 330, 276, 420, dark)
    e(484, 330, 524, 420, dark)
    e(250, 170, 510, 590, skin)
    if style == "long":
        d.pieslice([v * SS for v in (232, 130, 528, 470)], 180, 360, fill=hair)
        d.polygon([(x * SS, y * SS) for x, y in ((236, 300), (330, 215), (300, 330), (246, 420))], fill=hair)
    else:
        d.pieslice([v * SS for v in (240, 132, 520, 430)], 183, 357, fill=hair)
        d.chord([v * SS for v in (262, 440, 498, 606)], 18, 162, fill=tuple(int(a * 0.55 + b * 0.45) for a, b in zip(hair, skin, strict=True)))
    for x in (316, 444):
        if blink:
            d.arc([v * SS for v in (x - 24, 346, x + 24, 374)], 10, 170, fill=(50, 34, 30), width=5 * SS)
        else:
            e(x - 24, 342, x + 24, 378, (250, 248, 244))
            e(x - 12, 346, x + 12, 374, (52, 38, 32))
            e(x - 2, 350, x + 6, 358, (255, 255, 255))
        d.arc([v * SS for v in (x - 34, 306, x + 34, 350)], 200, 340, fill=hair, width=8 * SS)
    d.arc([v * SS for v in (362, 390, 402, 446)], 20, 160, fill=dark, width=6 * SS)
    o = 6 + 34 * mouth
    d.rounded_rectangle([v * SS for v in (340 - 4 * mouth, 498 - o / 2, 420 + 4 * mouth, 498 + o / 2)], int(o / 2 * SS), fill=(120, 44, 48))
    if mouth > 0.35:
        d.rectangle([v * SS for v in (352, 498 - o / 2 + 2, 408, 498 - o / 2 + 9)], fill=(246, 240, 236))
    d.arc([v * SS for v in (224, 120, 536, 460)], 185, 355, fill=(38, 40, 46), width=16 * SS)
    e(214, 300, 262, 430, (30, 32, 38))
    e(498, 300, 546, 430, (30, 32, 38))
    shade = Image.new("L", im.size, 0)
    ImageDraw.Draw(shade).ellipse([v * SS for v in (420, 120, 900, 1500)], fill=70)
    shade = shade.filter(ImageFilter.GaussianBlur(60 * SS))
    arr = np.asarray(im.resize((760, 1300), Image.LANCZOS)).astype(np.float32) / 255
    sh = np.asarray(shade.resize((760, 1300), Image.LANCZOS)).astype(np.float32)[..., None] / 255
    arr[..., :3] *= (1 - sh) * arr[..., 3:]
    return arr


HOSTS = [((226, 178, 148), (58, 36, 30), (38, 92, 104), "short"), ((168, 112, 82), (28, 22, 24), (176, 74, 52), "long")]


def sprites(k: int) -> list[list[np.ndarray]]:
    return [[_host(*HOSTS[k], m / 4, bool(b)) for m in range(5)] for b in range(2)]


def studio() -> np.ndarray:
    im = Image.new("RGB", (W, H))
    px = np.zeros((H, W, 3), np.float32)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    px[:] = (30, 34, 44)
    for cx, cy, r, c in ((430, 260, 620, (120, 66, 34)), (1500, 300, 640, (26, 74, 92)), (960, 1100, 800, (40, 30, 40))):
        g = np.exp(-(((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * (r * 0.5) ** 2)))[..., None]
        px += g * np.array(c, np.float32)
    im = Image.fromarray(np.clip(px, 0, 255).astype(np.uint8))
    lights = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lights)
    rng = np.random.default_rng(3)
    for _ in range(26):
        x, y, r = rng.uniform(0, W), rng.uniform(0, 420), rng.uniform(8, 34)
        c = [(255, 190, 120), (120, 210, 230), (255, 230, 190)][int(rng.integers(3))]
        d.ellipse([x - r, y - r, x + r, y + r], fill=(*c, 70))
    for x in range(700, 1240, 60):
        d.rectangle([x, 90, x + 40, 560], fill=(16, 18, 24, 140))
    im.paste(lights, (0, 0), lights)
    return np.asarray(im.filter(ImageFilter.GaussianBlur(5))).astype(np.float32) / 255


def _paste(dst: np.ndarray, spr: np.ndarray, x: float, y: float, s: float) -> None:
    w, h = int(760 * s) + 2, int(1300 * s) + 2
    x0, y0 = math.floor(x), math.floor(y)
    m = np.array([[s, 0, x - x0], [0, s, y - y0]], np.float32)
    a = cv2.warpAffine(spr, m, (w, h), flags=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
    sx, sy = max(0, -x0), max(0, -y0)
    ex, ey = min(w, dst.shape[1] - x0), min(h, dst.shape[0] - y0)
    if ex <= sx or ey <= sy:
        return
    a = a[sy:ey, sx:ex]
    r = dst[y0 + sy:y0 + ey, x0 + sx:x0 + ex]
    r *= 1 - a[..., 3:]
    r += a[..., :3]


def face_box(x: float, y: float, s: float, w: int = W, h: int = H) -> Box:
    return Box(x=(x + 250 * s) / w, y=(y + 200 * s) / h, w=260 * s / w, h=390 * s / h)


def _label(fr: np.ndarray, text: str, at: tuple[int, int], c: tuple[float, ...]) -> None:
    """OpenCV 5 only writes text on 8-bit pictures, so draw a mask and blend it."""
    (w, h), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_DUPLEX, 1.4, 3)
    x, y = at[0] - 6, at[1] - h - 8
    m = np.zeros((h + 28, w + 12), np.uint8)
    cv2.putText(m, text, (6, h + 8), cv2.FONT_HERSHEY_DUPLEX, 1.4, 255, 3, cv2.LINE_AA)
    r = fr[y:y + m.shape[0], x:x + m.shape[1]]
    a = m[..., None].astype(np.float32) / 255
    r[:] = r * (1 - a) + np.array(c, np.float32) * a


class Writer:
    def __init__(self, path: Path, wav: Path | None, size=(W, H), fps=FPS, crf=14):
        a = ["-i", str(wav), "-c:a", "aac", "-b:a", "256k"] if wav else []
        self.p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "-", *a,
                                   "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-threads", "2",
                                   "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-shortest", str(path)], stdin=subprocess.PIPE)

    def add(self, f: np.ndarray) -> None:
        img = np.clip(f[..., ::-1] * 255, 0, 255).astype(np.uint8) if f.dtype != np.uint8 else f
        self.p.stdin.write(img.tobytes())

    def close(self) -> None:
        self.p.stdin.close()
        if self.p.wait():
            raise RuntimeError("encode failed")


# ------------------------------------------------------------------ sound and words
def owner_narration(folder: Path, limit_s: float = 60.0) -> tuple[np.ndarray, list[Word]]:
    """The owner's stand-in narration and its word times (read only)."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(folder / "narration.wav"), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, check=True)
    x = np.frombuffer(r.stdout, np.float32).copy()
    words: list[Word] = []
    for sc in json.loads((folder / "clock.json").read_text())["scenes"]:
        ws, base = sc["words"], sc["start"]
        for i, w in enumerate(ws):
            nxt = ws[i + 1]["start"] if i + 1 < len(ws) else sc["end_of_speech"] - (base if sc["end_of_speech"] > sc["dur"] + 0.5 else 0)
            stop = w["text"][-1] in ".,?!:;"
            end = min(nxt - (0.05 if stop else 0.0), w["start"] + 0.12 + 0.085 * len(w["text"]))
            words.append(Word(text=w["text"], start=base + w["start"], end=base + max(end, w["start"] + 0.06)))
    words = [w for w in words if w.end < limit_s]
    return x[:int(limit_s * SR)], words


def dialogue(x: np.ndarray, words: list[Word], pauses: dict[int, float], turns: bool) -> tuple[np.ndarray, list[Word]]:
    """Insert dead air after the given word indexes and give every other sentence to a second, lower voice."""
    out, ws, shift, prev, sp = [], [], 0.0, 0, 0
    low = pitch(x, 0.80) if turns else x
    for i, w in enumerate(words):
        end = words[i + 1].start - 0.02 if i + 1 < len(words) else w.end + 0.6
        a, b = prev, int(end * SR)
        out.append((low if sp else x)[a:b])
        prev = b
        ws.append(w.model_copy(update={"start": w.start + shift, "end": w.end + shift, "speaker": f"S{sp}"}))
        if i in pauses:
            out.append(np.random.default_rng(i).normal(0, 0.0006, int(pauses[i] * SR)).astype(np.float32))
            shift += int(pauses[i] * SR) / SR
        if turns and w.text[-1] in ".?!":
            sp = 1 - sp
    return np.concatenate(out), ws


def pitch(x: np.ndarray, k: float) -> np.ndarray:
    r = subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", "-af", f"rubberband=pitch={k}:pitchq=quality", "-f", "f32le", "-"],
                       input=x.tobytes(), capture_output=True, check=True)
    y = np.frombuffer(r.stdout, np.float32)
    return np.pad(y, (0, max(0, len(x) - len(y))))[:len(x)]


def write_wav(path: Path, x: np.ndarray) -> Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", "-c:a", "pcm_s16le", str(path)], input=x.astype(np.float32).tobytes(), check=True)
    return path


def envelope(x: np.ndarray, n: int, fps: float = FPS) -> np.ndarray:
    hop = SR / fps
    e = np.array([np.sqrt(np.mean(x[int(i * hop):int((i + 1) * hop)] ** 2) + 1e-12) for i in range(n)])
    return np.clip(e / (np.percentile(e, 92) + 1e-6), 0, 1)


def signals(x: np.ndarray, sid: str, tracks: list[Track], cuts: list[float]) -> Analysis:
    hop = 0.05
    n = int(len(x) / SR / hop)
    db = [float(20 * np.log10(np.sqrt(np.mean(x[int(i * hop * SR):int((i + 1) * hop * SR)] ** 2)) + 1e-6)) for i in range(n)]
    quiet, sil, a = [v < -42 for v in db], [], None
    for i, q in enumerate([*quiet, False]):
        if q and a is None:
            a = i
        elif not q and a is not None:
            if (i - a) * hop >= 0.15:
                sil.append((a * hop, i * hop))
            a = None
    return Analysis(source_id=sid, scene_cuts=cuts, tracks=tracks, silences=sil, signals=[SignalSeries(name="loudness", hop_s=hop, values=db)])


def transcript(words: list[Word], sid: str) -> Transcript:
    segs, cur = [], []
    for w in words:
        cur.append(w)
        if w.text[-1] in ".?!":
            segs.append(Segment(id=len(segs), start=cur[0].start, end=cur[-1].end, text=" ".join(c.text for c in cur), speaker=cur[0].speaker, words=cur))
            cur = []
    return Transcript(source_id=sid, engine="fixture", language="en", segments=segs, speakers=sorted({w.speaker for w in words if w.speaker}))


def source(path: Path, dur: float, w: int = W, h: int = H, fps: float = FPS, **kw) -> Source:
    return Source(id=path.stem, path=str(path), title=path.stem, creator_id="self", acquisition_method="self_made", sha256="0" * 64, duration_s=dur, width=w, height=h, fps=fps, **kw)


# ------------------------------------------------------------------ scenes
def podcast(dest: Path, x: np.ndarray, words: list[Word], cut_every: float = 14.0) -> tuple[Source, Analysis, Transcript]:
    """Wide two-shot; every ``cut_every`` seconds it cuts to a close shot of the second host for 5 s."""
    dur = len(x) / SR
    n = int(dur * FPS)
    env, bg = envelope(x, n), studio()
    close_bg = cv2.resize(bg[60:660, 1000:1920 + 146 - 146], (W, H), interpolation=cv2.INTER_CUBIC)
    sp = [sprites(0), sprites(1)]
    wr = Writer(dest, write_wav(dest.with_suffix(".wav"), x))
    pts: dict[int, list[TrackPoint]] = {0: [], 1: [], 2: []}
    cuts: list[float] = []
    was = False
    wi = 0
    for f in range(n):
        t = f / FPS
        while wi + 1 < len(words) and words[wi + 1].start <= t:
            wi += 1
        who = int((words[wi].speaker or "S0")[1])
        close = cut_every > 0 and (t % cut_every) > cut_every - 5
        if close != was:
            cuts.append(round(t, 4))
            was = close
        fr = (close_bg if close else bg).copy()
        for k in (1,) if close else (0, 1):
            talk = env[f] if who == k else 0.0
            blink = (f + 37 * k) % 118 < 4
            sway = 9 * math.sin(t * 0.9 + k * 2) + 4 * math.sin(t * 2.3 + k)
            nod = 6 * math.sin(t * 1.7 + k) + 5 * talk
            s = 1.25 if close else 0.92
            px, py = (540, -30) if close else ((130, 120) if k == 0 else (1110, 120))
            if not close and k == 1 and 8 < t < 12:      # leans in, to give the crop something to follow
                px -= 170 * min(1.0, (t - 8) / 0.8) * (1.0 if t < 11 else 12 - t)
            _paste(fr, sp[k][int(blink)][round(talk * 4)], px + sway * s, py + nod * s, s)
            if f % 5 == 0:
                pts[2 if close else k].append(TrackPoint(t=t, box=face_box(px + sway * s, py + nod * s, s), speaking=float(talk > 0.2)))
        wr.add(fr)
    wr.close()
    tr = [Track(id=i, speaker=f"S{min(i, 1)}", points=p) for i, p in pts.items() if p]
    return source(dest, dur), signals(x, dest.stem, tr, cuts), transcript(words, dest.stem)


def game(dest: Path, x: np.ndarray, words: list[Word]) -> tuple[Source, Analysis, Transcript]:
    """A drawn side-scroller with a facecam in the lower left corner."""
    dur = len(x) / SR
    n = int(dur * FPS)
    env, sp = envelope(x, n), sprites(0)
    yy = np.linspace(0, 1, H, dtype=np.float32)[:, None, None]
    sky = (np.array([0.10, 0.07, 0.24]) * (1 - yy) + np.array([0.86, 0.36, 0.42]) * yy * 0.9).astype(np.float32) * np.ones((H, W, 1), np.float32)
    cv2.circle(sky, (1320, 420), 170, (0.99, 0.80, 0.52), -1, cv2.LINE_AA)
    rng = np.random.default_rng(5)
    layers = []
    for d, (c, base, amp) in enumerate((((0.34, 0.18, 0.42), 560, 150), ((0.20, 0.11, 0.32), 700, 120), ((0.09, 0.07, 0.20), 850, 70))):
        strip = np.zeros((H, W * 2, 4), np.float32)
        xs, top = 0, []
        while xs < W * 2:
            w = int(rng.integers(60, 200))
            h = base - int(rng.integers(0, amp * 2))
            top.append((xs, w, h))
            xs += w
        for x0, w, h in top:
            strip[h:, x0:x0 + w] = (*c, 1)
            if d < 2:
                for wy in range(h + 20, H, 46):
                    for wx in range(x0 + 14, x0 + w - 22, 34):
                        if rng.random() < 0.35:
                            strip[wy:wy + 16, wx:wx + 12, :3] = np.array((1.0, 0.82, 0.5)) * (0.55 + 0.2 * d)
        layers.append(strip)
    cam_bg = cv2.resize(studio(), (520, 292))
    wr = Writer(dest, write_wav(dest.with_suffix(".wav"), x))
    pts = []
    for f in range(n):
        t = f / FPS
        fr = sky.copy()
        for d, st in enumerate(layers):
            off = int(t * (60, 170, 420)[d]) % W
            v = st[:, off:off + W]
            fr = (fr * (1 - v[..., 3:]) + v[..., :3] * v[..., 3:]).astype(np.float32)
        y = int(520 + 120 * math.sin(t * 1.9) + 40 * math.sin(t * 4.1))
        cv2.fillPoly(fr, [np.array([[1010, y], [880, y - 46], [905, y], [880, y + 46]])], (0.75, 0.97, 0.30), cv2.LINE_AA)
        cv2.line(fr, (870, y), (870 - 90 - int(40 * abs(math.sin(t * 30))), y), (1.0, 0.65, 0.25), 14, cv2.LINE_AA)
        for k in range(4):
            ex = int(1900 - (t * 520 + k * 520) % 2200)
            ey = int(420 + 130 * k % 420 + 60 * math.sin(t * 2 + k))
            cv2.circle(fr, (ex, ey), 30, (1.0, 0.30, 0.42), -1, cv2.LINE_AA)
            cv2.circle(fr, (ex, ey), 14, (1.0, 0.85, 0.85), -1, cv2.LINE_AA)
        _label(fr, f"SCORE {int(t * 137):06d}", (1430, 80), (1, 1, 1))
        cam = cam_bg.copy()
        bob = 5 * math.sin(t * 1.4)
        _paste(cam, sp[int(f % 101 < 4)][round(env[f] * 4)], 88 + bob, -2 + 0.5 * bob, 0.42)
        fr[H - 292 - 24:H - 24, 24:544] = cam
        cv2.rectangle(fr, (24, H - 316), (544, H - 24), (0.75, 0.97, 0.30), 4)
        if f % 5 == 0:
            b = face_box(88 + bob, -2 + 0.5 * bob, 0.42, 520, 292)
            pts.append(TrackPoint(t=t, box=Box(x=(24 + b.x * 520) / W, y=(H - 316 + b.y * 292) / H, w=b.w * 520 / W, h=b.h * 292 / H), speaking=float(env[f] > 0.2)))
        wr.add(fr)
    wr.close()
    return source(dest, dur, niche="gaming"), signals(x, dest.stem, [Track(id=0, speaker="S0", points=pts)], []), transcript(words, dest.stem)


def screencast(dest: Path, x: np.ndarray, words: list[Word], with_cam: bool = True) -> tuple[Source, Analysis, Transcript]:
    """A drawn diagram that builds itself: the refrigeration loop, with an optional facecam in the upper right corner."""
    dur = len(x) / SR
    n = int(dur * FPS)
    env, sp = envelope(x, n), sprites(1)
    base = np.full((H, W, 3), (0.945, 0.935, 0.905), np.float32)
    for gx in range(0, W, 48):
        base[:, gx:gx + 1] *= 0.95
    for gy in range(0, H, 48):
        base[gy:gy + 1] *= 0.95
    boxes = [("EVAPORATOR", (180, 420), (0.30, 0.55, 0.80)), ("COMPRESSOR", (760, 700), (0.35, 0.36, 0.42)), ("CONDENSER", (1340, 420), (0.85, 0.40, 0.25)), ("VALVE", (760, 200), (0.80, 0.62, 0.25))]
    mids = [(c[0] + 190, c[1] + 80) for _, c, _ in boxes]
    cam_bg = cv2.resize(studio(), (420, 236))
    wr = Writer(dest, write_wav(dest.with_suffix(".wav"), x))
    pts = []
    for f in range(n):
        t = f / FPS
        fr = base.copy()
        for k in range(4):
            a, b = np.array(mids[k], float), np.array(mids[(k + 1) % 4], float)
            cv2.line(fr, tuple(int(v) for v in a), tuple(int(v) for v in b), (0.55, 0.57, 0.60), 22, cv2.LINE_AA)
            for m in range(5):
                q = a + (b - a) * (((t * 0.35) + m / 5) % 1)
                cv2.circle(fr, tuple(int(v) for v in q), 9, boxes[k][2], -1, cv2.LINE_AA)
        for k, (name, (bx, by), c) in enumerate(boxes):
            on = int(t / 4) % 4 == k
            cv2.rectangle(fr, (bx, by), (bx + 380, by + 160), c if on else tuple(0.55 + 0.4 * v for v in c), -1)
            cv2.rectangle(fr, (bx, by), (bx + 380, by + 160), (0.15, 0.18, 0.22), 5, cv2.LINE_AA)
            sz = cv2.getTextSize(name, cv2.FONT_HERSHEY_DUPLEX, 1.4, 3)[0]
            _label(fr, name, (bx + 190 - sz[0] // 2, by + 95), (1, 1, 1) if on else (0.1, 0.12, 0.15))
        if with_cam:
            cam = cam_bg.copy()
            bob = 4 * math.sin(t * 1.3)
            _paste(cam, sp[int(f % 97 < 4)][round(env[f] * 4)], 72 + bob, -4 + 0.5 * bob, 0.36)
            fr[24:260, W - 444:W - 24] = cam
            if f % 5 == 0:
                b = face_box(72 + bob, -4 + 0.5 * bob, 0.36, 420, 236)
                pts.append(TrackPoint(t=t, box=Box(x=(W - 444 + b.x * 420) / W, y=(24 + b.y * 236) / H, w=b.w * 420 / W, h=b.h * 236 / H), speaking=float(env[f] > 0.2)))
        wr.add(fr)
    wr.close()
    return source(dest, dur, niche="education"), signals(x, dest.stem, [Track(id=0, speaker="S0", points=pts)] if pts else [], []), transcript(words, dest.stem)
