import pytest

from clipfactory.core.models import Check, QAReport
from clipfactory.qa import fix_action, fix_words, fixes, limit_source, load_limits
from clipfactory.qa.limits import Sheet, fix


def test_every_limit_names_its_source():
    lim = load_limits()
    assert len(lim.checks) > 40
    for name, c in lim.checks.items():
        ok = c.source == "house rule" or c.source.startswith(("https://", "config/")) or c.source == "the campaign record"
        assert ok, f"{name}: {c.source}"
        assert c.high or c.low or c.note or c.source == "the campaign record", f"{name} says nothing about what is wanted"


def test_warn_and_fail_lines():
    lim = load_limits()
    c = lim.checks["technical.av_sync"]
    assert [c.judge(v) for v in (0, 59, 70, 81, -39, -50, -61)] == ["pass", "pass", "warn", "fail", "pass", "warn", "fail"]
    assert lim.checks["captions.contrast"].judge(1.9) == "fail"


def test_override_one_number_and_refuse_a_typo():
    lim = load_limits(override={"checks": {"captions.speed": {"high": [18, 20]}}, "sampling": {"asr": {"engine": "sherpa_onnx"}}})
    assert lim.checks["captions.speed"].high == (18, 20) and lim.checks["captions.speed"].source.startswith("https://")
    with pytest.raises(ValueError, match="does not exist"):
        load_limits(override={"checks": {"captions.sped": {"high": [1, 2]}}})
    with pytest.raises(ValueError, match="fail must not be below warn"):
        load_limits(override={"checks": {"captions.speed": {"high": [30, 20]}}})


def test_source_and_action_survive_the_check():
    s = Sheet(load_limits())
    c = s.add("captions.timing", 310.0, "Late.", fix=fix("shift_captions", "Move all captions.", by_ms=-310))
    assert c.status == "fail" and c.hard
    assert limit_source(c) == "house rule" and fix_action(c) == {"do": "shift_captions", "by_ms": -310} and fix_words(c) == "Move all captions."
    assert Check.model_validate_json(c.model_dump_json()) == c
    with pytest.raises(RuntimeError, match="twice"):
        s.add("captions.timing", 1.0)
    assert s.add("captions.drift", 1.0, fix=fix("x", "y")).fix is None       # a pass needs no repair


def test_fixes_are_sorted_and_not_repeated():
    a = Check(name="a", status="warn", hard=False, action=fix("rerender", "x").action, fix="x")
    b = Check(name="b", status="fail", hard=True, action=fix("shift_captions", "x", by_ms=5).action, fix="x")
    c = Check(name="c", status="fail", hard=False, fix='{"do": "rerender"} y')   # as stored before contracts 2.1
    r = QAReport(clip_id="c", render_sha256="0" * 64, scorer="t", checks=[a, b, c], score=1, verdict="revise")
    assert [(x["do"], x["must"]) for x in fixes(r)] == [("shift_captions", True), ("rerender", False)]


def test_the_doc_lists_every_check():
    from pathlib import Path
    doc = (Path(__file__).resolve().parents[3] / "docs" / "QUALITY.md").read_text()
    assert [n for n in load_limits().checks if f"`{n}`" not in doc] == []
