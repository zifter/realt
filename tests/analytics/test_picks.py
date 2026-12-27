from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from analytics.helpers import NOW, item
from realt.analytics import analyse, pick_top
from realt.analytics.items import Item
from realt.analytics.picks import Criteria, Pick, Shown, load_criteria, select

SINCE = datetime(2026, 12, 21, 9, tzinfo=UTC)
FRESH, OLD = "2026-12-22T06:00:00+00:00", "2026-12-10T06:00:00+00:00"
WISH = Criteria(price_max=420_000, bedrooms=(2, 3), bedrooms_best=(2,), year_min=2010, year_best=2020)


def view(diff: float | None = -15, confidence: str = "high", **changes: Any) -> dict[str, Any]:
    verdict = "insufficient" if diff is None else "below" if diff < -7 else "above" if diff > 7 else "near"
    return {
        "verdict": verdict, "confidence": None if diff is None else confidence, "diff_pct": diff,
        "n": 14, "refusal": "few_peers" if diff is None else None, "warnings": [], "twins": None,
    } | changes  # fmt: skip


def choose(
    *pairs: tuple[Item, dict[str, Any]], shown: dict[int, Shown] | None = None, criteria: Criteria = WISH
) -> list[Pick]:
    return select(
        [i for i, _ in pairs],
        {i.id: v for i, v in pairs},
        {"germasogeia": 80.0},
        shown or {},
        criteria,
        SINCE,
        NOW,
    )


def fresh(ident: int = 1, **changes: Any) -> Item:
    """Разная площадь у разных номеров, чтобы объекты не считались одной и той же квартирой."""
    return item(ident, **({"listed_at": FRESH, "title_deed": True, "covered_m2": 80 + 4 * ident} | changes))


def test_only_new_cheaper_and_returned() -> None:
    silent = item(1)  # висело при первом обходе
    stale = fresh(2, listed_at=OLD)
    cut = fresh(3, listed_at=None, price_from=330_000, price_changed_at=FRESH)
    rise = fresh(4, listed_at=None, price_from=280_000, price_changed_at=FRESH)
    back = fresh(5, listed_at=None, returned_at=FRESH)
    gone = fresh(6, status="missing")
    found = choose(*((i, view()) for i in (silent, stale, cut, rise, back, gone)))
    assert {p.object_id: p.reason for p in found} == {3: "price_down", 5: "returned"}
    assert next(p for p in found if p.object_id == 3).old_price_eur == 330_000


def test_never_padded_with_weak_options() -> None:
    dear = fresh(1), view(20)
    blank = fresh(2, area_id=None, bedrooms=None, year_built=None, condition=None, vat=None, title_deed=None)
    assert choose(dear, (blank, view(None))) == []


def test_at_most_three_best_first() -> None:
    found = choose(*((fresh(k), view(-8 - k)) for k in range(1, 7)))
    assert [p.object_id for p in found] == [6, 5, 4]
    assert [p.score for p in found] == sorted((p.score for p in found), reverse=True)


def test_neighbours_from_one_project_take_one_place() -> None:
    clones = [(fresh(k, covered_m2=80), view()) for k in range(1, 6)]
    assert len(choose(*clones)) == 1


def test_shown_object_returns_only_after_real_change() -> None:
    seen = {1: Shown(OLD, 300_000)}
    cut = {"listed_at": None, "price_from": 300_000, "price_changed_at": FRESH}
    assert choose((fresh(1, **cut, price_eur=298_000), view()), shown=seen) == []
    assert len(choose((fresh(1, **cut, price_eur=290_000), view()), shown=seen)) == 1
    assert len(choose((fresh(1, listed_at=None, returned_at=FRESH), view()), shown=seen)) == 1


def test_shown_offer_under_a_new_number_is_not_new() -> None:
    seen = {1: Shown("2026-12-22T07:00:00+00:00", 300_000)}
    first, again = fresh(1, covered_m2=145), fresh(2, covered_m2=145)
    assert choose((first, view()), (again, view()), shown=seen) == []
    # Дешевле — уже новость. И если показанное снято, такой же вариант снова новый.
    assert (
        len(choose((first, view()), (fresh(2, covered_m2=145, price_eur=280_000), view()), shown=seen)) == 1
    )
    sold = fresh(1, covered_m2=145, status="removed")
    assert [p.object_id for p in choose((sold, view()), (again, view()), shown=seen)] == [2]


def test_personal_limits_reject_known_and_keep_unknown() -> None:
    assert choose((fresh(1, price_eur=425_000, vat="none"), view())) == []
    assert choose((fresh(1, bedrooms=1), view())) == []
    assert choose((fresh(1, year_built=2005), view())) == []
    (kept,) = choose((fresh(1, year_built=None), view()))
    assert "год постройки" in kept.clarify


def test_future_completion_year_is_not_ready_housing() -> None:
    ready = WISH.model_copy(update={"conditions": ("new", "resale")})
    assert choose((fresh(1, condition="new", year_built=2028), view()), criteria=ready) == []
    assert len(choose((fresh(1, condition="new", year_built=2026), view()), criteria=ready)) == 1


def test_too_cheap_is_not_the_best() -> None:
    odd, good = (choose((fresh(1), view(d)))[0].parts["price"] for d in (-42, -20))
    assert odd < good


def test_confidence_and_suspicion() -> None:
    sure, unsure = (choose((fresh(1), view(-15, c)))[0].score for c in ("high", "low"))
    assert sure > unsure
    assert choose((fresh(1), view(None, refusal="outlier"))) == []
    assert "почему так дёшево" in choose((fresh(1), view(-28)))[0].clarify


def test_usual_price_earns_nothing_extra() -> None:
    usual, near, below = (
        choose((fresh(1), view(d, **more)))[0]
        for d, more in ((-22, {"verdict": "near", "warnings": ["usual_price"]}), (-7, {}), (-22, {}))
    )
    assert usual.parts["price"] == near.parts["price"] < below.parts["price"]
    assert "цена обычная для района" in usual.why.lower() and "дешевле" not in usual.why


def test_cheap_with_an_unnamed_tax_is_said_to_hold_with_it() -> None:
    (silent,), (named,) = (choose((fresh(1, vat=mark), view(-15))) for mark in (None, "extra"))
    assert "дешевле 14 похожих, даже если НДС добавится" in silent.why
    assert "дешевле 14 похожих" in named.why and "НДС" not in named.why


def test_large_area_is_a_question_to_the_seller() -> None:
    (pick,) = choose((fresh(1), view(-15, warnings=["size_large"])))
    assert "какая площадь без веранд" in pick.clarify


def test_why_is_one_short_line() -> None:
    (pick,) = choose((fresh(1, listed_at=None, price_from=330_000, price_changed_at=FRESH), view()))
    assert pick.why == "Подешевело на 9 %, на 15 % дешевле 14 похожих, спален: 2, 2026 год"
    assert not any("НДС" in ask for ask in pick.clarify)  # сумма с налогом уже в карточке


def test_price_limit_is_the_full_price() -> None:
    """353 000 € «+ НДС» — это 420 070 €: предел 420 000 € превышен, хотя цена в объявлении намного ниже."""
    assert choose((fresh(1, price_eur=353_000, vat="extra"), view())) == []
    (near,) = choose((fresh(1, price_eur=352_000, vat="extra"), view()))
    assert (near.price_eur, near.full_eur) == (352_000, 418_880)
    # Налога сверху нет или о нём не сказано — сравнивается цена из объявления.
    for mark in ("included", "none", None):
        (kept,) = choose((fresh(1, price_eur=415_000, vat=mark), view()))
        assert kept.full_eur == 415_000
    floor = WISH.model_copy(update={"price_min": 350_000})
    assert len(choose((fresh(1, price_eur=300_000, vat="extra"), view()), criteria=floor)) == 1


def test_unclear_tax_is_a_question_to_the_seller() -> None:
    asks = {
        mark: choose((fresh(1, vat=mark), view()))[0].clarify for mark in (None, "included", "none", "extra")
    }
    assert "входит ли НДС в цену" in asks[None]
    assert "точно ли НДС уже в цене" in asks["included"]  # новостройка: пометка часто ошибочна
    assert not any("НДС" in ask for ask in (*asks["none"], *asks["extra"]))


def test_criteria_file(tmp_path: Path) -> None:
    path = tmp_path / "criteria.toml"
    path.write_text('price_max = 250000\nkinds = ["house"]\n[weights]\nprice = 60\n', "utf-8")
    loaded = load_criteria(path)
    assert (loaded.price_max, loaded.kinds, loaded.weights.price, loaded.weights.area) == (
        250_000,
        ("house",),
        60,
        15,
    )
    path.write_text("price_maximum = 250000\n", "utf-8")
    with pytest.raises(ValidationError):
        load_criteria(path)


def test_empty_database_gives_valid_empty_answers(db: Any) -> None:
    a = analyse(db, NOW)
    assert a.market == {"rows": [], "change": None}
    assert {r["n"] for r in a.method["model_check"]} == {0}
    assert all(s["points"] == [] and s["status"] == "insufficient" for s in a.trends["series"])
    assert len(a.areas["areas"]) > 100
    assert pick_top(a, {}, Criteria(), SINCE) == []


def test_official_series_are_documented_and_plausible(db: Any) -> None:
    series = {s["id"]: s for s in analyse(db, NOW).official["series"]}
    for one in series.values():
        assert one["url"].startswith("https://") and one["licence"] and one["limits"] and one["points"]
        keys = [(p["period"], p["district"]) for p in one["points"]]
        assert len(keys) == len(set(keys))
        assert all(p["value"] >= 0 for p in one["points"])
    contracts = [
        p["value"]
        for p in series["dls-contracts"]["points"]
        if p["period"].startswith("2025") and p["district"] == "paphos"
    ]
    assert sum(contracts) == 3567  # годовой итог из той же публикации
