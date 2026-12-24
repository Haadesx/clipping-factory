import pytest
from build import ana, cand, face, say, seen, src, tr

from clipfactory.core.models import Box, Cut
from clipfactory.editing import build_plan, validate
from clipfactory.editing.activity import Activity, Event, below_cut_lines
from clipfactory.editing.captions import anchor_at, place
from clipfactory.editing.framing import box_at, face_cover, faces_on_screen, shots
from clipfactory.editing.styles import load_profile, load_style
from clipfactory.editing.timeline import Timeline


def plan(words, analysis, style="podcast_clean", profile="shorts", source=None, **kw):
    s = source or src()
    p = build_plan(cand(words[0].start, words[-1].end, **kw), tr(words), analysis, s, style, profile, use=None)
    validate(p, s)
    return p


LONG = "This is a long steady sentence that keeps going for quite a while so nothing has to change on screen at all."


def test_single_speaker_is_centred_with_eyes_on_the_upper_third():
    p = plan(say(LONG), ana(tracks=[face(0, 0.6)]))
    assert [s.layout for s in p.layouts] == ["single"]
    b = p.layouts[0].panels[0].keys[0].box
    assert abs((0.65 - b.x) / b.w - 0.5) < 0.02
    assert 0.2 < (0.25 + 0.42 * 0.3 - b.y) / b.h < 0.45


def test_small_drift_does_not_move_the_camera():
    p = plan(say(LONG), ana(tracks=[face(0, 0.5, path=lambda t: 0.5 + 0.015 * ((t * 2) % 2 - 1))]), style="podcast_clean")
    assert all(k.ease == "hold" for k in p.layouts[0].panels[0].keys)


def test_big_move_is_followed_smoothly_and_kept_in_frame():
    t = face(0, 0.2, path=lambda t: 0.2 if t < 3 else 0.6)
    p = plan(say(LONG), ana(tracks=[t]))
    ks = p.layouts[0].panels[0].keys
    assert any(k.ease == "smooth" for k in ks)
    last = ks[-1].box
    assert last.x < 0.6 and 0.7 < last.x + last.w


def test_camera_cuts_with_the_scene_instead_of_panning():
    a = face(0, 0.1, t1=3.99)
    b = face(1, 0.7, t0=4.0)
    p = plan(say(LONG), ana(tracks=[a, b], cuts=[4.0]))
    keys = [k for s in p.layouts for k in s.panels[0].keys]
    assert all(k.ease == "hold" for k in keys)
    xs = [(k.out_t, k.box.x) for k in keys]
    jump = next(t for (t, x), (_, x0) in zip(xs[1:], xs, strict=False) if abs(x - x0) > 0.3)
    start = p.cuts[0].start
    assert abs(jump - (4.0 - start)) < 1 / 30 + 1e-6


def two(style, a_words=12, **kw):
    w = say("This is the first of us talking for a good long time now.", speaker="A")
    x = say("And now the other one of us answers for a good long time too.", start=w[-1].end + 0.2, speaker="B")
    an = ana(tracks=[face(0, 0.15, speaker="A"), face(1, 0.75, speaker="B")])
    return plan(w + x, an, style, **kw), x


def test_speaker_switch_is_a_cut_just_before_the_first_word():
    p, x = two("podcast_clean")
    assert [s.layout for s in p.layouts] == ["single", "single"]
    a, b = (s.panels[0].keys[0].box for s in p.layouts)
    assert a.x < 0.2 and b.x > 0.6
    first = x[0].start - p.cuts[0].start
    assert 0 <= first - p.layouts[1].out_start <= 0.15


def test_quick_exchange_becomes_a_split():
    ws, t = [], 0.5
    for i, s in enumerate(["Did you see it?", "No I did not.", "It was right there.", "I was not looking.", "You never are though.", "That is not fair."]):
        got = say(s, start=t, speaker="AB"[i % 2])
        ws += got
        t = got[-1].end + 0.15
    p = plan(ws, ana(tracks=[face(0, 0.15, speaker="A"), face(1, 0.75, speaker="B")]))
    assert [s.layout for s in p.layouts] == ["split2"]
    top, bottom = p.layouts[0].panels
    assert top.dest.y == 0 and bottom.dest.y > 0.49 and top.keys[0].box.x < bottom.keys[0].box.x


def test_short_reply_does_not_flash_the_other_face():
    w = say("This is the first of us talking for a good long time now", speaker="A")
    y = say("Yes.", start=w[-1].end + 0.1, speaker="B")
    z = say("and then the first one of us carries on for a good long time again.", start=y[-1].end + 0.1, speaker="A")
    p = plan(w + y + z, ana(tracks=[face(0, 0.15, speaker="A"), face(1, 0.75, speaker="B")]), style="kinetic_bold")
    assert all(s.out_end - s.out_start >= 1.0 - 1e-6 for s in p.layouts)


def test_facecam_stack_does_not_show_the_camera_twice():
    cam = face(0, 0.05, y=0.75, w=0.06, h=0.14)
    p = plan(say(LONG), ana(tracks=[cam]), style="gaming_stack")
    s = p.layouts[0]
    assert s.layout == "stack_content" and len(s.panels) == 2
    game = s.panels[1].keys[0].box
    assert game.x >= 0.11 or game.x + game.w <= 0.05


def test_screen_share_keeps_the_whole_width():
    cam = face(0, 0.9, y=0.05, w=0.05, h=0.12)
    p = plan(say(LONG), seen("screen_share", (0.86, 0.02, 0.13, 0.22), tracks=[cam]), style="classroom_cards")
    s = p.layouts[0]
    assert s.layout == "stack_screen"
    screen = next(q for q in s.panels if q.role == "content")
    assert screen.keys[0].box.w > 0.97 and screen.dest.w > 0.85


def test_no_face_goes_letterbox():
    p = plan(say(LONG), ana(), style="documentary_subtle")
    assert p.layouts[0].layout == "letterbox_blur" and p.layouts[0].panels[0].fit == "contain_blur"


def test_joins_change_the_shot_size_and_accents_do_not_stutter():
    ws = say("one thing led to another and then it all fell apart badly for the rest of us over there.", gaps={5: 1.5, 11: 1.5})
    p = plan(ws, ana(tracks=[face(0, 0.45)]), style="kinetic_bold")
    assert len(p.cuts) == 3
    joins = [p.cuts[0].end - p.cuts[0].start, sum(c.end - c.start for c in p.cuts[:2])]
    ks = [k for s in p.layouts for k in s.panels[0].keys]
    for j in joins:
        before = [k for k in ks if k.out_t < j - 0.15][-1]
        after = next(k for k in ks if abs(k.out_t - j) < 0.15)       # the picture may lead the sound a little
        r = before.box.h / after.box.h
        assert max(r, 1 / r) >= 1.08


@pytest.mark.parametrize("profile", ["square", "longform", "x_landscape", "tiktok", "reels", "snapchat", "x_vertical", "shorts"])
@pytest.mark.parametrize("size", [(1920, 1080), (1280, 720), (3840, 2160), (1080, 1920), (1440, 1080), (1080, 1080)])
def test_any_source_shape_in_any_profile_is_a_valid_plan(profile, size):
    plan(say(LONG), ana(tracks=[face(0, 0.4)]), profile=profile, source=src(w=size[0], h=size[1]))


def test_same_inputs_same_plan_and_style_changes_the_id():
    a, _ = two("podcast_clean")
    b, _ = two("podcast_clean")
    c, _ = two("kinetic_bold")
    assert a == b and a.id != c.id


def test_box_at_interpolates_and_gives_up_on_gaps():
    t = face(0, 0.0, path=lambda t: t / 100)
    assert abs(box_at(t, 1.1).x - 0.011) < 1e-9
    assert box_at(face(0, 0.1, t1=1), 5) is None


def test_square_split_is_two_columns():
    ws, t = [], 0.5
    for i, s in enumerate(["Did you see it?", "No I did not.", "It was right there.", "I was not looking.", "You never are though.", "That is not fair."]):
        got = say(s, start=t, speaker="AB"[i % 2])
        ws += got
        t = got[-1].end + 0.15
    p = plan(ws, ana(tracks=[face(0, 0.15, speaker="A"), face(1, 0.75, speaker="B")]), profile="square")
    a, b = p.layouts[0].panels
    assert a.dest.h == b.dest.h == 1 and b.dest.x > 0.49


def test_known_webcam_rectangle_is_never_left():
    cam = face(0, 0.05, y=0.75, w=0.06, h=0.14)
    box = [0.0125, 0.7074, 0.2708, 0.2704]
    p = plan(say(LONG), seen("gameplay_facecam", box, tracks=[cam]), style="gaming_stack")
    top, game = p.layouts[0].panels
    for k in top.keys:
        assert k.box.x >= box[0] - 1e-6 and k.box.y >= box[1] - 1e-6 and k.box.x + k.box.w <= box[0] + box[2] + 1e-6 and k.box.y + k.box.h <= box[1] + box[3] + 1e-6
    assert game.keys[0].box.x >= box[0] + box[2]


@pytest.mark.parametrize("style", ["podcast_clean", "kinetic_bold", "documentary_subtle", "classroom_cards", "gaming_stack"])
@pytest.mark.parametrize("y,h", [(0.1, 0.3), (0.28, 0.36), (0.45, 0.3), (0.2, 0.45)])
def test_type_stays_off_eyes_and_mouth_once_the_title_has_gone(style, y, h):
    ws = say(LONG + " And then it goes on for another sentence so that we can see what happens later.")
    an = ana(tracks=[face(0, 0.45, y=y, h=h, w=h * 0.42)])
    p = plan(ws, an, style=style, hook="A title of our own")
    st, pr, tl = load_style(style), load_profile("shorts"), Timeline(p.cuts, p.fps)
    title = next((o for o in p.overlays if o.style.get("role") == "hook"), None)
    for pg in p.captions:
        if title and pg.out_start < title.out_end:
            continue
        b = place(pg, st, pr, anchor_at(p, st, pg))
        for f in faces_on_screen(p.layouts, an, tl, pg.out_start, pg.out_end):
            assert face_cover(b.y0 / 1920, b.y1 / 1920, b.x0 / 1080, b.x1 / 1080, f) < 0.2, (pg.out_start, b, f)


def test_title_that_repeats_the_opening_line_is_left_out():
    ws = say("The pump never makes any cold at all. It only moves the heat somewhere else in the room.")
    p = plan(ws, ana(tracks=[face(0, 0.45)]), hook="The pump never makes cold")
    assert not [o for o in p.overlays if o.style.get("role") == "hook"] and any("title left out" in n for n in p.notes)


INSET, SLIDE = (0.77, 0.27, 0.21, 0.53), (0.03, 0.14, 0.72, 0.72)


def test_a_new_slide_does_not_end_a_shot_but_a_camera_cut_does():
    tl = Timeline([Cut(start=0, end=10)], 30)
    for kind, want in (("slide", ["start"]), ("content", ["start"]), ("camera", ["start", "scene"]), (None, ["start", "scene"])):
        assert [s.kind for s in shots(tl, ana(cuts=[{"t": 4.0, "kind": kind}]))] == want


def test_the_slide_is_shown_without_the_webcam_beside_it():
    p = plan(say(LONG), seen("screen_share", INSET, SLIDE, tracks=[face(0, 0.84, y=0.45, w=0.07, h=0.16)]), style="classroom_cards")
    cam, slide = sorted(p.layouts[0].panels, key=lambda q: q.role != "facecam")
    b = slide.keys[0].box
    assert slide.role == "content" and b.w < 0.8 and b.x <= SLIDE[0] and b.x + b.w >= SLIDE[0] + SLIDE[2] and b.y <= SLIDE[1] and b.y + b.h >= SLIDE[1] + SLIDE[3]
    c = cam.keys[0].box
    assert cam.track_id == 0 and c.x > INSET[0] and c.x + c.w < INSET[0] + INSET[2]


def test_a_photo_on_the_slide_is_not_a_second_speaker():
    p = plan(say(LONG), seen("screen_share", INSET, SLIDE, tracks=[face(1, 0.17, y=0.37, w=0.05, h=0.11), face(0, 0.84, y=0.45, w=0.07, h=0.16)]), style="gaming_stack")
    assert p.layouts[0].layout == "stack_screen" and p.layouts[0].panels[0].track_id == 0


def test_a_small_face_in_a_corner_is_a_facecam_only_when_the_shot_is_not_known_to_be_something_else():
    corner = face(0, 0.05, y=0.75, w=0.06, h=0.14)
    assert plan(say(LONG), ana(tracks=[corner]), style="gaming_stack").layouts[0].layout == "stack_content"
    assert plan(say(LONG), seen("wide", tracks=[corner]), style="gaming_stack").layouts[0].layout == "single"


def test_a_slide_without_a_speaker_keeps_its_full_width():
    p = plan(say(LONG), seen("screen_share"), style="gaming_stack")
    assert p.layouts[0].layout == "letterbox_blur" and p.layouts[0].panels[0].keys[0].box.w == 1


def test_turns_from_the_analysis_name_the_speakers_of_a_plain_transcript():
    w = say("This is the first of us talking for a good long time now.")
    x = say("And now the other one of us answers for a good long time too.", start=w[-1].end + 0.2)
    turns = [{"start": 0, "end": w[-1].end, "speaker": "A"}, {"start": x[0].start, "end": x[-1].end, "speaker": "B"}]
    p = plan(w + x, ana(tracks=[face(0, 0.15, speaker="A"), face(1, 0.75, speaker="B")], turns=turns))
    assert [s.panels[0].track_id for s in p.layouts] == [0, 1] and [s.panels[0].role for s in p.layouts] == ["speaker"] * 2
    assert p.layouts[1].panels[0].keys[0].cause == "speaker"


# ---------------------------------------------------------------- what a picture editor would insist on

@pytest.mark.parametrize("style", ["podcast_clean", "kinetic_bold", "documentary_subtle", "gaming_stack"])
@pytest.mark.parametrize("y,h", [(0.1, 0.45), (0.2, 0.3), (0.3, 0.2)])
def test_a_single_is_no_closer_than_a_head_and_shoulders(style, y, h):
    """House rule: the face (brow to chin, as the tracker sees it) stays under 38 % of the frame with room above the hair."""
    an = ana(tracks=[face(0, 0.45, y=y, h=h, w=h * 0.42)])
    p = plan(say(LONG), an, style=style)
    tl = Timeline(p.cuts, p.fps)
    for t in (0.5, 3.0, 5.5):
        for f in faces_on_screen(p.layouts, an, tl, t, t + 0.1):
            assert f.h < 0.38 and f.y > 0.12 and 0.2 < f.y + 0.42 * f.h < 0.5, (t, f)


def test_under_the_title_the_picture_is_looser_and_the_change_back_is_a_cut():
    an = ana(tracks=[face(0, 0.45)])
    p = plan(say(LONG), an, hook="A title of our own")
    title = next(o for o in p.overlays if o.style.get("role") == "hook")
    tl = Timeline(p.cuts, p.fps)
    under, after = (faces_on_screen(p.layouts, an, tl, t, t + 0.05)[0] for t in (title.out_end - 0.2, title.out_end + 0.1))
    assert under.h < after.h * 0.95 and title.box.y + title.box.h < under.y + 0.3 * under.h
    assert any(abs(s.out_start - title.out_end) < 1e-6 for s in p.layouts) and all(k.ease == "hold" for k in p.layouts[0].panels[0].keys)


def test_a_switch_lands_two_to_four_frames_before_the_voice():
    for style in ("podcast_clean", "kinetic_bold", "documentary_subtle"):
        p, x = two(style)
        lead = round((Timeline(p.cuts, p.fps).to_out(x[0].start) - next(s.out_start for s in p.layouts if s.panels[0].track_id == 1)) * p.fps)
        assert 2 <= lead <= 4, (style, lead)


def test_the_listener_is_shown_while_the_room_laughs():
    a = say("This is the first of us telling a story for a good long time and it ends like this.", speaker="A")
    b = say("Well, I never would have done that.", start=a[-1].end + 2.4, speaker="B")
    an = ana(tracks=[face(0, 0.15, speaker="A"), face(1, 0.75, speaker="B")], silences=[(50.0, 51.0)])   # silence was measured, and this gap is not silent
    p = plan(a + b, an)
    t = Timeline(p.cuts, p.fps).to_out(a[-1].end + 0.9)
    shown = next(s for s in p.layouts if s.out_start <= t < s.out_end)
    assert t is not None and shown.panels[0].track_id == 1


def test_the_game_panel_keeps_the_width_and_never_shows_the_webcam():
    cam = (0.0125, 0.7074, 0.2708, 0.2704)
    p = plan(say(LONG), seen("gameplay_facecam", cam, tracks=[face(0, 0.05, y=0.75, w=0.06, h=0.14)]), style="gaming_stack")
    top, game = p.layouts[0].panels
    k = game.keys[0].box
    assert k.w > 0.68 and k.y < 0.02 and k.h > 0.6                 # the score along the top edge is in
    assert k.x >= cam[0] + cam[2] or k.y + k.h <= cam[1]
    assert 1 - game.dest.y - game.dest.h < load_profile("shorts").safe.bottom / 1920      # only the platform's own buttons sit under it
    assert game.dest.w == 1 and 0.9 < top.dest.h + game.dest.h <= 1.0


def test_a_shared_screen_goes_in_on_the_line_that_is_new_and_cuts_no_line(monkeypatch):
    rows = tuple(0.5 if i % 20 < 8 else 0.0 for i in range(360))
    act = Activity(events=[Event(4.0, Box(x=0.05, y=0.62, w=0.35, h=0.03), False, rows)], busy=0.05, ink=Box(x=0.05, y=0.05, w=0.5, h=0.8), rows=rows)
    monkeypatch.setattr("clipfactory.editing.framing.scan", lambda *a, **k: act)
    p = plan(say(LONG), seen("screen_share", INSET, SLIDE, tracks=[face(0, 0.84, y=0.45, w=0.07, h=0.16)]), style="podcast_clean")
    keys = next(q for q in p.layouts[0].panels if q.role == "content").keys
    first, last = keys[0].box, keys[-1].box
    assert last.w < first.w * 0.9 and last.x <= 0.05 and last.x + last.w >= 0.4 and last.y <= 0.62 and last.y + last.h >= 0.65
    assert [k.ease for k in keys] == ["hold", "smooth", "hold"]
    assert rows[min(359, round(last.y * 360))] == 0 or rows[round(last.y * 360) - 1] == 0
    act.events[:] = [Event(4.0, Box(x=0.0, y=0.0, w=0.7, h=0.8), True, rows)]      # a new slide is shown whole
    p = plan(say(LONG), seen("screen_share", INSET, SLIDE, tracks=[face(0, 0.84, y=0.45, w=0.07, h=0.16)]), style="podcast_clean")
    assert len(next(q for q in p.layouts[0].panels if q.role == "content").keys) == 1


def test_the_top_edge_never_runs_through_a_line_of_text():
    rows = tuple(0.5 if 10 <= i < 20 or 30 <= i < 40 else 0.0 for i in range(100))
    assert below_cut_lines(rows, 0.15, 2.0) == 0.20 and below_cut_lines(rows, 0.25, 2.0) == 0.25
    assert below_cut_lines(tuple(0.9 if i < 25 else 0.3 if i % 10 < 5 else 0.0 for i in range(100)), 0.0, 0.8) == 0.25


def test_speaker_changes_make_no_page_that_stays_at_the_old_height():
    ws, t = [], 0.5
    for i, s in enumerate(["This is a good long turn for the first of us to have.", "Did you see it?", "No I did not.", "It was right there.", "I was not looking.", "That is not fair."]):
        got = say(s, start=t, speaker="AB"[i % 2])
        ws += got
        t = got[-1].end + 0.15
    p = plan(ws, ana(tracks=[face(0, 0.15, speaker="A"), face(1, 0.75, speaker="B")]))
    st = load_style("podcast_clean")
    at = lambda s: st.captions.anchor_y.get(s.layout, st.captions.anchor_y["single"])  # noqa: E731
    jumps = [b.out_start for a, b in zip(p.layouts, p.layouts[1:], strict=False) if abs(at(a) - at(b)) > 0.012]
    assert jumps and {s.layout for s in p.layouts} >= {"single", "split2"}
    for j in jumps:
        assert not any(g.out_start < j - 1e-6 and g.out_end > j + 1.5 / p.fps for g in p.captions), j
