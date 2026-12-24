"""The letters we look for are the letters the renderer draws."""
import numpy as np
import pytest
from build import ana, cand, face, say, src, tr, used

from clipfactory.editing import ass, build_plan, load_profile, load_style, names
from clipfactory.qa import overlay as O


def made(style, profile="shorts", **kw):
    ws = say("Nothing gets colder than 26 degrees in here. Nobody told the milk.", start=0.5)
    return build_plan(cand(0.5, ws[-1].end, hook="A title of our own"), tr(ws), ana(tracks=[face(0, 0.4)]), src(), style, profile, use=used(disclosure="Ad", **kw))


@pytest.mark.parametrize("style", names("styles"))
def test_letter_events_hold_text_and_nothing_else(style):
    p = made(style)
    st, pr = load_style(style), load_profile("shorts")
    events = O.letter_events(ass.build(p, st, pr).events)
    text = " ".join(e.rsplit("}", 1)[1] for e in events)
    assert all(r"\p4" not in e and r"\blur" not in e for e in events)
    assert "Ad" in text and "degrees" in text.lower()
    assert {O.group_of(int(e.split(":")[1].split(",")[0])) for e in events} >= {"caption", "label"}


@pytest.mark.parametrize("style", ["podcast_clean", "gaming_stack", "classroom_cards"])
def test_letters_are_found_inside_the_safe_area(style):
    p = made(style)
    st, pr = load_style(style), load_profile("shorts")
    looks = O.draw(p, st, pr, O.plan_looks(p, p.fps, round(p.out_duration * p.fps), 40))
    caps = [x for k in looks for x in k.letters if x.group == "caption"]
    assert len({k.page for k in looks if any(x.group == "caption" for x in k.letters)}) == len(p.captions)
    s = pr.safe
    for x in caps:
        assert x.box[0] >= s.left - 2 and x.box[2] <= 1080 - s.right + 2 and x.box[1] >= s.top - 2 and x.box[3] <= 1920 - s.bottom + 2
        assert len(x.ys) >= 40 and np.median(x.word) >= 0  # points know which word they belong to
    label = [x for k in looks for x in k.letters if x.group == "label"]
    assert len(label) == len(looks) and all(np.median(x.want) > 200 for x in label)
