"""Two small games invented for these fixtures, played by a script-driven autopilot and drawn with OpenCV.

Both are deterministic given the timeline. ``bed`` returns the game's own audio (music and blips).
"""
from __future__ import annotations

import cv2
import numpy as np

from . import sounds
from .draw import Layer, body, glow, stamp, text_sprite, vgrad
from .scenes import FH, FPS, FW, Person, Seat
from .script import Script
from .timeline import Timeline
from .tts import SR


def states(tl: Timeline, n: int) -> tuple[list[str], list[tuple[int, str]]]:
    """Held state per frame plus one-shot events."""
    held = {"menu", "run", "calm", "swarm", "demo", "pause", "boss", "boss_low", "last_life", "over"}
    st, shots, cur, prev, until = [], [], "menu", "menu", None
    ev = [e for e in tl.events if e["kind"] == "game"]
    j = 0
    for i in range(n):
        if until is not None and i >= until:
            cur, until = prev, None
        while j < len(ev) and ev[j]["t"] <= i / FPS:
            k = ev[j]["args"][0]
            dur = ev[j]["opts"].get("dur")
            if k in held:
                if dur and k in ("swarm", "demo"):
                    prev, until = (cur if cur not in ("swarm", "demo") else prev), i + int(float(dur) * FPS)
                else:
                    until = None
                cur = k
            shots.append((i, k))
            j += 1
        st.append(cur)
    return st, shots


class Cam:
    """Facecam box with border and a small lit room behind the streamer."""

    def __init__(self, p: Person, x: int, y: int, w: int, h: int, px: int, light):
        self.p, self.box = p, (x, y, w, h)
        self.tile = vgrad(w, h, (58, 46, 84), (30, 26, 44))
        glow(self.tile, w * 0.15, h * 0.2, w * 0.35, light, 0.55)
        glow(self.tile, w * 0.95, h * 0.5, w * 0.25, (80, 200, 255), 0.35)
        cv2.rectangle(self.tile, (int(w * .68), int(h * .10)), (int(w * .9), int(h * .36)), (92, 120, 170), -1)
        self.fg = Layer(w, h)
        self.cx, self.cy, self.px = w / 2, h * 0.47, px
        body(self.fg, self.cx, self.cy + px * 0.6, px, p.look.top)
        self.fg.blend(self.tile)
        self.seat = Seat(p, self.cx, self.cy, px, self.fg)

    def draw(self, img, i):
        x, y, w, h = self.box
        t = self.tile.copy()
        self.seat.draw(t, i)
        img[y:y + h, x:x + w] = t
        cv2.rectangle(img, (x - 3, y - 3), (x + w + 2, y + h + 2), (230, 230, 240), 3)

    def layout(self):
        x, y, w, h = self.box
        return [x / FW, y / FH, w / FW, h / FH]


def _bed(tl: Timeline, st: list[str], blips: list[float], seed: int, mood: dict[str, str], level=-11.0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = len(st) * SR // FPS
    y = np.zeros(n, np.float32)
    beds = {m: sounds.music(40, rng, m) for m in {"menu", *mood.values()}}
    lab = [mood.get(s, "menu") if s != "pause" else "" for s in st]
    a = 0
    for i in range(1, len(st) + 1):
        if i == len(st) or lab[i] != lab[a]:
            if lab[a]:
                m = (i - a) * SR // FPS
                seg = np.tile(beds[lab[a]], m // len(beds[lab[a]]) + 1)[:m].copy()
                k = min(m // 2, SR // 4)
                seg[:k] *= np.linspace(0, 1, k)
                seg[m - k:] *= np.linspace(1, 0, k)
                y[a * SR // FPS:a * SR // FPS + m] += seg * sounds.db(level)
            a = i
    b = sounds.sfx("blip", 0.12, rng) * sounds.db(level - 1)
    for t in blips:
        k = int(t * SR)
        y[k:k + len(b)] += b[: max(0, n - k)]
    return y


class Runner:
    """Lantern Run: side-scroller. The autopilot jumps each spike; scripted events cost flames or end the boss."""
    GROUND = 850
    PX = 620

    def __init__(self, s: Script, tl: Timeline, n: int):
        self.rng = np.random.default_rng(77)
        self.st, self.shots = states(tl, n)
        self.n = n
        self.cam = Cam(Person("kit", tl, n, 107), 40, 690, 470, 350, 205, (255, 120, 200))
        speed = {"menu": 0, "pause": 0, "run": 9, "demo": 11, "swarm": 15, "boss": 6, "boss_low": 6, "over": 0}
        self.scroll = np.cumsum([speed.get(x, 9) for x in self.st]).astype(float)
        self.falls = [i for i, k in self.shots if k == "trapdoor"]
        self.hits = [i for i, k in self.shots if k == "hit"]
        self.wins = [i for i, k in self.shots if k == "win"]
        v = np.diff(self.scroll, prepend=0.0)
        for f in self.falls:                                    # the world stops while the lantern falls
            v[f:f + 100] = 0
        self.scroll = np.cumsum(v)
        self.obst = self.course()
        self.y, self.jumps = self.play()
        self.bosshits = [int(x["start"] * FPS) for x in tl.sounds if x["label"] == "hit"] + self.wins
        self.booms = [int(x["start"] * FPS) for x in tl.sounds if x["label"] == "explosion"]
        self.make_art()
        self.cuts = self._cuts()
        self.layout = {"kind": "gameplay_with_facecam", "content_box": [0, 0, 1, 1], "speaker_box": self.cam.layout()}

    def _cuts(self):
        out = []
        for i in range(1, self.n):
            a, b = self.st[i - 1], self.st[i]
            full = {"menu": "menu", "pause": "pause", "boss": "boss", "boss_low": "boss"}
            if full.get(a, "cave") != full.get(b, "cave"):
                out.append({"t": round(i / FPS, 3), "kind": "content", "to": full.get(b, "cave")})
        for f in self.falls:
            out.append({"t": round((f + 45) / FPS, 3), "kind": "content", "to": "fall_black"})
            out.append({"t": round((f + 100) / FPS, 3), "kind": "content", "to": "cave"})
        return sorted(out, key=lambda c: c["t"])

    def course(self):
        xs, x = [], 1800.0
        end = self.scroll[-1] + 4000
        while x < end:
            xs.append((x, int(self.rng.integers(1, 4)), self.rng.random() < 0.3))
            x += float(self.rng.uniform(420, 820))
        return xs

    def play(self):
        """Jump arcs timed so each spike group is cleared."""
        y = np.zeros(self.n)
        jumps = []
        ox = np.array([o[0] for o in self.obst])
        i = 0
        while i < self.n - 1:
            v = self.scroll[i + 1] - self.scroll[i]
            if v > 0:
                lead = 13 * v
                wx = self.scroll[i] + self.PX
                k = np.searchsorted(ox, wx)
                if k < len(ox) and ox[k] - wx < lead + v and self.st[i] not in ("boss", "boss_low"):
                    m = min(34, self.n - i)
                    p = np.arange(m) / 34
                    y[i:i + m] = 4 * 235 * p * (1 - p)
                    jumps.append(i)
                    i += m
                    continue
                if self.st[i] in ("boss", "boss_low") and self.rng.random() < 0.012:
                    m = min(34, self.n - i)
                    p = np.arange(m) / 34
                    y[i:i + m] = 4 * 260 * p * (1 - p)
                    jumps.append(i)
                    i += m
                    continue
            i += 1
        return y, jumps

    def bed(self, tl):
        return _bed(tl, self.st, [j / FPS for j in self.jumps], 3, {"run": "run", "demo": "run", "swarm": "tense", "boss": "tense", "boss_low": "tense"})

    def make_art(self):
        def strip(top, bot, seed, w=3840):
            """Seamless cave silhouette: ceiling and floor spikes drawn twice so it wraps."""
            r = np.random.default_rng(seed)
            m = np.zeros((FH, w), np.uint8)
            for _ in range(46):
                x, d, ww = int(r.integers(0, w)), int(r.integers(60, top)), int(r.integers(50, 170))
                for off in (-w, 0, w):
                    cv2.fillPoly(m, [np.array([(x - ww + off, 0), (x + ww + off, 0), (x + off, d)])], 255, cv2.LINE_AA)
            for _ in range(40):
                x, d, ww = int(r.integers(0, w)), int(r.integers(50, bot)), int(r.integers(60, 200))
                for off in (-w, 0, w):
                    cv2.fillPoly(m, [np.array([(x - ww + off, FH), (x + ww + off, FH), (x + off, FH - 200 - d)])], 255, cv2.LINE_AA)
            return m
        self.pal = {"cave": ((36, 26, 66), (92, 56, 108), (58, 38, 84), (30, 20, 46)),
                    "purple": ((58, 22, 82), (140, 60, 130), (90, 36, 104), (44, 16, 58)),
                    "boss": ((14, 44, 66), (60, 130, 140), (30, 82, 98), (12, 34, 48))}
        self.art = {}
        far, near = strip(330, 260, 1), strip(200, 130, 2)
        for k, (a, b, c, d) in self.pal.items():
            ff = np.zeros((FH, 3840 + FW, 3), np.uint8)
            xx = np.arange(3840 + FW) * 2 * np.pi / 1920            # light that repeats with the strip, so no seam
            yy = np.exp(-((np.arange(FH) - 430) / 300.0) ** 2)
            lit = (0.5 + 0.5 * np.cos(xx))[None, :, None] * yy[:, None, None] * 0.35
            base = np.clip(vgrad(3840 + FW, FH, a, b) + lit * np.array(b[::-1]) * 1.6, 0, 255).astype(np.uint8)
            fm = np.concatenate([far, far[:, :FW]], 1)[..., None] > 127
            ff[:] = np.where(fm, np.array(c[::-1], np.uint8), base)
            nm = np.concatenate([near, near[:, :FW]], 1)
            self.art[k] = (ff, nm, np.array(d[::-1], np.uint8))
        self.crystals = [(float(x), int(self.rng.integers(18, 60)), int(self.rng.integers(0, 3))) for x in np.arange(0, self.scroll[-1] + 4000, 260)]

    def theme(self, i):
        if self.st[i] in ("boss", "boss_low"):
            return "boss"
        paused = [j for j, k in self.shots if k == "pause"]
        return "purple" if paused and i > paused[0] else "cave"

    def flames(self, i):
        f = 3
        for h in self.hits:
            if h <= i and (h > 10):
                f -= 1
        for j, k in self.shots:                                  # health refills at a new area
            if k in ("pause", "boss") and j <= i:
                f = 3 - sum(1 for h in self.hits if j < h <= i)
        return max(1, f)

    def frame(self, i: int) -> np.ndarray:
        st = self.st[i]
        th = self.theme(i)
        ff, nm, dark = self.art[th]
        sc = self.scroll[i]
        o = int(sc * 0.25) % 3840
        img = ff[:, o:o + FW].copy()
        shake = 0
        for b in self.booms + self.hits:
            if 0 <= i - b < 12:
                shake = int(10 * np.sin((i - b) * 2.4) * (1 - (i - b) / 12))
        G = self.GROUND + shake
        cv2.rectangle(img, (0, G), (FW, FH), dark.tolist(), -1)
        edge = (int(dark[0]) + 70, int(dark[1]) + 60, int(dark[2]) + 70)
        cv2.rectangle(img, (0, G), (FW, G + 10), edge, -1)
        for x in range(-int(sc) % 120, FW, 120):
            cv2.line(img, (x, G + 40), (x - 40, G + 200), edge, 3)
        for x, h, c in self.crystals:
            sx = x - sc * 0.6
            if -80 < sx < FW + 80:
                col = [(220, 190, 90), (200, 110, 220), (120, 220, 170)][c]
                cv2.fillPoly(img, [np.array([(int(sx) - h // 3, G), (int(sx), G - h * 2), (int(sx) + h // 3, G)])], col, cv2.LINE_AA)
        fall = next((i - f for f in self.falls if 0 <= i - f < 100), None)
        if st not in ("menu",):
            for x, m, bat in self.obst:
                sx = x - sc
                if -200 < sx < FW + 200 and st not in ("boss", "boss_low"):
                    for q in range(m):
                        a = int(sx + (q - m / 2) * 52)
                        cv2.fillPoly(img, [np.array([(a, G), (a + 26, G - 78), (a + 52, G)])], (210, 214, 236), cv2.LINE_AA)
                        cv2.line(img, (a + 26, G - 78), (a + 40, G), (150, 150, 190), 3, cv2.LINE_AA)
                    if bat:
                        by = int(330 + 40 * np.sin(i * 0.09 + x))
                        w = int(26 * np.sin(i * 0.6 + x))
                        cv2.fillPoly(img, [np.array([(int(sx) - 64, by - w), (int(sx), by + 14), (int(sx) + 64, by - w), (int(sx), by - 10)])], (50, 36, 60), cv2.LINE_AA)
        if any(0 < f - i < 200 for f in self.falls) or (fall is not None and fall < 45):      # the gold-framed door
            f = next(f for f in self.falls if -45 < f - i < 200)
            dx = int(self.PX + max(0, self.scroll[min(f, self.n - 1)] - sc) + 40)
            cv2.rectangle(img, (dx - 80, G - 230), (dx + 80, G), (60, 190, 250), -1)
            cv2.rectangle(img, (dx - 58, G - 208), (dx + 58, G), (18, 10, 16), -1)
            glow_c = (120, 230, 255)
            cv2.circle(img, (dx, G - 262), 20 + int(4 * np.sin(i * 0.3)), glow_c, -1, cv2.LINE_AA)
        won = bool(self.wins) and i >= self.wins[0]              # once beaten, the moth stays beaten
        if (st in ("boss", "boss_low") and not won) or any(0 <= i - w < 150 for w in self.wins):
            self.moth(img, i, G)
        if fall is not None:
            y = G - 60 + int(0.5 * 1.6 * fall ** 2)
        else:
            y = G - 52 - int(self.y[i])
        if st != "menu":
            hurt = any(0 <= i - h < 40 for h in self.hits)
            if not (hurt and i // 3 % 2):
                self.lantern(img, self.PX, y, i)
        if fall is not None and fall >= 45:
            img[:] = (10, 6, 10)
            stamp(img, text_sprite("IT WAS A HOLE", 64, (240, 200, 120)), 720, 480)
        for b in self.booms:
            if 0 <= i - b < 24:
                r = int(40 + 14 * (i - b))
                cv2.circle(img, (1250 + (b * 37) % 400, 420 + (b * 53) % 260), r, (90, 180, 255), max(2, 26 - (i - b)), cv2.LINE_AA)
        self.hud(img, i, st)
        self.cam.draw(img, i)
        return img

    def lantern(self, img, x, y, i):
        ov = img[max(0, y - 170):y + 170, x - 170:x + 170]
        if ov.size:
            if not hasattr(self, "_g"):
                yy, xx = np.mgrid[-170:170, -170:170]
                self._g = (np.exp(-(xx ** 2 + yy ** 2) / 9000)[..., None] * np.array([60, 140, 210])).astype(np.uint8)
            cv2.add(ov, self._g[:ov.shape[0]], dst=ov)
        cv2.rectangle(img, (x - 30, y - 34), (x + 30, y + 40), (40, 44, 60), -1)
        cv2.rectangle(img, (x - 22, y - 26), (x + 22, y + 32), (120, 220, 255), -1)
        fl = int(6 * np.sin(i * 0.9))
        cv2.ellipse(img, (x, y + 8), (11, 20 + fl), 0, 0, 360, (40, 130, 255), -1, cv2.LINE_AA)
        cv2.ellipse(img, (x, y - 40), (20, 16), 0, 180, 360, (40, 44, 60), 6, cv2.LINE_AA)
        leg = int(14 * np.sin(i * 0.7))
        cv2.line(img, (x - 12, y + 40), (x - 12 + leg, y + 54), (40, 44, 60), 7, cv2.LINE_AA)
        cv2.line(img, (x + 12, y + 40), (x + 12 - leg, y + 54), (40, 44, 60), 7, cv2.LINE_AA)

    def moth(self, img, i, G):
        w = next((w for w in self.wins if 0 <= i - w < 150), None)
        cx, cy = int(1330 + 170 * np.sin(i * 0.031)), int(400 + 90 * np.sin(i * 0.047))
        if w is not None:
            r = np.random.default_rng(5)
            q = i - w
            for _ in range(140):
                a, v = r.uniform(0, 6.28), r.uniform(3, 17)
                px, py = int(cx + np.cos(a) * v * q), int(cy + np.sin(a) * v * q + 0.12 * q * q)
                cv2.rectangle(img, (px, py), (px + 14, py + 14), tuple(int(c) for c in r.integers(90, 255, 3)), -1)
            stamp(img, text_sprite("MOTH DEFEATED", 96, (255, 226, 120)), 780, 210)
            return
        fl = np.sin(i * 0.35)
        flash = any(0 <= i - b < 8 for b in self.bosshits)
        col = (255, 255, 255) if flash else (150, 120, 190)
        for sgn in (-1, 1):
            cv2.ellipse(img, (cx + sgn * 120, cy - 20), (140, int(80 + 34 * fl)), sgn * 24, 0, 360, col, -1, cv2.LINE_AA)
            cv2.ellipse(img, (cx + sgn * 95, cy + 80), (90, int(54 + 20 * fl)), sgn * -20, 0, 360, tuple(int(c * 0.8) for c in col), -1, cv2.LINE_AA)
            cv2.circle(img, (cx + sgn * 130, cy - 20), 26, (60, 200, 250), -1, cv2.LINE_AA)
            cv2.line(img, (cx + sgn * 10, cy - 90), (cx + sgn * 56, cy - 160), (60, 50, 70), 6, cv2.LINE_AA)
        cv2.ellipse(img, (cx, cy + 10), (36, 110), 0, 0, 360, (70, 56, 84), -1, cv2.LINE_AA)
        for sgn in (-1, 1):
            cv2.circle(img, (cx + sgn * 16, cy - 72), 11, (60, 60, 250), -1, cv2.LINE_AA)
        if i % 90 < 45 and self.st[i] in ("boss", "boss_low"):
            q = i % 90
            cv2.circle(img, (int(cx - q * 16), int(cy + 100 + q * 7)), 18, (220, 120, 250), -1, cv2.LINE_AA)

    def hud(self, img, i, st):
        for j in range(3):
            on = j < self.flames(i)
            cv2.ellipse(img, (76 + j * 62, 74), (18, 28), 0, 0, 360, (50, 150, 255) if on else (70, 66, 76), -1, cv2.LINE_AA)
        stamp(img, text_sprite(f"{int(self.scroll[i] / 40):05d} m", 44, (240, 240, 250)), 1640, 50)
        name = {"boss": "THE GLASS CAVERN", "purple": "VIOLET CAVE", "cave": "FIRST CAVE"}[self.theme(i)]
        won = bool(self.wins) and i >= self.wins[0]
        if st in ("boss", "boss_low") and not won:
            left = 9 if st == "boss" else 3
            s0 = next((j for j, k in self.shots if k == "boss_low"), 0)
            left -= sum(1 for b in self.bosshits if s0 < b <= i)
            cv2.rectangle(img, (660, 50), (1260, 84), (40, 36, 50), -1)
            cv2.rectangle(img, (664, 54), (664 + int(592 * max(0, left) / 9), 80), (90, 80, 240), -1)
        stamp(img, text_sprite(name, 30, (225, 215, 240)), 840, 98)
        if self.flames(i) == 1 and st == "boss_low" and not won and i // 12 % 2:
            stamp(img, text_sprite("ONE FLAME LEFT", 40, (255, 120, 90)), 270, 54)
        if st == "menu":
            stamp(img, text_sprite("LANTERN RUN", 150, (255, 214, 120)), 470, 330)
            if i // 20 % 2:
                stamp(img, text_sprite("press start", 48, (230, 230, 240)), 840, 540)
        if st == "pause":
            img[:] = (img * 0.45).astype(np.uint8)
            stamp(img, text_sprite("PAUSED", 120, (240, 240, 250)), 730, 420)


CHAT = [("pim_nights", "evening all"), ("toastgoblin", "magnet!!"), ("vee42", "wave 30 tonight?"), ("otterbyte", "what did you eat"),
        ("mossy_lane", "hello from the bus"), ("kettlefan", "RIP kettle"), ("quietquin", "that music though"), ("pim_nights", "be nice please"),
        ("lemonade_ok", "first time here hi"), ("vee42", "MAGNET"), ("driftwood7", "circle them"), ("toastgoblin", "good toast?"),
        ("otterbyte", "behind you"), ("sunday_ferry", "so close last time"), ("kettlefan", "descale it"), ("pim_nights", "breathe"),
        ("mossy_lane", "crisps??"), ("quietquin", "go on rafe"), ("driftwood7", "no lasers"), ("lemonade_ok", "how do i play this")]


class Orbit:
    """Orbit Salvage: top-down arena. The ship follows a smooth path; the enemy pack obeys the scripted state."""

    def __init__(self, s: Script, tl: Timeline, n: int):
        self.st, self.shots = states(tl, n)
        self.n = n
        self.cam = Cam(Person("rafe", tl, n, 108), 1440, 30, 450, 340, 200, (120, 255, 200))
        r = np.random.default_rng(88)
        self.hits = [i for i, k in self.shots if k == "hit"]
        self.booms = [int(x["start"] * FPS) for x in tl.sounds if x["label"] == "explosion"]
        self.squeeze = next((i for i, k in self.shots if k == "squeeze"), -999)
        self.win = next((i for i, k in self.shots if k == "win"), -999)
        self.over = next((i for i, k in self.shots if k == "over"), 10 ** 9)
        self.last = next((i for i, k in self.shots if k == "last_life"), 10 ** 9)
        t = np.arange(n) / FPS
        rate = {"calm": 0.35, "swarm": 0.9, "demo": 0.75, "last_life": 0.5, "menu": 0, "pause": 0, "over": 0}
        ph = np.cumsum([rate.get(x, 0.4) for x in self.st]) / FPS
        self.x = 700 + 330 * np.sin(ph * 1.31) + 120 * np.sin(ph * 2.7 + 1)
        self.yy = 560 + 230 * np.sin(ph * 1.73 + 0.6) + 80 * np.sin(ph * 3.1)
        demo = np.array([x == "demo" for x in self.st])
        a = np.cumsum(demo) / FPS * 1.5
        w = np.clip(np.convolve(demo.astype(float), np.ones(45) / 45, "same"), 0, 1)
        self.x = self.x * (1 - w) + w * (700 + 430 * np.cos(a))
        self.yy = self.yy * (1 - w) + w * (560 + 360 * np.sin(a))
        if self.squeeze > 0:                                    # held in the middle, then a dash through the gap
            q = self.squeeze
            L = min(260, q)
            k = np.clip((np.arange(n) - (q - L)) / 60, 0, 1) * (np.arange(n) < q + 200)
            dash = np.clip((np.arange(n) - q) / 16, 0, 1)
            tx = 700 + 26 * np.sin(t * 3) + dash * 420
            ty = 560 + 20 * np.cos(t * 2.3) - dash * 300
            back = np.clip((np.arange(n) - q - 120) / 80, 0, 1)
            k = k * (1 - back)
            self.x, self.yy = self.x * (1 - k) + tx * k, self.yy * (1 - k) + ty * k
        self.scrap = r.uniform(0, 1, (26, 3))
        self.en = r.uniform(0, 1, (70, 5))
        sky = vgrad(FW, FH, (10, 14, 34), (24, 16, 44))
        glow(sky, 400, 300, 420, (70, 60, 160), 0.35)
        glow(sky, 1100, 860, 360, (30, 110, 120), 0.30)
        for lim, cnt, seed in ((170, 260, 1), (255, 70, 2)):
            q = np.random.default_rng(seed)
            for _ in range(cnt):
                c = int(q.integers(90, lim))
                cv2.circle(sky, (int(q.integers(0, FW)), int(q.integers(0, FH))), int(q.integers(1, 3)), (c, c, c), -1, cv2.LINE_AA)
        more = sky.copy()                                       # wave thirty really has more stars
        q = np.random.default_rng(3)
        for _ in range(420):
            cv2.circle(more, (int(q.integers(0, FW)), int(q.integers(0, FH))), int(q.integers(1, 4)), (230, 240, 255), -1, cv2.LINE_AA)
        for im in (sky, more):
            cv2.rectangle(im, (1400, 0), (FW, FH), (38, 28, 26), -1)
            cv2.line(im, (1400, 0), (1400, FH), (90, 80, 70), 3)
        self.sky, self.more = sky, more
        self.msgs = []
        tt, j = 6.0, 0
        while tt < n / FPS:
            self.msgs.append((tt, *CHAT[j % len(CHAT)]))
            tt += float(r.uniform(2.2, 9.0))
            j += 1
        out = []
        full = {"menu": "menu", "pause": "pause", "over": "over"}
        for i in range(1, n):
            a0, b0 = full.get(self.st[i - 1], "arena"), full.get(self.st[i], "arena")
            if a0 != b0:
                out.append({"t": round(i / FPS, 3), "kind": "content", "to": b0})
        self.cuts = out
        self.layout = {"kind": "gameplay_with_facecam_and_chat", "content_box": [0, 0, 1400 / FW, 1], "speaker_box": self.cam.layout(),
                       "chat_box": [1400 / FW, 400 / FH, 520 / FW, 680 / FH]}

    def bed(self, tl):
        return _bed(tl, self.st, [i / FPS for i in range(self.n) if self.st[i] == "swarm" and i % 7 == 0], 4,
                    {"calm": "calm", "demo": "calm", "swarm": "tense", "last_life": "tense", "over": "menu"})

    def wave(self, i):
        t = i / FPS
        marks = [(0, 1)] + [(e, w) for e, w in ((self.n * .10 / FPS, 3), (self.n * .20 / FPS, 6), (self.n * .30 / FPS, 7), (self.n * .42 / FPS, 9),
                 (self.n * .5 / FPS, 12), (self.n * .6 / FPS, 16), (self.n * .67 / FPS, 19), (self.last / FPS, 29), (self.win / FPS, 30))]
        return max(w for e, w in marks if e <= t)

    def frame(self, i: int) -> np.ndarray:
        st = self.st[i]
        won = i >= self.win > 0
        img = (self.more if won else self.sky).copy()
        t = i / FPS
        x, y = float(self.x[i]), float(self.yy[i])
        j = min(i + 3, self.n - 1)
        ang = np.arctan2(self.yy[j] - y + 1e-6, self.x[j] - x + 1e-6)
        if st not in ("menu", "over"):
            for a, b, c in self.scrap[: 14 if st != "last_life" else 6]:
                sx, sy = int((a * 1400 + t * 22 * (c - 0.5)) % 1380), int((b * 1080 + t * 16 * (a - 0.5)) % 1060)
                cv2.rectangle(img, (sx - 9, sy - 9), (sx + 9, sy + 9), (170, 170, 178), -1)
                cv2.rectangle(img, (sx - 4, sy - 4), (sx + 4, sy + 4), (120, 120, 130), -1)
            self.enemies(img, i, st, x, y)
            if st == "swarm" or (self.win > 0 and 0 <= i - self.win < 25):
                for q in range(6):
                    d = ((i * 26 + q * 120) % 720)
                    cv2.circle(img, (int(x + np.cos(ang) * d), int(y + np.sin(ang) * d)), 6, (120, 255, 255), -1, cv2.LINE_AA)
            hurt = any(0 <= i - h < 40 for h in self.hits)
            if not (hurt and i // 3 % 2):
                R = np.array([[np.cos(ang), -np.sin(ang)], [np.sin(ang), np.cos(ang)]])
                tri = (np.array([(34, 0), (-24, -22), (-12, 0), (-24, 22)]) @ R.T + (x, y)).astype(int)
                fl = (np.array([(-14, -9), (-14 - 26 - 8 * np.sin(i), 0), (-14, 9)]) @ R.T + (x, y)).astype(int)
                cv2.fillPoly(img, [fl], (60, 170, 255), cv2.LINE_AA)
                cv2.fillPoly(img, [tri], (240, 230, 210), cv2.LINE_AA)
        for b in self.booms:
            q = i - b
            if 0 <= q < 26:
                r = np.random.default_rng(b)
                bx, by = int(r.uniform(250, 1150)), int(r.uniform(200, 880))
                if self.win > 0 and abs(b - self.win) < 60:
                    bx, by, q = 700, 560, q * 2
                cv2.circle(img, (bx, by), 20 + 12 * q, (70, 190, 255), max(2, 30 - q), cv2.LINE_AA)
                cv2.circle(img, (bx, by), 6 + 7 * q, (200, 240, 255), max(2, 18 - q), cv2.LINE_AA)
        cv2.rectangle(img, (1400, 0), (FW, FH), (38, 28, 26), -1)
        cv2.line(img, (1400, 0), (1400, FH), (90, 80, 70), 3)
        if any(0 <= i - h < 6 for h in self.hits):
            img[:, :1400] = cv2.addWeighted(img[:, :1400], 0.6, np.full_like(img[:, :1400], (60, 60, 255)), 0.4, 0)
        self.hud(img, i, st, won)
        self.cam.draw(img, i)
        return img

    def enemies(self, img, i, st, x, y):
        t = i / FPS
        red = (70, 70, 235)
        if st == "last_life" and i < self.win:
            prog = np.clip((i - self.last) / max(1, self.squeeze - self.last), 0, 1)
            rad = 520 - 350 * prog
            if i > self.squeeze:
                rad = max(60, 170 - 6 * (i - self.squeeze))
            m = 34
            for q in range(m):
                a = 2 * np.pi * q / m + t * 0.35
                gap = abs((a + 0.62 + np.pi) % (2 * np.pi) - np.pi)
                if gap < 0.22 + 0.25 * (1 - prog):              # the one gap, top right
                    continue
                self.foe(img, 700 + rad * np.cos(a), 560 + rad * np.sin(a) * 0.92, red, i + q)
            return
        cnt = {"swarm": 56, "demo": 30}.get(st, 9)
        if self.win > 0 and 0 <= i - self.win < 400:
            cnt = 0
        for q in range(cnt):
            a, b, c, d, e = self.en[q]
            if st == "demo":                                    # they trail behind on the circle
                k = max(0, i - 14 - int(q * 2.2))
                ex, ey = self.x[k] + 26 * (a - 0.5) * 3, self.yy[k] + 26 * (b - 0.5) * 3
            else:
                sp = 0.5 + (1.3 if st == "swarm" else 0.35) * c
                ex = 700 + 640 * np.cos(sp * t * 0.7 + 6.28 * a) * (0.45 + 0.55 * d)
                ey = 560 + 470 * np.sin(sp * t * 0.9 + 6.28 * b) * (0.45 + 0.55 * e)
            self.foe(img, ex, ey, red if q % 4 else (90, 130, 255), i + q * 5)

    @staticmethod
    def foe(img, ex, ey, col, k):
        r = 17 + int(3 * np.sin(k * 0.3))
        cv2.circle(img, (int(ex), int(ey)), r, col, -1, cv2.LINE_AA)
        cv2.circle(img, (int(ex) - 5, int(ey) - 4), 4, (255, 255, 255), -1, cv2.LINE_AA)
        cv2.circle(img, (int(ex) + 6, int(ey) - 4), 4, (255, 255, 255), -1, cv2.LINE_AA)

    def hud(self, img, i, st, won):
        lost = sum(1 for h in self.hits if h <= i)
        ships = 3 - (1 if lost >= 2 else 0) - (1 if lost >= 3 else 0)
        ships = {True: 0}.get(i >= self.over, 1 if i >= self.last else ships)
        for q in range(3):
            c = (240, 230, 210) if q < ships else (80, 74, 70)
            cv2.fillPoly(img, [np.array([(50 + q * 56, 84), (70 + q * 56, 38), (90 + q * 56, 84)])], c, cv2.LINE_AA)
        stamp(img, text_sprite(f"WAVE {self.wave(i)}", 52, (255, 230, 140)), 590, 34)
        stamp(img, text_sprite(f"{int(i * 1.7) // 10 * 10:06d}", 44, (230, 236, 250)), 1190, 40)
        shown = [m for m in self.msgs if m[0] <= i / FPS][-9:]
        for q, (_, who, msg) in enumerate(shown):
            col = [(255, 170, 120), (140, 220, 255), (190, 255, 160), (255, 150, 220)][len(who) % 4]
            stamp(img, text_sprite(who, 26, col), 1430, 430 + q * 70)
            stamp(img, text_sprite(msg, 26, (225, 225, 232), "regular"), 1430, 460 + q * 70)
        if st == "last_life" and i // 12 % 2 and not won:
            stamp(img, text_sprite("LAST SHIP", 44, (255, 110, 90)), 600, 110)
        if won and i - self.win < 130:
            stamp(img, text_sprite("WAVE 30", 170, (255, 226, 120)), 350, 420)
        if st == "menu":
            stamp(img, text_sprite("ORBIT SALVAGE", 130, (255, 214, 120)), 170, 400)
            stamp(img, text_sprite("one ship / forty waves", 46, (210, 220, 240)), 440, 570)
        if st == "pause":
            img[:, :1400] = (img[:, :1400] * 0.4).astype(np.uint8)
            cv2.circle(img, (700, 400), 90, (230, 230, 230), -1, cv2.LINE_AA)
            cv2.rectangle(img, (650, 450), (750, 520), (230, 230, 230), -1)
            for sx in (664, 736):
                cv2.circle(img, (sx, 400), 24, (40, 30, 40), -1, cv2.LINE_AA)
            stamp(img, text_sprite("PAUSED", 90, (240, 240, 250)), 530, 560)
        if st == "over":
            stamp(img, text_sprite("GAME OVER", 160, (255, 110, 90)), 210, 420)
