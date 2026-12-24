"""Who may do what, and what a hostile page, name or path gets."""
import json
import logging
import re

import pytest

from clipfactory.api import create_app
from clipfactory.api.auth import TRIES
from clipfactory.api.queries import clean
from clipfactory.api.settings import settings
from clipfactory.core.config import ConfigError
from clipfactory.core.models import Clip, ClipState

from .conftest import HOME, PHRASE, Browser, fk

LOOKS = ["/api/status", "/api/status/x", "/api/review", "/api/review/x", "/api/doctor", "/api/report/money", "/api/opportunities", "/api/view/now", "/api/view/review", "/api/view/queue", "/api/view/sources",
         "/api/view/library", "/api/view/money", "/api/view/opportunities", "/api/view/engine", "/api/view/health", "/api/view/clip/x", "/api/view/post/x", "/api/view/compare", "/api/rating-sheet.csv", "/api/events", f"/media/{'a' * 64}", f"/media/{'a' * 64}/captions.vtt"]
PEOPLE = [("/api/clips/x/decide", {"outcome": "approve", "render_sha256": "a" * 64}), ("/api/clips/x/revise", {"style": "auto"}), ("/api/pause", {}), ("/api/resume", {}), ("/api/cancel", {"id": "x"}),
          ("/api/permissions/confirm", {"ids": ["g1"], "note": "read it"}), ("/api/exceptions", {"rule": "r", "subject": "g1", "reason": "fine"}), ("/api/terms", {"campaign_id": "k1"}), ("/api/dismiss", {"id": "x"}),
          ("/api/clips/x/export", {}), ("/api/clips/x/text", {"platform": "youtube", "text_hash": "a" * 16}), ("/api/clips/x/posted", {"platform": "youtube", "url": "https://youtu.be/abcdefgh"}),
          ("/api/numbers", {"text": "a,b", "format": {}}), ("/api/money/received", {"amount": "1", "evidence": "line 1", "source": "campaign"}), ("/api/prefer", {"winner": "x", "loser": "y"}), ("/api/rating-pack", {})]
VERBS = [("/api/add", {"path": "/x.mp4", "creator_id": "c1", "grant_id": "g1"}), ("/api/run", {"use_id": "x"}), ("/api/retry", {"id": "x"})]


def audits(f, kind=None):
    return [e for e in f.events.tail(kinds=[kind or "audit."])]


# ------------------------------------------------------------------ nobody
@pytest.mark.parametrize("path", LOOKS)
def test_nobody_sees_anything_without_signing_in(anyone, path):
    r = anyone.get(path)
    assert r.status_code == 401 and r.json()["state"] == "sign_in"


@pytest.mark.parametrize(("path", "body"), PEOPLE + VERBS)
def test_nobody_changes_anything_without_signing_in(anyone, factory, path, body):
    assert anyone.post(path, body).status_code == 401
    assert not audits(factory)


def test_every_route_was_covered(app):
    known = {p.replace("/x", "/{id}").replace("a" * 64, "{sha}") for p in LOOKS} | {p.replace("/x/", "/{id}/") for p, _ in PEOPLE + VERBS} | {"/api/session", "/{name:path}"}
    known |= {"/api/status/{some_id:path}", "/api/review/{clip_id}", "/api/report/{kind}", "/api/view/{name}", "/api/view/clip/{clip_id}", "/api/clips/{clip_id}/decide", "/api/clips/{clip_id}/revise", "/api/view/post/{clip_id}",
              "/api/clips/{clip_id}/export", "/api/clips/{clip_id}/text", "/api/clips/{clip_id}/posted"}
    assert {r.path for r in app.routes if hasattr(r, "path")} <= known, "a new route needs a line in this file"


# ------------------------------------------------------------------ the agent
@pytest.mark.parametrize(("path", "body"), PEOPLE)
def test_the_agent_cannot_do_what_only_a_person_may(agent, factory, path, body):
    r = agent.post(path, json=body)
    assert r.status_code == 403 and r.json()["state"] == "needs_person"
    assert not audits(factory)


def test_the_agent_looks_and_uses_its_verbs(agent, made):
    f, clips = made
    assert agent.get("/api/status").json()["ok"] and agent.get("/api/review").json()["data"]["to_decide"] and agent.get("/api/doctor").status_code == 200
    use = clips[0].use_id
    assert agent.post("/api/run", json={"use_id": use, "clips": 1}).json()["state"] == "queued"
    assert agent.post("/api/retry", json={"id": "nothing"}).status_code == 404
    assert [(e.kind, e.data["by"], e.data["ok"]) for e in audits(f)] == [("audit.run", "agent", True), ("audit.retry", "agent", False)]
    assert f.store.get(Clip, clips[0].id).state is ClipState.AWAITING_APPROVAL


def test_an_agent_cannot_borrow_the_persons_cookie(person, app, made):
    """A request that names a token is judged by the token alone."""
    _, clips = made
    r = person.post(f"/api/clips/{clips[0].id}/decide", {"outcome": "approve", "render_sha256": clips[0].render_sha256}, authorization=f"Bearer {app.state.agent.make()}")
    assert r.status_code == 403
    assert person.get("/api/status", headers={"authorization": "Bearer cfa_wrong"}).status_code == 401


def test_the_agent_adds_only_from_the_hand_over_folder(agent, factory, talk, tmp_path):
    fk.allow(factory)
    body = {"creator_id": "c1", "grant_id": "g1"}
    link = tmp_path / "inbox" / "link.mp4"
    link.symlink_to(talk)
    for path in (talk, tmp_path / "inbox" / ".." / "data" / "x.mp4", "/etc/passwd", link):
        r = agent.post("/api/add", json=body | {"path": str(path)})
        assert r.status_code == 409 and "hand-over" in r.json()["blocked_by"][0]["why"], path
    kept = factory.status()["data"]["refused_adds"]
    assert len(kept) == 3 and not any(k["can_retry"] for k in kept)                      # a trace a person sees, and no way round by "try again"
    for k in kept:
        assert agent.post("/api/retry", json={"id": k["id"]}).status_code == 403
    assert factory.status()["data"]["sources"] == 0
    inside = tmp_path / "inbox" / "talk.mp4"
    inside.write_bytes(talk.read_bytes())
    assert agent.post("/api/add", json=body | {"path": str(inside)}).json()["state"] == "added"


def test_a_new_agent_token_ends_the_old_one(app, agent):
    assert agent.get("/api/status").status_code == 200
    text = app.state.agent.path.read_text()
    app.state.agent.make()
    assert agent.get("/api/status").status_code == 401
    assert "cfa_" not in text and app.state.agent.path.stat().st_mode & 0o077 == 0


# ------------------------------------------------------------------ a person
def test_a_person_approves_and_it_is_on_record(person, made):
    f, clips = made
    c = clips[0]
    r = person.post(f"/api/clips/{c.id}/decide", {"outcome": "approve", "render_sha256": c.render_sha256, "seconds": 31})
    assert r.status_code == 200 and f.store.get(Clip, c.id).state is ClipState.APPROVED
    a = f.store.approval(c.id)
    assert (a.actor.name, a.actor.kind, a.method, a.render_sha256) == ("Test Person", "human", "web_session", c.render_sha256)
    (e,) = audits(f, "audit.approve")
    assert e.data | {"by": "Test Person", "ok": True, "seconds": 31} == e.data and e.subject == c.id
    assert a.seconds == 31                               # the service keeps it too: time spent is part of what a clip costs


def test_an_approval_is_for_the_file_on_the_screen(person, made):
    f, clips = made
    r = person.post(f"/api/clips/{clips[0].id}/decide", {"outcome": "approve", "render_sha256": clips[1].render_sha256})
    assert r.status_code == 409 and f.store.get(Clip, clips[0].id).state is ClipState.AWAITING_APPROVAL
    assert person.post(f"/api/clips/{clips[0].id}/decide", {"outcome": "approve"}).status_code == 400


def test_a_rejection_needs_a_known_reason(person, made):
    f, clips = made
    url, body = f"/api/clips/{clips[0].id}/decide", {"outcome": "reject", "render_sha256": clips[0].render_sha256}
    assert person.post(url, body).status_code == 400
    assert person.post(url, body | {"reasons": ["because"]}).status_code == 400
    assert person.post(url, body | {"reasons": ["framing", "audio"], "note": "too close"}).status_code == 200
    a = f.store.approval(clips[0].id)
    assert (a.reasons, a.note) == (["framing", "audio"], "too close")
    r = person.post(f"/api/clips/{clips[1].id}/decide", {"outcome": "reject", "render_sha256": clips[1].render_sha256, "reasons": ["other"], "note": "seen it before"})
    assert r.status_code == 200 and f.store.approval(clips[1].id).reasons == ["other"]


def test_an_old_sign_in_may_look_but_not_change(person, made, app):
    f, clips = made
    session = next(iter(app.state.sessions._open.values()))
    session.decide_until = 0
    assert person.get("/api/session").json()["role"] == "viewer" and person.get("/api/view/now").status_code == 200
    r = person.post(f"/api/clips/{clips[0].id}/decide", {"outcome": "approve", "render_sha256": clips[0].render_sha256})
    assert r.status_code == 403 and r.json()["state"] == "passphrase"
    assert person.post("/api/run", {"use_id": clips[0].use_id}).json()["state"] == "passphrase"
    assert f.store.get(Clip, clips[0].id).state is ClipState.AWAITING_APPROVAL
    session.look_until = 0
    assert person.get("/api/view/now").status_code == 401


def test_a_new_passphrase_ends_every_session(person, factory):
    assert person.get("/api/status").status_code == 200
    factory.authority.set_passphrase("Test Person", "another sentence", PHRASE)
    assert person.get("/api/status").status_code == 401


def test_signing_out_ends_the_session_on_the_server(person, app):
    cookie = person.http.cookies["clipfactory"]
    assert person.http.request("DELETE", "/api/session", json={}, headers={"origin": HOME, "x-csrf": person.csrf}).status_code == 200
    b = Browser(app)
    b.http.cookies.set("clipfactory", cookie)
    assert b.get("/api/status").status_code == 401


def test_permissions_are_confirmed_together(person, factory):
    fk.allow(factory, fk.grant("g1"), fk.licence("g2"), confirmed=False)
    r = person.post("/api/permissions/confirm", {"ids": ["g1", "g2", "g1"], "note": "read both pages"})
    assert r.json()["data"]["permissions"] == ["g1", "g2"] and not factory.gate.registry.needs_confirmation()
    assert person.post("/api/permissions/confirm", {"ids": ["g1", "none"], "note": "read"}).status_code == 409


# ------------------------------------------------------------------ hostile pages
def test_another_site_cannot_use_the_cookie(person, made):
    f, clips = made
    url, body = f"/api/clips/{clips[0].id}/decide", {"outcome": "approve", "render_sha256": clips[0].render_sha256}
    assert person.http.post(url, json=body).status_code == 403                                                   # no secret
    assert person.post(url, body, x_csrf="guess").status_code == 403
    assert person.post(url, body, origin="https://evil.example").status_code == 403
    assert person.post(url, body, origin="null").status_code == 403
    assert person.http.post(url, content=json.dumps(body), headers={"content-type": "text/plain", "x-csrf": person.csrf}).status_code == 415   # what a plain form can send
    assert f.store.get(Clip, clips[0].id).state is ClipState.AWAITING_APPROVAL
    assert person.post(url, body).status_code == 200


def test_the_cookie_is_out_of_reach_of_scripts_and_other_sites(anyone):
    c = anyone.sign_in().headers["set-cookie"].lower()
    assert "httponly" in c and "samesite=strict" in c and "path=/" in c
    assert "cfs." not in c and "cfs." not in anyone.get("/api/session").text


def test_signing_in_from_another_site_is_refused(anyone):
    r = anyone.http.post("/api/session", json={"passphrase": PHRASE}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403 and "set-cookie" not in r.headers


def test_behind_https_the_cookie_is_secure(factory):
    cfg = factory.cfg.model_copy(update={"stages": {"api": {"https": True, "allowed_hosts": ["clips.example"]}}})
    from starlette.testclient import TestClient
    http = TestClient(create_app(cfg, factory=factory), base_url="https://clips.example")
    r = http.post("/api/session", json={"passphrase": PHRASE})
    assert r.headers["set-cookie"].startswith("__Host-clipfactory=") and "secure" in r.headers["set-cookie"].lower() and "strict-transport-security" in r.headers
    assert http.get("/api/status").status_code == 200


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1.evil.example", "localhost.evil.example:8710", "", "[::1", "127.0.0.1@evil.example"])
def test_other_host_names_get_nothing(person, host):
    assert person.get("/api/status", headers={"host": host}).status_code == 421
    assert person.get("/", headers={"host": host}).status_code == 421


@pytest.mark.parametrize("host", ["localhost:8710", "127.0.0.1", "[::1]:8710", "LOCALHOST"])
def test_our_own_names_work(anyone, host):
    assert anyone.get("/api/session", headers={"host": host}).status_code == 200


# ------------------------------------------------------------------ guessing
def test_guessing_is_slowed_down(anyone, factory):
    seen = [anyone.sign_in(f"wrong phrase {i}").status_code for i in range(TRIES + 2)]
    assert seen[0] == 403 and set(seen[5:]) == {429}
    r = anyone.sign_in()
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0                                          # the right one has to wait too
    assert {e.data["result"] for e in audits(factory, "audit.sign_in")} == {"refused", "locked"}


def test_a_right_passphrase_does_not_use_up_the_tries(anyone):
    assert {anyone.sign_in().status_code for _ in range(TRIES + 2)} == {200}


# ------------------------------------------------------------------ nothing leaks
def test_the_passphrase_and_tokens_are_never_written_down(app, factory, caplog):
    caplog.set_level(logging.DEBUG)
    b = Browser(app)
    b.sign_in("not the right words")
    b.sign_in()
    b.http.post("/api/session", json={"passphrase": {"deep": "secret-in-a-bad-body"}})
    token = app.state.agent.make()
    b.get("/api/status", headers={"authorization": f"Bearer {token}"})
    files = "\n".join(p.read_text() for p in (factory.cfg.paths.data_dir / "events").glob("*.jsonl"))
    rows = json.dumps([dict(r) for r in factory.store.conn.execute("SELECT * FROM events")]) + json.dumps([dict(r) for r in factory.store.conn.execute("SELECT * FROM settings")])
    for secret in (PHRASE, "not the right words", "secret-in-a-bad-body", token, "cfs.", b.csrf, b.http.cookies["clipfactory"]):
        assert secret not in files + rows + caplog.text, secret
    s = next(iter(app.state.sessions._open.values()))
    assert "cfs." not in repr(s) and s.csrf not in repr(s)


def test_a_bad_body_is_not_repeated(anyone):
    r = anyone.http.post("/api/session", json={"passphrase": "", "extra": "my secret"})
    assert r.status_code == 400 and "my secret" not in r.text


def test_a_bug_shows_no_details(person, factory, monkeypatch, caplog):
    monkeypatch.setattr(factory, "status", lambda *_: 1 / 0)
    r = person.get("/api/status")
    assert r.status_code == 500 and "division" not in r.text and "division" in caplog.text and "content-security-policy" in r.headers


def test_no_answer_holds_a_path_of_this_machine(person, made, tmp_path):
    f, clips = made
    for path in ["/api/status", f"/api/status/{clips[0].id}", "/api/review", f"/api/review/{clips[0].id}", f"/api/view/clip/{clips[0].id}", "/api/doctor", *(p for p in LOOKS if "/view/" in p and not p.endswith("/x"))]:
        assert str(tmp_path) not in person.get(path).text, path


def test_paths_become_links():
    from pathlib import Path
    sha = "ab" * 32
    assert clean({"watch": f"/srv/x/objects/ab/{sha}.mp4", "sheet": None, "why": "look in /srv/x/run", "n": [1, {"file": "/home/me/a.mp4"}]}, Path("/srv/x")) == {
        "watch": f"/media/{sha}", "sheet": None, "why": "look in <data folder>/run", "n": [1, {"file": "a.mp4"}]}


# ------------------------------------------------------------------ headers and sizes
@pytest.mark.parametrize("path", ["/", "/api/session", "/nothing", "/app.css", "/api/status"])
def test_every_answer_has_the_headers(anyone, path):
    h = anyone.get(path).headers
    csp = h["content-security-policy"]
    assert "default-src 'none'" in csp and "unsafe" not in csp and "frame-ancestors 'none'" in csp
    assert h["x-content-type-options"] == "nosniff" and h["referrer-policy"] == "no-referrer" and h["x-frame-options"] == "DENY"
    if path.startswith("/api"):
        assert h["cache-control"] == "no-store"


def test_the_page_keeps_its_own_rules(app):
    """No inline script or style, nothing from another address, no text turned into HTML."""
    from clipfactory.api.app import page_files
    files = {n: b.decode() for n, (b, *_) in page_files().items() if not n.endswith(".ttf")}
    assert {"index.html", "app.css", "js/app.js", "js/views/review.js"} <= set(files)
    html = files["index.html"]
    assert "<style" not in html and " style=" not in html and html.count("<script") == html.count("<script src=") + html.count('<script type="module" src=')
    for name, text in files.items():
        assert not any(x in text for x in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function")), name
        links = re.findall(r"https?://(?!www\.w3\.org/)[^\s\"')]+|url\([\"']?//", text)
        assert not links, (name, links)


def test_big_requests_are_cut_off(person):
    assert person.post("/api/retry", {"id": "x" * 100_000}).status_code == 413
    assert person.http.post("/api/retry", content=(b"x" * 9000 for _ in range(20)), headers={"content-type": "application/json", "x-csrf": person.csrf}).status_code >= 400


# ------------------------------------------------------------------ settings
@pytest.mark.parametrize("bad", [{"host": "0.0.0.0"}, {"host": "clips.example"}, {"allowed_hosts": ["*"]}, {"allowed_hosts": ["https://x"]}, {"nonsense": 1}])
def test_unsafe_settings_are_refused(tmp_path, bad):
    with pytest.raises(ConfigError):
        settings(fk.config(tmp_path, stages={"api": bad}))


def test_the_default_is_this_machine_only(tmp_path):
    assert settings(fk.config(tmp_path)).host == "127.0.0.1" and settings(fk.config(tmp_path, stages={"api": {"host": "0.0.0.0", "https": True}})).https
