"""One thing is broken at a time. Each must stop the upload before a single request, and say who can fix it."""
import socket

import pytest

from clipfactory.core import models as m
from clipfactory.core.config import Config, ConfigError
from clipfactory.distribution import DryRun, ManualExport, publish
from clipfactory.distribution import publications as pubs
from clipfactory.distribution.gate import check

from .conftest import AGENT, PERSON
from .test_youtube import ON, go, yt  # noqa: F401  (fixtures)

S = m.ClipState


def switch(**kw):
    return lambda w: setattr(w, "cfg", w.switches(youtube=ON, **kw))


def sql(w, text, *args):
    """What a bug or another program could do to the database behind our back."""
    with w.store.tx() as c:
        c.execute(text, args)


def regrant(**kw):
    return lambda w: w.store.put(w.grant.model_copy(update=kw))


def repack(**kw):
    def change(w):
        p = w.store.get(m.PublishPackage, "clip1", "youtube").model_copy(update=kw)
        w.store.put(p)
    return change


def new_render(w):
    w.store.set_clip_state("clip1", S.AWAITING_APPROVAL)
    w.file.write_bytes(w.file.read_bytes() + b"\0" * 8)
    import hashlib
    sha = hashlib.sha256(w.file.read_bytes()).hexdigest()
    w.store.put(w.render.model_copy(update={"sha256": sha}))
    w.store.set_clip_state("clip1", S.PLANNED)
    w.store.set_clip_state("clip1", S.RENDERED, render_sha256=sha)
    w.qa("clip1", sha, revision=1)
    w.store.set_clip_state("clip1", S.AWAITING_APPROVAL)


def money_and_no_switch(w):
    from clipfactory.distribution import approve_text
    w.use = w.store.put(w.use.model_copy(update={"disclosure": "Ad"}))
    p = w.package()
    approve_text(w.store, "clip1", "youtube", text_hash=pubs.package_hash(p), actor=PERSON, method="cli")
    switch(activation=False)(w)


BREAKS = {
    "publishing off": (switch(publishing=False), "publishing.enabled"),
    "activation off": (money_and_no_switch, "operator.commercial_activation"),
    "adapter off": (lambda w: setattr(w, "cfg", w.switches(youtube=ON | {"enabled": False})), "youtube"),
    "approval taken back": (lambda w: w.store.approve("clip1", actor=PERSON, method="cli", render_sha256=w.sha, outcome="revoked"), "approval"),
    "rejected later": (lambda w: w.store.approve("clip1", actor=PERSON, method="cli", render_sha256=w.sha, outcome="rejected"), "approval"),
    "rendered again": (new_render, "approval"),
    "approval of other bytes": (lambda w: sql(w, "INSERT INTO approvals (clip_id, render_sha256, outcome, approver, actor_kind, method, created_at) VALUES "
                                              "('clip1', ?, 'approved', 'x', 'human', 'cli', 1)", "e" * 64), "approval"),
    "approval without a login": (lambda w: sql(w, "INSERT INTO approvals (clip_id, render_sha256, outcome, approver, actor_kind, method, created_at) VALUES "
                                               "('clip1', ?, 'approved', 'x', 'human', 'unrecorded', 1)", w.sha), "approval"),
    "quality failed": (lambda w: w.qa("clip1", w.sha, verdict="revise", revision=1), "quality"),
    "quality undecided": (lambda w: w.qa("clip1", w.sha, verdict="human_review", revision=1), "quality"),
    "quality of other bytes": (lambda w: w.qa("clip1", "e" * 64), "quality"),
    "words changed": (repack(title="Something else"), "text"),
    "labels changed": (repack(ai_label=True), "text"),
    "made public": (repack(privacy="public"), "privacy"),
    "file changed": (lambda w: w.file.write_bytes(b"x"), "file"),
    "file changed but still plays": (lambda w: w.file.write_bytes(w.file.read_bytes() + b"\0" * 8), "file"),
    "file gone": (lambda w: w.file.unlink(), "file"),
    "permission withdrawn": (regrant(permission=m.PermissionClass.PROHIBITED), "rights.grant.prohibited"),
    "permission unread": (regrant(human_confirmed=False), "rights.grant.unconfirmed_outside"),
    "music unknown": (regrant(third_party_content=None), "rights.third_party_content"),
    "risk flagged": (lambda w: w.store.put(w.candidate.model_copy(update={"risk_flags": ["accusation"]})), "clip.risk_flags"),
    "ai question open": (repack(ai_label=None), "disclosure.ai_label"),
}


def test_the_untouched_clip_passes(go):  # noqa: F811
    v = check(go.world.store, go.world.engine, go.world.cfg, "clip1", "youtube", route="api", account="demo")
    assert v.ok and v.blocked_by == [] and v.decision.outcome == "allow"


@pytest.mark.parametrize("name", BREAKS)
def test_each_broken_condition_stops_the_upload_before_any_request(go, yt, name):  # noqa: F811
    breaker, expect = BREAKS[name]
    breaker(go.world)
    out = go()
    assert out.state == "blocked" and expect in {b.what for b in out.blocked_by}, out.blocked_by
    assert all(b.why and b.fix and b.who for b in out.blocked_by)
    assert yt.log == [] and pubs.everything(go.world.store) == [] and go.world.store.get(m.Clip, "clip1").state is not S.PUBLISHED


def test_no_approval_no_text_no_clip(world, yt):  # noqa: F811
    world.cfg = world.switches(youtube=ON)
    whats = {b.what for b in check(world.store, world.engine, world.cfg, "clip1", "youtube", route="api").blocked_by}
    assert {"clip.state", "approval", "text"} <= whats
    assert check(world.store, world.engine, world.cfg, "nope", "youtube", route="api").blocked_by[0].what == "clip"


def test_defaults_block_everything(ready):
    from .conftest import config
    whats = {b.what for b in check(ready.store, ready.engine, config(ready.tmp), "clip1", "youtube", route="api").blocked_by}
    assert "publishing.enabled" in whats and "operator.commercial_activation" not in whats   # our own footage, no money


def test_an_unpaid_clip_of_our_own_footage_needs_only_the_publishing_switch(go, yt):  # noqa: F811
    go.world.cfg = go.world.switches(youtube=ON, activation=False)
    assert go().state == "posted"


def test_licensed_footage_needs_both_switches_even_unpaid(go, yt):  # noqa: F811
    ev = m.Evidence(url="https://example.org", kind="contract", verified_on="2026-12-20", confidence="high")
    regrant(permission=m.PermissionClass.COMMERCIAL_AUTHORIZED, platforms=["youtube"], allows_monetization=True, allows_automation=True, allows_editing=True, evidence=[ev])(go.world)
    go.world.cfg = go.world.switches(youtube=ON, activation=False)
    out = go()
    assert out.state == "blocked" and "operator.commercial_activation" in {b.what for b in out.blocked_by} and yt.log == []


def test_words_written_for_an_earlier_render_do_not_go_out(go, yt):  # noqa: F811
    repack(render_sha256="d" * 64)(go.world)
    out = go()
    assert out.state == "blocked" and any("earlier version" in b.why for b in out.blocked_by) and yt.log == []


def test_switches_cannot_come_from_the_environment(tmp_path):
    for name in ("CLIPFACTORY__PUBLISHING__ENABLED", "CLIPFACTORY__OPERATOR__COMMERCIAL_ACTIVATION"):
        with pytest.raises(ConfigError):
            Config.load(None, env={name: "true"})


@pytest.mark.parametrize("platform", ["tiktok", "x", "instagram", "facebook", "snapchat"])
def test_platforms_without_an_adapter_cannot_be_reached_by_api(ready, platform):
    v = check(ready.store, ready.engine, ready.switches(), "clip1", platform, route="api")
    assert "adapter" in {b.what for b in v.blocked_by} and not v.ok


@pytest.mark.parametrize("name", ["publishing off", "activation off", "approval taken back", "quality failed", "words changed", "file changed but still plays"])
def test_the_gate_holds_even_with_rule_files_that_allow_everything(go, yt, monkeypatch, name):  # noqa: F811
    from clipfactory.rights.rules import Ruling
    yes = m.Decision(outcome="allow", action="publish", reasons=[], rule_ids=["loose@1"])
    monkeypatch.setattr(type(go.world.engine), "evaluate", lambda self, action, ctx, scopes=None: Ruling(decision=yes, findings=[], ruleset="x"))
    BREAKS[name][0](go.world)
    out = go()
    assert out.state == "blocked" and {b.what for b in out.blocked_by} >= {BREAKS[name][1]} and yt.log == []


def test_all_reasons_are_listed_at_once(go):  # noqa: F811
    for name in ("quality failed", "words changed", "permission unread"):
        BREAKS[name][0](go.world)
    assert {"quality", "text", "rights.grant.unconfirmed_outside"} <= {b.what for b in go().blocked_by}


def test_a_refusal_is_on_record(go):  # noqa: F811
    go.world.cfg = go.world.switches(publishing=False)
    go()
    w = go.world
    assert w.store.decisions("clip1")[0].outcome == "block"
    assert w.events.tail(kinds=["distribution.blocked"])[0].data["by"]


# ------------------------------------------------------------- by hand
def by_hand(w, platform="youtube"):
    return publish(w.store, w.engine, w.cfg, ManualExport(w.tmp / "out"), "clip1", platform)


def test_by_hand_works_with_every_switch_off_when_no_money_is_involved(ready):
    ready.cfg = ready.switches(publishing=False, activation=False)
    out = by_hand(ready)
    assert out.state == "exported", out.blocked_by


def test_by_hand_with_money_needs_activation(ready):
    w = ready
    w.campaign()
    paid = w.store.put(m.SourceUse(id="use2", source_id="src", grant_id="g", campaign_id="k"))
    w.add_clip("clip2", w.sha, use=paid)
    w.package("clip2")
    w.approve("clip2")
    w.cfg = w.switches(publishing=False, activation=False)
    out = publish(w.store, w.engine, w.cfg, ManualExport(w.tmp / "out"), "clip2", "youtube")
    assert out.state == "blocked" and {b.what for b in out.blocked_by} == {"operator.commercial_activation"}
    w.cfg = w.switches(publishing=False, activation=True)
    assert publish(w.store, w.engine, w.cfg, ManualExport(w.tmp / "out"), "clip2", "youtube").state == "exported"


def test_a_paid_clip_needs_the_label_in_the_picture_too(ready):
    w = ready
    w.use = w.store.put(w.use.model_copy(update={"disclosure": "Ad"}))
    w.add_clip("clip2", w.sha)
    w.package("clip2")
    w.approve("clip2")
    w.store.put(w.plan.model_copy(update={"overlays": []}))
    out = publish(w.store, w.engine, w.cfg, ManualExport(w.tmp / "o"), "clip2", "youtube")
    assert out.state == "blocked" and [b.what for b in out.blocked_by] == ["disclosure"]
    w.store.put(w.plan)
    assert publish(w.store, w.engine, w.cfg, ManualExport(w.tmp / "o"), "clip2", "youtube").state == "exported"


@pytest.mark.parametrize("name", [n for n in BREAKS if n not in ("publishing off", "activation off", "adapter off", "ai question open")])
def test_by_hand_is_not_a_way_round(ready, name):
    breaker, expect = BREAKS[name]
    breaker(ready)
    out = by_hand(ready)
    assert out.state == "blocked" and expect in {b.what for b in out.blocked_by}
    assert not (ready.tmp / "out").exists()


def test_a_ban_that_only_covers_publishing_also_stops_the_hand_over(ready):
    """The permission says nothing about earning; packaging is fine with that, posting a paid clip is not."""
    ev = m.Evidence(url="https://example.org", kind="official", verified_on="2026-12-20", confidence="high")
    w = ready
    w.store.put(w.grant.model_copy(update={"permission": m.PermissionClass.COMMERCIAL_AUTHORIZED, "platforms": ["*"], "allows_editing": True, "allows_automation": True,
                                           "evidence": [ev], "allows_monetization": False}))
    assert by_hand(w).state == "exported"                # unpaid
    w.use = w.store.put(w.use.model_copy(update={"disclosure": "Ad"}))
    w.add_clip("clip2", w.sha)
    w.package("clip2")
    w.approve("clip2")
    out = publish(w.store, w.engine, w.cfg, ManualExport(w.tmp / "o"), "clip2", "youtube")
    assert "rights.monetization_not_granted" in {b.what for b in out.blocked_by}


def test_an_open_ai_question_goes_on_the_checklist(world):
    world.package(realistic_ai=None)
    world.approve()
    out = by_hand(world)
    assert out.state == "exported" and out.warnings
    text = next((world.tmp / "out").rglob("CHECKLIST.md")).read_text()
    assert "Answer for yourself" in text


# ------------------------------------------------------------- dry run
def test_dry_run_never_connects_and_leaves_no_trace(ready, monkeypatch):
    def no(*a, **kw):
        raise AssertionError("a dry run opened a connection")
    monkeypatch.setattr(socket.socket, "connect", no)
    ready.cfg = ready.switches(youtube={"enabled": True, "account": "demo", "made_for_kids": False})
    out = publish(ready.store, ready.engine, ready.cfg, DryRun(), "clip1", "youtube")
    assert out.state == "blocked" and out.data["request"]["status"]["privacyStatus"] == "private"
    assert all("is not set" in b.why for b in out.blocked_by)
    assert publish(ready.store, ready.engine, ready.cfg, DryRun(route="by_hand"), "clip1", "tiktok").state == "blocked"   # no text for it yet
    assert publish(ready.store, ready.engine, ready.cfg, DryRun(route="by_hand"), "clip1", "youtube").state == "would_post"
    assert pubs.everything(ready.store) == [] and ready.store.decisions("clip1") == []


def test_an_agent_cannot_approve(world):
    from clipfactory.distribution import ReviewError
    world.package()
    with pytest.raises(ReviewError):
        world.approve(actor=AGENT)
    assert "approval" in {b.what for b in check(world.store, world.engine, world.cfg, "clip1", "youtube", route="by_hand").blocked_by}
