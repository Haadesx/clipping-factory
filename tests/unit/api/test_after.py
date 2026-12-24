"""After the approval: the folder, the words, the link, the numbers, the money. And: which of two is better."""
import json

import pytest

from clipfactory.analytics import validation
from clipfactory.api.app import BODY_LIMIT
from clipfactory.api.queries import checklist
from clipfactory.core.models import Candidate, Preference, PublishPackage

from .conftest import PHRASE, drain, fk

SEEN = "2026-12-24T18:00:00Z"
OURS = {"name": "my sheet", "platform": "youtube", "url": "Link", "views": "Views", "likes": "Likes", "captured_at": "Day"}


@pytest.fixture
def approved(person, made, monkeypatch):
    """One approved clip. The stand-in video is no real mp4, so the check of the container is left out here; tests/unit/distribution has it."""
    monkeypatch.setattr("clipfactory.distribution.gate.container_problem", lambda *_: None)
    f, clips = made
    c = clips[0]
    r = person.post(f"/api/clips/{c.id}/decide", {"outcome": "approve", "render_sha256": c.render_sha256, "seconds": 20})
    assert r.status_code == 200, r.text
    return f, c, r.json()["data"]


# ------------------------------------------------------------------ posting by hand
def test_an_approval_gives_everything_that_posting_by_hand_needs(person, approved, tmp_path):
    f, c, done = approved
    assert [x["ok"] for x in done["exports"]] == [True], done
    d = person.get(f"/api/view/post/{c.id}").json()
    (kit,) = d["kits"]
    assert (kit["name"], kit["title"], kit["post"]) == ("YouTube Shorts", "A title", None) and "Text" in kit["text"]
    assert kit["folder"].startswith(f"export/{c.id}-") and (f.cfg.paths.data_dir / kit["folder"] / "clip.mp4").is_file()
    assert kit["text_approved"] and kit["clip_approved"] and not kit["stale"]
    assert {s["part"] for s in kit["checklist"]} == {"Before", "Post", "After"} and any(s["text"] == "Upload the video."  for s in kit["checklist"])
    assert str(tmp_path) not in json.dumps(d)


def test_words_that_changed_need_a_new_yes_and_a_new_folder(person, approved):
    f, c, _ = approved
    p = f.store.get(PublishPackage, c.id, "youtube")
    f.store.put(p.model_copy(update={"title": "Another title"}))
    (kit,) = person.get(f"/api/view/post/{c.id}").json()["kits"]
    assert (kit["title"], kit["text_approved"], kit["stale"], kit["folder"], kit["checklist"]) == ("Another title", False, True, None, [])
    assert person.post(f"/api/clips/{c.id}/export").status_code == 409
    assert person.post(f"/api/clips/{c.id}/text", {"platform": "youtube", "text_hash": "0" * 16}).status_code == 409      # not the words that were on the screen
    assert person.post(f"/api/clips/{c.id}/text", {"platform": "youtube", "text_hash": kit["text_hash"]}).json()["data"]["exports"][0]["ok"]
    (kit,) = person.get(f"/api/view/post/{c.id}").json()["kits"]
    assert kit["text_approved"] and kit["folder"]


def test_a_clip_that_is_not_approved_has_words_but_no_folder(person, made):
    _, clips = made
    d = person.get(f"/api/view/post/{clips[0].id}").json()
    assert d["kits"][0]["folder"] is None and not d["kits"][0]["clip_approved"]
    r = person.post(f"/api/clips/{clips[0].id}/export", {"platform": "youtube"})
    assert r.status_code == 409 and any("approve" in b["fix"].lower() for b in r.json()["blocked_by"])
    assert person.get("/api/view/post/none").status_code == 404 and person.post("/api/clips/none/export").status_code == 404


def test_i_posted_this(person, approved):
    f, c, _ = approved
    url = f"/api/clips/{c.id}/posted"
    assert person.post(url, {"platform": "youtube", "url": "https://evil.example/shorts/abcdefghijk"}).status_code == 400
    assert person.post(url, {"platform": "youtube", "url": "javascript:alert(1)"}).status_code == 400
    assert person.post(url, {"platform": "youtube", "url": "https://youtu.be/abcdefghijk", "posted_at": "2026-12-24T10:00:00"}).status_code == 400      # no time zone
    r = person.post(url, {"platform": "youtube", "url": " https://www.youtube.com/shorts/abcdefghijk ", "privacy": "public"})
    assert r.status_code == 200, r.text
    (kit,) = person.get(f"/api/view/post/{c.id}").json()["kits"]
    assert kit["post"] | {"state": "posted", "url": "https://www.youtube.com/shorts/abcdefghijk", "by": "Test Person"} == kit["post"]
    assert person.get("/api/view/library").json()["posted"] == 1
    assert person.post(url, {"platform": "youtube", "url": "https://youtu.be/lmnopqrstuv"}).status_code == 409            # one clip, one platform, one post


# ------------------------------------------------------------------ numbers
def test_numbers_from_a_table_reach_the_library(person, approved):
    f, c, _ = approved
    f.posted(c.id, "youtube", "https://youtu.be/abcdefghijk", credential=PHRASE)
    f.store.conn.execute("UPDATE publications SET json=json_set(json, '$.posted_at', '2026-12-20T10:00:00Z')")
    table = "Day,Link,Views,Likes\n2026-12-23,https://youtu.be/abcdefghijk,\"1,234\",56\n2026-12-23,https://youtu.be/lmnopqrstuv,9,1\n2026-12-23,https://youtu.be/abcdefghijk,1.2K,56\n"
    r = person.post("/api/numbers", {"text": table, "format": OURS})
    d = r.json()["data"]
    assert r.status_code == 200 and r.json()["state"] == "partly_imported", r.text
    assert (d["added"], d["unknown_videos"], [p["row"] for p in d["problems"]]) == (1, ["lmnopqrstuv"], [4])
    (row,) = person.get("/api/view/library").json()["clips"]
    assert row["numbers"][0]["views"] == 1234
    assert person.post("/api/numbers", {"text": table, "format": OURS}).json()["data"]["unchanged"] == 1


def test_a_table_that_does_not_fit_says_what_it_has(person):
    r = person.post("/api/numbers", {"text": "Day,Link\n", "format": OURS})
    assert r.status_code == 400 and "no column 'Views'" in r.json()["blocked_by"][0]["why"]
    assert person.post("/api/numbers", {"text": "Day,Link,Views,Likes\n", "format": {**OURS, "likes": "Views"}}).status_code == 400


def test_only_the_table_may_be_big(person):
    big = "Link,Views\n" + "https://youtu.be/abcdefghijk,1\n" * 9000
    assert len(big) > 4 * BODY_LIMIT
    r = person.post("/api/numbers", {"text": big, "format": {"name": "x", "platform": "youtube", "url": "Link", "views": "Views"}, "captured_at": SEEN})
    assert r.status_code == 200 and r.json()["data"]["unknown_videos"]
    assert person.post("/api/money/received", {"amount": "1", "evidence": big, "source": "x"}).status_code == 413


# ------------------------------------------------------------------ money
def test_money_counts_when_it_arrived_and_says_why(person, made):
    f, clips = made
    assert person.post("/api/money/received", {"amount": "12.50", "source": "campaign"}).status_code == 400              # no evidence
    assert person.post("/api/money/received", {"amount": "a lot", "source": "campaign", "evidence": "payout 81"}).status_code == 400
    r = person.post("/api/money/received", {"amount": "$12.50", "source": "campaign", "evidence": "payout 81", "clip_id": clips[0].id})
    assert r.status_code == 200, r.text
    d = person.get("/api/view/money").json()
    assert d["micros"]["received"] == 12_500_000 and {e["evidence"] for e in d["entries"] if e["kind"] == "received"} == {"payout 81"}
    (e,) = [e for e in f.events.tail(kinds=["audit.received"]) if e.data["ok"]]
    assert e.data | {"by": "Test Person", "evidence": "payout 81"} == e.data
    person.post("/api/money/received", {"amount": "12.50", "source": "campaign", "evidence": "payout 81", "clip_id": clips[0].id})
    assert person.get("/api/view/money").json()["micros"]["received"] == 12_500_000         # pressed twice, counted once


# ------------------------------------------------------------------ which of two
def test_two_clips_without_a_word_about_how_they_were_made(person, made):
    f, clips = made
    d = person.get("/api/view/compare").json()
    assert {x["clip_id"] for x in d["pair"]} == {c.id for c in clips} and d["blind"] and d["left"] == 1
    assert set(d["pair"][0]) == {"clip_id", "watch", "seconds", "thumbnail"} and d["pair"] == person.get("/api/view/compare").json()["pair"]
    assert person.get(f"/api/view/compare?skip={d['id']}").json()["pair"] is None
    a, b = (x["clip_id"] for x in d["pair"])
    assert person.post("/api/prefer", {"winner": a, "loser": b}).json()["data"]["blind"] is True
    (p,) = f.store.list(Preference)
    assert (p.winner, p.loser, p.rater.name, p.blind) == (a, b, "Test Person", True)
    after = person.get("/api/view/compare").json()
    assert after["pair"] is None and after["answers"] == 1
    assert person.post("/api/prefer", {"winner": a, "loser": a}).status_code == 400 and person.post("/api/prefer", {"winner": a, "loser": "none"}).status_code == 404


def test_an_answer_about_a_clip_that_was_already_judged_is_not_blind(person, made):
    f, clips = made
    person.post(f"/api/clips/{clips[0].id}/decide", {"outcome": "approve", "render_sha256": clips[0].render_sha256})
    d = person.get("/api/view/compare").json()
    assert d["blind"] is False
    assert person.post("/api/prefer", {"winner": clips[0].id, "loser": clips[1].id, "blind": True}).status_code == 400           # the page has no say in it
    assert person.post("/api/prefer", {"winner": clips[0].id, "loser": clips[1].id}).json()["data"]["blind"] is False


def test_the_sheet_for_the_raters_holds_no_answers(person, made, monkeypatch):
    f, clips = made
    t = person.get("/api/view/compare").json()["test"]
    assert (t["dealt"], t["need"], t["need_plain"], t["have_plain"]) == (False, 100, 30, 2)
    assert person.post("/api/rating-pack").status_code == 409 and person.get("/api/rating-sheet.csv").status_code == 404
    cand = f.store.get(Candidate, clips[0].candidate_id)
    f.store.put(cand.model_copy(update={"method": "deterministic"}))
    monkeypatch.setattr(validation, "CLIPS", 1)
    monkeypatch.setattr(validation, "BASELINE", 1)
    assert person.post("/api/rating-pack").status_code == 200
    r = person.get("/api/rating-sheet.csv")
    assert r.text.splitlines() == ["clip_no,rater,rating,reason,date", "001,,,,", "002,,,,"] and "attachment" in r.headers["content-disposition"]
    assert person.get("/api/view/compare").json()["test"] | {"dealt": True, "folder": "validation/e1"} == person.get("/api/view/compare").json()["test"]
    assert not any(c.id in r.text for c in clips)


# ------------------------------------------------------------------ changing a clip, and what became of it
def test_every_change_is_kept_with_who_asked(person, made):
    f, clips = made
    c = clips[0]
    r = person.post(f"/api/clips/{c.id}/revise", {"style": "kinetic_bold", "title": "Better", "words": {"weeks": "months"}, "note": "too calm", "reasons": ["taste"], "seconds": 14})
    assert r.status_code == 200, r.text
    drain(f)
    d = person.get(f"/api/view/clip/{c.id}").json()
    first, last = d["changes"][0], d["changes"][-1]
    assert first["by"] is None and first["verdict"] == "pass" and not first["current"]
    assert (last["by"], last["current"], last["changes"]) == ("Test Person", True, {"style": "kinetic_bold", "title": "Better", "words": {"weeks": "months"}})
    (e,) = f.events.tail(kinds=["review.decision"])
    assert (e.data["outcome"], e.data["reasons"], e.data["note"], e.data["seconds"]) == ("revise", ["taste"], "too calm", 14)
    assert person.post(f"/api/clips/{c.id}/revise", {"note": "nothing else"}).status_code == 400


# ------------------------------------------------------------------ files that were refused
def test_a_refused_file_is_shown_with_its_way_out(person, factory, talk, tmp_path):
    fk.allow(factory, confirmed=False)
    assert person.post("/api/add", {"path": str(talk), "creator_id": "c1", "grant_id": "g1"}).status_code == 409
    (x,) = person.get("/api/view/sources").json()["refused"]
    assert x["title"] == "“talk.mp4” was not added" and x["why"]
    assert (x["act"]["do"], x["also"]["do"]) == ("confirm", "retry"), x
    assert [s["kind"] for s in person.get("/api/view/now").json()["stuck"]] == ["refused"] and str(talk.parent) not in person.get("/api/view/now").text + person.get("/api/status").text
    person.post("/api/permissions/confirm", {"ids": ["g1"], "note": "read it"})
    assert person.post("/api/retry", {"id": x["id"]}).json()["state"] == "added"
    assert person.get("/api/view/sources").json()["refused"] == []
    person.post("/api/add", {"path": str(tmp_path / "gone.mp4"), "creator_id": "c1", "grant_id": "g1"})
    (x,) = person.get("/api/view/sources").json()["refused"]
    assert person.post("/api/dismiss", {"id": x["id"]}).status_code == 200 and person.get("/api/view/sources").json()["refused"] == []


def test_the_checklist_is_read_step_by_step():
    text = "# Post\n\n## Before\n\n- [ ] Watch `clip.mp4` once.\n\n## Post\n\n- [ ] Set it to: **private**.\n      Nobody has chosen public.\n"
    assert checklist(text) == [{"part": "Before", "text": "Watch the video once."}, {"part": "Post", "text": "Set it to: private. Nobody has chosen public."}]
