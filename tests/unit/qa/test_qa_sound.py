import numpy as np
import pytest

from clipfactory.qa import sound as S


def voice(seconds=4.0, rate=S.LOW, seed=1):
    """Noise bursts with the rhythm of speech."""
    rng = np.random.default_rng(seed)
    n = int(seconds * rate)
    x = np.convolve(rng.normal(size=n), np.hanning(9) / 4.5, "same")
    gate = np.repeat(rng.uniform(0.15, 1, n // 1600 + 1), 1600)[:n]
    return (0.12 * x * gate).astype(np.float32)


@pytest.mark.parametrize("late", [0, 37, -52, 120, -120])
def test_lag_is_found_through_noise_and_level(late):
    x = voice()
    k = late * S.LOW // 1000
    y = 0.4 * np.roll(x, k) + 0.01 * voice(seed=2)
    got, clear = S.lag(x, y, S.LOW // 2)
    assert abs(1000 * got / S.LOW - late) < 1 and clear > 12


def test_unrelated_sound_has_no_clear_lag():
    assert S.lag(voice(seed=1), voice(seed=9), S.LOW // 2)[1] < 12


def test_clipping_is_told_from_limiting():
    clean = voice(8.0, seed=4)[:, None]
    gain = 0.8 / np.abs(clean).max()
    limited = np.tanh(clean * gain * 1.5) * 0.8          # bends the peaks, does not flatten them
    flat = np.clip(clean * gain * 5, -0.8, 0.8)
    assert S.pile_up(clean) < 0.75 and S.pile_up(limited) < 0.9 and S.pile_up(flat) > 1.5
    assert S.pile_up(np.zeros((100, 2))) == 0


def test_longest_run():
    assert S.longest(np.array([0, 1, 1, 0, 1, 1, 1], bool), 0.01) == (0.04, 0.07)
    assert S.longest(np.zeros(5, bool), 0.01) is None
