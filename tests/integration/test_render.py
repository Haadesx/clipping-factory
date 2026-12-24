"""Render tests on footage that carries its own truth: every frame shows its number, every beep has a flash."""
from __future__ import annotations

import json
import subprocess
import sys
import threading
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import ImageFont

sys.path.insert(0, str(Path(__file__).parents[1] / "unit" / "editing"))
from build import ana, cand, face, say, tr, used  # noqa: E402

from clipfactory.core.models import Box, CropKey, Cut, EditPlan, LayoutSpan, Overlay, Panel, Source  # noqa: E402
from clipfactory.editing import PlanError, ass, build_plan, fonts, load_profile, load_style, names  # noqa: E402
from clipfactory.editing.compose import Composer, split_planes  # noqa: E402
from clipfactory.editing.framing import crop_at  # noqa: E402
from clipfactory.editing.sheet import contact_sheet  # noqa: E402
from clipfactory.editing.timeline import Timeline  # noqa: E402
from clipfactory.media import encoders  # noqa: E402
from clipfactory.media import render as R

pytestmark = pytest.mark.slow
SR, BITS = 48000, 12
FAST = {"threads": 2, "preset": "ultrafast", "encoder": "libx264"}


def make_source(dest: Path, fps: Fraction, seconds: float, beeps: list[float], size=(640, 360), voice: bool = False, tags=("bt709", "bt709", "bt709")) -> Source:
    """Left third: the frame number as 12 black/white bars. Right third: white on a beep, else mid grey."""
    w, h = size
    n = int(seconds * fps)
    x = np.zeros(int(seconds * SR), np.float32)
    for b in beeps:
        i = int(b * SR)
        t = np.arange(int(0.06 * SR)) / SR
        x[i:i + len(t)] += 0.5 * np.sin(2 * np.pi * 1000 * t).astype(np.float32)
    if voice:
        t = np.arange(len(x)) / SR
        x += (0.08 * np.sin(2 * np.pi * 180 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))).astype(np.float32)
    wav = dest.with_suffix(".f32")
    x.tofile(wav)
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}", "-r", f"{fps.numerator}/{fps.denominator}", "-i", "-",
                          "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", str(wav), "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8", "-pix_fmt", "yuv420p", "-g", "48", "-bf", "2",
                          "-colorspace", tags[0], "-color_primaries", tags[1], "-color_trc", tags[2], "-c:a", "pcm_s16le", str(dest)], stdin=subprocess.PIPE)
    for f in range(n):
        im = np.full((h, w), 110, np.uint8)
        for k in range(BITS):
            im[k * h // BITS:(k + 1) * h // BITS, :w // 3] = 235 if f >> k & 1 else 16
        t = f / float(fps)
        if any(b <= t + 1e-6 < b + 0.1 for b in beeps):
            im[:, 2 * w // 3:] = 235
        p.stdin.write(im.tobytes())
    p.stdin.close()
    assert p.wait() == 0
    return Source(id=dest.stem, path=str(dest), title="t", creator_id="c", acquisition_method="self_made", sha256="0" * 64, duration_s=n / float(fps), width=w, height=h, fps=float(fps))


def wide_plan(src: Source, cuts: list[tuple[int, int]], keys: list[CropKey] | None = None, **kw) -> EditPlan:
    """Whole frame in, whole frame out (16:9), so the bars can be read back."""
    fps = float(Fraction(src.fps).limit_denominator(1001))
    cs = [Cut(start=a / fps, end=b / fps) for a, b in cuts]
    dur = Timeline(cs, fps).duration
    return EditPlan(id="p", candidate_id="c", source_id=src.id, style="podcast_clean", profile="longform", out_width=1920, out_height=1080, fps=fps, cuts=cs,
                    layouts=[LayoutSpan(out_start=0, out_end=dur, layout="full", panels=[Panel(dest=Box(x=0, y=0, w=1, h=1), keys=keys or [CropKey(out_t=0, box=Box(x=0, y=0, w=1, h=1), ease="hold")])])],
                    **kw)


def frames(path: str, w=480, h=270) -> np.ndarray:
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vf", f"scale={w}:{h}:flags=area,format=gray", "-f", "rawvideo", "-"], capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, h, w)


def numbers(fr: np.ndarray) -> list[int]:
    _, h, w = fr.shape
    return [sum(int(f[int((k + 0.5) * h / BITS), w // 6] > 126) << k for k in range(BITS)) for f in fr]


def sound(path: str) -> np.ndarray:
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(SR), "-af", "aresample=async=1:first_pts=0", "-f", "f32le", "-"], capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.float32)


def onsets(x: np.ndarray, thr: float = 0.1) -> list[float]:
    hot = np.flatnonzero(np.abs(x) > thr)
    return [hot[0] / SR, *[hot[i + 1] / SR for i in np.flatnonzero(np.diff(hot) > 0.1 * SR)]] if len(hot) else []


@pytest.mark.parametrize("fps,tags,clean", [(Fraction(30), ("bt709",) * 3, "none"), (Fraction(30000, 1001), ("bt709",) * 3, "voice"), (Fraction(25), ("bt470bg", "bt470bg", "gamma28"), "voice")])
def test_exact_frames_and_sync_through_cuts(tmp_path, fps, tags, clean):
    f = float(fps)
    beeps = [round(t * f) / f for t in (2.0, 3.5, 5.2, 7.7, 9.0)]
    src = make_source(tmp_path / "s.mkv", fps, 11, beeps, tags=tags)
    cuts = [(int(a * f), int((a + n) * f)) for a, n in ((1.37, 1.0), (3.17, 2.23), (7.3, 1.03), (8.8, 1.33))]
    seen: list[float] = []
    p = wide_plan(src, cuts)
    p.audio.cleanup = clean                           # the voice chain must not delay the sound
    r = R.render(p, src, tmp_path / "out", {**FAST, "progress": seen.append})
    fr = frames(r.path)
    want = [n for a, b in cuts for n in range(a, b)]
    got = numbers(fr)
    assert got == want, [(i, g, w) for i, (g, w) in enumerate(zip(got, want, strict=False)) if g != w][:5]
    lit = fr[:, 135, 400] > 170
    flash = [i / f for i in range(len(lit)) if lit[i] and (i == 0 or not lit[i - 1])]
    beep = onsets(sound(r.path))
    assert len(flash) == len(beep) == 5
    err = [round(float(1000 * (b - a)), 2) for a, b in zip(flash, beep, strict=True)]
    print("A/V error ms", err)
    assert max(abs(e) for e in err) < 5.0
    assert seen[-1] == 1.0 and seen == sorted(seen)
    assert not [p for p in (tmp_path / "out").iterdir() if p.name.startswith(".")]


@pytest.mark.parametrize("fps", [Fraction(30), Fraction(30000, 1001), Fraction(24000, 1001)])
def test_every_frame_of_a_two_panel_layout_arrives(tmp_path, fps):
    """Two panels, one with three camera holds: the right frame in both, and none lost at the end."""
    src = make_source(tmp_path / "s.mkv", fps, 5, [])
    f, n = float(fps), 97
    half = Box(x=0, y=0, w=1, h=0.5)
    whole = Box(x=0, y=0, w=1, h=0.5)                    # the top six bars
    keys = [CropKey(out_t=k / f, box=whole.model_copy(update={"y": 0.0005 * i}), ease="hold") for i, k in enumerate((0, 41, 78))]
    p = wide_plan(src, [(20, 20 + n)])
    p.layouts[0].panels = [Panel(dest=half, keys=keys), Panel(dest=Box(x=0, y=0.5, w=1, h=0.5), keys=[CropKey(out_t=0, box=Box(x=0, y=0.5, w=1, h=0.5), ease="hold")])]
    assert numbers(frames(R.render(p, src, tmp_path / "o", FAST).path)) == list(range(20, 20 + n))


def test_a_moving_crop_goes_where_the_plan_says(tmp_path):
    """The dark/light edge of the flash panel must cross the frame on the smoothstep curve, without whole-pixel steps."""
    src = make_source(tmp_path / "s.mkv", Fraction(30), 3, [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 2.0])
    a, b = Box(x=0.40, y=0.1, w=0.5, h=0.5), Box(x=0.46, y=0.1, w=0.5, h=0.5)
    r = R.render(wide_plan(src, [(0, 60)], [CropKey(out_t=0, box=a, ease="smooth"), CropKey(out_t=2, box=b, ease="hold")]), src, tmp_path / "o", FAST)
    fr = frames(r.path, 1920, 1080)
    err = []
    for i in (5, 20, 30, 40, 55):
        u = i / 60
        x = a.x + (b.x - a.x) * u * u * (3 - 2 * u)
        row = fr[i, 540].astype(float)
        edge = np.interp(172, row[600:1400], np.arange(600, 1400))
        err.append(edge - (426 / 640 - x) / 0.5 * 1920)
    assert max(err) - min(err) < 0.3 and max(abs(e) for e in err) < 1.5, err


def test_speed_change_keeps_length_and_sync(tmp_path):
    src = make_source(tmp_path / "s.mkv", Fraction(30), 5, [2.0])
    p = wide_plan(src, [(0, 30), (30, 90), (90, 120)])
    p.cuts[1].speed = 2.0
    p.layouts[0].out_end = 3.0
    r = R.render(p, src, tmp_path / "o", FAST)
    fr = frames(r.path)
    assert len(fr) == 90
    n = numbers(fr)
    assert n[:30] == list(range(30)) and n[60:] == list(range(90, 120)) and all(abs(n[30 + k] - (30 + 2 * k)) <= 1 for k in range(30))
    lit = int(np.argmax(fr[:, 135, 400] > 170)) / 30
    assert abs(onsets(sound(r.path))[0] - lit) < 0.04


def test_loudness_tags_faststart_and_sidecars(tmp_path):
    src = make_source(tmp_path / "s.mkv", Fraction(30), 8, [2, 3, 4, 5], voice=True)
    ws = say("Four hundred people never came back from the mountain that winter.", start=1.0)
    s = src
    p = build_plan(cand(1.0, ws[-1].end, hook="What the mountain kept"), tr(ws), ana(tracks=[face(0, 0.4)]), s, "podcast_clean", "shorts", use=used(disclosure="Ad"))
    r = R.render(p, s, tmp_path / "o", FAST)
    i, tp = R.measure_loudness(r.path, R.RenderConfig())
    assert abs(i + 14) <= 0.7 and tp <= -1.0 + 0.05, (i, tp)
    j = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", r.path], capture_output=True, text=True).stdout)["streams"]
    v = next(x for x in j if x["codec_type"] == "video")
    assert (v["color_space"], v["color_primaries"], v["color_transfer"], v["color_range"], v["pix_fmt"], v["width"], v["height"]) == ("bt709", "bt709", "bt709", "tv", "yuv420p", 1080, 1920)
    head = Path(r.path).read_bytes()
    assert 0 < head.find(b"moov") < head.find(b"mdat")
    srt = Path(r.captions_path).read_text()
    assert "Four hundred" in srt and srt.count("-->") == len(p.captions)
    assert cv2.imread(r.thumbnail_path).shape == (1920, 1080, 3)
    assert r.encoder_fallback is None and abs(r.av_offset_ms) < 1 and r.tools["ffmpeg"][0].isdigit()
    sheet = contact_sheet(r.path, tmp_path / "sheet.jpg", count=4, columns=4, width=120, profile=load_profile("shorts"))
    assert cv2.imread(str(sheet)) is not None


@pytest.mark.parametrize("hexa", ["#C6F432", "#FF6A3D", "#8FE3B0", "#D9381E", "#F6F1E4", "#1F5FBF"])
def test_style_colours_come_out_as_written(tmp_path, hexa):
    s = ass.Script(320, 240, 30)
    s.shape(1, 0, 30, 0, 0, ass._rrect(320, 240, 0), rf"\bord0{ass._c(1, hexa)}")
    f = tmp_path / "c.ass"
    f.write_text(s.render())
    r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=320x240:r=30:d=0.2", "-vf",
                        f"format=yuv420p,ass={f},scale=in_color_matrix=bt709:in_range=tv,format=rgb24", "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True, check=True)
    px = np.frombuffer(r.stdout, np.uint8).reshape(240, 320, 3)[120, 160].astype(int)
    assert np.abs(px - [int(hexa[k:k + 2], 16) for k in (1, 3, 5)]).max() <= 7, px   # lime sits just outside what BT.601 can carry; the rest are within 2


@pytest.mark.parametrize("style", names("styles"))
def test_only_our_fonts_are_used(tmp_path, style):
    ws = say("Nothing gets colder than 26 degrees in here.", start=0.5)
    src = Source(id="s", path="x", title="", creator_id="c", acquisition_method="self_made", sha256="0" * 64, duration_s=10, width=1920, height=1080, fps=30)
    p = build_plan(cand(0.5, ws[-1].end, hook="A title of our own"), tr(ws), ana(), src, style, "shorts", use=used(disclosure="Ad"))
    st, pr = load_style(style), load_profile("shorts")
    script = ass.build(p, st, pr)
    d = tmp_path / "f"
    d.mkdir()
    for f in script.used.values():
        (d / Path(f.file).name).write_bytes(f.path.read_bytes())
    (tmp_path / "a.ass").write_text(script.render())
    r = subprocess.run(["ffmpeg", "-v", "info", "-f", "lavfi", "-i", "color=black:s=1080x1920:r=30:d=4", "-vf", f"ass={tmp_path / 'a.ass'}:fontsdir={d}", "-f", "null", "-"], capture_output=True, text=True)
    picks = [ln.split("->")[1].split(",")[0].strip() for ln in r.stderr.splitlines() if "fontselect:" in ln]
    ours = {Path(f.file).stem for f in script.used.values()}
    assert picks and set(picks) <= ours, (picks, ours)


@pytest.mark.parametrize("style", names("styles"))
def test_words_are_drawn_where_we_measured(tmp_path, style):
    """The planner's widths and baselines must match libass, or captions would touch, overlap or leave the safe area."""
    f = load_style(style).fonts.caption
    s = ass.Script(1080, 400, 30)
    em, base = 80.0, 220.0
    s.text(1, 0, 30, f, em, rf"\an5\pos(540,{fonts.box_centre_from_baseline(f, em, base):.2f})\bord0", "Hxgamb 26")
    (tmp_path / "a.ass").write_text(s.render())
    r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=1080x400:r=30:d=0.1", "-vf", f"ass={tmp_path / 'a.ass'}:fontsdir={f.path.parent},format=gray",
                        "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True, check=True)
    ys, xs = np.where(np.frombuffer(r.stdout, np.uint8).reshape(400, 1080) > 120)
    x0, y0, x1, y1 = ImageFont.truetype(str(f.path), 1000).getbbox("Hxgamb 26", anchor="ls")
    left = 540 - fonts.width(f, "Hxgamb 26", em) / 2
    assert np.allclose([ys.min(), ys.max() + 1], [base + y0 * em / 1000, base + y1 * em / 1000], atol=1.5)
    # Pillow's x range runs from pen start to pen end, so the ink sits a side bearing inside it.
    assert left + x0 * em / 1000 - 1 <= xs.min() <= left + 0.08 * em and left + x1 * em / 1000 - 0.08 * em <= xs.max() <= left + x1 * em / 1000 + 1


def test_cancel_and_failures_leave_nothing(tmp_path, monkeypatch):
    src = make_source(tmp_path / "s.mkv", Fraction(30), 6, [1.0])
    p, out = wide_plan(src, [(0, 170)]), tmp_path / "o"
    stop = threading.Event()
    with pytest.raises(R.RenderCancelled):
        R.render(p, src, out, {**FAST, "preset": "veryslow", "cancel": stop, "progress": lambda v: stop.set() if v > 0.05 else None})
    assert not list(out.iterdir())
    with pytest.raises(R.RenderError, match="timed out"):
        R.render(p, src, out, {**FAST, "timeout_s": 0.2})
    assert not list(out.iterdir())
    monkeypatch.setattr(R.shutil, "disk_usage", lambda _: type("U", (), {"free": 1000})())
    with pytest.raises(R.RenderError, match="disk space"):
        R.render(p, src, out, FAST)
    monkeypatch.undo()
    bad = p.model_copy(deep=True)
    bad.layouts[0].panels[0].keys[0].box.x = 0.7
    with pytest.raises(PlanError):
        R.render(bad, src, out, FAST)
    broken = src.model_copy(update={"path": str(tmp_path / "gone.mp4")})
    with pytest.raises(R.RenderError, match="missing"):
        R.render(p, broken, out, FAST)
    assert not list(out.iterdir())


def test_silent_source_renders(tmp_path):
    src = make_source(tmp_path / "s.mkv", Fraction(30), 2, []).model_copy(update={"has_audio": False})
    r = R.render(wide_plan(src, [(0, 45)]), src, tmp_path / "o", FAST)
    assert abs(r.duration_s - 1.5) < 1e-6


def test_text_with_braces_and_quotes_is_only_text(tmp_path):
    src = make_source(tmp_path / "s.mkv", Fraction(30), 2, [])
    p = wide_plan(src, [(0, 30)], overlays=[Overlay(kind="disclosure", out_start=0, out_end=1.0, text=r"{\pos(0,0)} it's: 100% \N [ok];'", box=Box(x=0.1, y=0.1, w=0.5, h=0.04))])
    R.render(p, src, tmp_path / "it's a dir; really", FAST)


def test_encoder_probe_falls_back(monkeypatch):
    monkeypatch.setattr(encoders, "works", lambda n, f="ffmpeg": n == "libx264")
    assert encoders.choose("auto").name == "libx264"
    e = encoders.choose("hevc_nvenc")
    assert e.name == "libx264" and "fell back" in e.note
    monkeypatch.setattr(encoders, "works", lambda n, f="ffmpeg": True)
    assert encoders.choose("auto").name == encoders.HARDWARE
    for n in encoders.KNOWN:
        a = encoders.args(n, fps=30, max_kbps=12000)
        assert a[a.index("-maxrate") + 1] == "12000k" and a[a.index("-g") + 1] == "60"
    monkeypatch.setattr(encoders, "works", lambda n, f="ffmpeg": False)
    with pytest.raises(RuntimeError):
        encoders.choose("auto")


def test_splice_keeps_length_and_has_no_clicks():
    fps = 30
    tl = Timeline([Cut(start=1.0, end=2.0), Cut(start=3.0, end=3.5), Cut(start=5.0, end=6.1)], fps)
    t = np.arange(8 * SR) / SR
    x = np.stack([np.sin(2 * np.pi * 220 * t)] * 2, 1).astype(np.float32) * 0.5
    y = R.splice(x, 0.0, tl, [12, 12, 12], lambda *_: None)
    assert len(y) == round(2.6 * SR)
    steepest = np.abs(np.diff(x[:, 0])).max()
    assert np.abs(np.diff(y[:, 0])).max() < steepest * 2.2
    assert np.allclose(y[SR // 2], x[SR + SR // 2])
    assert np.allclose(y[SR + SR // 4], x[3 * SR + SR // 4])


def test_each_join_has_its_own_fade():
    tl = Timeline([Cut(start=0, end=1), Cut(start=2, end=3), Cut(start=4, end=5)], 30)
    x = np.ones((6 * SR, 2), np.float32)
    x[2 * SR - SR // 2:3 * SR + SR // 2] = -1
    y = R.splice(x, 0.0, tl, [12, 0, 200], lambda *_: None)[:, 0]
    assert y[SR - 1] == 1 and y[SR] == -1                # no fade: a hard join
    assert abs(y[2 * SR]) < 0.05 and y[2 * SR - SR // 20] < -0.4 and y[2 * SR - SR // 9] == -1


@pytest.mark.gpu
@pytest.mark.parametrize("enc", encoders.NVENC)
def test_nvenc_on_the_rig(tmp_path, enc):
    src = make_source(tmp_path / "s.mkv", Fraction(30), 4, [1.0])
    r = R.render(wide_plan(src, [(0, 90)]), src, tmp_path / "o", {"encoder": enc, "hwaccel": "cuda"})
    assert r.encoder == enc and numbers(frames(r.path)) == list(range(90))


@pytest.mark.parametrize("push,seconds", [(1.03, 5), (1.05, 5), (1.12, 4)])
def test_a_slow_push_is_smooth_below_a_quarter_pixel_and_never_steps_back(push, seconds):
    """Soft dots, located to a hundredth of a pixel in the composed frames, before the encoder adds noise of its own."""
    w, h, W, H, n = 1920, 1080, 1080, 1920, seconds * 30
    a = Box(x=0.35, y=0, w=0.31640625, h=1)
    b = Box(x=a.x + (a.w - a.w / push) / 2, y=(1 - 1 / push) * 0.36, w=a.w / push, h=1 / push)
    keys = [CropKey(out_t=0, box=a, ease="linear"), CropKey(out_t=seconds, box=b, ease="hold")]
    src = Source(id="s", path="x", title="", creator_id="c", acquisition_method="self_made", sha256="0" * 64, duration_s=seconds, width=w, height=h, fps=30)
    p = EditPlan(id="p", candidate_id="c", source_id="s", style="podcast_clean", profile="shorts", out_width=W, out_height=H, fps=30, cuts=[Cut(start=0, end=seconds)],
                 layouts=[LayoutSpan(out_start=0, out_end=seconds, layout="single", panels=[Panel(dest=Box(x=0, y=0, w=1, h=1), keys=keys)])])
    at = [(x, y) for x in (780.3, 960.0, 1130.7) for y in (200.4, 540.0, 880.9)]
    yy, xx = np.mgrid[0:h, 0:w]
    im = np.full((h, w), 60.0)
    for x, y in at:
        im += 150 * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * 4.0 ** 2))
    planes = split_planes(np.concatenate([np.round(im).astype(np.uint8).ravel(), np.full(w * h // 2, 128, np.uint8)]).tobytes(), w, h)
    comp, got, want, r = Composer(p, src, load_style("podcast_clean")), [], [], 24
    g = np.arange(-r, r + 1)
    for f in range(n):
        y8, box = comp.frame(f, planes)[0], crop_at(keys, f / 30)
        for x, y in at:
            ex, ey = (x + 0.5 - box.x * w) / (box.w * w) * W - 0.5, (y + 0.5 - box.y * h) / (box.h * h) * H - 0.5
            i, j = round(ex), round(ey)
            c = np.clip(y8[j - r:j + r + 1, i - r:i + r + 1].astype(float) - 68, 0, None)
            got.append((i + (c.sum(0) * g).sum() / c.sum(), j + (c.sum(1) * g).sum() / c.sum()))
            want.append((ex, ey))
    got, want = (np.array(k).reshape(n, len(at), 2) for k in (got, want))
    e = got - want
    e -= e.mean(0)
    step, true = np.diff(got, axis=0), np.diff(want, axis=0)
    print("worst error px", np.abs(e).max())
    assert np.abs(e).max() < 0.25
    assert not ((np.sign(step) != np.sign(true)) & (np.abs(step) > 0.01) & (np.abs(true) > 0.01)).any()


def test_a_line_replayed_in_front_is_shown_from_its_own_frames(tmp_path):
    """The cold open is the one cut that is out of source order. Picture and sound both come from there."""
    beeps = [1.0, 7.0]
    src = make_source(tmp_path / "s.mkv", Fraction(30), 9, beeps)
    p = wide_plan(src, [(195, 240), (20, 80)])
    p.cuts[0].reason = "cold_open"
    r = R.render(p, src, tmp_path / "o", FAST)
    assert numbers(frames(r.path)) == [*range(195, 240), *range(20, 80)]
    assert np.allclose(onsets(sound(r.path)), [0.5, 1.5 + 1 / 3], atol=0.005)
    p.cuts[0].reason = None
    with pytest.raises(PlanError, match="cut_overlap"):
        R.render(p, src, tmp_path / "o", FAST)


def test_a_panel_that_leaves_room_is_carried_on_without_a_hard_edge(tmp_path):
    src = make_source(tmp_path / "s.mkv", Fraction(30), 2, [])
    p = wide_plan(src, [(0, 6)], [CropKey(out_t=0, box=Box(x=0.35, y=0.2, w=0.3, h=0.3 * 16 / 9 / 1.125), ease="hold")])      # the plain grey part
    p.out_width, p.out_height, p.profile = 1080, 1920, "shorts"
    p.layouts[0].panels[0].dest = Box(x=0, y=0.25, w=1, h=0.5)
    fr = frames(R.render(p, src, tmp_path / "o", FAST).path, 270, 480)[3].astype(int)
    assert np.abs(np.diff(fr[:, 135])).max() <= 24 and fr[118, 135] > 60 and fr[2, 135] < fr[240, 135]
