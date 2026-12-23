from datetime import timedelta

import pytest
from rights_factory import DAY, evidence, grant, source, use

from clipfactory.core.models import Creator
from clipfactory.core.models import PermissionClass as P
from clipfactory.rights import (
    Actor,
    Clearance,
    MemoryProvenanceRepo,
    ProvenanceChain,
    ProvenanceError,
    Registry,
    RightsError,
)

HUMAN, AGENT = Actor(name="Op", kind="human"), Actor(name="Hermes", kind="agent")


@pytest.fixture
def reg():
    r = Registry()
    r.add_creator(Creator(id="c1", name="One"), AGENT)
    r.add_grant(grant(), AGENT)
    return r


# -------------------------------------------------------------------- registry
def test_a_record_cannot_arrive_confirmed(reg):
    assert reg.repo.get_grant("g1").human_confirmed is False
    assert [g.id for g in reg.needs_confirmation()] == ["g1"]


def test_only_a_person_confirms(reg):
    with pytest.raises(RightsError, match="only a person"):
        reg.confirm_grant("g1", AGENT, "read it")
    with pytest.raises(RightsError):
        reg.confirm_grant("g1", HUMAN, " ")
    assert reg.confirm_grant("g1", HUMAN, "read the page").human_confirmed
    assert [e.kind for e in reg.repo.events("g1")] == ["grant_added", "grant_confirmed"]


def test_nothing_to_confirm_without_proof(reg):
    reg.add_grant(grant(id="g2", evidence=[]), AGENT)
    with pytest.raises(RightsError, match="no proof"):
        reg.confirm_grant("g2", HUMAN, "ok")


def test_changing_scope_cancels_confirmation_and_exceptions(reg):
    reg.confirm_grant("g1", HUMAN, "read")
    reg.clear(Clearance(rule_id="rights.territory_limited", rule_version=1, subject_id="g1", by=HUMAN, reason="ok", cleared_on=DAY))
    same = reg.change_grant("g1", AGENT, platforms=["youtube"])
    assert same.human_confirmed, "a change that changes nothing keeps the confirmation"
    assert not reg.change_grant("g1", AGENT, platforms=["*"]).human_confirmed
    assert reg.context(source=source(), today=DAY).clearances == []
    assert reg.repo.events("g1")[-1].detail["changed"]["platforms"] == [["youtube"], ["*"]]


@pytest.mark.parametrize("field,value", [("human_confirmed", True), ("creator_id", "x"), ("nope", 1), ("evidence", [])])
def test_protected_fields(reg, field, value):
    with pytest.raises(RightsError, match="cannot change"):
        reg.change_grant("g1", HUMAN, **{field: value})


def test_agents_may_stop_use_but_not_restore_it(reg):
    assert reg.revoke_grant("g1", AGENT, "creator asked").permission == P.PROHIBITED
    with pytest.raises(RightsError, match="only a person"):
        reg.change_grant("g1", AGENT, permission=P.OWNED)
    assert reg.change_grant("g1", HUMAN, permission=P.COMMERCIAL_AUTHORIZED).human_confirmed is False


def test_agents_cannot_accept_exceptions(reg):
    with pytest.raises(RightsError):
        reg.clear(Clearance(rule_id="r.x", rule_version=1, subject_id="g1", by=AGENT, reason="ok", cleared_on=DAY))


def test_duplicates_and_orphans_are_refused(reg):
    with pytest.raises(RightsError):
        reg.add_grant(grant(), AGENT)
    with pytest.raises(RightsError):
        reg.add_creator(Creator(id="c1", name="again"), AGENT)
    with pytest.raises(RightsError, match="register creator"):
        reg.add_grant(grant(id="g3", creator_id="ghost"), AGENT)


def test_stored_records_cannot_be_changed_from_outside(reg):
    reg.repo.get_grant("g1").platforms.append("*")
    assert reg.repo.get_grant("g1").platforms == ["youtube"]


def test_expiry_and_recheck_lists(reg):
    reg.add_grant(grant(id="soon", expires_on=DAY + timedelta(days=5)), AGENT)
    reg.add_grant(grant(id="old", evidence=[evidence(verified_on=DAY - timedelta(days=40))]), AGENT)
    reg.add_grant(grant(id="hearsay", evidence=[evidence(verified_on=DAY - timedelta(days=40)), evidence(kind="community")]), AGENT)
    reg.add_grant(grant(id="mine", permission=P.OWNED, evidence=[]), AGENT)
    assert [g.id for g in reg.expiring(7, DAY)] == ["soon"]
    assert reg.expiring(4, DAY) == []
    assert {g.id for g in reg.revalidation_due(DAY)} == {"old", "hearsay"}
    assert reg.revalidation_due_on(reg.repo.get_grant("g1")) == DAY + timedelta(days=30)
    assert reg.revalidation_due_on(reg.repo.get_grant("mine")) is None


def test_find_grant_prefers_the_right_one(reg):
    reg.add_grant(grant(id="camp", permission=P.CAMPAIGN_CONDITIONAL, campaign_id="k1", platforms=["*"]), AGENT)
    reg.add_grant(grant(id="dead", expires_on=DAY - timedelta(days=1), platforms=["*"]), AGENT)
    assert reg.find_grant("c1", on=DAY).id == "g1"
    assert reg.find_grant("c1", campaign_id="k1", on=DAY).id == "camp"
    assert reg.find_grant("nobody") is None


def test_a_refusal_wins_where_it_applies(reg):
    reg.add_grant(grant(id="no", permission=P.PROHIBITED, platforms=["tiktok"]), AGENT)
    assert reg.find_grant("c1", platform="tiktok", on=DAY).id == "no"
    assert reg.find_grant("c1", platform="youtube", on=DAY).id == "g1"


def test_context_fills_in_the_paperwork(reg):
    ctx = reg.context(source=source(), platform="youtube", today=DAY)
    assert ctx.grant.id == "g1" and ctx.creator.name == "One"
    assert reg.context(source=source(), use=use(grant_id="ghost"), today=DAY).grant is None


def test_one_file_two_campaigns_two_answers(reg):
    """The same footage may be used for one campaign and not for the other; the file itself says nothing."""
    from rights_factory import RULES, campaign

    from clipfactory.rights import RuleEngine
    reg.add_grant(grant(id="for_k1", permission=P.CAMPAIGN_CONDITIONAL, campaign_id="k1"), AGENT)
    reg.confirm_grant("for_k1", HUMAN, "read it")
    reg.add_grant(grant(id="for_k2", permission=P.PROHIBITED, campaign_id="k2"), AGENT)
    engine, file = RuleEngine.load(RULES), source()
    answers = {k: engine.decide("ingest", reg.context(source=file, use=use(id=f"u_{k}", grant_id=f"for_{k}", campaign_id=k), campaign=campaign(id=k),
                                                      platform="youtube", today=DAY)).outcome for k in ("k1", "k2")}
    assert answers == {"k1": "allow", "k2": "block"}


# -------------------------------------------------------------------- provenance
def build(key=None):
    c = ProvenanceChain(key=key)
    c.append("source", "s1", {"sha256": "abc"})
    c.append("candidate", "k1", {"start": 1.5, "end": 9.25}, "s1")
    c.append("source", "s2", {"sha256": "def"})
    c.append("clip", "v1", {"path": "é.mp4"}, "k1")
    c.append("package", "p1", {"title": "t"}, "v1")
    return c


def test_lineage_and_clean_chain():
    c = build()
    assert c.verify() == []
    assert [r.subject_id for r in c.lineage("package", "p1")] == ["s1", "k1", "v1", "p1"]


@pytest.mark.parametrize("change", [
    {"payload": {"sha256": "zzz"}}, {"subject_id": "s9"}, {"kind": None}, {"prev_hash": "1" * 64}, {"parent_hash": "1" * 64},
], ids=lambda c: next(iter(c)))
@pytest.mark.parametrize("row", range(5))
def test_any_edit_is_noticed(row, change):
    c = build()
    rows = c.repo._rows
    if "kind" in change:
        change = {"kind": "clip" if rows[row].kind != "clip" else "source"}
    rows[row] = rows[row].model_copy(update=change)
    assert c.verify()


def test_removed_rows_are_noticed():
    c = build()
    head = c.head()
    del c.repo._rows[2]
    assert c.verify()
    d = build()
    head = d.head()
    d.repo._rows.pop()
    assert d.verify() == [], "a cut tail needs the stored head"
    assert d.verify(head) == ["records that existed earlier were removed or rewritten"]


def test_growth_after_the_stored_head_is_fine():
    c = build()
    head = c.head()
    c.append("source", "s3", {})
    assert c.verify(head) == []


def test_a_rewrite_without_the_key_is_noticed():
    c = build(key=b"secret")
    assert c.verify() == []
    forged = ProvenanceChain(c.repo)
    assert forged.verify()


@pytest.mark.parametrize("args", [
    ("candidate", "x", {}, None), ("source", "x", {}, "s1"), ("clip", "x", {}, "s1"), ("candidate", "x", {}, "ghost"),
])
def test_wrong_parents_are_refused(args):
    with pytest.raises(ProvenanceError):
        build().append(*args)


def test_payload_must_be_plain():
    with pytest.raises(ProvenanceError):
        build().append("source", "x", {"v": float("nan")})
    with pytest.raises(ProvenanceError):
        build().append("source", "x", {"v": object()})


def test_two_writers_cannot_take_the_same_place():
    repo = MemoryProvenanceRepo()
    first = ProvenanceChain(repo).append("source", "a", {})
    with pytest.raises(ProvenanceError):
        repo.append(first)
