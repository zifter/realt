"""Лента «Рекомендации»: кто попадает, в каком порядке и насколько варианты разные. Рынок придуман."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from analytics.helpers import NOW, item, town
from realt.analytics import Analysis, feed
from realt.analytics.items import Item

AREAS = ("germasogeia", "zakaki", "agia-fyla", "neapolis", "ypsonas", "erimi", "omonoia", "katholiki")


def ago(days: float) -> str:
    return (NOW - timedelta(days=days)).isoformat()


def price(
    diff: float = -15, confidence: str | None = "high", verdict: str | None = None, usual: bool = False
) -> dict[str, Any]:
    kind = "near" if usual else "below" if diff <= -7 else "above" if diff >= 7 else "near"
    return {
        "verdict": verdict or kind, "confidence": confidence, "diff_pct": diff, "n": 20,
        "warnings": ["usual_price"] if usual else [], "twins": None,
    }  # fmt: skip


def apart(ident: int, **changes: Any) -> Item:
    """Каждый — в своём районе, на своей точке и от своего продавца: пределы разнообразия молчат."""
    base = {
        "area_id": AREAS[ident % len(AREAS)],
        "lat": 34.60 + ident / 100,
        "covered_m2": 60 + 3 * ident,
        "seller": f"s{ident}",
    }
    return item(ident, **base | changes)


def limassol(
    items: list[Item],
    values: dict[int, dict[str, Any]] | None = None,
    kind: str | None = None,
    beds: int | None = None,
) -> feed.Slice:
    values = values or {}
    prices = {i.id: values.get(i.id, price()) for i in items}
    city = next(c for c in feed.build(items, prices, {}, NOW) if c.district == "limassol")
    return next(s for s in city.slices if (s.kind, s.beds) == (kind, beds))


def ids(city: feed.Slice, group: str) -> list[int]:
    return [c.item.id for code, choices in city.groups if code == group for c in choices]


def test_removed_stale_and_unvalued_stay_out() -> None:
    items = [
        apart(1),
        apart(2, status="removed"),
        apart(3, status="missing"),
        apart(4, last_seen=ago(feed.CHECKED_DAYS + 0.1)),
        apart(5, price_eur=None),
        apart(6, listed_at=ago(1)),
        apart(7, listed_at=ago(1)),
    ]
    nothing = price(0, None, "insufficient") | {"diff_pct": None}
    city = limassol(items, {6: nothing, 7: price(20)})
    assert ids(city, "below") == [1]
    assert [code for code, _ in city.groups] == ["below"], "пустых групп нет, а «дороже» не советуем и новым"
    assert city.held["stale"] == 1


def test_too_cheap_and_unsure_are_not_bargains() -> None:
    items = [
        apart(1),
        apart(2),
        apart(3),
        apart(4, listed_at=ago(1)),
        apart(5, listed_at=ago(1)),
        apart(6),
    ]
    values = {
        2: price(-34), 3: price(-20, "low"), 4: price(-34), 5: price(-25, "low"), 6: price(-22, usual=True),
    }  # fmt: skip
    city = limassol(items, values)
    assert ids(city, "below") == [1]
    assert city.held == {"stale": 0, "cheap": 2, "unsure": 2, "usual": 1}
    # Новое с неточным сравнением показать можно, но выгодой его не называем.
    (choice,) = next(choices for code, choices in city.groups if code == "new")
    assert choice.item.id == 5
    assert "дешевле" not in choice.why and "неточное" in choice.why


def test_low_confidence_never_outranks_a_fair_price() -> None:
    fair, unsure = apart(1, listed_at=ago(1)), apart(2, listed_at=ago(1))
    assert feed.score(unsure, price(-25, "low"), {}) <= feed.score(fair, price(0), {})


def test_many_same_homes_at_the_same_price_move_an_offer_down() -> None:
    crowded = price(-22) | {"twins": {"same": 8, "all": 60}}
    rare = price(-15) | {"twins": {"same": 0, "all": 60}}
    assert ids(limassol([apart(1), apart(2)], {1: crowded, 2: rare}), "below") == [2, 1]


def test_choice_of_kind_and_bedrooms_is_ranked_on_its_own() -> None:
    size = feed.SIZES["below"]
    flats = [apart(n, bedrooms=2) for n in range(1, 17)]
    homes = [apart(n, kind="house", bedrooms=3) for n in range(17, 27)]
    studios = [apart(27, bedrooms=0), apart(28, bedrooms=1), apart(29, bedrooms=None)]
    items = [*flats, *homes, *studios]
    values = {i.id: price(-9) for i in homes}
    everything = limassol(items, values)
    assert everything.checked == len(items) and len(ids(everything, "below")) == size
    only = limassol(items, values, "house")
    assert only.checked == len(homes) and set(ids(only, "below")) == {i.id for i in homes}, "места заново"
    assert set(ids(limassol(items, values, "apartment", 1), "below")) == {27, 28}
    empty = limassol(items, values, "house", 4)
    assert (empty.checked, empty.groups) == (0, ())


def test_same_look_takes_no_more_than_half_while_there_is_a_choice() -> None:
    flats = [apart(n, bedrooms=2) for n in range(1, 13)]
    others = [apart(n, bedrooms=3 if n % 2 else 1) for n in range(13, 21)]
    chosen = ids(limassol([*flats, *others], {i.id: price(-9) for i in others}), "below")
    size = feed.SIZES["below"]
    assert len(chosen) == size and sum(n < 13 for n in chosen) == size // feed.ALIKE
    assert len(ids(limassol(flats), "below")) == size, "других нет — берём что есть"


def test_two_areas_in_one_offer_become_a_question() -> None:
    (choice,) = limassol([apart(1, area_id="zakaki", named_areas=("erimi",))]).groups[0][1]
    assert any(q.startswith("какой это район: ") and " или " in q for q in choice.ask)


def test_each_object_once_and_why_tells_the_rest() -> None:
    cut = {"price_from": 330_000, "price_changed_at": ago(3)}
    city = limassol(
        [apart(1, listed_at=ago(2), **cut), apart(2, listed_at=ago(2)), apart(3, **cut), apart(4)],
        {2: price(1), 3: price(2), 4: price(0)},
    )
    assert (ids(city, "below"), ids(city, "new"), ids(city, "dropped")) == ([1], [2], [3])
    lines = [c.why for _, choices in city.groups for c in choices]
    assert lines == [
        "На 15 % дешевле 20 похожих, подешевело на 9 %, новое",
        "Новое, цена как у 20 похожих",
        "Подешевело на 9 %, цена как у 20 похожих",
    ]


def test_old_or_tiny_drop_is_not_news() -> None:
    items = [
        apart(1, price_from=330_000, price_changed_at=ago(40)),
        apart(2, price_from=301_000, price_changed_at=ago(1)),
        apart(3, price_from=280_000, price_changed_at=ago(1)),
    ]
    assert limassol(items, {n: price(0) for n in (1, 2, 3)}).groups == ()


def test_two_per_building_and_three_per_area() -> None:
    same = [apart(n, area_id="zakaki", bedrooms=n, lat=34.7 + n / 1e5, lng=33.0) for n in range(1, 6)]
    assert len(ids(limassol(same), "below")) == feed.PER_SPOT
    spread = [apart(n, area_id="zakaki", bedrooms=n) for n in range(1, 8)]
    assert len(ids(limassol(spread), "below")) == feed.PER_AREA
    # Точки нет ни у кого: считаем, что это одно место.
    blind = [apart(n, area_id="zakaki", bedrooms=n, lat=None, lng=None) for n in range(1, 6)]
    assert len(ids(limassol(blind), "below")) == feed.PER_SPOT


def test_building_limit_covers_the_whole_feed() -> None:
    house = {"area_id": "zakaki", "lat": 34.7, "lng": 33.0}
    items = [
        apart(1, bedrooms=1, **house),
        apart(2, bedrooms=2, **house),
        apart(3, bedrooms=3, listed_at=ago(1), **house),
    ]
    city = limassol(items, {3: price(0)})
    assert ids(city, "below") == [1, 2] and ids(city, "new") == []


def test_same_offer_from_two_sellers_is_shown_once() -> None:
    twin = {"area_id": "zakaki", "covered_m2": 80, "price_eur": 300_000}
    assert ids(limassol([apart(1, **twin), apart(2, **twin)]), "below") == [1]


def test_one_seller_and_new_builds_do_not_fill_the_feed() -> None:
    size = feed.SIZES["below"]
    one = [apart(n, seller="big") for n in range(1, 17)]
    # Остальные чуть хуже по цене, но им оставлены места.
    others = [apart(n, seller=f"s{n}") for n in range(17, 25)]
    old = [apart(n, condition="resale", year_built=2015, vat="none", bedrooms=1) for n in range(25, 33)]
    villas = [apart(n, kind="house") for n in range(33, 37)]
    values = {i.id: price(-10) for i in (*others, *old, *villas)}
    chosen = ids(limassol([*one, *others, *old, *villas], values), "below")
    assert len(chosen) == size
    assert sum(n < 17 for n in chosen) == size // feed.SELLER
    assert sum(25 <= n < 33 for n in chosen) == size // feed.RESALE
    assert sum(n >= 33 for n in chosen) == size // feed.HOUSES


def test_seller_limit_yields_when_there_is_nobody_else() -> None:
    assert len(ids(limassol([apart(n, seller="big") for n in range(1, 9)]), "below")) == 8


def test_better_price_goes_first_and_order_is_stable() -> None:
    items = [apart(n) for n in range(1, 6)]
    values = {1: price(-8), 2: price(-18), 3: price(-12), 4: price(-12, "medium"), 5: price(-18)}
    assert ids(limassol(items, values), "below") == [2, 5, 3, 4, 1]
    assert limassol(items, values) == limassol(items[::-1], values)


def test_resale_is_not_asked_about_vat() -> None:
    (choice,) = limassol([apart(1, vat=None, condition="resale", year_built=2010)]).groups[0][1]
    assert not any("НДС" in question for question in choice.ask)


def test_unnamed_tax_is_mentioned_next_to_the_discount() -> None:
    city = limassol([apart(1, vat=None), apart(2), apart(3, vat=None, condition="resale", year_built=2010)])
    lines = {c.item.id: c.why for _, choices in city.groups for c in choices}
    assert lines[1] == "На 15 % дешевле 20 похожих, даже если НДС добавится"
    assert lines[2] == lines[3] == "На 15 % дешевле 20 похожих"


def test_whole_chain_on_a_made_up_market() -> None:
    items = [
        *town(),
        item(900, price_eur=275_000, covered_m2=85, area_id="germasogeia", seller="x", lat=34.72),
    ]
    a = Analysis({i.id: i for i in items}, NOW)
    paphos, limassol_ = a.feed(items)
    city = limassol_.slices[0]
    assert all(s.groups == () for s in paphos.slices) and city.checked == len(items)
    shown = [c.item for _, choices in city.groups for c in choices]
    assert 900 in {i.id for i in shown}
    assert len({i.id for i in shown}) == len(shown)


def test_feed_says_the_same_as_the_object_card() -> None:
    """Вывод о цене один на карточку, карту и ленту: своих поправок у ленты нет."""
    crowd = [
        item(
            900 + n,
            price_eur=3_400 * (80 + n),
            covered_m2=80 + n,
            listed_at=ago(1),
            lat=34.6 + n / 50,
            seller=f"c{n}",
        )
        for n in range(10)
    ]
    alone = item(950, price_eur=225_000, area_id="zakaki", covered_m2=85, seller="y", lat=34.6)
    items = [*town(), *crowd, alone]
    a = Analysis({i.id: i for i in items}, NOW)
    groups = {
        c.item.id: (code, c) for s in a.feed(items)[1].slices for code, those in s.groups for c in those
    }
    assert groups[950][0] == "below" and a.valuations[950]["verdict"] == "below"
    for ident, (code, choice) in groups.items():
        card = a.valuations[ident]
        assert (code == "below") <= (card["verdict"] == "below"), ident
        assert ("дешевле" in choice.why) <= (card["verdict"] == "below"), ident
        assert ("обычная для района" in choice.why) == ("usual_price" in card["warnings"]), ident
    usual = [i for i in crowd if "usual_price" in a.valuations[i.id]["warnings"]]
    assert usual and all(a.valuations[i.id]["verdict"] == "near" for i in usual)
    assert any(i.id in groups for i in usual), "как новое показать можно, как выгоду — нет"


@pytest.mark.parametrize("number", [feed.CHECKED_DAYS, feed.NEW_DAYS, feed.TOO_CHEAP, feed.PER_SPOT])
def test_rules_in_words_use_numbers_from_code(number: int) -> None:
    assert any(str(number) in rule for rule in feed.rules())
