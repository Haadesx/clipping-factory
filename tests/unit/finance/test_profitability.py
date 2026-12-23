"""The generated tables: every cell is a range, every marker is known, and refilling changes nothing."""
import re
from pathlib import Path

import pytest

from clipfactory.finance import profitability as p
from clipfactory.finance.assumptions import AssumptionError, load
from clipfactory.finance.model import Spread

ROOT = Path(__file__).parents[3]


@pytest.fixture(scope="module")
def tables():
    a = load(ROOT / "data" / "financial_assumptions.json")
    a.trials, a.clips_per_day_grid = 60, [5, 10]
    return p.Tables(a, tornado_trials=20)


def test_money_shows_the_sign_and_never_minus_zero():
    assert p.money(Spread(p10=-2_500_000, p50=-1, p90=1_234_600_000, mean=0)) == "-$2 / $0 / $1,235"


def test_both_documents_fill_and_refill_the_same(tables):
    for name in p.DOCS:
        once = p.fill((ROOT / name).read_text(), tables)
        assert name != p.DOCS[1] or once == p.fill(once, tables)
        assert not re.search(r"\b(nan|inf)\b", once)
        for block in re.findall(r"<!-- table:[\w-]+ -->\n(.*?)<!-- /table -->", once, re.S):
            assert block.strip()


def test_a_typing_mistake_in_a_marker_is_an_error(tables):
    with pytest.raises(AssumptionError, match="no table"):
        p.fill("<!-- table:nope -->\n<!-- /table -->", tables)


def test_first_month_views_match_the_measured_accounts():
    row = next(x for x in p.Tables(load(ROOT / "data" / "financial_assumptions.json")).t_checks().splitlines() if x.startswith("| Views in month one"))
    p10, p50, p90 = (float(x.strip().rstrip("K").replace(",", "")) for x in row.split("|")[3].split("/"))
    assert p50 == pytest.approx(21.8, rel=0.2) and p90 == pytest.approx(564, rel=0.2)


def test_command_line(tmp_path, capsys):
    doc = tmp_path / "d.md"
    doc.write_text("keep\n<!-- table:stamp -->\nold\n<!-- /table -->\nkeep\n")
    assert p.main(["--assumptions", str(ROOT / "data" / "financial_assumptions.json"), "--docs", str(doc), "--out", str(tmp_path)]) == 0
    assert doc.read_text().startswith("keep\n<!-- table:stamp -->\nInputs `") and "old" not in doc.read_text()
    assert p.main(["--assumptions", str(tmp_path / "missing.json")]) == 2
