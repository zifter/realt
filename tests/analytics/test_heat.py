"""Карта цен: одинаковое жильё, малая выборка, верхний предел сбора, ячейки. Рынок придуман."""

from __future__ import annotations

import math
import random
from dataclasses import replace
from typing import Any

import pytest

from analytics.helpers import item, town
from realt import geo
from realt.analytics import heat, value
from realt.analytics.items import Item

SEA_SIDE, INLAND = "germasogeia", "zakaki"


def layer(items: list[Item], kind: str = "apartment") -> dict[str, Any]:
    return next(x for x in heat.build(items, 2026)["layers"] if x["kind"] == kind)


def area(found: dict[str, Any], ident: str) -> dict[str, Any]:
    result: dict[str, Any] = next(a for a in found["areas"] if a["area_id"] == ident)
    return result


def mixed(n: int = 240) -> list[Item]:
    """Два района с одной и той же ценой одинакового жилья: в одном студии новые, в другом большие и старые."""
    dice = random.Random(3)
    result = []
    for ident in range(1, n + 1):
        big = ident % 2 == 0
        # Состав разный, но не полностью: иначе поправку на площадь не отличить от района.
        size = dice.uniform(75, 130) if big else dice.uniform(55, 105)
        year = 2005 if big and ident % 4 else 2026
        price = (
            4000 * (size / 100) ** -0.4 * (0.8 if year < 2020 else 1) * math.exp(dice.gauss(0, 0.04)) * size
        )
        result.append(
            item(
                ident, area_id=INLAND if big else SEA_SIDE, covered_m2=round(size, 1), price_eur=int(price),
                bedrooms=1 if size < 70 else 2 if size < 100 else 3, year_built=year,
                condition="resale" if year < 2020 else "new", vat="none" if year < 2020 else "extra",
            )
        )  # fmt: skip
    return result


def test_difference_of_mix_is_not_a_difference_of_price() -> None:
    items = mixed()
    raw = {
        a: sorted(i.ppm2 or 0 for i in items if i.area_id == a)[len(items) // 4] for a in (INLAND, SEA_SIDE)
    }
    assert raw[SEA_SIDE] > raw[INLAND] * 1.15  # простая медиана видит разницу, которой нет
    found = layer(items)
    assert area(found, SEA_SIDE)["ppm2"] == pytest.approx(area(found, INLAND)["ppm2"], rel=0.05)


def test_real_difference_stays_and_order_goes_from_expensive() -> None:
    found = layer(town())
    assert [a["area_id"] for a in found["areas"]] == [SEA_SIDE, INLAND]
    assert area(found, INLAND)["ppm2"] / area(found, SEA_SIDE)["ppm2"] == pytest.approx(0.8, abs=0.04)
    # Образец — новая квартира 85 м² с НДС.
    assert area(found, SEA_SIDE)["ppm2"] == pytest.approx(4000 * 0.85**-0.25 * 1.19, rel=0.05)
    assert area(found, INLAND)["diff_pct"] < 0 < area(found, SEA_SIDE)["diff_pct"]


def test_tax_is_counted_the_same_way() -> None:
    """Одно и то же жильё: «+ НДС» и новостройка, которая о налоге молчит. Налог прибавлен один раз."""
    items = [replace(i, vat=None) if i.id % 3 == 0 and i.vat == "extra" else i for i in town()]
    model = heat.Pool(items, 2026).models["apartment"]
    assert model
    same = [item(n, vat=vat, price_eur=300_000) for n, vat in enumerate(("extra", None, "included"), 1)]
    prices = heat.alike(same, heat.HOMES[0], model)
    # Образец отличается от этой квартиры только площадью и годом, поэтому уровень близок к полной цене м².
    size = model.beta["size"] * (math.log(85) - math.log(same[0].covered_m2 or 1))
    assert prices[1] == pytest.approx((same[0].full_ppm2 or 0) * math.exp(size), rel=0.02)
    assert prices[2] == pytest.approx(prices[1], rel=0.02)
    assert (
        prices[3] == prices[2]
    )  # «НДС включён» у новостройки — почти всегда ошибка, считаем его неназванным
    assert 0.2 < layer(items)["vat_assumed"] < 0.4


def test_card_and_map_treat_an_unnamed_tax_alike() -> None:
    """Карта прибавляет к молчащей новостройке налог — значит, и карточка не вправе сравнивать её без него."""
    items = [replace(i, vat=None) if i.id % 3 == 0 and i.vat == "extra" else i for i in town()]
    pool = value.Pool(items, 2026)
    for price in range(200_000, 420_000, 20_000):
        silent, named = (item(9000, vat=vat, price_eur=price) for vat in (None, "extra"))
        on_map = heat.alike([silent, named], heat.HOMES[0], pool.models["apartment"])
        assert on_map[silent.id] == on_map[named.id]
        assert value.value(silent, pool)["verdict"] == value.value(named, pool)["verdict"]


def test_few_listings_get_no_number() -> None:
    few = [item(1000 + n, area_id="tala", price_eur=300_000 + 9_000 * n) for n in range(7)]
    row = area(layer([*town(), *few]), "tala")
    assert (row["n"], row["status"], row["reason"]) == (7, "insufficient", "few")
    assert row["ppm2"] is row["half"] is row["diff_pct"] is None
    assert not (row["rough"] or row["capped"] or row["one_spot"])


def test_identical_flats_of_one_project_count_once() -> None:
    same = [item(1000 + n, area_id="tala", price_eur=300_000 + n) for n in range(40)]
    assert area(layer([*town(), *same]), "tala")["n"] == 1


def test_mixture_of_cheap_and_expensive_gets_no_number() -> None:
    odd = [
        item(1000 + n, area_id="tala", price_eur=(170_000 if n % 2 else 640_000) + 6_000 * n)
        for n in range(12)
    ]
    row = area(layer([*town(), *odd]), "tala")
    assert (row["status"], row["reason"], row["ppm2"]) == ("insufficient", "spread", None)


def test_small_or_single_project_sample_is_marked_rough() -> None:
    def tala(n: int, spots: int) -> dict[str, Any]:
        extra = [
            item(1000 + k, area_id="tala", price_eur=300_000 + 6_000 * k, lat=34.83 + 0.001 * (k % spots))
            for k in range(n)
        ]
        return area(layer([*town(), *extra]), "tala")

    assert (tala(12, 12)["rough"], tala(12, 12)["one_spot"]) == (True, False)
    assert (tala(24, 24)["rough"], tala(24, 24)["one_spot"]) == (False, False)
    assert (tala(24, 1)["rough"], tala(24, 1)["one_spot"]) == (True, True)


def test_prices_near_the_limit_are_marked() -> None:
    def tala(price: int) -> bool:
        extra = [
            item(1000 + n, area_id="tala", covered_m2=120, price_eur=price + 5_000 * n) for n in range(20)
        ]
        return bool(area(layer([*town(), *extra]), "tala")["capped"])

    assert tala(604_000)
    assert not tala(400_000)


def test_prices_outside_the_collected_window_are_ignored() -> None:
    """Кто-то из источников отдаёт и более дорогое: район с таким источником не должен казаться дороже."""
    rich = [item(1000 + n, area_id="tala", price_eur=900_000 + 9_000 * n) for n in range(20)]
    assert all(a["area_id"] != "tala" for a in layer([*town(), *rich])["areas"])


def test_cells_show_only_real_points() -> None:
    center = geo.areas()["tala"].center
    assert center
    lat, lng = center
    own = item(1, area_id="tala", lat=lat + 0.004, lng=lng)
    at_center = item(2, area_id="tala", lat=lat, lng=lng)
    no_point = item(3, area_id="tala", lat=None, lng=None)
    far = item(4, area_id="tala", lat=lat + 0.05, lng=lng)
    assert heat.cells([own, at_center, no_point, far]) == {"tala": [heat.cell(lat + 0.004, lng)]}


def test_border_cell_belongs_to_the_area_with_more_listings() -> None:
    a, b = geo.areas()["chloraka"].center, geo.areas()["empa"].center
    assert a and b
    lat, lng = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    mine = [item(n, area_id="chloraka", lat=lat, lng=lng) for n in (1, 2)]
    assert heat.cells([*mine, item(3, area_id="empa", lat=lat, lng=lng)]) == {
        "chloraka": [heat.cell(lat, lng)]
    }


def test_closed_source_changes_the_level_but_not_the_drawing() -> None:
    hidden = [
        item(1000 + n, area_id="tala", price_eur=300_000 + 6_000 * n, lat=34.8361, lng=32.4400, public=False)
        for n in range(20)
    ]
    row = area(layer([*town(), *hidden]), "tala")
    assert row["ppm2"] and row["cells"] == []


def test_neighbouring_points_fall_into_neighbouring_cells() -> None:
    q, r = heat.cell(34.70, 33.05)
    step = heat.CELL_M * math.sqrt(3) / 111_195 / math.cos(math.radians(heat.GRID[0]))
    assert heat.cell(34.70, 33.05 + step) == (q + 1, r)
    assert heat.cell(*heat.GRID) == (0, 0)


@pytest.mark.parametrize(
    ("levels", "expected"),
    [
        ([3500, 4000, 4500, 5200, 6000, 6600, 7000], [3750, 4500, 5250, 6000, 6750]),
        ([], []),
        ([4000, 4000, 4000], []),
    ],
)
def test_scale_has_round_steps(levels: list[int], expected: list[int]) -> None:
    assert heat.breaks(levels) == expected


def test_same_input_same_answer() -> None:
    items = town()
    assert heat.build(items, 2026) == heat.build(list(reversed(items)), 2026)


def test_empty_market_is_not_an_error() -> None:
    assert [x["areas"] for x in heat.build([], 2026)["layers"]] == [[], []]
