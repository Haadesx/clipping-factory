"""Who is on screen, in which layout, and how the crop window moves.

The camera behaves like an operator with a locked-off head: it holds, it cuts when the speaker or the shot
changes, and it only pans when the subject has clearly left the comfortable zone. All thresholds are house
rules held in the style's ``framing`` block.

A picture cut or an edit join is always a ``hold`` key followed by a new one; see ``CropKey``.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from statistics import median

from clipfactory.core.models import (
    Analysis,
    Box,
    CropKey,
    LayoutSpan,
    Panel,
    Region,
    Source,
    SpeakerTurn,
    Track,
    Word,
)

from .styles import Framing, Profile
from .timeline import Timeline

FULL = Box(x=0, y=0, w=1, h=1)
GAP_PX = 6                    # line between stacked panels, on a 1080 px short side
SWITCH_LEAD_S = 0.10          # cut to a speaker just before the first word, as a vision mixer would
FACECAM_MAX_H = 0.36          # without classified shots: a face smaller than this, parked near an edge, is a facecam
WINDOW_TRIM = 0.006           # a webcam window is found to within a pixel of 320; its border must not show
STEP_S = 0.1
MAX_FACE_H = 0.62             # forehead to chin, as a share of the crop
WEBCAM_SLACK = 1.8            # a webcam is small in the source: a soft face beats showing the desktop around it


@dataclass
class Shot:
    """A run of output frames with no cut in it: one kept piece of one source shot."""
    f0: int
    f1: int
    src0: float
    src1: float
    kind: str                                            # start | join | scene
    faces: list[Track] = field(default_factory=list)
    view: str | None = None                              # the analyser's kind of shot; None: not classified
    cam: Region | None = None
    screen: Region | None = None                         # the slide or game beside the webcam


@dataclass
class Beat:
    """A run of output frames with one layout and one subject."""
    f0: int
    f1: int
    layout: str
    tracks: tuple[int, ...] = ()


def shots(tl: Timeline, analysis: Analysis) -> list[Shot]:
    """Only camera cuts end a shot: when a slide changes beside a webcam, the framing stays."""
    out: list[Shot] = []
    cuts = analysis.camera_cuts
    fps = float(tl.fps)
    for k, p in enumerate(tl.pieces):
        edges = [(p.f0, p.src0, "join" if k else "start")]
        for c in cuts:
            f = p.f0 + round((c - p.src0) / p.speed * fps)
            if p.f0 < f < p.f1:
                edges.append((f, c, "scene"))
        if k and any(tl.pieces[k - 1].src1 - 1e-3 <= c <= p.src0 + 1e-3 for c in cuts):
            edges[0] = (p.f0, p.src0, "scene")
        for n, (f, t, kind) in enumerate(edges):
            f1, t1 = (edges[n + 1][0], edges[n + 1][1]) if n + 1 < len(edges) else (p.f1, p.src1)
            if f1 > f:
                out.append(Shot(f, f1, t, t1, kind))
    for s in out:
        s.faces = [t for t in analysis.tracks if t.kind == "face" and coverage(t, s.src0, s.src1) >= 0.5]
        mid = (s.src0 + s.src1) / 2
        s.view = next((k.kind for k in analysis.shots if k.start <= mid < k.end), None)
        s.cam = analysis.region("facecam", s.src0, s.src1)
        s.screen = analysis.region("screen", s.src0, s.src1) or analysis.region("content", s.src0, s.src1)
    return out


def box_at(track: Track, t: float, max_gap: float = 1.0) -> Box | None:
    pts = track.points
    lo, hi = 0, len(pts)
    while lo < hi:
        m = (lo + hi) // 2
        if pts[m].t < t:
            lo = m + 1
        else:
            hi = m
    a, b = (pts[lo - 1] if lo else None), (pts[lo] if lo < len(pts) else None)
    if a and b and b.t - a.t <= max_gap:
        u = (t - a.t) / (b.t - a.t) if b.t > a.t else 0.0
        return Box(**{k: getattr(a.box, k) + (getattr(b.box, k) - getattr(a.box, k)) * u for k in "xywh"})
    near = min((p for p in (a, b) if p), key=lambda p: abs(p.t - t), default=None)
    return near.box if near and abs(near.t - t) <= max_gap / 2 else None


def coverage(track: Track, a: float, b: float) -> float:
    n = max(3, int((b - a) / STEP_S))
    return sum(box_at(track, a + (b - a) * (k + 0.5) / n) is not None for k in range(n)) / n


def median_box(track: Track, a: float, b: float) -> Box | None:
    n = max(3, int((b - a) / STEP_S))
    got = [x for k in range(n) if (x := box_at(track, a + (b - a) * (k + 0.5) / n))]
    return Box(**{k: median(getattr(g, k) for g in got) for k in "xywh"}) if got else None


def _speaking(track: Track, a: float, b: float) -> float:
    v = [p.speaking for p in track.points if a <= p.t <= b and p.speaking is not None]
    return sum(v) / len(v) if v else 0.0


def track_for(speaker: str | None, faces: Sequence[Track], a: float, b: float) -> Track | None:
    """The face that is talking: by diarised name first, then by mouth activity, then the biggest."""
    if not faces:
        return None
    named = [t for t in faces if speaker is not None and t.speaker == speaker]
    pool = named or [t for t in faces if speaker is None or t.speaker is None] or None
    if pool is None:
        return None
    return max(pool, key=lambda t: (round(_speaking(t, a, b), 2), (m.h if (m := median_box(t, a, b)) else 0), -t.id))


def is_facecam(track: Track, shot: Shot) -> bool:
    b = median_box(track, shot.src0, shot.src1)
    if not b:
        return False
    cx, cy = b.x + b.w / 2, b.y + b.h / 2
    if shot.view:
        w = shot.cam.box if shot.cam else None
        return w is not None and w.x <= cx <= w.x + w.w and w.y <= cy <= w.y + w.h
    if b.h > FACECAM_MAX_H:
        return False
    return (cx < 0.3 or cx > 0.7) and (cy < 0.4 or cy > 0.6)


def _window(aspect_px: float, src_aspect: float, h: float) -> tuple[float, float]:
    """(w, h) in source shares for a crop of ``h`` with the panel's pixel aspect."""
    w = h * aspect_px / src_aspect
    return (1.0, src_aspect / aspect_px) if w > 1.0 else (w, h)


class Camera:
    def __init__(self, tl: Timeline, analysis: Analysis, source: Source, profile: Profile, cfg: Framing):
        self.tl, self.analysis, self.source, self.profile, self.cfg = tl, analysis, source, profile, cfg
        self.src_aspect = source.width / source.height
        self.fps = float(tl.fps)
        self.by_id = {t.id: t for t in analysis.tracks}

    # ---------------------------------------------------------- windows
    def _min_h(self, dest: Box, slack: float = 1.0) -> float:
        return min(1.0, dest.h * self.profile.height / (self.source.height * self.cfg.max_upscale * slack))

    def base_window(self, face: Box | None, dest: Box, wanted: float | None = None, slack: float = 1.0) -> tuple[float, float]:
        aspect = dest.w * self.profile.width / (dest.h * self.profile.height)
        h = 1.0
        if face:
            h = min(1.0, max(self._min_h(dest, slack), face.h / (wanted or self.cfg.face_h)))
        return _window(aspect, self.src_aspect, h)

    def _aim(self, face: Box, w: float, h: float, others: Sequence[Box], eye_y: float) -> tuple[float, float]:
        cx = face.x + face.w / 2
        eye = face.y + face.h * 0.42
        x, y = cx - w / 2, eye - eye_y * h
        for o in others:                                 # never slice a neighbour's face with the frame edge
            for edge, sign in ((x, 1), (x + w, -1)):
                if o.x < edge < o.x + o.w:
                    shift = (o.x + o.w - edge) if sign > 0 else -(edge - o.x)
                    if abs(shift) <= 0.22 * w:
                        x += shift
        return min(max(x, 0.0), 1.0 - w), min(max(y, 0.0), 1.0 - h)

    # ---------------------------------------------------------- paths
    def path(self, track: Track | None, shot: Shot, f0: int, f1: int, dest: Box, zoom: float, push: float = 1.0,
             eye_y: float | None = None, wanted: float | None = None, centre: Box | None = None, bounds: Box | None = None, slack: float = 1.0,
             window: Box | None = None, cause: str | None = None) -> list[CropKey]:
        """Keys for one uncut run. Holds; pans only when the face leaves the dead zone and stays out.

        ``bounds`` is a region the window may not leave, such as the webcam rectangle inside a game capture.
        ``window`` is a crop chosen by the caller. ``cause`` says why this run starts here."""
        if window:
            return [CropKey(out_t=self.tl.t(f0), box=window, ease="hold", cause=cause)]
        cfg = self.cfg
        eye = cfg.eye_y if eye_y is None else eye_y
        a = shot.src0 + (f0 - shot.f0) / self.fps
        b = shot.src0 + (f1 - shot.f0) / self.fps
        face = median_box(track, a, min(b, a + 1.2)) if track else None
        w, h = self.base_window(face, dest, wanted, slack)
        if bounds:
            k = min(bounds.w / w, bounds.h / h)
            w, h = w * k, h * k
        floor_h = self._min_h(dest, 1.25 * slack) if not bounds else h / 1.3
        z = min(zoom, max(1.0, h / floor_h)) if zoom > 1 else 1.0
        if face and z > 1:                               # a close-up is already tight: do not crop the head
            z = max(1.0, min(z, MAX_FACE_H * h / face.h))
        w, h = w / z, h / z
        t0, t1 = self.tl.t(f0), self.tl.t(f1)
        if face is None:
            c = centre or FULL
            x = min(max(c.x + c.w / 2 - w / 2, 0.0), 1 - w)
            y = min(max(c.y + c.h / 2 - h / 2, 0.0), 1 - h)
            keys = [CropKey(out_t=t0, box=Box(x=x, y=y, w=w, h=h), ease="hold", cause=cause)]
            return self._push(keys, t1, push)
        if bounds:
            x, y = self._aim(face, w, h, (), eye)
            x, y = min(max(x, bounds.x), bounds.x + bounds.w - w), min(max(y, bounds.y), bounds.y + bounds.h - h)
            return [CropKey(out_t=t0, box=Box(x=x, y=y, w=w, h=h), ease="hold", cause=cause)]
        others = [m for t in shot.faces if track and t.id != track.id and (m := median_box(t, a, b))]
        x, y = self._aim(face, w, h, others, eye)
        keys = [CropKey(out_t=t0, box=Box(x=x, y=y, w=w, h=h), ease="hold", cause=cause)]
        if push > 1.0:
            # A push drifts towards where the face is on average, so it never needs a second move.
            whole = median_box(track, a, b) or face
            x, y = self._aim(whole, w, h, others, eye)
            keys = [CropKey(out_t=t0, box=Box(x=x, y=y, w=w, h=h), ease="hold", cause=cause)]
            return self._push(keys, t1, push, whole)
        out_since: float | None = None
        t = a
        move = cfg.move_s
        while t < b - move * 0.8:
            now = box_at(track, t)
            if now is None:
                t += STEP_S
                continue
            tx, ty = self._aim(now, w, h, others, eye)
            off = max(abs(tx - x) / w, abs(ty - y) / h * 0.8)
            if off <= cfg.dead_zone:
                out_since = None
            elif out_since is None:
                out_since = t
            elif t - out_since >= 0.25 or off > cfg.dead_zone * 2:
                s0 = max(a, t - 0.15)
                ahead = median_box(track, s0 + move, min(b, s0 + move + 0.5)) or now
                nx, ny = self._aim(ahead, w, h, others, eye)
                o0, o1 = t0 + (s0 - a), min(t1, t0 + (s0 - a) + move)
                if o0 <= keys[-1].out_t + 1e-6:
                    keys[-1] = keys[-1].model_copy(update={"ease": "smooth"})
                else:
                    keys.append(CropKey(out_t=o0, box=Box(x=x, y=y, w=w, h=h), ease="smooth", cause="follow"))
                keys.append(CropKey(out_t=o1, box=Box(x=nx, y=ny, w=w, h=h), ease="hold", cause="follow"))
                x, y, out_since = nx, ny, None
                t = s0 + move
                continue
            t += STEP_S
        return keys

    def _push(self, keys: list[CropKey], t1: float, push: float, face: Box | None = None) -> list[CropKey]:
        k = keys[-1]
        if push <= 1.0 or t1 - k.out_t < 0.5:
            return keys
        b = k.box
        w, h = b.w / push, b.h / push
        # Keep the eyes where they are on screen while the frame closes in.
        ax = (face.x + face.w / 2 - b.x) / b.w if face else 0.5
        ay = (face.y + face.h * 0.42 - b.y) / b.h if face else 0.5
        ax, ay = min(max(ax, 0.0), 1.0), min(max(ay, 0.0), 1.0)
        end = Box(x=b.x + (b.w - w) * ax, y=b.y + (b.h - h) * ay, w=w, h=h)
        return [*keys[:-1], k.model_copy(update={"ease": "linear"}), CropKey(out_t=t1, box=end, ease="hold", cause="push")]

    # ---------------------------------------------------------- layout choice
    def beats(self, all_shots: list[Shot], turns: Sequence[tuple[float, float, str | None]]) -> list[Beat]:
        """``turns`` are (out start, out end, speaker)."""
        cfg, tall = self.cfg, self.profile.width / self.profile.height < self.src_aspect * 0.9
        out: list[Beat] = []
        for s in all_shots:
            for b in self._shot_beats(s, turns, tall):
                same = out and out[-1].layout == b.layout and out[-1].tracks == b.tracks
                if same:
                    out[-1].f1 = b.f1
                else:
                    out.append(b)
        # A beat shorter than the minimum hold joins its neighbour unless a picture cut fences it in.
        scene = {s.f0 for s in all_shots if s.kind in ("scene", "start")}
        need = round(cfg.min_hold_s * self.fps)
        k = 0
        while k < len(out):
            b = out[k]
            if b.f1 - b.f0 < need and len(out) > 1:
                if k and b.f0 not in scene:
                    out[k - 1].f1 = b.f1
                    out.pop(k)
                    k = max(0, k - 1)
                    continue
                if k + 1 < len(out) and b.f1 not in scene:
                    out[k + 1].f0 = b.f0
                    out.pop(k)
                    continue
            if k and out[k - 1].layout == b.layout and out[k - 1].tracks == b.tracks:
                out[k - 1].f1 = b.f1
                out.pop(k)
                continue
            k += 1
        return out

    def _shot_beats(self, s: Shot, turns: Sequence[tuple[float, float, str | None]], tall: bool) -> list[Beat]:
        cfg, faces = self.cfg, s.faces
        t0, t1 = self.tl.t(s.f0), self.tl.t(s.f1)
        here = [(max(a, t0), min(b, t1), sp) for a, b, sp in turns if b > t0 and a < t1]
        if not faces:
            if not tall:
                return [Beat(s.f0, s.f1, "full")]
            if s.view == "screen_share":                 # cropping a slide cuts its words
                return [Beat(s.f0, s.f1, "letterbox_blur")]
            return [Beat(s.f0, s.f1, "letterbox_blur" if cfg.no_face == "letterbox_blur" else "single")]
        cams = [f for f in faces if is_facecam(f, s)]
        if s.view and cams:                              # a face on the slide or in the game is not a speaker
            faces = cams[:1]
        if len(faces) == 1 and cams and cfg.facecam == "stack" and tall:
            return [Beat(s.f0, s.f1, "stack_content", (cams[0].id,))]
        if len(faces) == 1 and cams and not tall:
            return [Beat(s.f0, s.f1, "full")]
        if not tall:
            return [Beat(s.f0, s.f1, "full", tuple(f.id for f in faces))]
        boxes = {f.id: median_box(f, s.src0, s.src1) for f in faces}
        ordered = sorted(faces, key=lambda f: boxes[f.id].x if boxes[f.id] else 0.0)
        if len(faces) == 1:
            return [Beat(s.f0, s.f1, "single", (faces[0].id,))]
        # Everyone fits in one window: a two-shot, no switching needed.
        w, _ = self.base_window(None, FULL)
        got = [b for b in boxes.values() if b]
        if max(b.x + b.w for b in got) - min(b.x for b in got) <= w * 0.86:
            return [Beat(s.f0, s.f1, "single", tuple(f.id for f in ordered))]
        talking = []
        for a, b, sp in here:
            t = track_for(sp, faces, self.tl.to_src(a), self.tl.to_src(b))
            if t is None:
                continue
            if talking and talking[-1][2] == t.id:
                talking[-1] = (talking[-1][0], b, t.id)
            else:
                talking.append((a, b, t.id))
        ids = {t for _, _, t in talking}
        if len(ids) == 2 and cfg.two_speakers != "switch":
            quick = any(b - a < cfg.min_hold_s * 1.5 for a, b, _ in talking[1:]) or len(talking) >= 4
            if cfg.two_speakers == "split" or quick:
                pair = tuple(f.id for f in ordered if f.id in ids)
                return [Beat(s.f0, s.f1, "split2", pair)]
        if not talking:
            big = max(ordered, key=lambda f: boxes[f.id].h if boxes[f.id] else 0.0)
            return [Beat(s.f0, s.f1, "single", (big.id,))] if len(faces) <= 2 else [Beat(s.f0, s.f1, "letterbox_blur")]
        out = []
        for k, (a, _, tid) in enumerate(talking):
            f0 = s.f0 if k == 0 else max(s.f0, self.tl.frame(a - SWITCH_LEAD_S))
            if out:
                out[-1].f1 = f0
            out.append(Beat(f0, s.f1, "single", (tid,)))
        return [b for b in out if b.f1 > b.f0]

    # ---------------------------------------------------------- spans
    def spans(self, all_shots: list[Shot], beats: list[Beat], zooms: Sequence[tuple[int, float]],
              join_zooms: Sequence[tuple[int, float]]) -> list[LayoutSpan]:
        """Step functions of (output frame, zoom), starting at frame 0. A split screen only ever
        changes size to hide a join: punching both people in at once says nothing about either."""
        out = []
        for n, b in enumerate(beats):
            runs = []
            fresh = "speaker" if n and beats[n - 1].layout == b.layout else "layout"
            steps = join_zooms if b.layout == "split2" else zooms
            for s in all_shots:
                f0, f1 = max(b.f0, s.f0), min(b.f1, s.f1)
                if f1 <= f0:
                    continue
                marks = [f0, *[f for f, _ in steps if f0 < f < f1], f1]
                runs += [(s, x, y, _zoom_at(steps, x), s.kind if x == s.f0 else fresh if x == b.f0 else "punch")
                         for x, y in zip(marks, marks[1:], strict=False)]
            out.append(LayoutSpan(out_start=self.tl.t(b.f0), out_end=self.tl.t(b.f1), layout=b.layout, panels=self._panels(b, runs)))
        return out

    def _keys(self, runs, dest: Box, track_id: int | None, punch: bool, **kw) -> list[CropKey]:
        keys: list[CropKey] = []
        cfg = self.cfg.punch
        for s, f0, f1, z, cause in runs:
            tr = self.by_id.get(track_id) if track_id is not None else None
            if tr is not None and tr not in s.faces:
                tr = None
            push = cfg.scale if punch and cfg.mode == "push" else 1.0
            got = self.path(tr, s, f0, f1, dest, z if punch else 1.0, push, cause=cause, **kw)
            for k in got:
                if keys and k.out_t - keys[-1].out_t < 0.5 / self.fps:
                    keys[-1] = k                         # same frame: the later run's key is the cut
                elif keys and k.box == keys[-1].box and keys[-1].ease == "hold" and k.ease == "hold":
                    continue
                else:
                    keys.append(k)
        return keys

    def _panels(self, b: Beat, runs) -> list[Panel]:
        cfg, unit = self.cfg, self.profile.unit
        gap = GAP_PX * unit / self.profile.height
        if b.layout == "split2":
            h = (1 - gap) / 2
            top, bot = Box(x=0, y=0, w=1, h=h), Box(x=0, y=h + gap, w=1, h=h)
            if self.profile.width / self.profile.height > 0.8:     # square: two columns, or each half would hold both people
                g = GAP_PX * unit / self.profile.width
                h = (1 - g) / 2
                top, bot = Box(x=0, y=0, w=h, h=1), Box(x=h + g, y=0, w=h, h=1)
            return [Panel(dest=d, role="speaker", track_id=t, keys=self._keys(runs, d, t, True, eye_y=0.40, wanted=0.40)) for d, t in zip((top, bot), b.tracks, strict=True)]
        if b.layout == "stack_content":
            cam = _trim(runs[0][0].cam.box, self.src_aspect) if runs[0][0].cam else None
            native = self.profile.width / self.src_aspect / self.profile.height   # content at full width, uncropped
            head = cfg.header if cfg.content_fit == "contain" else 0.0
            rest = native if cfg.content_fit == "contain" else 1 - cfg.facecam_share - gap
            face_h = 1 - rest - gap - (head + gap if head else 0.0)
            y0 = head + gap if head else 0.0
            fy, cy = (y0, y0 + face_h + gap) if cfg.facecam_on == "top" else (y0 + rest + gap, y0)
            fd, cd = Box(x=0, y=fy, w=1, h=face_h), Box(x=0, y=cy, w=1, h=rest)
            # Without a known webcam rectangle, stay so tight on the face that the desktop around it cannot show.
            face_kw = {"bounds": cam, "eye_y": 0.46} if cam else {"wanted": 0.66, "eye_y": 0.50, "slack": WEBCAM_SLACK}
            return [Panel(dest=fd, role="facecam", track_id=b.tracks[0], keys=self._keys(runs, fd, b.tracks[0], True, **face_kw)),
                    Panel(dest=cd, role="content", keys=self._keys(runs, cd, None, False, centre=self._content_box(b.tracks[0], runs, cd),
                                                                   window=self._screen_window(runs, cd)))]
        if b.layout == "letterbox_blur":
            keep = 1.0 if runs[0][0].view == "screen_share" else cfg.wide_keep
            box = Box(x=(1 - keep) / 2, y=0, w=keep, h=1)
            return [Panel(dest=FULL, fit="contain_blur", role="full", keys=[CropKey(out_t=self.tl.t(b.f0), box=box, ease="hold", cause=runs[0][4])])]
        if len(b.tracks) > 1:                            # two-shot or wide: centre the group, never zoom past it
            boxes = [m for t in b.tracks if (m := median_box(self.by_id[t], runs[0][0].src0, runs[0][0].src1))]
            x0, x1 = min(k.x for k in boxes), max(k.x + k.w for k in boxes)
            y0, y1 = min(k.y for k in boxes), max(k.y + k.h for k in boxes)
            group = Box(x=x0, y=min(y0, 0.1), w=x1 - x0, h=max(y1 - y0, 0.8 - min(y0, 0.1)))
            return [Panel(dest=FULL, role="group", keys=self._keys(runs, FULL, None, True, centre=group))]
        # An uncropped capture keeps its scoreboard and webcam frame: no zoom while the whole picture is on show.
        capture = b.layout == "full" and any(is_facecam(t, s) for s, *_ in runs for t in s.faces)
        one = b.tracks[0] if b.tracks else None
        return [Panel(dest=FULL, role="speaker" if one is not None else "full", track_id=one, keys=self._keys(runs, FULL, one, not capture))]

    def _screen_window(self, runs, dest: Box) -> Box | None:
        """Just the slide, without the desktop and the webcam round it, when a slide change showed where it is."""
        r = runs[0][0].screen
        if self.cfg.content_fit != "contain" or r is None or r.kind != "screen" or r.conf < 0.6:
            return None
        k = dest.w * self.profile.width / (dest.h * self.profile.height) / self.src_aspect    # window w / h, in source shares
        b, m = r.box, 0.012
        h = max(b.h + 2 * m, (b.w + 2 * m) / k)
        w = h * k
        if w > 0.95 or h > 1:
            return None
        return Box(x=min(max(b.x + b.w / 2 - w / 2, 0), 1 - w), y=min(max(b.y + b.h / 2 - h / 2, 0), 1 - h), w=w, h=h)

    def _content_box(self, cam_id: int, runs, dest: Box) -> Box | None:
        """Aim the content crop at the middle of the slide or game, sliding off the facecam if it would show twice."""
        shot = runs[0][0]
        known = shot.cam.box if shot.cam else None
        cam = known or median_box(self.by_id[cam_id], runs[0][0].src0, runs[0][0].src1)
        w, _ = self.base_window(None, dest)
        if cam is None or w > 0.95:
            return None
        mid = shot.screen.box.x + shot.screen.box.w / 2 if shot.screen else 0.5
        x = min(max(mid - w / 2, 0.0), 1 - w)
        pad = 0.008 if known else cam.w * 2.0            # house rule: a webcam picture is up to five faces wide
        left, right = cam.x - pad, cam.x + cam.w + pad
        if right <= x or left >= x + w:
            return Box(x=x, y=0, w=w, h=1)
        x = min(right, 1 - w) if cam.x < 0.5 else max(left - w, 0.0)
        return Box(x=x, y=0, w=w, h=1)


def _trim(b: Box, src_aspect: float) -> Box:
    dx, dy = WINDOW_TRIM, WINDOW_TRIM * src_aspect
    return Box(x=b.x + dx, y=b.y + dy, w=b.w - 2 * dx, h=b.h - 2 * dy)


def name_speakers(words: Sequence[Word], heard: Sequence[SpeakerTurn]) -> list[Word]:
    """Give words the analyser's speakers when the transcript came without any."""
    if not heard or any(w.speaker for w in words):
        return list(words)
    out = []
    for w in words:
        t = max(heard, key=lambda t: min(t.end, w.end) - max(t.start, w.start))
        out.append(w.model_copy(update={"speaker": t.speaker}) if min(t.end, w.end) > max(t.start, w.start) else w)
    return out


def _zoom_at(zooms: Sequence[tuple[int, float]], f: int) -> float:
    z = 1.0
    for at, v in zooms:
        if at > f:
            break
        z = v
    return z


def zoom_steps(all_shots: list[Shot], tl: Timeline, cfg: Framing, accents: Sequence[tuple[float, float]]) -> list[tuple[int, float]]:
    """Punch-ins. ``accents`` are (out start of the emphasised word, out end of its sentence).

    An edit join inside one shot toggles the size, so the jump reads as a cut to a tighter lens
    rather than a glitch. An accent pushes in on the word and lets go when the sentence is over.
    """
    p = cfg.punch
    fps = float(tl.fps)
    joins = [s.f0 for s in all_shots if s.kind == "join"] if p.hide_joins else []
    scenes = {s.f0 for s in all_shots if s.kind == "scene"}
    events: list[tuple[int, str]] = [(f, "join") for f in joins] + [(f, "scene") for f in scenes]
    if p.mode == "cut":
        for a, b in accents:
            events += [(tl.frame(a) - 1, "in"), (min(tl.frame(b), tl.frame(a) + round(p.max_hold_s * fps)), "out")]
    level, last, last_in = 1.0, 0, -(10**9)
    scale = p.scale if p.mode != "push" else 1.0 + (p.scale - 1.0) * 1.2 + 0.06
    need = round(cfg.min_hold_s * fps)
    out: list[tuple[int, float]] = [(0, 1.0)]
    for f, kind in sorted(events, key=lambda e: (e[0], e[1] != "scene")):
        new = level
        if kind == "scene":
            new = 1.0
        elif kind == "join":
            new = scale if level == 1.0 else 1.0
        elif kind == "in" and level == 1.0 and f - last >= need and f - last_in >= p.min_gap_s * fps:
            if any(0 < j - f < need for j in joins) or any(0 < j - f < need for j in scenes):
                continue
            new, last_in = scale, f
        elif kind == "out" and level > 1.0 and f - last >= need:
            if any(0 < j - f < need for j in joins):
                continue
            new = 1.0
        if new != level:
            level = new
            last = f
            if out[-1][0] == f:
                out[-1] = (f, new)
            else:
                out.append((max(f, 0), new))
    return out


def turns(words: Sequence[Word], tl: Timeline) -> list[tuple[float, float, str | None]]:
    out: list[tuple[float, float, str | None]] = []
    for w in words:
        a, b = tl.to_out(w.start), tl.to_out(w.end)
        if a is None or b is None:
            continue
        if out and out[-1][2] == w.speaker:
            out[-1] = (out[-1][0], b, w.speaker)
        else:
            out.append((a, b, w.speaker))
    return out


def crop_at(keys: Sequence[CropKey], t: float) -> Box:
    """The window at an output time, by the same rules the renderer uses."""
    i = max((n for n, k in enumerate(keys) if k.out_t <= t + 1e-6), default=0)
    a = keys[i]
    if a.ease == "hold" or i + 1 >= len(keys):
        return a.box
    b = keys[i + 1]
    u = min(max((t - a.out_t) / max(b.out_t - a.out_t, 1e-6), 0.0), 1.0)
    if a.ease == "smooth":
        u = u * u * (3 - 2 * u)
    return Box(**{k: getattr(a.box, k) + (getattr(b.box, k) - getattr(a.box, k)) * u for k in "xywh"})


def faces_on_screen(layouts: Sequence[LayoutSpan], analysis: Analysis, tl: Timeline, a: float, b: float) -> list[Box]:
    """Where faces are in the output frame between two output times, sampled every quarter second."""
    out: list[Box] = []
    n = max(2, int((b - a) / 0.25))
    for k in range(n):
        t = a + (b - a) * (k + 0.5) / n
        span = next((s for s in layouts if s.out_start <= t < s.out_end), None)
        if span is None:
            continue
        for p in span.panels:
            win = crop_at(p.keys, t)
            for tr in analysis.tracks:
                f = box_at(tr, tl.to_src(t)) if tr.kind == "face" else None
                if f is None:
                    continue
                x0, x1 = max(f.x, win.x), min(f.x + f.w, win.x + win.w)
                y0, y1 = max(f.y, win.y), min(f.y + f.h, win.y + win.h)
                if x1 - x0 < f.w * 0.4 or y1 - y0 < f.h * 0.4 or p.fit != "cover":
                    continue
                sx, sy = p.dest.w / win.w, p.dest.h / win.h
                out.append(Box(x=p.dest.x + (x0 - win.x) * sx, y=p.dest.y + (y0 - win.y) * sy, w=(x1 - x0) * sx, h=(y1 - y0) * sy))
    return out


# How bad it is to cover each part of a detected face (forehead to chin), top to bottom. House rule: hair and the
# tip of the chin are cheap, eyes and mouth are not.
FACE_COST = ((0.0, 0.12, 0.1), (0.12, 0.28, 0.5), (0.28, 0.84, 1.0), (0.84, 1.0, 0.25))


def face_cover(y0: float, y1: float, x0: float, x1: float, f: Box) -> float:
    """0..about 1: how much of a face a block hides, weighted by what it hides."""
    wide = max(0.0, min(x1, f.x + f.w) - max(x0, f.x)) / max(f.w, 1e-6)
    return wide * sum(w * max(0.0, min(y1, f.y + b * f.h) - max(y0, f.y + a * f.h)) / max(f.h, 1e-6) for a, b, w in FACE_COST)


def free_y(h: float, x0: float, x1: float, want: float, lo: float, hi: float, faces: Sequence[Box], bands: Sequence[tuple[float, float]], pull: float = 1.0) -> float:
    """The height nearest ``want`` where a block of height ``h`` hides no eyes or mouth and no caption.
    ``pull`` is how strongly it holds on to ``want``."""
    best = (1e9, want)
    y = lo
    while y <= max(lo, hi - h) + 1e-9:
        hid = [face_cover(y, y + h, x0, x1, f) for f in faces] or [0.0]
        cost = abs(y - want) * pull + 20.0 * sum(hid) / len(hid) + 20.0 * max(hid)
        cost += sum(60.0 * max(0.0, min(y + h, b) - max(y, a)) for a, b in bands)
        if cost < best[0] - 1e-9:
            best = (cost, y)
        y += 0.004
    return best[1]
