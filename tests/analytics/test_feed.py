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


def price(diff: float = -15, confidence: str | None = "high", verdict: str | None = None) -> dict[str, Any]:
    kind = "below" if diff <= -7 else "above" if diff >= 7 else "near"
    return {"verdict": verdict or kind, "confidence": confidence, "diff_pct": diff, "n": 20}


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
    city = next(c for c in feed.build(items, items, prices, {}, NOW) if c.district == "limassol")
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
    nothing = {"verdict": "insufficient", "confidence": None, "diff_pct": None, "n": 3}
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
        apart(6, condition="resale", year_built=None),
    ]
    city = limassol(items, {2: price(-34), 3: price(-20, "low"), 4: price(-34), 5: price(-25, "low")})
    assert ids(city, "below") == [1]
    assert city.held == {"stale": 0, "cheap": 2, "unsure": 3, "usual": 0}
    # Новое с неточным сравнением показать можно, но выгодой его не называем.
    (choice,) = next(choices for code, choices in city.groups if code == "new")
    assert choice.item.id == 5
    assert "дешевле" not in choice.why and "неточное" in choice.why


def test_low_confidence_never_outranks_a_fair_price() -> None:
    fair, unsure = apart(1, listed_at=ago(1)), apart(2, listed_at=ago(1))
    assert feed.score(unsure, price(-25, "low"), {}, bargain=False) <= feed.score(
        fair, price(0), {}, bargain=False
    )


def test_price_must_look_low_without_the_model_too() -> None:
    around = [
        apart(n, area_id="zakaki", covered_m2=80, price_eur=240_000 + 10_000 * n, lat=34 + n, bedrooms=n % 5)
        for n in range(1, 11)
    ]
    assert not feed.usual_here(around[1], around)
    assert feed.usual_here(around[7], around)
    assert not feed.usual_here(around[7], around[:5]), "сравнить почти не с кем — не мешаем"


@pytest.mark.parametrize(
    ("changes", "usual"),
    [
        ({}, True),
        ({"size": 90}, True),  # просторнее за те же деньги
        ({"size": 90, "price_eur": 330_000}, False),
        ({"price_eur": 345_000}, False),
        ({"bedrooms": 3}, False),
        ({"area_id": "erimi"}, False),
        ({"size": 62, "price_eur": 230_000}, False),  # теснее — уже не такое же
    ],
)
def test_same_homes_at_the_same_price_mean_a_usual_price(changes: dict[str, Any], usual: bool) -> None:
    mine = apart(1, area_id="zakaki", covered_m2=80)
    size = changes.pop("size", 80)
    twins = [
        apart(n, **{"area_id": "zakaki", "covered_m2": size + 2 * n, "lat": 34 + n} | changes) for n in (2, 3)
    ]
    dear = [apart(n, area_id="zakaki", covered_m2=80 + 2 * n, price_eur=400_000) for n in range(4, 10)]
    city = limassol([mine, *twins, *dear], {i.id: price(3) for i in (*twins, *dear)})
    assert (1 not in ids(city, "below")) is usual
    assert city.held["usual"] == usual


def test_old_and_new_resale_are_not_twins() -> None:
    def flat(ident: int, year: int | None) -> Item:
        return apart(ident, area_id="zakaki", covered_m2=80 + 2 * ident, condition="resale", year_built=year)

    mine = flat(1, 2012)
    assert not feed.usual_here(mine, [flat(2, 1995), flat(3, 1996), flat(4, 1994)])
    assert feed.usual_here(mine, [flat(2, 2010), flat(3, None)]), "год не указан — это может быть такая же"


def test_silent_tax_does_not_look_like_a_discount() -> None:
    mine = apart(1, area_id="zakaki", covered_m2=80, vat=None)
    others = [apart(n, area_id="zakaki", covered_m2=80 + 2 * n, price_eur=305_000) for n in (2, 3)]
    assert mine.full_ppm2 and others[0].full_ppm2 and mine.full_ppm2 < 0.9 * others[0].full_ppm2
    assert feed.usual_here(mine, others), "новостройка молчит о налоге, а он, скорее всего, добавится"


def test_house_called_a_half_elsewhere_is_not_a_bargain() -> None:
    home = {"kind": "house", "area_id": "zakaki", "covered_m2": 150, "bedrooms": 3}
    mine = apart(1, subtype="detached", **home)
    half = apart(2, subtype="semi_detached", **home | {"covered_m2": 150.5}, price_eur=310_000)
    values = {2: price(0)}
    assert ids(limassol([mine], values), "below") == [1]
    city = limassol([mine, half], values)
    assert ids(city, "below") == [] and city.held["unsure"] == 1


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


@pytest.mark.parametrize("number", [feed.CHECKED_DAYS, feed.NEW_DAYS, feed.TOO_CHEAP, feed.PER_SPOT])
def test_rules_in_words_use_numbers_from_code(number: int) -> None:
    assert any(str(number) in rule for rule in feed.rules())
