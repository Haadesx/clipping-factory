"""Podcast and talk scenes. Each scene has ``cuts``, ``layout`` and ``frame(i) -> BGR uint8``."""
from __future__ import annotations

import cv2
import numpy as np

from .cast import CAST
from .draw import Layer, Text, body, glow, mic, poly_mask, pose, stamp, text_sprite, vgrad
from .face import Head, mouth_track
from .script import Script
from .timeline import Timeline
from .tts import SR

FPS, FW, FH = 30, 1920, 1080


class Person:
    def __init__(self, sid: str, tl: Timeline, n: int, seed: int):
        self.id, self.look = sid, CAST[sid]
        laughs = [(x["start"], x["end"]) for x in tl.sounds if x["label"] == "laugh" and x["speaker"] == sid]
        self.mouth, self.blink = mouth_track(tl.stems[sid], SR, FPS, n, laughs, seed)
        self.pose = pose(np.arange(n) / FPS, seed, (self.mouth > 0).astype(float))
        for a, b in laughs:                                    # shoulders-up shake
            i = np.arange(int(a * FPS), min(n, int(b * FPS)))
            self.pose[i, 1] += 0.022 * np.sin(2 * np.pi * 5 * i / FPS)
            self.pose[i, 2] += 2.0
        self.heads: dict[int, Head] = {}

    def at(self, px: int) -> Head:
        if px not in self.heads:
            self.heads[px] = Head(self.look, px)
        return self.heads[px]


class Seat:
    """One person in one camera set-up: fixed place, static foreground, moving head."""

    def __init__(self, person: Person, cx: float, cy: float, px: int, fg: Layer):
        self.p, self.cx, self.cy, self.px, self.fg = person, cx, cy, px, fg

    def draw(self, img: np.ndarray, i: int) -> list[float]:
        dx, dy, rot = self.p.pose[i]
        x, y = self.cx + dx * self.px, self.cy + dy * self.px
        h = self.p.at(self.px)
        b = h.draw(img, x, y, rot, int(self.p.mouth[i]), int(self.p.blink[i]))
        self.fg.blend(img, (x - h.w / 2, y - h.h / 2, x + h.w / 2, y + h.h / 2))
        return [b[0] / FW, b[1] / FH, b[2] / FW, b[3] / FH]


def shadow_text(img, xy, s, size, color, glow_color=None):
    if glow_color:
        g = np.zeros_like(img)
        t = Text(g)
        t.put(xy, s, size, glow_color, anchor="mm")
        t.done()
        g = cv2.GaussianBlur(g, (0, 0), 18).astype(np.float32) * 1.7
        img[:] = np.clip(img + g, 0, 255).astype(np.uint8)
    t = Text(img)
    t.put(xy, s, size, color, anchor="mm")
    t.done()


def studio(kind: str) -> np.ndarray:
    if kind == "side_door":
        img = vgrad(FW, FH, (64, 50, 56), (38, 30, 38))
        for x in range(0, FW, 64):                             # wooden slats
            cv2.rectangle(img, (x, 0), (x + 50, 760), (52 + (x // 64 * 37) % 12, 62, 92), -1)
            cv2.line(img, (x + 50, 0), (x + 50, 760), (22, 24, 38), 6)
        glow(img, 300, 260, 260, (255, 170, 90), 0.42)
        glow(img, 1640, 240, 240, (90, 150, 255), 0.22)
        shadow_text(img, (960, 190), "SIDE DOOR", 92, (255, 240, 220), (255, 120, 60))
        cv2.rectangle(img, (180, 150), (212, 420), (40, 44, 52), -1)      # lamp
        cv2.ellipse(img, (196, 150), (110, 66), 0, 180, 360, (120, 190, 250), -1, cv2.LINE_AA)
        shelf(img, 1500, 330, 360, 3)
    else:
        img = vgrad(FW, FH, (34, 58, 66), (20, 34, 42))
        for y in range(0, 760, 86):                            # tiles
            for x in range(-(y // 86 % 2) * 86, FW, 172):
                cv2.rectangle(img, (x + 3, y + 3), (x + 169, y + 83), (74 + (x * 7 + y) % 11, 68 + (x + y) % 9, 38), -1)
        glow(img, 960, 60, 420, (255, 214, 150), 0.40)
        for x in (520, 960, 1400):                             # pendant lights
            cv2.line(img, (x, 0), (x, 110), (30, 30, 30), 5)
            cv2.ellipse(img, (x, 150), (62, 46), 0, 180, 360, (60, 170, 230), -1, cv2.LINE_AA)
            cv2.circle(img, (x, 152), 20, (210, 245, 255), -1, cv2.LINE_AA)
        cv2.rectangle(img, (790, 250), (1130, 400), (24, 24, 28), -1)
        t = Text(img)
        t.put((960, 300), "LATE", 54, (250, 226, 170), anchor="mm").put((960, 356), "CHECKOUT", 54, (250, 226, 170), anchor="mm")
        t.done()
        shelf(img, 60, 330, 300, 5)
        shelf(img, 1560, 330, 300, 9)
    return img


def shelf(img, x, y, w, seed) -> None:
    rng = np.random.default_rng(seed)
    cv2.rectangle(img, (x, y), (x + w, y + 16), (40, 62, 92), -1)
    cx = x + 12
    while cx < x + w - 90:
        bw, bh = int(rng.integers(18, 40)), int(rng.integers(90, 150))
        cv2.rectangle(img, (cx, y - bh), (cx + bw, y), tuple(int(c) for c in rng.integers(60, 190, 3)), -1)
        cv2.rectangle(img, (cx, y - bh + 14), (cx + bw, y - bh + 20), (200, 210, 220), -1)
        cx += bw + 3
    px = x + w - 50                                             # plant
    for a in np.linspace(-1.2, 1.2, 9):
        cv2.ellipse(img, (int(px + 32 * np.sin(a)), int(y - 74 - 28 * np.cos(a))), (12, 40), np.degrees(a), 0, 360, (70, 128 + int(30 * np.cos(a * 3)), 66), -1, cv2.LINE_AA)
    cv2.rectangle(img, (px - 24, y - 46), (px + 24, y), (78, 110, 178), -1)


class Podcast:
    on_twos = True
    def __init__(self, s: Script, tl: Timeline, n: int):
        multi = s.scene == "podcast_cuts"
        ids = list(s.speakers)
        people = [Person(sid, tl, n, 100 + j) for j, sid in enumerate(ids)]
        bg = studio("side_door" if multi else "late")
        px, y = (270, 430) if multi else (236, 470)
        xs = (560, 1360) if multi else (620, 1300)
        self.shots: dict[str, tuple[np.ndarray, list[Seat]]] = {}
        fg = Layer(FW, FH)
        for j, p in enumerate(people):
            body(fg, xs[j], y + px * 0.60, px, p.look.top)
        self.table(fg, 800 if multi else 830)
        for j in range(2):
            mic(fg, xs[j] + (0.42 if j == 0 else -0.42) * px, y + px * 0.60, px, 1 if j == 0 else -1)
        seats = [Seat(p, xs[j], y, px, fg) for j, p in enumerate(people)]
        base = bg.copy()
        fg.blend(base)
        self.shots["wide"] = (base, seats)
        if multi:
            for j, p in enumerate(people):
                ox = 0 if j == 0 else FW - 1100
                z = cv2.GaussianBlur(cv2.resize(bg[60:679, ox:ox + 1100], (FW, FH), interpolation=cv2.INTER_LINEAR), (0, 0), 11)
                cf = Layer(FW, FH)
                cx, cy, cpx = (900 if j == 0 else 1020), 440, 500
                body(cf, cx, cy + cpx * 0.60, cpx, p.look.top)
                mic(cf, cx + (0.50 if j == 0 else -0.50) * cpx, cy + cpx * 0.70, cpx, 1 if j == 0 else -1)
                b = z.copy()
                cf.blend(b)
                self.shots["close_" + p.id] = (b, [Seat(p, cx, cy, cpx, cf)])
        self.shot = self.direct(s, tl, n) if multi else ["wide"] * n
        self.cuts = [{"t": round(i / FPS, 3), "kind": "camera", "to": self.shot[i]} for i in range(1, n) if self.shot[i] != self.shot[i - 1]]
        faces = {k: {st.p.id: [round(v, 4) for v in ((st.cx - st.px * 0.367) / FW, (st.cy - st.px / 2) / FH, st.px * 0.733 / FW, st.px / FH)] for st in v[1]}
                 for k, v in self.shots.items()}
        self.layout = {"kind": "two_shot_multicam" if multi else "two_shot_locked", "shots": faces}

    @staticmethod
    def table(fg: Layer, y: int) -> None:
        h, w = fg.a.shape
        yy = np.mgrid[0:h, 0:w][0]
        m = poly_mask(w, h, [(60, y + 60), (240, y), (w - 240, y), (w - 60, y + 60), (w + 40, h + 40), (-40, h + 40)], 1.2)
        fg.paint(m, (134, 92, 60), 1.05 - 0.6 * np.clip((yy - y) / 300, 0, 1))
        for x, c in ((770, (222, 214, 200)), (1150, (90, 140, 150))):
            mm = np.zeros((h, w), np.uint8)
            cv2.rectangle(mm, (x, y - 18), (x + 66, y + 66), 255, -1)
            cv2.ellipse(mm, (x + 72, y + 22), (22, 26), 0, 0, 360, 255, 9, cv2.LINE_AA)
            cv2.ellipse(mm, (x + 33, y + 66), (33, 9), 0, 0, 360, 255, -1, cv2.LINE_AA)
            fg.paint(mm.astype(np.float32) / 255, c)
            mm[:] = 0
            cv2.ellipse(mm, (x + 33, y - 18), (33, 9), 0, 0, 360, 255, -1, cv2.LINE_AA)
            fg.paint(mm.astype(np.float32) / 255, (60, 40, 30))

    def direct(self, s: Script, tl: Timeline, n: int) -> list[str]:
        """A plain vision-mixer: close-ups follow long turns, reactions break them up, wides reset."""
        rng = np.random.default_rng(41)
        ids = list(s.speakers)
        want: list[tuple[float, str]] = [(0.0, "wide")]
        last_wide = 0.0
        for u, nx in zip(tl.utterances, tl.utterances[1:] + [None], strict=True):
            a, d = u["start"], u["end"] - u["start"]
            if a < 9:
                continue
            other = next(i for i in ids if i != u["speaker"])
            if a - last_wide > 38 and d > 1.5:
                want.append((a - 0.1, "wide"))
                last_wide = a
                if d > 6:
                    want.append((a + 3.2, "close_" + u["speaker"]))
            elif d > 1.7:
                want.append((a + float(rng.uniform(-0.12, 0.25)), "close_" + u["speaker"]))
                if d > 9:
                    r = a + d * float(rng.uniform(0.45, 0.6))
                    want += [(r, "close_" + other), (r + float(rng.uniform(1.9, 2.8)), "close_" + u["speaker"])]
            elif nx is not None and nx["start"] < u["end"]:
                want.append((a, "wide"))
                last_wide = a
        shot, prev_t, seq = "wide", -9.0, []
        for t, w in sorted(want):
            if w != shot and t - prev_t >= 1.7:
                seq.append((t, w))
                shot, prev_t = w, t
        out, j, cur = [], 0, "wide"
        for i in range(n):
            while j < len(seq) and seq[j][0] <= i / FPS:
                cur = seq[j][1]
                j += 1
            out.append(cur)
        return out

    def frame(self, i: int) -> np.ndarray:
        base, seats = self.shots[self.shot[i]]
        img = base.copy()
        for st in seats:
            st.draw(img, i)
        return img


# ------------------------------------------------------------------ talks
INK, PAPER, ACC = (34, 40, 58), (248, 244, 234), (214, 84, 52)


def slide_image(sl: dict, no: int, w=1376, h=774) -> np.ndarray:
    img = np.full((h, w, 3), PAPER[::-1], np.uint8)
    k, rows = sl["kind"], sl["rows"]
    t = Text(img)
    if k == "title":
        img[:] = INK[::-1]
        t = Text(img)
        t.put((90, 250), "The calendar is held", 88, PAPER).put((90, 356), "together with tape", 88, PAPER)
        t.put((94, 520), rows[0], 44, (240, 180, 120)).put((94, 584), rows[1], 34, (170, 180, 200), "regular")
        t.done()
        return img
    t.put((80, 56), sl["title"], 58, INK)
    t.d.rectangle((80, 138, 200, 146), fill=ACC)
    t.put((w - 50, h - 46), str(no), 26, (150, 146, 136), "regular", "ra")
    if k == "bullets":
        for i, r in enumerate(rows):
            y = 220 + i * 118
            t.d.ellipse((84, y + 14, 108, y + 38), fill=ACC)
            t.put((140, y), r, 44, INK, "regular")
    elif k == "number":
        t.put((w // 2, 400), rows[0], 190, ACC, anchor="mm").put((w // 2, 570), rows[1], 46, INK, "regular", "mm")
    elif k == "table":
        xs = (90, 560, 960)
        for i, r in enumerate(rows):
            y = 210 + i * 120
            if i == 0:
                t.d.rectangle((70, y - 18, w - 70, y + 70), fill=(228, 220, 202))
            for x, c in zip(xs, r.split(";"), strict=True):
                t.put((x, y), c, 40, ACC if i and x == xs[2] else INK, "bold" if i == 0 or x == xs[2] else "regular")
            t.d.line((70, y + 84, w - 70, y + 84), fill=(200, 192, 176), width=2)
    elif k == "calendar1582":
        for c, d in enumerate("Mon Tue Wed Thu Fri Sat Sun".split()):
            t.put((160 + c * 176, 190), d, 34, (120, 116, 106), anchor="mm")
        days = [1, 2, 3, 4, *range(15, 32)]                     # 1 Oct 1582 (Julian) was a Monday
        for j, d in enumerate(days):
            c, r = j % 7, j // 7
            x, y = 160 + c * 176, 290 + r * 128
            hot = d in (4, 15)
            t.d.rounded_rectangle((x - 78, y - 54, x + 78, y + 54), 12, fill=ACC if hot else (236, 229, 212))
            t.put((x, y), str(d), 52, PAPER if hot else INK, anchor="mm")
        t.put((w // 2, 724), "The 5th to the 14th do not exist", 36, ACC, anchor="mm")
    elif k == "orbit":
        t.d.ellipse((288, 230, 1088, 690), outline=(170, 164, 150), width=4)
        t.d.ellipse((610, 405, 710, 505), fill=(244, 180, 60))
        for x, r, a in ((288, rows[0], "la"), (1088, rows[1], "ra")):
            t.d.ellipse((x - 26, 434, x + 26, 486), fill=(60, 120, 190))
            d, km = r.split(";")
            t.put((x + (46 if a == "la" else -46), 412), d, 38, INK, anchor=a).put((x + (46 if a == "la" else -46), 464), km, 32, ACC, anchor=a)
        t.put((w // 2, 730), "Orbit not to scale: the real one is almost a circle", 26, (120, 116, 106), "regular", "mm")
    elif k == "knuckles":
        t.d.rounded_rectangle((120, 440, 1250, 700), 60, fill=(236, 190, 160))
        names = "Jan Feb Mar Apr May Jun Jul".split()
        second = {"Jan": "Aug", "Feb": "Sep", "Mar": "Oct", "Apr": "Nov", "May": "Dec"}
        for j, m in enumerate(names):
            x = 200 + j * 162
            hi = j % 2 == 0
            if hi:
                t.d.ellipse((x - 88, 330, x + 88, 560), fill=(236, 190, 160))
            y = 390 if hi else 480
            t.put((x, y), m, 44, ACC if hi else INK, anchor="mm").put((x, y + 54), second.get(m, ""), 38, ACC if hi else INK, anchor="mm")
        t.put((w // 2, 240), "Knuckle = 31 days.  Dip = shorter.", 44, INK, "regular", "mm")
    elif k == "photo":
        t.done()
        from skimage import data  # NASA portrait shipped with scikit-image, shown unaltered
        ph = cv2.resize(data.astronaut()[..., ::-1], (560, 560), interpolation=cv2.INTER_CUBIC)
        img[176:736, 80:640] = ph
        t = Text(img)
        for i, r in enumerate(rows[:2]):
            t.put((690, 280 + i * 110), r, 40, INK, "regular")
        t.put((690, 700), rows[2], 26, (120, 116, 106), "regular")
    t.done()
    return img


class TalkSlides:
    """Slide with a speaker inset; the operator goes full-frame on the speaker for ``* cam full``."""
    on_twos = True

    def __init__(self, s: Script, tl: Timeline, n: int):
        self.p = Person("ines", tl, n, 105)
        room = vgrad(FW, FH, (44, 40, 60), (22, 20, 32))
        glow(room, 1700, 300, 380, (255, 200, 150), 0.25)
        self.slides, self.bases = {}, {}
        ix, iy, iw, ih = 1480, 300, 400, 560                    # inset
        fg = Layer(FW, FH)
        body(fg, ix + iw / 2, 560 + 210 * 0.60, 210, self.p.look.top)
        fg.a[:, :ix] = fg.a[:, ix + iw:] = 0
        fg.a[iy + ih:] = 0
        self.inset = Seat(self.p, ix + iw / 2, 560, 210, fg)
        for no, sl in s.slides.items():
            b = room.copy()
            b[150:150 + 774, 60:60 + 1376] = slide_image(sl, no)
            cv2.rectangle(b, (ix - 4, iy - 4), (ix + iw + 3, iy + ih + 3), (180, 190, 220), 4)
            b[iy:iy + ih, ix:ix + iw] = vgrad(iw, ih, (120, 96, 110), (70, 58, 74))
            fg.blend(b)
            t = Text(b)
            t.put((ix + iw / 2, iy + ih + 34), "Ines Calloway", 30, (225, 220, 235), anchor="mm")
            t.done()
            self.bases["slide", no] = b
        full = vgrad(FW, FH, (70, 54, 74), (34, 28, 42))
        for x in range(0, FW, 240):                             # curtain folds
            full[:, x:x + 120] = (full[:, x:x + 120] * 0.88).astype(np.uint8)
        full = cv2.GaussianBlur(full, (0, 0), 28)
        glow(full, 900, 380, 420, (255, 210, 170), 0.22)
        ff = Layer(FW, FH)
        body(ff, 960, 450 + 460 * 0.60, 460, self.p.look.top)
        ff.blend(full)
        self.bases["full", 0] = full
        self.fullseat = Seat(self.p, 960, 450, 460, ff)
        state, self.state, self.cuts = ("slide", 1), [], []
        ev = [e for e in tl.events if e["kind"] in ("slide", "cam")]
        j, no, mode = 0, 1, "slide"
        for i in range(n):
            while j < len(ev) and ev[j]["t"] <= i / FPS:
                if ev[j]["kind"] == "slide":
                    no = int(ev[j]["args"][0])
                else:
                    mode = ev[j]["args"][0]
                j += 1
            new = ("full", 0) if mode == "full" else ("slide", no)
            if i and new != state:
                self.cuts.append({"t": round(i / FPS, 3), "kind": "camera" if new[0] != state[0] else "slide",
                                  "to": "speaker_full" if new[0] == "full" else f"slide_{new[1]}"})
            state = new
            self.state.append(state)
        self.layout = {"kind": "slides_with_inset", "content_box": [60 / FW, 150 / FH, 1376 / FW, 774 / FH],
                       "speaker_box": [ix / FW, iy / FH, iw / FW, ih / FH],
                       "note": "Slide 9 holds a real photographic face (NASA portrait) that never speaks."}

    def frame(self, i: int) -> np.ndarray:
        st = self.state[i]
        img = self.bases[st].copy()
        (self.fullseat if st[0] == "full" else self.inset).draw(img, i)
        return img


class TalkScreen:
    """Terminal screen-share with a corner webcam. Text appears as it is typed."""
    on_twos = True
    ROWS = 13

    def __init__(self, s: Script, tl: Timeline, n: int):
        self.p = Person("owen", tl, n, 106)
        self.ev = [e for e in tl.events if e["kind"] == "term"]
        b = np.full((FH, FW, 3), (46, 38, 32), np.uint8)
        cv2.rectangle(b, (0, 0), (FW, 54), (70, 60, 52), -1)
        for x, c in ((34, (86, 95, 255)), (70, (46, 188, 255)), (106, (64, 200, 40))):
            cv2.circle(b, (x, 27), 11, c, -1, cv2.LINE_AA)
        t = Text(b)
        t.put((960, 27), "python3  small_change", 26, (190, 196, 204), "regular", "mm")
        t.done()
        ix, iy, iw, ih = 1480, 700, 400, 340
        b[iy:iy + ih, ix:ix + iw] = vgrad(iw, ih, (150, 160, 150), (96, 106, 98))
        cv2.rectangle(b, (ix + 40, iy + 30), (ix + 120, iy + 150), (150, 178, 190), -1)
        fg = Layer(FW, FH)
        body(fg, ix + iw / 2, iy + 158 + 190 * 0.60, 190, self.p.look.top)
        fg.a[:, :ix] = fg.a[:, ix + iw:] = 0
        fg.a[iy + ih:] = 0
        fg.blend(b)
        cv2.rectangle(b, (ix - 3, iy - 3), (ix + iw + 2, iy + ih + 2), (200, 200, 200), 3)
        self.base0 = b
        self.seat = Seat(self.p, ix + iw / 2, iy + 158, 190, fg)
        self.small = 24.0                                       # font is enlarged when he "makes it bigger"
        self.cuts: list[dict] = []
        self.layout = {"kind": "screen_with_inset", "content_box": [0, 54 / FH, 1, (FH - 54) / FH],
                       "speaker_box": [ix / FW, iy / FH, iw / FW, ih / FH]}
        big = next((u["end"] for u in tl.utterances if "make that bigger" in u["text"]), 0)
        self.big_at = big
        self._key, self._img = None, None

    def lines(self, t: float) -> tuple[list[tuple[str, tuple]], bool]:
        out: list[list] = [["Python 3.12", (140, 150, 165)], ["", (0, 0, 0)]]
        busy = False
        for e in self.ev:
            if e["t"] > t:
                break
            if e["mode"] == "type":
                done = min(1.0, (t - e["t"]) / e["dur"])
                busy = done < 1
                out.append([">>> " + e["text"][: int(round(done * len(e["text"])))], (235, 238, 242)])
            elif e["mode"] == "out" and e["text"]:
                out.append([e["text"], (255, 203, 107)])
        done_typing = not busy
        if done_typing:
            out.append([">>> ", (235, 238, 242)])
        return out[-self.ROWS:], busy

    def frame(self, i: int) -> np.ndarray:
        t = i / FPS
        ls, busy = self.lines(t)
        size = 22 if t < self.big_at else 46
        cur = busy or (i // 15) % 2 == 0
        key = (tuple(x[0] for x in ls), size, cur)
        if key != self._key:
            img = self.base0.copy()
            y = 90
            for j, (tx, c) in enumerate(ls):
                sz = size
                while sz > 30 and len(tx) * sz * 0.602 > 1820:
                    sz -= 2
                stamp(img, text_sprite(tx or " ", sz, c, "mono"), 48, y)
                if j == len(ls) - 1 and cur:
                    x = 50 + int(len(tx) * sz * 0.602)
                    cv2.rectangle(img, (x, y + 8), (x + int(size * 0.55), y + int(size * 1.2)), (240, 240, 240), -1)
                y += int(size * 1.62)
            if y > 690:                                         # keep the webcam in front of long output
                yy, xx = slice(697, 1043), slice(1477, 1883)
                img[yy, xx] = self.base0[yy, xx]
            self._key, self._img = key, img
        img = self._img.copy()
        self.seat.draw(img, i)
        return img
