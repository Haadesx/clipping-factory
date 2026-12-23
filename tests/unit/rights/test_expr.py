import itertools
from datetime import date

import pytest

from clipfactory.core.models import PermissionClass, RightsGrant
from clipfactory.rights.expr import UNKNOWN, Evaluator, ExprError, parse

GRANT = RightsGrant(id="g", creator_id="c", permission=PermissionClass.OWNED, platforms=["tiktok"],
                    expires_on=date(2027, 1, 1))


def ev(text, defines=None, **roots):
    roots = {"grant": GRANT, "today": date(2026, 12, 23), "gone": None, **roots}
    e = Evaluator(roots, {k: parse(v) for k, v in (defines or {}).items()})
    return e(parse(text))


@pytest.mark.parametrize("text,want", [
    ("grant.permission == 'owned'", True),
    ("'tiktok' in grant.platforms", True),
    ("'x' not in grant.platforms", True),
    ("today < grant.expires_on", True),
    ("1 < 2 <= 2", True),
    ("-1 < 0", True),
    ("missing(gone)", True),
    ("missing(gone.anything.below)", True),
    ("known(grant.valid_from)", False),
    ("gone.x == 1", UNKNOWN),
    ("grant.allows_monetization == true", UNKNOWN),
    ("not (grant.allows_monetization == true)", UNKNOWN),
    ("len(grant.platforms) == 1", True),
    ("blank(grant.restrictions)", True),
    ("blank('  ')", True),
    ("'a' in ['b', gone.x]", UNKNOWN),
    ("'b' in ['b', gone.x]", True),
])
def test_values(text, want):
    assert ev(text) is want


def test_kleene_tables():
    lit = {True: "true", False: "false", UNKNOWN: "gone.x == 1"}
    for a, b in itertools.product(lit, repeat=2):
        both = [a, b]
        want_and = False if False in [x for x in both if x is not UNKNOWN] else UNKNOWN if UNKNOWN in both else True
        want_or = True if True in [x for x in both if x is not UNKNOWN] else UNKNOWN if UNKNOWN in both else False
        assert ev(f"({lit[a]}) and ({lit[b]})") is want_and
        assert ev(f"({lit[a]}) or ({lit[b]})") is want_or


def test_unknown_never_has_a_truth_value():
    with pytest.raises(TypeError):
        bool(UNKNOWN)


@pytest.mark.parametrize("text", [
    "", "   ", "a b", "__import__('os')", "().__class__", "grant.__class__", "grant._x", "lambda: 1", "[x for x in y]",
    "grant.platforms[0]", "open('f')", "grant.model_dump()", "1 if true else 2", "f'{grant}'", "none", "None",
    "len(1, 2)", "len(x=1)", "a is b", "1 + 1", "x := 1", "b'x' == b'x'", "\x00", "(" * 500 + "1" + ")" * 500,
    "not " * 60 + "true", "1 == 1 " + "or 1 == 1 " * 400,
])
def test_rejected_at_parse_time(text):
    with pytest.raises(ExprError):
        parse(text)


@pytest.mark.parametrize("text", [
    "grant.platfroms == 'x'", "nosuch == 1", "grant.permission", "grant.permission < 'z'", "'a' in 'abc'",
    "grant.permission == 1", "not grant.permission", "grant.id.upper == 'x'", "len(1) == 1", "true == 1",
])
def test_misuse_raises_instead_of_guessing(text):
    with pytest.raises(ExprError):
        ev(text)


def test_missing_facts_are_recorded_but_not_when_only_asked_about():
    e = Evaluator({"grant": GRANT})
    assert e(parse("missing(grant.valid_from) and grant.allows_editing == true")) is UNKNOWN
    assert e.missing == ["grant.allows_editing"]


def test_defines_and_cycles():
    assert ev("free and true", {"free": "grant.permission in ['owned']"}) is True
    with pytest.raises(ExprError, match="itself"):
        ev("a", {"a": "b", "b": "a"})


@pytest.mark.parametrize("text,phrases,want", [
    ("We talk Politics today", ["politics"], True), ("geopolitics only", ["politics"], False),
    ("anything", [], False), ("a c++ guide", ["c++"], True),
])
def test_mentions_any(text, phrases, want):
    assert ev("mentions_any(t, p)", t=text, p=phrases) is want


def test_has_all_ignores_case_and_prefix():
    assert ev("has_all(h, n)", h=["#Ad", "Clips"], n=["ad", "#clips"]) is True
    assert ev("has_all(h, n)", h=["clips"], n=["#ad"]) is False
    assert ev("has_all(h, n)", h="thanks @SomeBrand!", n=["@somebrand"]) is True
    assert ev("has_all(gone.x, n)", n=["a"]) is UNKNOWN
