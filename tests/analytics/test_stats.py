from __future__ import annotations

import pytest

from realt.analytics.stats import median, quantile, solve, spread, weighted_quantile


def test_quantile_interpolates_and_ignores_order() -> None:
    assert quantile([4, 1, 3, 2], 0.5) == 2.5
    assert quantile([10], 0.9) == 10
    assert median([]) is None


def test_weighted_quantile_follows_weight() -> None:
    assert weighted_quantile([(100, 1), (200, 1), (300, 1)], 0.5) == 200
    assert weighted_quantile([(100, 9), (900, 1)], 0.5) < 250
    with pytest.raises(ValueError, match="весами"):
        weighted_quantile([], 0.5)


def test_small_sample_keeps_n_but_hides_numbers() -> None:
    assert spread(range(7)) == {"n": 7, "p10": None, "p25": None, "median": None, "p75": None, "p90": None}
    middle = spread(range(8))
    assert middle["median"] is not None and middle["p10"] is None
    assert spread(range(20))["p90"] is not None


def test_solve() -> None:
    assert solve([[2, 1], [1, 3]], [5, 10]) == pytest.approx([1, 3])
    with pytest.raises(ValueError, match="вырожденная"):
        solve([[1, 1], [1, 1]], [1, 2])
