"""Thirty-one days later, and other ways a permission changes while work is going on."""
import orch_fakes as fk
import pytest

from clipfactory.core.models import Clip, ClipState, PublishPackage
from clipfactory.orchestrator.gate import Blocked
from clipfactory.orchestrator.pipeline import Pipeline

WORDS = "a quiet test phrase"


def drain(f, limit=50):
    """Do all queued work in this process, on the test's clock."""
    ended = []
    for _ in range(limit):
        job = f.store.claim("test")
        if job is None:
            return ended
        try:
            result = Pipeline(f.cfg, f.store, f.artifacts, f.events, tools=fk.FakeTools(f.cfg), gate=f.gate).execute(job)
            f.store.complete_job(job, result)
            ended.append((job.kind, result["state"]))
        except Blocked as e:
            f.events.emit("job.blocked", job.id, state=e.state, blocked_by=e.blocked_by)
            f.store.defer_job(job, f.cfg.pipeline.recheck_s, f"blocked: {e}")
            ended.append((job.kind, "blocked"))
    raise AssertionError("the queue never ends")


def test_after_31_days_rendering_goes_on_and_packaging_waits(factory, talk, clock):
    fk.allow(factory, fk.licence())
    factory.authority.set_passphrase("Ada", WORDS)
    use_id = factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"]
    clock.days(31)
    job_id = factory.run(use_id, clips=2)["data"]["job_id"]
    ended = drain(factory)
    assert ended.count(("clip", "awaiting_approval")) == 2   # rendered, checked, ready to be watched
    assert ended.count(("package", "blocked")) == 2
    assert len(factory.store.list(Clip, state=ClipState.AWAITING_APPROVAL)) == 2
    assert factory.store.list(PublishPackage) == []

    now = factory.status()
    assert now["state"] == "blocked"
    assert now["blocked_by"][0]["what"] == "permission g1"
    assert "31 days ago" in now["blocked_by"][0]["why"] and now["blocked_by"][0]["fix"]
    assert "g1" in now["data"]["alarms"][0]["why"] or "31 days" in now["data"]["alarms"][0]["why"]
    assert any("g1" in x for x in now["data"]["look_soon"])
    assert factory.status(job_id)["blocked_by"][0]["what"] == "permission g1"
    assert any("g1" in x for x in factory.status(use_id)["data"]["look_soon"])
    assert any(c["what"] == "permission checks" and "g1" in c["why"] for c in factory.doctor()["data"]["checks"])
    assert drain(factory) == []                          # it waits instead of trying in a loop

    assert factory.confirm_grants(["g1"], credential="wrong", note="read")["state"] == "needs_person"
    assert factory.confirm_grants(["g1"], credential=WORDS, note="the page still says yes")["ok"]
    assert drain(factory) == [("package", "packaged")] * 2   # woken at once
    assert len(factory.store.list(PublishPackage)) == 2
    assert factory.status()["blocked_by"] == []


def test_the_recorded_answer_is_the_one_the_rules_gave(factory, talk, clock):
    fk.allow(factory, fk.licence())
    use_id = factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"]
    clock.days(31)
    factory.run(use_id, clips=1)
    drain(factory)
    d = factory.store.decisions(use_id)
    assert [x.outcome for x in d if x.action == "process"] == ["escalate"]   # once, although it was asked at four boundaries
    assert "31 days" in d[0].reasons[0]


def test_expired_permission_stops_everything(factory, talk, clock):
    fk.allow(factory, fk.licence(expires_on="2027-01-10"))
    use_id = factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"]
    clock.days(20)
    r = factory.run(use_id)
    assert r["state"] == "blocked" and "ended on 2027-01-10" in r["blocked_by"][0]["why"]
    assert factory.store.jobs() == []


def test_a_no_between_two_stages_stops_the_next_one(factory, talk, monkeypatch):
    fk.allow(factory, fk.licence())
    use_id = factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"]
    factory.run(use_id, clips=1)
    real = fk.FakeTools.transcribe

    def transcribe(self, source, report):
        factory.gate.registry.revoke_grant("g1", fk.ME, "they changed their mind")
        return real(self, source, report)
    monkeypatch.setattr(fk.FakeTools, "transcribe", transcribe)
    fk.FakeTools.calls.clear()
    assert drain(factory) == [("source", "blocked")]
    assert fk.FakeTools.calls == ["prepare", "transcribe"]


def test_confirming_needs_a_person(factory):
    fk.allow(factory, confirmed=False)
    assert factory.confirm_grants(["g1"], credential=None, note="x")["state"] == "needs_person"
    factory.authority.set_passphrase("Ada", WORDS)
    assert factory.confirm_grants(["g1", "g7"], credential=WORDS, note="x")["state"] == "blocked"
    assert not factory.gate.registry.repo.get_grant("g1").human_confirmed   # all or nothing
    assert factory.confirm_grants(["g1"], credential=WORDS, note="x")["ok"]


def test_accepting_an_exception(factory, talk):
    fk.allow(factory, fk.licence(third_party_content="music in the background", ))
    factory.authority.set_passphrase("Ada", WORDS)
    use_id = factory.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"]
    factory.run(use_id, clips=1)
    assert drain(factory)[-1] == ("package", "blocked")
    rule = factory.status()["blocked_by"][0]["rule"]
    assert rule == "rights.third_party_content"
    assert factory.accept_exception("rights.grant.missing", "g1", credential=WORDS, reason="x")["state"] == "blocked"   # a block stays a block
    assert factory.accept_exception(rule, "g1", credential=WORDS, reason="licensed library music")["ok"]
    assert drain(factory) == [("package", "packaged")]


@pytest.mark.parametrize("mode", ["research"])
def test_research_mode_never_packages(tmp_path, talk, mode):
    from clipfactory.service import Factory
    with Factory(fk.config(tmp_path / "d", pipeline={"mode": mode})) as f:
        fk.allow(f, confirmed=False)
        f.run(f.add(talk, creator_id="c1", grant_id="g1")["data"]["use_id"], clips=1)
        assert drain(f) == [("source", "selected"), ("clip", "awaiting_approval")]
