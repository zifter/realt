from __future__ import annotations

import pytest

from realt import geo
from realt.analytics import quality as q

SEA = next(p for p in q.PARTS if p.code == "sea")
NOISE = next(p for p in q.PARTS if p.code == "motorway_noise")
CAFES = next(p for p in q.PARTS if p.code == "food")
CLINIC = next(p for p in q.PARTS if p.code == "clinic")


def test_grade_is_bounded_and_monotonic() -> None:
    marks = [q.grade(SEA, m) for m in (0, 500, 1000, 3000, 10_000, 30_000)]
    assert marks[0] == marks[1] == 100 and marks[-1] == marks[-2] == 0
    assert marks == sorted(marks, reverse=True)


def test_noise_is_better_far_from_the_motorway() -> None:
    assert q.grade(NOISE, 50) == 0 and q.grade(NOISE, 300) < q.grade(NOISE, 700) < q.grade(NOISE, 2000)


def test_empty_map_is_unknown_not_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(geo, "count_within", lambda *a: 0)
    monkeypatch.setattr(geo, "closest", lambda *a: 12_000)
    cafes, clinic, sea = (q.component(p, 34.9, 32.6) for p in (CAFES, CLINIC, SEA))
    assert cafes["value"] is None and cafes["score"] is None and cafes["note"] == q.GAP
    assert clinic["value"] == 12_000 and clinic["score"] is None
    assert sea["score"] == 0  # берег нанесён полностью: далеко — значит далеко


def test_total_uses_only_known_parts_and_needs_coverage() -> None:
    parts = [
        {"code": "sea", "score": 100.0},
        {"code": "school", "score": 50.0},
        {"code": "food", "score": None},
    ]
    weights = {"sea": 3, "school": 1, "food": 1}
    assert q.total(parts, weights) == (87.5, 0.8)
    assert q.total(parts, {"sea": 1, "school": 1, "food": 8}) == (None, 0.2)
    assert q.total(parts, {}) == (None, 0.0)


def test_area_without_center_has_no_score() -> None:
    assert q.quality(None) == {"score": None, "coverage": 0.0, "components": []}


def test_only_physical_measures_are_used() -> None:
    assert {p.source for p in q.PARTS} <= {
        "coast", "school", "supermarket", "hospital", "motorway", "bus_stop",
        "pharmacy", "clinic", "kindergarten", "food", "park",
    }  # fmt: skip


def test_real_map_puts_seaside_town_above_mountain_village() -> None:
    town, village = (q.quality(geo.areas()[name].center) for name in ("kato-paphos", "pentalia"))
    assert town["score"] > village["score"] + 40
