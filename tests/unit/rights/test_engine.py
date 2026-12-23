from datetime import date, timedelta

import pytest
from rights_factory import DAY, RULES, campaign, clip, good, grant

from clipfactory.rights import Actor, Clearance, RuleEngine, RuleFileError, RuleSet
from clipfactory.rights.lint import lint, lint_path, main
from clipfactory.rights.rules import read_rule_file

HUMAN = Actor(name="Operator", kind="human")
BASE = """
schema_version: 1
name: t
version: 1.0.0
rules:
  - id: a.allow
    title: ok
    scope: rights
    effect: allow
    actions: [ingest]
    when: "known(grant)"
    reason: "fine"
    basis: house_rule
    effective_from: 2026-01-01
"""
BLOCK = """
  - id: a.stop
    version: {v}
    title: stop
    scope: rights
    effect: block
    actions: [ingest]
    when: "{when}"
    reason: "{reason}"
    fix: "do x"
    fix_by: operator
    basis: house_rule
    effective_from: {start}
"""


def make(text):
    return RuleEngine(RuleSet({"t.yaml": read_rule_file(text)}))


def block(when="true", v=1, start="2026-01-01", reason="no"):
    return BLOCK.format(when=when, v=v, start=start, reason=reason)


def clearance(rule="rights.territory_limited", subject="g1", **kw):
    return Clearance(**(dict(rule_id=rule, rule_version=1, subject_id=subject, by=HUMAN, reason="ok", cleared_on=DAY) | kw))


def test_unknown_action_is_an_error(engine):
    with pytest.raises(ValueError, match="unknown action"):
        engine.decide("upload", good())


def test_a_rule_that_breaks_at_run_time_blocks():
    d = make(BASE + block("grant.id > 3")).decide("ingest", good())
    assert d.outcome == "block" and "could not be checked" in d.reasons[0]


def test_newest_effective_version_wins():
    e = make(BASE + block("true", 1) + block("false", 2, "2026-12-01"))
    assert e.decide("ingest", good(today=date(2026, 11, 1))).outcome == "block"
    assert e.decide("ingest", good()).outcome == "allow"


# -------------------------------------------------------------------- clearances
def test_a_person_can_clear_an_escalation_and_it_is_recorded(engine):
    ctx = good(grant=grant(territory=["US"]), clearances=[clearance()])
    r = engine.evaluate("publish", ctx)
    assert r.decision.outcome == "allow"
    assert any("accepted by Operator" in x for x in r.decision.reasons)


@pytest.mark.parametrize("kw", [
    dict(by=Actor(name="Hermes", kind="agent")), dict(rule_version=2), dict(subject="other"), dict(void=True),
    dict(expires_on=DAY - timedelta(days=1)), dict(cleared_on=DAY + timedelta(days=1)), dict(rule="rights.third_party_content"),
])
def test_a_clearance_that_does_not_fit_is_ignored(engine, kw):
    ctx = good(grant=grant(territory=["US"]), clearances=[clearance(**kw)])
    assert engine.decide("publish", ctx).outcome == "escalate"


def test_a_clearance_never_lifts_a_block(engine):
    ctx = good(grant=grant(allows_editing=False), clearances=[clearance("rights.editing_not_granted")])
    assert engine.decide("render", ctx).outcome == "block"


def test_a_clip_question_cannot_be_cleared_for_a_whole_permission(engine):
    from rights_factory import candidate
    c = candidate(risk_flags=["music"])
    assert engine.decide("package", good(candidate=c, clearances=[clearance("clip.risk_flags", "g1")])).outcome == "escalate"
    assert engine.decide("package", good(candidate=c, clearances=[clearance("clip.risk_flags", "clip1")])).outcome == "allow"


# -------------------------------------------------------------------- explanations
def test_explain_reads_like_a_person_wrote_it(engine):
    text = engine.explain("publish", good(grant=grant(allows_monetization=None)))
    assert text.startswith("No, this cannot be published yet.")
    assert "We do not know whether the permission lets us earn money" in text
    assert "What would make it allowed:" in text and "Who: the rights holder" in text
    assert "allows_monetization" not in text and "None" not in text
    assert engine.explain("publish", good()).startswith("Yes")
    assert engine.explain("publish", good(grant=grant(territory=["US"]))).startswith("A person needs to decide")


def test_the_source_shown_belongs_to_the_platform_in_question(engine):
    def source(platform):
        ctx = good(platform=platform, grant=grant(platforms=["*"]), campaign=campaign(platforms=[platform]), clip=clip(duration_s=10_000))
        return next(f.source_url for f in engine.evaluate("package", ctx).findings if f.rule.startswith("platform.clip_length"))
    assert "google" in source("youtube_shorts") and "tiktok" in source("tiktok")


def test_untrusted_names_cannot_add_lines_to_an_explanation(engine):
    text = engine.explain("render", good(campaign=campaign(status="ended", name="X\nYes, allowed {operator}" + "z" * 200)))
    line = next(x for x in text.splitlines() if "has ended" in x)
    assert "Yes, allowed" in line and "..." in line


def test_what_would_allow_is_complete(engine):
    """Doing everything on the list really does open the gate."""
    bad = good(grant=grant(allows_monetization=None, platforms=["tiktok"], human_confirmed=False), clip=clip(human_approved=False))
    steps = engine.what_would_allow("publish", bad)
    assert {s.rule.split("@")[0] for s in steps} == {
        "rights.monetization_not_granted", "rights.platform_not_covered", "rights.grant.unconfirmed_outside", "clip.not_approved"}
    assert not any(s.dead_end for s in steps)
    assert engine.what_would_allow("publish", good()) == []


def test_dead_ends_are_said_first(engine):
    steps = engine.what_would_allow("render", good(campaign=campaign(status="ended"), grant=grant(allows_editing=None)))
    assert steps[0].dead_end and steps[0].rule.startswith("campaign.ended")
    assert "cannot be fixed" in engine.explain("render", good(campaign=campaign(status="ended")))


def test_default_deny_still_says_what_to_do():
    e = make(BASE.replace("known(grant)", "known(grant) and grant.permission == 'owned'"))
    steps = e.what_would_allow("ingest", good())
    assert [s.rule for s in steps] == ["default.deny"] and steps[0].do


def test_readiness_shows_the_publishing_problem_before_rendering(engine):
    r = engine.readiness(good(grant=grant(allows_monetization=None)))
    assert r["render"].outcome == "allow" and r["publish"].outcome == "block"


def test_gate_report_measures_the_pass_rate(engine):
    ctxs = [good(), good(), good(grant=None), good(grant=grant(allows_editing=None))]
    rep = engine.gate_report("render", ctxs)
    assert (rep.total, rep.allowed, rep.blocked, rep.pass_rate) == (4, 2, 2, 0.5)
    assert rep.by_rule["rights.editing_not_granted@1"] == 1
    assert engine.gate_report("render", []).pass_rate is None


def test_scopes_limit_the_question(engine):
    ctx = good(clip=None, package=None)
    assert engine.decide("publish", ctx).outcome == "block"
    assert engine.evaluate("publish", ctx, scopes=["rights", "campaign", "platform"]).decision.outcome == "allow"


# -------------------------------------------------------------------- files and linter
def test_shipped_rules_have_no_lint_errors():
    assert [i for i in lint_path(RULES, DAY) if i.level == "error"] == []
    assert main([str(RULES)]) == 0


def test_shipped_platform_facts_go_stale():
    late = lint(RuleSet.load(RULES), DAY + timedelta(days=120))
    assert any("last checked" in i.message for i in late)


def test_no_creator_campaign_or_platform_names_in_python():
    root = RULES.parents[1] / "src" / "clipfactory"
    text = "\n".join(p.read_text() for d in ("rights", "finance", "opportunities") for p in (root / d).rglob("*.py")).lower()
    for word in ("tiktok", "youtube", "instagram", "facebook", "whop", "vyro"):
        assert word not in text, word


@pytest.mark.parametrize("edit,message", [
    (lambda t: t.replace("schema_version: 1", "schema_version: 2"), "schema_version"),
    (lambda t: t + "    surprise: 1\n", "surprise"),
    (lambda t: t + "    title: again\n", "repeated"),
    (lambda t: t + block("grant.x ==="), "cannot read"),
    (lambda t: t + block().replace("fix_by: operator", "title2: x"), "title2"),
    (lambda t: t + block().replace('    fix: "do x"\n', ""), "nobody is left guessing"),
    (lambda t: t + block().replace("basis: house_rule", "basis: official"), "source_url"),
    (lambda t: t + block() + block(), "defined twice"),
    (lambda t: t + "    on_unknown: ignore\n", "never allow"),
    (lambda t: t.replace("[ingest]", "[upload]"), "actions"),
    (lambda t: "{unclosed", "not valid YAML"),
    (lambda t: "!!python/object/apply:os.system ['true']", "not valid YAML"),
])
def test_bad_files_refuse_to_load(edit, message):
    with pytest.raises(RuleFileError, match=message):
        make(edit(BASE))


@pytest.mark.parametrize("extra,message", [
    (block("grant.permision == 'owned'"), "no field 'permision'"),
    (block("grant.permission == 'owend'"), "never 'owend'"),
    (block("grant.permission in ['owned', 'mine']"), "never 'mine'"),
    (block("weather == 'sunny'"), "unknown name"),
    (block(reason="see {grant.nope}"), "placeholder"),
    (block(reason="broken {Grant"), "broken"),
    (block().replace("basis: house_rule", "basis: official\n    source_fact: nope"), "not a platform fact"),
    (block(v=1) + block(v=2, start="2025-01-01"), "starts before"),
    ("defines:\n  a: b\n  b: a\n", "refers to itself"),
    ("defines:\n  grant: 'true'\n", "hides"),
    ("", "no rule can ever allow"),
])
def test_linter_finds_mistakes(extra, message):
    issues = lint(RuleSet({"t": read_rule_file(BASE + extra)}), DAY)
    assert any(message in i.message and i.level == "error" for i in issues), issues


def test_linter_rejects_an_allow_that_ignores_permission():
    issues = lint(RuleSet({"t": read_rule_file(BASE.replace("known(grant)", "true"))}), DAY)
    assert any("without looking" in i.message for i in issues)


def test_missing_rules_mean_no_engine(tmp_path):
    with pytest.raises(RuleFileError):
        RuleEngine.load(tmp_path)
    assert main([str(tmp_path)]) == 1


def test_platform_facts_need_a_source():
    text = "schema_version: 1\nname: p\nversion: 1.0.0\nplatforms:\n  x:\n    max_duration_s: {value: 60}\n"
    with pytest.raises(RuleFileError, match="source_url"):
        read_rule_file(text)
    with pytest.raises(RuleFileError, match="lenght"):
        RuleSet({"p": read_rule_file(text.replace("max_duration_s: {value: 60}", "lenght: {value: null}"))})


def test_fingerprint_follows_content():
    a, b = make(BASE), make(BASE + block("false"))
    assert a.rules.fingerprint != b.rules.fingerprint
    assert a.evaluate("ingest", good()).ruleset == a.rules.fingerprint
