"""Corrections to one clip, joins where picture and sound change apart, and what stays off the subject."""
import numpy as np
import pytest
from build import ana, cand, face, say, seen, src, tr, used

from clipfactory.core.models import Box, SceneCut
from clipfactory.editing import build_plan, validate
from clipfactory.editing.activity import Activity
from clipfactory.editing.captions import anchor
from clipfactory.editing.framing import crop_at
from clipfactory.editing.styles import load_style
from clipfactory.editing.timeline import Timeline
from clipfactory.editing.tweaks import Tweaks, style_of

LONG = "so this is the part where everything went wrong and nobody in the room said a word about it until the very end."
TWO = [face(0, 0.12, speaker="A"), face(1, 0.75, speaker="B")]


def plan(words, analysis, style="podcast_clean", tweaks=None, **use):
    s = src()
    p = build_plan(cand(words[0].start, words[-1].end), tr(words), analysis, s, style, "shorts", use=used(**use), tweaks=tweaks)
    validate(p, s)
    return p


def test_no_tweaks_is_the_same_plan_and_a_tweak_is_another_one():
    ws, an = say(LONG), ana(tracks=[face(0, 0.45)])
    a, b, c = plan(ws, an), plan(ws, an, tweaks=Tweaks()), plan(ws, an, tweaks=Tweaks(calm=True))
    assert a.id == b.id and a.tweaks == {} and c.id != a.id and c.tweaks == {"calm": True}


def test_captions_move_in_time_and_height_but_never_out_of_the_safe_area():
    ws, an = say(LONG), ana(tracks=[face(0, 0.45)])
    a, b = plan(ws, an), plan(ws, an, tweaks=Tweaks(caption_shift_ms=200, caption_y=0.25))
    assert b.captions[0].lines[0][0].out_start - a.captions[0].lines[0][0].out_start == pytest.approx(0.2, abs=0.01)
    assert b.captions[1].y > a.captions[1].y and b.captions[1].y < 1 - 672 / 1920


def test_the_look_is_read_from_the_plan_by_everybody():
    p = plan(say(LONG), ana(tracks=[face(0, 0.45)]), tweaks=Tweaks(caption_bed=2, loose=True))
    plain, got = load_style("podcast_clean"), style_of(p)
    assert got.captions.scrim > plain.captions.scrim and got.framing.punch.mode == "none" and got.framing.screen.zoom == 1.0
    assert len({round(k.box.h, 3) for s in p.layouts for k in s.panels[0].keys}) == 1


@pytest.mark.parametrize("side,track", [("left", 0), ("right", 1)])
def test_a_person_can_say_which_side_to_show(side, track):
    p = plan(say(LONG, speaker="A"), ana(tracks=TWO), tweaks=Tweaks(crop_side=side))
    assert {q.track_id for s in p.layouts for q in s.panels} == {track}


def test_a_picture_without_a_face_is_cropped_to_the_side_asked_for():
    k = plan(say(LONG), ana(), tweaks=Tweaks(crop_side="right")).layouts[0].panels[0].keys[0].box
    assert k.w < 0.5 and k.x + k.w == pytest.approx(1.0, abs=1e-3)


def test_what_must_stay_is_not_cut_out():
    ws, an = say(LONG, gaps={8: 2.0}), ana(tracks=[face(0, 0.45)])
    gap = (ws[8].end, ws[9].start)
    assert len(plan(ws, an).cuts) == 2 and len(plan(ws, an, tweaks=Tweaks(keep=(gap,))).cuts) == 1


def test_the_picture_goes_first_when_a_pause_is_shortened_inside_a_shot():
    ws = say(LONG, gaps={8: 2.0})
    p = plan(ws, ana(tracks=[face(0, 0.45)]))
    b, t = p.cuts[1], Timeline(p.cuts, p.fps)
    assert b.reason == "pause" and 0 < b.picture_lead_s <= 0.12
    assert t.shown[1].f0 < t.pieces[1].f0 and t.shown[1].src0 == pytest.approx(b.start - b.picture_lead_s, abs=1e-3)


def test_the_new_voice_goes_first_when_the_camera_changes_with_the_speaker():
    a = say("this is what I thought would happen to us that day.", speaker="A")
    b = say("no it was nothing like that at all you know it.", start=a[-1].end + 2.0, speaker="B")
    an = ana(tracks=[face(0, 0.45, t1=a[-1].end + 0.9, speaker="A"), face(1, 0.45, t0=a[-1].end + 1.0, speaker="B")], cuts=[SceneCut(t=a[-1].end + 0.95, kind="camera")])
    p = plan([*a, *b], an)
    late = [c for c in p.cuts if c.picture_lead_s < 0]
    t = Timeline(p.cuts, p.fps)
    assert len(late) == 1 and t.shown[1].f0 > t.pieces[1].f0
    assert not any(k.start < a[-1].end + 0.95 < k.end for k in t.shown if hasattr(k, "start"))


def test_a_join_next_to_a_word_stays_straight():
    ws = say("so um this is the part where everything went wrong and nobody said a word.", gaps={0: 0.0})
    assert all(c.picture_lead_s == 0 for c in plan(ws, ana(tracks=[face(0, 0.45)])).cuts if c.reason == "filler")


CAM = (0.0125, 0.68, 0.25, 0.30)


def marks(hud: bool) -> np.ndarray:
    m = np.zeros((18, 32), np.float32)
    if hud:
        m[1, 1:4] = 0.4
    return m


@pytest.mark.parametrize("hud", [True, False])
def test_hearts_above_the_webcam_keep_the_whole_width_of_the_game(monkeypatch, hud):
    monkeypatch.setattr("clipfactory.editing.framing.scan", lambda *a, **k: Activity(busy=0.9, marks=marks(hud)))
    p = plan(say(LONG), seen("gameplay_facecam", CAM, tracks=[face(0, 0.05, y=0.75, w=0.06, h=0.14)]), style="gaming_stack", campaign_id="c")
    cam, game = p.layouts[0].panels
    k = game.keys[0].box
    assert (k.x == 0 and k.w == 1 and k.h == 1) if hud else k.x > 0.25
    st = load_style("gaming_stack")
    if hud:                                              # a wide game is lower, and the captions stay above the line between the two
        assert all(g.y < cam.dest.h for g in p.captions) and p.captions[2].y == pytest.approx(anchor(st, "stack_content") + cam.dest.h - st.framing.facecam_share, abs=0.03)


def test_a_known_game_is_a_game_whatever_the_shot_was_called(monkeypatch):
    monkeypatch.setattr("clipfactory.editing.framing.scan", lambda *a, **k: Activity(busy=0.1))
    an = seen("screen_share", CAM, (0.0, 0.0, 1.0, 1.0), tracks=[face(0, 0.05, y=0.75, w=0.06, h=0.14)])
    an.regions = [r.model_copy(update={"is_game": True}) if r.kind == "screen" else r for r in an.regions]
    assert plan(say(LONG), an, style="gaming_stack").layouts[0].layout == "stack_content"


def _over(a: Box, b: Box) -> float:
    w, h = min(a.x + a.w, b.x + b.w) - max(a.x, b.x), min(a.y + a.h, b.y + b.h) - max(a.y, b.y)
    return max(0.0, w) * max(0.0, h) / (a.w * a.h)


INSET, SLIDE = (0.77, 0.27, 0.21, 0.53), (0.03, 0.14, 0.72, 0.72)


@pytest.mark.parametrize("style", ["podcast_clean", "documentary_subtle", "classroom_cards", "gaming_stack", "kinetic_bold"])
def test_the_ad_label_is_on_nobody_and_on_no_slide(style):
    p = plan(say(LONG, gaps={8: 1.2}), seen("screen_share", INSET, SLIDE, tracks=[face(0, 0.84, y=0.45, w=0.07, h=0.16)]), style=style, campaign_id="c")
    labels = [o for o in p.overlays if o.kind == "disclosure"]
    assert labels[0].out_start == 0 and labels[-1].out_end == pytest.approx(p.layouts[-1].out_end) and all(a.out_end == b.out_start for a, b in zip(labels, labels[1:], strict=False))
    for s in p.layouts:
        label = next(o.box for o in labels if o.out_start <= s.out_start + 1e-6 < o.out_end)
        for q in s.panels:
            if q.role == "content":
                assert _over(label, q.dest) < 0.35
            elif q.track_id is not None:
                k = crop_at(q.keys, s.out_start)
                f = Box(x=0.84, y=0.45, w=0.07, h=0.16)
                on = Box(x=q.dest.x + max(0, f.x - k.x) / k.w * q.dest.w, y=q.dest.y + max(0, f.y - k.y) / k.h * q.dest.h, w=f.w / k.w * q.dest.w, h=f.h / k.h * q.dest.h)
                assert _over(label, on) < 0.02, (style, s.layout)


def test_a_key_line_stays_inside_the_free_area_with_its_outline():
    from clipfactory.editing.captions import anchor_at, place
    from clipfactory.editing.styles import load_profile
    st, prof = load_style("kinetic_bold"), load_profile("shorts")
    p = plan(say("we threw away flour all week and it was Eleven thousand pounds. nobody had counted."), ana(tracks=[face(0, 0.45)]), style="kinetic_bold")
    edge = 1.25 * st.captions.outline * prof.unit
    boxes = [place(g, st, prof, anchor_at(p, st, g)) for g in p.captions]
    assert min(b.x0 for b in boxes) - edge >= prof.safe.right - 1 and max(b.x1 for b in boxes) + edge <= prof.width - prof.safe.right + 1


def test_in_turns_the_speaker_carries_the_title_and_comes_back():
    words = say(LONG + " " + LONG.capitalize() + " " + LONG.capitalize())
    p = build_plan(cand(words[0].start, words[-1].end, hook="Nobody warned me about this"), tr(words),
                   seen("screen_share", INSET, SLIDE, tracks=[face(0, 0.84, y=0.45, w=0.07, h=0.16)]), src(), "documentary_subtle", "shorts", use=used())
    kinds = [s.layout for s in p.layouts]
    assert kinds[0] == "single" and "stack_screen" in kinds and "screen" not in kinds


HOOK = "I'm going to ask a computer that cost me two thousand pounds to add naught point one and nought point two."


@pytest.mark.parametrize("style", ["classroom_cards", "podcast_clean", "kinetic_bold", "gaming_stack", "documentary_subtle"])
@pytest.mark.parametrize("title,shown", [("A computer cannot add 0.1 and 0.2", "A computer cannot"), (None, "I'm going to ask"), ("Let me um make that bigger", "Let me make")])
def test_a_title_is_never_wider_than_the_frame(style, title, shown):
    from clipfactory.editing import fonts
    from clipfactory.editing.styles import load_profile
    ws, st, prof = say(LONG), load_style(style), load_profile("shorts")
    p = build_plan(cand(ws[0].start, ws[-1].end, hook=HOOK, title=title), tr(ws), ana(tracks=[face(0, 0.45)]), src(), style, "shorts", use=used())
    for o in (o for o in p.overlays if o.style.get("role") == "hook"):
        assert " ".join(o.text.split()).lower().startswith(shown.lower())
        lines = o.text.split("\n")
        assert len(lines) <= 3 and max(fonts.width(st.fonts.title, x, o.style["em"]) for x in lines) <= prof.width - prof.safe.left - prof.safe.right


@pytest.mark.parametrize("words,card", [(["23"], False), (["10s"], False), (["Twenty", "ninth"], False), (["1"], False), (["1999."], True), (["Eleven", "fifty", "nine"], True), (["sixty", "seconds"], True), (["Never"], True)])
def test_a_small_bare_number_gets_no_card(words, card):
    from clipfactory.editing.textrules import deserves_a_card
    assert deserves_a_card(words) is card


def test_words_the_recogniser_ran_together_are_written_apart():
    from clipfactory.editing.textrules import readable
    assert readable("write\u00a319.99") == "write \u00a319.99" and readable("\u00a35") == "\u00a35" and readable("US$5") == "US$5"


def test_shown_whole_means_the_whole_screen(monkeypatch):
    from clipfactory.editing import framing
    act = Activity(ink=Box(x=0.02, y=0.3, w=0.5, h=0.6), rows=tuple([0.0] * 100 + [0.5] * 260))
    monkeypatch.setattr(framing, "scan", lambda *a, **k: act)
    an = seen("screen_share", cam=(0.72, 0.04, 0.24, 0.3), screen=None, tracks=[face(0, 0.8, y=0.08, w=0.06, h=0.14)])
    box = lambda p: next(q for s in p.layouts for q in s.panels if q.role == "content").keys[0].box  # noqa: E731
    assert box(plan(say(LONG), an, "classroom_cards")).w < 0.8 and box(plan(say(LONG), an, "classroom_cards", tweaks=Tweaks(loose=True))).w > 0.99
