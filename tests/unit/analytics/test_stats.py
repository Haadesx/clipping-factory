import math

import numpy as np
import pytest
from scipy import stats as sp

from clipfactory.analytics.stats import compare_logs, cramers_v, median_until, shrink, t_quantile, wilson


def test_wilson_matches_scipy_and_the_critics_bar():
    for k, n in [(0, 10), (47, 76), (73, 100), (10, 10)]:
        want = sp.binomtest(k, n).proportion_ci(method="wilson")
        assert wilson(k, n) == pytest.approx((want.low, want.high), abs=1e-9)
    assert wilson(73, 100)[0] > 0.62 > wilson(71, 100)[0]     # why the bar is 73


@pytest.mark.parametrize("p", [0.95, 0.975, 0.9917])
@pytest.mark.parametrize("df", [5, 10, 30, 200])
def test_t_quantile(p, df):
    assert t_quantile(p, df) == pytest.approx(sp.t.ppf(p, df), rel=0.01)


def test_the_test_interval_covers_the_truth_and_rarely_cries_wolf():
    rng, hit, wolf, n = np.random.default_rng(1), 0, 0, 800
    for _ in range(n):
        a, b = np.expm1(rng.normal(7.4, 1.3, 30)), np.expm1(rng.normal(7.0, 1.3, 30))
        e = compare_logs(a, b, 0.95)
        hit += e.low <= math.exp(0.4) <= e.high
        same = compare_logs(b, np.expm1(rng.normal(7.0, 1.3, 30)), 0.95)
        wolf += not same.low <= 1 <= same.high
    assert 0.93 <= hit / n <= 0.97 and wolf / n <= 0.07


def test_shrinking_covers_and_beats_the_raw_best():
    """Six styles whose true effects are small: the raw winner is mostly luck, and the shrunk ranges know it."""
    rng, inside, total, raw_err, err = np.random.default_rng(2), 0, 0, 0.0, 0.0
    for rep in range(150):
        true = rng.normal(0, 0.2, 6)
        groups = {str(i): np.expm1(rng.normal(7 + true[i], 1.0, 8)) for i in range(6)}
        out = shrink(groups, seed=rep, draws=4000)
        rel = true - true.mean()
        for i in range(6):
            s = out[str(i)]
            inside, total = inside + (s.low <= math.exp(rel[i]) <= s.high), total + 1
        best = max(out, key=lambda k: out[k].raw_ratio)
        raw_err += (math.log(out[best].raw_ratio) - rel[int(best)]) ** 2
        err += (math.log(out[best].ratio) - rel[int(best)]) ** 2
    assert 0.86 <= inside / total <= 0.97
    assert err < 0.5 * raw_err


def test_shrinking_lets_strong_evidence_through():
    rng = np.random.default_rng(3)
    out = shrink({"a": np.expm1(rng.normal(9, 0.5, 60)), "b": np.expm1(rng.normal(7, 0.5, 60)), "c": np.expm1(rng.normal(7, 0.5, 60))})
    assert out["a"].low > 2 and out["b"].high < 1
    assert shrink({"a": [1, 2, 3], "b": [2, 3, 4]}) == shrink({"a": [1, 2, 3], "b": [2, 3, 4]})


def test_unfinished_ones_push_the_median_later():
    assert median_until([(2, True), (4, True), (6, True)]) == 4
    assert median_until([(2, True), (4, False), (6, False), (8, False)]) is None
    assert median_until([(2, True), (3, True), (4, False), (9, True), (10, False)]) == 9
    assert median_until([(1, False)]) is None


def test_cramers_v():
    assert cramers_v(list("aabb"), list("xxyy")) == pytest.approx(1)
    assert cramers_v(list("abab"), list("xxyy")) == pytest.approx(0)
