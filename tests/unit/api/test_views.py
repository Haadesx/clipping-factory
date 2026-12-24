"""What the pages are told: true numbers, and for every obstacle the one thing that removes it."""
import json
import time
from datetime import UTC, datetime

from clipfactory.api.queries import Views, web
from clipfactory.core.models import (
    Campaign,
    Candidate,
    Clip,
    ClipState,
    LedgerEntry,
    LedgerKind,
    MetricsSnapshot,
    Source,
    SourceUse,
)

from .conftest import drain, fk

KINDS = ("estimated", "pending", "approved", "received")


def approve(person, c):
    assert person.post(f"/api/clips/{c.id}/decide", {"outcome": "approve", "render_sha256": c.render_sha256}).status_code == 200


def test_an_empty_factory_has_no_numbers(person):
    now, money, engine = (person.get(f"/api/view/{x}").json() for x in ("now", "money", "engine"))
    assert now["ready"] == now["stuck"] == now["running"] == [] and now["last_finished"] is None
    assert money["entries_per_kind"] == {} and money["entries"] == [] and money["costs"]["electricity_micros"] is None
    assert engine["speed"]["stages"] == [] and engine["quality"]["clips_checked"] == 0 and engine["models"] == []


def test_a_clip_to_watch_has_links_that_work(person, made):
    _, clips = made
    d = person.get("/api/view/now").json()
    assert {c["clip_id"] for c in d["ready"]} == {c.id for c in clips} and d["stuck"] == []
    for c in d["ready"]:
        assert c["source"] == "talk" and person.http.head(c["watch"]).status_code == 200


def test_a_permission_in_the_way_has_its_button(person, factory, talk):
    """Blocked work names the permission; one press on the button lets it go on."""
    fk.allow(factory)
    use = factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"]
    factory.gate.registry.change_grant("g1", fk.ME, restrictions=["say our name"])       # a changed permission loses its confirmation
    s = person.get("/api/view/sources").json()["sources"][0]
    assert (s["use_id"], s["can_make"]) == (use, False)
    step = s["blocks"][0]
    assert step["act"] == {"do": "confirm", "ids": ["g1"]} and step["why"] and step["fix"]
    assert person.post("/api/permissions/confirm", {"ids": step["act"]["ids"], "note": "read the new terms"}).status_code == 200
    after = person.get("/api/view/sources").json()["sources"][0]
    assert after["can_make"] or after["blocks"][0]["act"]["do"] == "accept"


def test_a_question_for_a_person_can_be_answered_here(person, factory, talk):
    fk.allow(factory, fk.licence(restrictions=["Say our name first"]))
    factory.add(talk, creator_id="c1", grant_id="g1")
    seen = []
    for _ in range(4):
        s = person.get("/api/view/sources").json()["sources"][0]
        blocks = s["blocks"]
        assert s["can_make"] == (not blocks)               # the worker asks again before it renders, so the page must not promise more
        if not blocks:
            break
        act = blocks[0]["act"]
        assert act["do"] == "accept", blocks[0]
        seen.append(act["rule"])
        assert person.post("/api/exceptions", {"rule": act["rule"], "subject": act["subject"], "reason": "we do say it"}).status_code == 200
    assert "rights.restrictions_listed" in seen and not blocks


def test_a_broken_file_and_a_missing_worker_are_said_once(person, factory, talk, tmp_path):
    fk.allow(factory)
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    factory.add(bad, creator_id="c1", grant_id="g1")
    use = factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"]
    factory.run(use)
    stuck = person.get("/api/view/now").json()["stuck"]
    assert [(x["kind"], x["act"]["do"]) for x in stuck] == [("worker", "command"), ("file", "retry")] and str(tmp_path) not in json.dumps(stuck)
    (row,) = person.get("/api/view/queue").json()["waiting"]
    assert row["why"] == "The factory is switched off." and row["title"] == "talk"


def test_the_queue_says_why(person, factory, talk):
    fk.allow(factory)
    use = factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"]
    factory.run(use)
    assert person.post("/api/pause", {"kind": "sources"}).status_code == 200
    d = person.get("/api/view/queue").json()
    assert d["paused"] == ["source"] and d["waiting"][0]["why"] == "This kind of work is paused."
    run = factory.cfg.paths.data_dir / "run"
    run.mkdir(exist_ok=True)
    (run / "worker.json").write_text(json.dumps({"pid": 1, "at": time.time(), "doing": [], "waiting": "others use the processor", "fix": "It starts by itself."}))
    person.post("/api/resume", {"kind": "all"})
    d = person.get("/api/view/queue").json()
    assert d["worker"]["running"] and d["waiting"][0]["why"] == "Others use the processor. It starts by itself."
    (run / "worker.json").write_text(json.dumps({"pid": 1, "at": time.time() - 300, "doing": [], "waiting": None}))
    assert person.get("/api/view/queue").json()["worker"]["running"] is False                  # an old note is no sign of life


def test_a_trim_moves_the_edges_and_both_versions_can_be_compared(person, made):
    f, clips = made
    c = clips[0]
    old, sha = f.store.get(Candidate, c.candidate_id), c.render_sha256
    too_much = person.post(f"/api/clips/{c.id}/revise", {"trim": {"head_s": 9.0, "tail_s": 9.9}})
    assert too_much.status_code in (200, 400)
    if too_much.status_code == 200:
        drain(f)
        c = f.store.get(Clip, c.id)
        old, sha = f.store.get(Candidate, c.candidate_id), c.render_sha256
    r = person.post(f"/api/clips/{c.id}/revise", {"trim": {"tail_s": -1.5}, "style": "kinetic_bold"})
    assert r.status_code == 200, r.text
    assert person.get(f"/api/view/clip/{c.id}").json()["jobs"]
    drain(f)
    d = person.get(f"/api/view/clip/{c.id}").json()
    new = f.store.get(Candidate, f.store.get(Clip, c.id).candidate_id)
    assert new.end > old.end and d["state"] == "awaiting_approval" and not d["jobs"]
    assert [v["render_sha256"] for v in d["versions"]][-2:] == [sha, d["render_sha256"]] and [v["current"] for v in d["versions"]][-2:] == [False, True]
    assert d["versions"][-1]["style"] == "kinetic_bold"
    for v in d["versions"]:
        assert v["watch"] is None or person.http.head(v["watch"]).status_code == 200
    assert person.post(f"/api/clips/{c.id}/revise", {"trim": {"head_s": 0}}).status_code == 400
    assert person.post(f"/api/clips/{c.id}/revise", {"trim": {"head_s": 99}}).status_code == 400


def test_four_kinds_of_money_are_never_mixed(person, factory):
    for i, k in enumerate(KINDS):
        factory.store.add_ledger(LedgerEntry(id=f"e{i}", kind=LedgerKind(k), amount_micros=(i + 1) * 1_000_000, source="campaign", evidence="statement 7" if k == "received" else None))
    factory.store.add_ledger(LedgerEntry(id="c", kind=LedgerKind.COST, amount_micros=250_000, source="electricity"))
    d = person.get("/api/view/money").json()
    assert [d["micros"][k] for k in KINDS] == [1_000_000, 2_000_000, 3_000_000, 4_000_000]
    assert d["cost_by_source"] == {"electricity": 250_000} and all(e["kind"] != "cost" for e in d["entries"])


def test_the_library_follows_a_clip(person, made):
    f, clips = made
    approve(person, clips[0])
    f.events.emit("distribution.exported", clips[0].id, platform="youtube", folder="/srv/secret/place")
    f.store.add_metrics(MetricsSnapshot(clip_id=clips[0].id, platform="youtube", captured_at=datetime(2026, 12, 23, tzinfo=UTC), views=1234))
    d = person.get("/api/view/library").json()
    (c,) = d["clips"]
    assert (c["approved_by"], c["folders"], c["posts"], c["numbers"]) == ("Test Person", ["youtube"], [], [])     # numbers belong to a post, and there is none
    assert "/srv/secret" not in json.dumps(d)
    person.post(f"/api/clips/{clips[1].id}/decide", {"outcome": "reject", "render_sha256": clips[1].render_sha256, "reasons": ["taste", "audio"], "note": "a hum", "seconds": 9})
    (no,) = person.get("/api/view/library").json()["rejected"]
    assert (no["why_not"], no["note"], no["rejected_by"]) == (["taste", "audio"], "a hum", "Test Person")
    said = person.get(f"/api/view/clip/{clips[1].id}").json()["decision"]
    assert (said["reasons"], said["note"], said["seconds"]) == (["taste", "audio"], "a hum", 9)


def test_campaigns_come_with_a_name_a_reason_and_a_safe_link(person, factory):
    factory.store.put(Campaign(id="k1", name="Clip our show", marketplace="Example", url="javascript:alert(1)", status="active", rate_per_1k_micros=1_000_000, platforms=["youtube"]))
    (r,) = person.get("/api/view/opportunities").json()["campaigns"]
    assert r["name"] == "Clip our show" and r["url"] is None and r["explanation"] and r["next_steps"]


def test_only_web_links_become_links():
    assert web("https://example.com/a?b=1") and web("http://example.com")
    assert not any(web(x) for x in ("javascript:alert(1)", "data:text/html,x", "file:///etc/passwd", "//example.com", 'https://x" onclick="y', None, ""))


def test_a_clip_that_is_gone_is_said_to_be(person):
    assert person.get("/api/view/clip/none").status_code == 404 and person.get("/api/view/none").status_code == 404


def test_looking_changes_nothing(person, made):
    f, _ = made
    before = f.events.last_id()
    for name in ("now", "review", "queue", "sources", "library", "money", "opportunities", "engine", "health"):
        assert person.get(f"/api/view/{name}").status_code == 200
    assert f.events.last_id() == before


def test_views_read_records_the_service_wrote(made):
    f, clips = made
    v = Views(f)
    assert f.store.list(Source) and f.store.list(SourceUse) and v.clip(clips[0].id)["versions"][0]["current"]
    assert {c["state"] for c in v.cards(ClipState.AWAITING_APPROVAL)} == {"awaiting_approval"}
