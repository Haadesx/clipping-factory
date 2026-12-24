import json

import pytest
from build import ana, cand, face, say, src, tr, used

from clipfactory.core.models import Box, EditPlan
from clipfactory.editing import PlanError, build_plan, check, load_profile, load_style, names, validate
from clipfactory.editing.captions import anchor_at, place
from clipfactory.editing.framing import faces_on_screen
from clipfactory.editing.plan import _inked, label_size
from clipfactory.editing.styles import root
from clipfactory.editing.timeline import Timeline, output_fps, rational_fps

TEXT = "The pump squeezes the gas until it reaches 80 degrees. Nothing else in the kitchen gets that hot on its own today."


def make(style="podcast_clean", profile="shorts", text=TEXT, source=None, **kw) -> EditPlan:
    ws = say(text)
    s = source or src()
    return build_plan(cand(ws[0].start, ws[-1].end, hook=kw.pop("hook", "Why your pump runs hot")), tr(ws), ana(tracks=[face(0, 0.45)]), s, style, profile, use=kw.pop("use", None), **kw)


@pytest.mark.parametrize("style", names("styles"))
@pytest.mark.parametrize("profile", names("profiles"))
def test_every_style_in_every_profile_validates(style, profile):
    p = make(style, profile, use=used(disclosure="Ad"))
    validate(p, src())
    assert EditPlan.model_validate_json(p.model_dump_json()) == p


def test_hook_is_up_on_the_first_frame_and_leaves():
    o = next(o for o in make().overlays if o.style.get("role") == "hook")
    assert o.out_start == 0 and 1.5 <= o.out_end <= 3.6


def test_no_hook_text_means_no_card():
    assert not [o for o in make(hook=None).overlays if o.style.get("role") == "hook"]


def test_disclosure_lasts_the_whole_clip_and_defaults_on_for_campaigns():
    assert not [o for o in make().overlays if o.kind == "disclosure"]
    p = make(use=used(campaign_id="camp"))
    d = next(o for o in p.overlays if o.kind == "disclosure")
    assert d.out_start == 0 and d.out_end == pytest.approx(p.out_duration) and "Ad" in d.text


def test_one_file_gets_the_label_of_its_use():
    label = lambda use: [o.text for o in make(use=use).overlays if o.kind == "disclosure"]  # noqa: E731
    assert label(None) == label(used()) == [] and label(used(disclosure="Werbung")) == ["Werbung"] and len(label(used(campaign_id="k", disclosure=""))) == 1
    assert make(use=used(campaign_id="k")).id != make(use=used()).id


def test_every_page_knows_its_place():
    p = make()
    assert all(0 < c.y < 1 and c.align in ("top", "middle", "bottom") for c in p.captions)


def test_cards_show_the_number_with_its_unit():
    cards = [o.text for o in make("classroom_cards", text="It starts slowly and quietly enough at first. " + TEXT).overlays if o.style.get("role") == "card"]
    assert "80 degrees" in cards


def apart(a: Box, b: Box) -> bool:
    return a.x + a.w <= b.x + 1e-6 or b.x + b.w <= a.x + 1e-6 or a.y + a.h <= b.y + 1e-6 or b.y + b.h <= a.y + 1e-6


@pytest.mark.parametrize("style", names("styles"))
@pytest.mark.parametrize("profile", ["shorts", "square", "longform", "tiktok"])
def test_the_ad_label_has_clear_space_of_its_own(style, profile):
    """Off every title, card, caption and head for the whole clip, inside the safe area, and never moving."""
    p = make(style, profile, text="It starts slowly and quietly enough at first. " + TEXT, use=used(disclosure="Ad"))
    st, pr, an, tl = load_style(style, load_profile(profile).aspect), load_profile(profile), ana(tracks=[face(0, 0.45)]), Timeline(p.cuts, p.fps)
    (d,) = [o for o in p.overlays if o.kind == "disclosure"]
    assert (d.out_start, d.out_end) == (0, pytest.approx(p.out_duration))
    b = d.box
    assert b.y * pr.height >= pr.safe.top - 1 and (b.y + b.h) * pr.height <= pr.height - pr.safe.bottom + 1
    assert b.x * pr.width >= pr.safe.left - 1 and (b.x + b.w) * pr.width <= pr.width - pr.safe.right + 1
    for o in p.overlays:
        assert o.kind != "text" or apart(b, _inked(o, st, pr)), o
    for g in p.captions:
        q = place(g, st, pr, anchor_at(p, st, g))
        assert apart(b, Box(x=q.x0 / pr.width, y=q.y0 / pr.height, w=(q.x1 - q.x0) / pr.width, h=(q.y1 - q.y0) / pr.height)), g
    for f in faces_on_screen(p.layouts, an, tl, 0.0, tl.duration):
        assert apart(b, Box(x=max(0, f.x), y=max(0, f.y - 0.1 * f.h), w=f.w, h=min(1.1 * f.h, 1 - max(0, f.y - 0.1 * f.h))))


def test_the_ad_label_is_big_enough_to_read():
    for profile in names("profiles"):
        pr = load_profile(profile)
        for style in names("styles"):
            _, h = label_size("Ad", load_style(style, pr.aspect), pr)
            assert h / min(pr.width, pr.height) >= 0.04, (style, profile)


def broken(edit) -> set[str]:
    p = make()
    edit(p)
    return {x.code for x in check(p, src()) if x.level == "error"}


def test_validator_accepts_a_good_plan():
    assert not broken(lambda p: None)


def test_validator_rejects_impossible_plans():
    def crop(p):
        p.layouts[0].panels[0].keys[0].box.x = 0.95
    def squash(p):
        p.layouts[0].panels[0].keys[0].box.w *= 0.5
    def gap(p):
        p.layouts[0].out_start = 1.0
    def dup(p):
        p.layouts.append(p.layouts[-1].model_copy())
    def overlap(p):
        p.captions[1].out_start = p.captions[0].out_start
    def late(p):
        p.captions[0].out_end = p.captions[0].lines[0][0].out_start + 0.05
    def fast(p):
        p.captions[-1].out_end = p.captions[-1].out_start + 0.1
    def three(p):
        w = p.captions[0].lines[0][0]
        p.captions[0].lines = [[w], [w], [w]]
    def cuts(p):
        p.cuts = [p.cuts[0], p.cuts[0].model_copy()]
    def outside(p):
        p.cuts[-1].end = 900
    def grid(p):
        p.cuts[0].end += 0.011
    def panels(p):
        p.layouts[0].panels.append(p.layouts[0].panels[0].model_copy())
    for edit, code in ((crop, "crop_outside_source"), (squash, "stretched"), (gap, "layout_gap"), (dup, "layout_overlap"), (overlap, "caption_overlap"), (late, "caption_gap"),
                       (fast, "unreadable"), (three, "caption_lines"), (cuts, "cut_overlap"), (outside, "cut_outside_source"), (grid, "off_grid"), (panels, "panel_overlap")):
        assert code in broken(edit), code


def test_validate_raises_with_the_reasons():
    p = make()
    p.layouts[0].panels[0].keys[0].box.x = 0.95
    with pytest.raises(PlanError, match="crop_outside_source"):
        validate(p, src())


def test_too_long_for_the_platform():
    ws = say(" ".join(["Word after word goes by."] * 60), rate=0.5)
    s = src(dur=400)
    p = build_plan(cand(ws[0].start, ws[-1].end), tr(ws), ana(), s, "podcast_clean", "snapchat", use=None)
    assert "too_long" in {x.code for x in check(p, s)}


def test_silent_window_still_gives_a_picture():
    s = src()
    p = build_plan(cand(10, 15), tr(say("Far away from here.")), ana(), s, "documentary_subtle", "shorts", use=None)
    validate(p, s)
    assert not p.captions and p.out_duration == pytest.approx(5)


def test_fps():
    assert rational_fps(29.97).numerator == 30000 and float(output_fps(59.94, 60)) == pytest.approx(59.94, abs=1e-3)
    assert output_fps(120, 60) == 60 and output_fps(1000, 60) == 30


def _lum(h):
    v = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in v)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    x, y = sorted((_lum(a), _lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


@pytest.mark.parametrize("name", names("styles"))
def test_style_colours_are_readable(name):
    """WCAG 2.2 SC 1.4.3: 4.5:1 for text, 3:1 for large text. Every text colour against what it sits on."""
    s = load_style(name)
    pal = s.palette
    ground = pal["paper"] if s.captions.mode == "marker" else pal["ink"]
    ink = pal["ink"] if s.captions.mode == "marker" else pal["text"]
    assert _contrast(ink, ground) >= 7
    assert _contrast(pal["accent"], ground) >= 3.5 and _contrast(pal["accent2"], ground) >= 3.5


def test_styles_differ_and_fonts_carry_their_licence():
    looks = {(s.captions.mode, s.fonts.caption.family, s.hook.design) for s in map(load_style, names("styles"))}
    assert len(looks) == len(names("styles")) >= 5
    for n in names("styles"):
        raw = json.loads((root() / "config/styles" / f"{n}.json").read_text())
        assert set(raw["aspects"]) == {"9:16", "1:1", "16:9"} and raw["rules"]
        for f in raw["fonts"].values():
            p = root() / "assets/fonts" / f["file"]
            assert p.is_file() and "SIL Open Font License" in (p.parent / "OFL.txt").read_text()


def test_profiles_name_a_source_for_the_safe_area():
    for n in names("profiles"):
        assert {"safe", "loudness", "max_duration_s", "max_video_kbps"} <= set(load_profile(n).sources)
    with pytest.raises(ValueError):
        load_style("../../etc/passwd")
