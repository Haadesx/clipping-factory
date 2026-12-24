"""The upload adapter against a local server. No test reaches the network."""
import hashlib
import json
from datetime import timedelta

import pytest

from clipfactory.core import models as m
from clipfactory.distribution import (
    YouTube,
    YouTubePublisher,
    platform,
    publish,
    record_post,
    settings,
    settle,
)
from clipfactory.distribution import publications as pubs
from clipfactory.distribution.gate import Passed, check
from clipfactory.distribution.youtube import TOKEN, UPLOAD, Endpoints, NotReady

from .conftest import AGENT, NOW, PERSON
from .fake_youtube import FakeYouTube

ENV = {"YT_ID": "demo-id", "YT_PASS": "demo-pass", "YT_REFRESH": "demo-refresh"}
NAMES = {"client_id_env": "YT_ID", "client_secret_env": "YT_PASS", "refresh_token_env": "YT_REFRESH"}
ON = {"enabled": True, "account": "demo", "made_for_kids": False, **NAMES}


@pytest.fixture
def yt():
    server = FakeYouTube()
    yield server
    server.close()


@pytest.fixture
def go(ready, yt):
    """``go()`` publishes clip1 the real way, with a fresh adapter each time, as a restarted worker would."""
    ready.cfg = ready.switches(youtube=ON)
    waits = []

    def run(clip="clip1", env=ENV, **kw):
        adapter = YouTube(settings(ready.cfg).youtube, platform("youtube"), env=env, endpoints=Endpoints(f"{yt.base}/upload", f"{yt.base}/token"),
                          sleep=waits.append, tries=3, timeout_s=5, **kw)
        try:
            return publish(ready.store, ready.engine, ready.cfg, YouTubePublisher(adapter), clip, "youtube")
        finally:
            adapter.close()
    run.waits, run.world, run.yt = waits, ready, yt
    return run


def record(w, clip="clip1"):
    return pubs.get(w.store, clip, "youtube", "demo")


# ------------------------------------------------------------- the good path
def test_upload_sends_the_file_and_every_label(go, yt):
    out = go()
    assert out.state == "posted", out
    (video,) = yt.videos
    assert hashlib.sha256(video["data"]).hexdigest() == go.world.sha
    meta = video["meta"]
    assert meta["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": False}
    assert meta["paidProductPlacementDetails"] == {"hasPaidProductPlacement": False}
    assert meta["snippet"]["title"] == '"I paid for the same train ticket twice."' and "Station stories" in meta["snippet"]["description"]
    _, _, query, headers = next(x for x in yt.log if x[0] == "open")
    assert query == {"uploadType": ["resumable"], "part": ["snippet,status,paidProductPlacementDetails"], "notifySubscribers": ["false"]}
    assert headers["X-Upload-Content-Type"] == "video/mp4" and int(headers["X-Upload-Content-Length"]) == len(video["data"])
    assert record(go.world).url == "https://www.youtube.com/watch?v=vid00000001" and out.data["privacy"] == "private"
    assert go.world.store.get(m.Clip, "clip1").state is m.ClipState.PUBLISHED


def test_the_second_call_does_nothing(go, yt):
    go()
    n = len(yt.log)
    assert go().state == "already_posted" and len(yt.log) == n and len(yt.videos) == 1


# ------------------------------------------------------------- interruptions never make two videos
@pytest.mark.parametrize("faults", [["half"], ["half", "half"], ["lost_answer"], [(503, "backendError")], [(500, "x"), "half"], ["half", "lost_answer"], [(401, "authTokenExpired")]])
def test_faults_within_one_run(go, yt, faults):
    yt.puts += faults
    out = go()
    assert out.state == "posted" and len(yt.videos) == 1 and hashlib.sha256(yt.videos[0]["data"]).hexdigest() == go.world.sha
    assert len(yt.sessions) == 1


@pytest.mark.parametrize("faults", [["half"] * 3, ["lost_answer"] + ["x"] * 2])
def test_a_later_run_continues_the_same_session(go, yt, faults):
    yt.puts, yt.asks = list(faults), [(503, "backendError")] * 3
    first = go()
    assert first.state == "try_later" and record(go.world).state == "uploading" and "session_url" not in first.data
    yt.puts, yt.asks = [], []
    assert go().state == "posted"
    assert len(yt.videos) == 1 and len(yt.sessions) == 1


def test_a_crash_after_the_last_byte_is_recognised(go, yt, monkeypatch):
    real = YouTube._read
    monkeypatch.setattr(YouTube, "_read", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        go()
    monkeypatch.setattr(YouTube, "_read", real)
    assert len(yt.videos) == 1 and record(go.world).unsure
    puts = yt.kinds().count("put")
    assert go().state == "posted" and yt.kinds().count("put") == puts and len(yt.videos) == 1


def test_a_vanished_session_after_the_bytes_went_out_needs_a_person(go, yt):
    yt.puts = ["gone_after"]
    out = go()
    assert out.state == "ask_person" and len(yt.videos) == 1
    n = len(yt.log)
    assert go().state == "ask_person" and len(yt.log) == n
    with pytest.raises(PermissionError):
        settle(go.world.store, "clip1", "youtube", actor=AGENT, account="demo")
    done = settle(go.world.store, "clip1", "youtube", actor=PERSON, account="demo", url="https://www.youtube.com/shorts/vid00000001")
    assert done.state == "posted" and record(go.world).remote_id == "vid00000001" and go().state == "already_posted"


def test_a_crash_and_then_an_expired_session_needs_a_person_too(go, yt):
    yt.puts, yt.asks = ["lost_answer"], [(503, "backendError")] * 3
    assert go().state == "try_later" and len(yt.videos) == 1
    yt.sessions.clear()                                  # a week later
    yt.asks = []
    assert go().state == "ask_person" and len(yt.videos) == 1


def test_a_person_who_finds_nothing_frees_the_clip(go, yt):
    yt.puts = ["gone_after"]
    go()
    settle(go.world.store, "clip1", "youtube", actor=PERSON, account="demo")
    assert record(go.world).state == "failed" and go().state == "posted"


def test_a_session_that_expired_before_the_end_is_replaced(go, yt):
    yt.puts, yt.asks = ["half"], []
    yt.puts.append("gone")                               # turned away while the server still lacked bytes
    assert go().state == "posted" and len(yt.videos) == 1 and yt.kinds().count("open") == 2


def test_new_text_does_not_ride_on_an_old_session(go, yt):
    yt.puts, yt.asks = ["half"] * 3, [(503, "backendError")] * 3
    assert go().state == "try_later"
    w = go.world
    p = w.package(title="A better title")
    from clipfactory.distribution import approve_text
    approve_text(w.store, "clip1", "youtube", text_hash=pubs.package_hash(p), actor=PERSON, method="web_session")
    yt.puts, yt.asks = [], []
    assert go().state == "posted" and [v["meta"]["snippet"]["title"] for v in yt.videos] == ["A better title"]


def test_an_old_session_that_had_finished_is_reported_not_repeated(go, yt):
    yt.puts, yt.asks = ["lost_answer"], [(503, "backendError")] * 3
    assert go().state == "try_later" and len(yt.videos) == 1
    w = go.world
    p = w.package(title="A better title")
    from clipfactory.distribution import approve_text
    approve_text(w.store, "clip1", "youtube", text_hash=pubs.package_hash(p), actor=PERSON, method="web_session")
    yt.asks = []
    out = go()
    assert out.state == "posted" and len(yt.videos) == 1 and any("text it had then" in x for x in out.warnings)


def test_two_workers(go, yt):
    pid = pubs.publication_id("clip1", "youtube", "demo")
    assert go.world.store.acquire_permit(f"publish:{pid}", "other", ttl_s=60)
    assert go().state == "busy" and not yt.log


def test_a_worker_that_lost_its_lease_stops_before_sending(go, yt, monkeypatch):
    real = YouTube._open

    def slow(self, body, size):
        url = real(self, body, size)
        go.world.clock.t += 10_000                       # the lease ran out while this worker hung
        assert go.world.store.acquire_permit(f"publish:{pubs.publication_id('clip1', 'youtube', 'demo')}", "other", ttl_s=60)
        return url
    monkeypatch.setattr(YouTube, "_open", slow)
    assert go().state == "busy" and yt.kinds() == ["open"] and not yt.videos


# ------------------------------------------------------------- refusals
def test_quota_is_try_later_and_nothing_is_posted(go, yt):
    yt.opens = [(403, "quotaExceeded")]
    out = go()
    assert out.state == "try_later" and "quotaExceeded" in out.message and go().state == "posted"


def test_a_plain_no_is_final_for_this_try_and_echoes_nothing(go, yt):
    yt.opens = [(400, "invalidTitle")]
    out = go()
    assert out.state == "refused" and "invalidTitle" in out.message and "SENSITIVE" not in json.dumps(out.as_dict())
    assert record(go.world).state == "failed"


def test_a_refusal_while_the_answer_is_unknown_keeps_the_session(go, yt):
    yt.puts, yt.asks = ["lost_answer"], [(403, "forbidden")]
    assert go().state == "try_later" and record(go.world).state == "uploading"
    assert go().state == "posted" and len(yt.videos) == 1


def test_our_own_daily_limit_comes_first(go, yt):
    w = go.world
    w.cfg = w.switches(youtube=ON, max_posts_per_day=1)
    w.add_clip("other", "b" * 64)
    pubs.save(w.store, pubs.Publication(id="old", clip_id="other", platform="youtube", account="demo", adapter="youtube", render_sha256="b" * 64, package_hash="",
                                        state="failed", starts=[w.clock.t - 3600]))
    out = go()
    assert out.state == "blocked" and "limit is 1" in out.message and not yt.log
    w.clock.t += 86400
    assert go().state == "posted"


def test_an_expired_access_token_is_renewed(go, yt):
    yt.tokens = ["stale", "good"]
    assert go().state == "posted" and yt.refreshes == 2


def test_a_dead_sign_in_says_who_must_act(go, yt):
    yt.token_ok = False
    out = go()
    assert out.state == "try_later" and "operator has to sign in" in out.message and not yt.videos


def test_a_video_that_is_more_open_than_asked_raises_an_alarm(go, yt):
    yt.force_privacy = "public"
    out = go()
    assert out.state == "posted" and any("Change it now by hand" in w for w in out.warnings) and record(go.world).privacy == "public"
    assert go.world.events.tail(kinds=["distribution.posted"])[-1].level == "warning"


def test_the_token_never_follows_a_foreign_address(go, yt):
    yt.location = "https://evil.example/session?upload_id=1"
    out = go()
    assert out.state == "refused" and "not Google's" in out.message


@pytest.mark.parametrize("url, ok", [("https://www.googleapis.com/upload/x?upload_id=1", True), ("https://youtube.googleapis.com/x", True), ("http://www.googleapis.com/x", False),
                                     ("https://googleapis.com.evil.example/x", False), ("https://evilgoogleapis.com/x", False), ("https://a@www.googleapis.com/x", False)])
def test_session_addresses(url, ok):
    assert Endpoints().session_ok(url) is ok


def test_other_endpoints_are_refused():
    assert Endpoints() == Endpoints(UPLOAD, TOKEN)
    with pytest.raises(ValueError):
        Endpoints(upload="https://example.org/upload")


# ------------------------------------------------------------- the request itself
def body(w, **package):
    p = w.package(**package)
    return YouTube(settings(w.switches(youtube=ON)).youtube, platform("youtube"), env=ENV).body(p, NOW)


def test_a_time_on_a_private_post_is_not_sent_because_it_would_publish_it(world):
    b = body(world, scheduled_for=NOW + timedelta(days=1))
    assert b["status"]["privacyStatus"] == "private" and "publishAt" not in b["status"]


def test_a_public_post_with_a_time_is_private_until_then(world):
    b = body(world, privacy="public", scheduled_for=NOW + timedelta(days=1))
    assert b["status"]["privacyStatus"] == "private" and b["status"]["publishAt"] == "2026-12-24T15:00:00Z"
    assert "publishAt" not in body(world, privacy="public", scheduled_for=NOW - timedelta(days=1))["status"]


@pytest.mark.parametrize("package", [{"ai_label": None}, {"paid_label": None}])
def test_an_unknown_label_is_not_a_no(world, package):
    with pytest.raises(NotReady, match="must all be yes or no"):
        body(world, **package)


@pytest.mark.parametrize("change, word", [({"enabled": False}, "enabled is false"), ({"made_for_kids": None}, "made_for_kids"), ({"account": None}, "account"),
                                          ({"refresh_token_env": None}, "refresh_token_env")])
def test_what_the_operator_has_not_given_stops_it_and_is_named(go, yt, change, word):
    go.world.cfg = go.world.switches(youtube=ON | change)
    out = go()
    assert out.state == "blocked" and any(word in b.why for b in out.blocked_by) and not yt.log


def test_a_missing_variable_is_named_and_its_value_never_shown(go, yt):
    out = go(env={"YT_ID": "x", "YT_PASS": "y"})
    assert out.state == "blocked" and "YT_REFRESH is not set" in out.blocked_by[0].why and not yt.log


# ------------------------------------------------------------- not without the gate
def test_nothing_but_the_gate_can_make_a_pass(ready, tmp_path):
    with pytest.raises(PermissionError):
        Passed(object(), clip_id="clip1", platform="youtube", route="api", render_sha256=ready.sha, package_hash="", path=ready.file)


def test_the_adapter_refuses_a_hand_pass_an_old_pass_and_no_pass(ready, yt, monkeypatch):
    ready.cfg = ready.switches(youtube=ON)
    adapter = YouTube(settings(ready.cfg).youtube, platform("youtube"), env=ENV, endpoints=Endpoints(f"{yt.base}/upload", f"{yt.base}/token"))
    package = ready.store.get(m.PublishPackage, "clip1", "youtube")
    pub = pubs.Publication(id="x", clip_id="clip1", platform="youtube", account="demo", adapter="youtube", render_sha256=ready.sha, package_hash="")
    hand = check(ready.store, ready.engine, ready.cfg, "clip1", "youtube", route="by_hand").passed
    api = check(ready.store, ready.engine, ready.cfg, "clip1", "youtube", route="api").passed
    assert hand and api
    with pytest.raises(AttributeError):
        hand.route = "api"
    monkeypatch.setattr("clipfactory.distribution.gate.PASS_SECONDS", -1.0)
    for passed in (hand, api, None, True):
        with pytest.raises(NotReady):
            adapter.upload(passed, package, pub, lambda **kw: pub, lambda: NOW)
    assert not yt.log


def test_a_file_swapped_after_the_check_is_not_sent(go, yt, monkeypatch):
    real = YouTubePublisher.deliver

    def swap(self, *a):
        go.world.file.write_bytes(b"something else")
        return real(self, *a)
    monkeypatch.setattr(YouTubePublisher, "deliver", swap)
    out = go()
    assert out.state == "blocked" and "not the approved one" in out.message and not yt.log


def test_posted_by_hand_first_means_no_upload(go, yt):
    record_post(go.world.store, "clip1", "youtube", "https://youtu.be/abcdefghijk", actor=PERSON)
    assert go().state == "already_posted" and not yt.log
