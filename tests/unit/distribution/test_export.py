import hashlib
import json
from datetime import UTC, datetime

import pytest

from clipfactory.core import models as m
from clipfactory.core.db import ConflictError
from clipfactory.distribution import ManualExport, publish, record_post
from clipfactory.distribution import publications as pubs
from clipfactory.distribution.publish import remote_id_of

from .conftest import AGENT, PERSON


def export(w, platform="youtube"):
    return publish(w.store, w.engine, w.cfg, ManualExport(w.tmp / "out"), "clip1", platform)


def folder(w, platform="youtube"):
    return w.tmp / "out" / f"clip1-{w.sha[:8]}" / platform


def test_the_folder_has_everything_and_the_right_bytes(ready):
    out = export(ready)
    d = folder(ready)
    assert out.data["folder"] == str(d)
    assert sorted(p.name for p in d.iterdir()) == ["CHECKLIST.md", "captions.srt", "clip.mp4", "post.json", "post.txt", "thumbnail.jpg"]
    assert hashlib.sha256((d / "clip.mp4").read_bytes()).hexdigest() == ready.sha
    facts = json.loads((d / "post.json").read_text())
    assert facts["render_sha256"] == ready.sha and "not known to impact" in facts["schedule"]["basis"] and facts["package"]["privacy"] == "private"
    assert (d / "post.txt").read_text().startswith("TITLE\n")
    assert ready.store.get(m.Clip, "clip1").state is m.ClipState.APPROVED   # a folder is not a post


def test_exporting_again_replaces_the_folder_and_leaves_no_litter(ready):
    export(ready)
    (folder(ready) / "stray.txt").write_text("x")
    export(ready)
    assert not (folder(ready) / "stray.txt").exists() and [p.name for p in folder(ready).parent.iterdir()] == ["youtube"]


def test_the_checklist_is_plain_and_complete(ready):
    export(ready)
    text = (folder(ready) / "CHECKLIST.md").read_text()
    for part in ("Watch `clip.mp4`", "**Private**", "Suggested time: 2026-12-23 17:00 UTC", "House rule for spacing", "the answer is no", "record it in the factory", "accept terms, answer for yourself"):
        assert part in text
    assert "paid" not in text.lower().split("## after")[0].split("## post")[0]


def test_missing_extras_are_said_not_hidden(ready):
    ready.file.with_suffix(".jpg").unlink()
    export(ready)
    assert "no thumbnail picture" in (folder(ready) / "CHECKLIST.md").read_text() and json.loads((folder(ready) / "post.json").read_text())["missing_files"] == ["thumbnail.jpg"]


def test_a_campaign_checklist_for_a_platform_nobody_may_automate(world):
    w = world
    w.campaign()
    w.use = w.store.put(m.SourceUse(id="use2", source_id="src", grant_id="g", campaign_id="k"))
    w.add_clip("clip1b", w.sha)
    w.package("clip1b", platform="tiktok")
    w.approve("clip1b")
    out = publish(w.store, w.engine, w.cfg, ManualExport(w.tmp / "out"), "clip1b", "tiktok")
    assert out.state == "exported", out.blocked_by
    d = next((w.tmp / "out").rglob("tiktok"))
    text = (d / "CHECKLIST.md").read_text()
    assert "Submit the link within 30 minutes" in text and "Disclose commercial content" in text and "readable in the picture" in text
    assert (d / "post.txt").read_text().startswith("Ad \u00b7 Paid partnership\n")


# ------------------------------------------------------------- telling us about the post
URL = "https://www.youtube.com/shorts/abcdefghijk"


def test_a_recorded_post_moves_the_clip_and_blocks_a_second_one(ready):
    out = record_post(ready.store, "clip1", "youtube", URL, actor=PERSON, privacy="unlisted")
    assert out.state == "posted" and out.warnings == [] and pubs.out_there(ready.store, "clip1") == ["youtube"]
    assert ready.store.get(m.Clip, "clip1").state is m.ClipState.PUBLISHED
    assert record_post(ready.store, "clip1", "youtube", "https://youtu.be/abcdefghijk", actor=PERSON).state == "already_posted"
    with pytest.raises(ConflictError, match="duplicate"):
        record_post(ready.store, "clip1", "youtube", "https://youtu.be/zzzzzzzzzzz", actor=PERSON)
    assert export(ready).state == "already_posted"


def test_the_same_file_under_another_clip_id_is_a_duplicate(ready):
    record_post(ready.store, "clip1", "youtube", URL, actor=PERSON)
    ready.add_clip("clip2", ready.sha)
    out = publish(ready.store, ready.engine, ready.cfg, ManualExport(ready.tmp / "out"), "clip2", "youtube")
    assert out.state == "blocked" and out.blocked_by[0].what == "duplicate"


def test_a_post_that_was_never_approved_is_kept_as_a_fact_with_a_warning(world):
    out = record_post(world.store, "clip1", "youtube", URL, actor=PERSON)
    assert out.state == "posted" and any("cannot go from" in w for w in out.warnings) and pubs.out_there(world.store, "clip1") == ["youtube"]


def test_who_and_when(ready):
    with pytest.raises(PermissionError):
        record_post(ready.store, "clip1", "youtube", URL, actor=AGENT)
    with pytest.raises(ValueError, match="future"):
        record_post(ready.store, "clip1", "youtube", URL, actor=PERSON, posted_at=datetime(2027, 1, 1, tzinfo=UTC))


@pytest.mark.parametrize("platform, url, rid", [
    ("youtube", URL, "abcdefghijk"), ("youtube", "https://m.youtube.com/watch?v=abcdefghijk&t=3", "abcdefghijk"), ("youtube", "https://youtu.be/abcdefghijk?si=x", "abcdefghijk"),
    ("tiktok", "https://www.tiktok.com/@a/video/7123456789", "7123456789"), ("tiktok", "https://vm.tiktok.com/ZMabc/", None), ("instagram", "https://www.instagram.com/reel/Cx_1-a/", "Cx_1-a"),
    ("x", "https://x.com/a/status/99", "99"), ("facebook", "https://www.facebook.com/reel/42", "42"),
])
def test_ids_in_links(platform, url, rid):
    assert remote_id_of(platform, url) == rid


@pytest.mark.parametrize("url", ["http://youtube.com/watch?v=abcdefghijk", "https://youtube.com.evil.example/watch?v=abcdefghijk", "javascript:alert(1)", "https://tiktok.com/@a/video/1"])
def test_links_to_somewhere_else(url):
    with pytest.raises(ValueError, match="not an https link to youtube"):
        remote_id_of("youtube", url)
