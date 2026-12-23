"""Где дороже, где дешевле: цена м² одинакового жилья по районам.

Простая медиана врёт: в одном районе продают студии, в другом — виллы. Поэтому каждую цену сначала приводим к
одному образцу (площадь, спальни, новое, с НДС) теми же поправками, что и в «Выше или ниже рынка», и только
потом берём медиану района. Считаем по районам, а не по сетке: своя точка есть лишь у половины объявлений.
Ячейки нужны только для рисунка — они показывают, где в районе стоят объявления, и цвет дальше не идёт.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Any

from realt import geo
from realt.analytics.items import Item
from realt.analytics.stats import MIN_N, MIN_TAILS, median, quantile
from realt.analytics.value import MAX_SPREAD, SIZE_REACH, Model, Pool, features, offer_key
from realt.sources.base import CONTEXT
from realt.vat import STANDARD_PCT

PRICES = (CONTEXT[0][0], CONTEXT[1][1])  # всё, что собираем: соседние цены нужны как раз для таких сравнений
NEAR_CAP = 600_000  # объявления дороже этой цены стоят у верхнего края сбора
CAPPED = 0.15  # их доля в районе, с которой уровень заметно занижен: см. docs/methodology.md
CELL_M = 400  # радиус ячейки: примерно такова точность точек в объявлениях
FAR_M = 3_000  # точка дальше от центра района — скорее ошибка места
GRID = (34.75, 32.75)
STEPS = (50, 100, 150, 200, 250, 300, 400, 500, 750, 1000, 1500, 2000)
CLASSES = 6  # больше ступеней глаз на карте не различает


@dataclass(frozen=True)
class Home:
    """Образец, к которому приводим цены. Взяты самые частые площадь и число спален."""

    kind: str
    covered_m2: float
    bedrooms: int
    plot_m2: float | None

    @property
    def sizes(self) -> tuple[int, int]:
        """Насколько другое по площади жильё ещё берём: как у «похожих» в оценке."""
        return round(self.covered_m2 * math.exp(-SIZE_REACH)), round(self.covered_m2 * math.exp(SIZE_REACH))


HOMES = (Home("apartment", 85, 2, None), Home("house", 150, 3, 300))


def build(items: Iterable[Item], year: int) -> dict[str, Any]:
    """Содержимое heat.json. Объявления закрытых источников входят в уровни, но не в рисунок."""
    chosen = [i for i in items if i.price_eur is not None and PRICES[0] <= i.price_eur <= PRICES[1]]
    pool = Pool(chosen, year)
    return {
        "grid": {"lat": GRID[0], "lng": GRID[1], "radius_m": CELL_M},
        "price_eur": list(PRICES),
        "layers": [_layer(home, pool) for home in HOMES],
    }


def _layer(home: Home, pool: Pool) -> dict[str, Any]:
    model = pool.models[home.kind]
    low, high = home.sizes
    sample = [i for i in pool.items if i.kind == home.kind and low <= (i.covered_m2 or 0) <= high]
    # Десять одинаковых квартир одного проекта — одно мнение о цене.
    offers = list({offer_key(i): i for i in sorted(sample, key=lambda i: -i.id)}.values())
    prices = alike(offers, home, model) if model else {}
    inside: dict[str, list[Item]] = defaultdict(list)
    whole: dict[str, list[float]] = defaultdict(list)
    for item in offers:
        if item.area_id:
            inside[item.area_id].append(item)
        if item.id in prices:
            whole[item.district].append(prices[item.id])
    middle = {d: median(v) if len(v) >= MIN_N else None for d, v in whole.items()}
    drawn = cells(i for i in sample if i.public)
    rows = [_row(ident, inside[ident], prices, middle, drawn.get(ident, [])) for ident in inside]
    rows.sort(key=lambda r: (r["ppm2"] is None, -(r["ppm2"] or r["n"]), r["area_id"]))
    new = [i for i in offers if i.new_build]
    return {
        "kind": home.kind,
        "home": {
            "covered_m2": home.covered_m2, "bedrooms": home.bedrooms, "plot_m2": home.plot_m2,
            "vat_pct": STANDARD_PCT,
        },
        "size_m2": [low, high],
        "vat_assumed": round(sum(i.vat_likely or i.vat_doubtful for i in new) / len(new), 3) if new else None,
        "breaks": breaks([r["ppm2"] for r in rows if r["ppm2"]]),
        "districts": [
            {"district": d, "n": len(whole[d]), "ppm2": _tens(middle.get(d))} for d in geo.DISTRICTS
        ],
        "areas": rows,
    }  # fmt: skip


def alike(items: Sequence[Item], home: Home, model: Model) -> dict[int, float]:
    """Цена м² каждого объявления, как если бы это был образец: новое жильё, цена с НДС."""
    usual = sum(model.sources.get(i.size_source or "", 0.0) for i in items) / max(len(items), 1)
    result = {}
    for item in items:
        like = replace(
            item, covered_m2=home.covered_m2, bedrooms=home.bedrooms, plot_m2=home.plot_m2, subtype=None,
            condition="new", year_built=model.year, vat="extra",
        )  # fmt: skip
        mine, wanted = features(item, model.year), features(like, model.year)
        shift = sum(model.beta[name] * (wanted[name] - mine[name]) for name in mine)
        shift += usual - model.sources.get(item.size_source or "", 0.0)
        # Модель сравнивает полные цены: налог уже внутри, а новостройкам без ясной пометки его даёт её поправка.
        result[item.id] = (item.full_ppm2 or 0.0) * math.exp(shift)
    return result


def _row(
    ident: str,
    offers: Sequence[Item],
    prices: dict[int, float],
    middle: dict[str, float | None],
    drawn: list[tuple[int, int]],
) -> dict[str, Any]:
    values = [prices[i.id] for i in offers if i.id in prices]
    level, reason = median(values), None
    low, high = quantile(values, 0.25), quantile(values, 0.75)
    if level is None or low is None or high is None or len(values) < MIN_N:
        level, reason = None, "few"
    elif high - low > MAX_SPREAD * level:
        level, reason = None, "spread"  # середина между «дёшево» и «дорого» не описывает ни то ни другое
    base = middle.get(geo.areas()[ident].district)
    spots = Counter((i.lat, i.lng) for i in offers if i.lat is not None)
    one_spot = bool(spots) and max(spots.values()) * 2 > len(offers)
    return {
        "area_id": ident,
        "n": len(offers),
        "status": "ok" if level else "insufficient",
        "reason": reason,
        "ppm2": _tens(level),
        "half": [_tens(low), _tens(high)] if level else None,
        "diff_pct": round((level / base - 1) * 100, 1) if level and base else None,
        "rough": bool(level) and (len(offers) < MIN_TAILS or one_spot),
        "one_spot": bool(level) and one_spot,
        "capped": bool(level) and sum((i.price_eur or 0) >= NEAR_CAP for i in offers) >= CAPPED * len(offers),
        "cells": [list(c) for c in drawn],
    }


def _tens(value: float | None) -> int | None:
    """До десятков: точнее эти цены не известны."""
    return None if value is None else round(value / 10) * 10


def breaks(levels: Sequence[int]) -> list[int]:
    """Круглые границы ступеней шкалы. Середину рынка делим поровну, края уходят в крайние ступени."""
    low, high = quantile(levels, 0.1), quantile(levels, 0.9)
    if low is None or high is None or high <= low:
        return []
    inner = CLASSES - 2
    step = next((s for s in STEPS if s * inner >= high - low), STEPS[-1])
    first = round(((low + high) / 2 - step * inner / 2) / step) * step
    return [first + step * k for k in range(CLASSES - 1)]


def cells(items: Iterable[Item]) -> dict[str, list[tuple[int, int]]]:
    """Шестиугольные ячейки, где правда стоят объявления района.

    Объявления без своей точки ячеек не дают: центр района — это «где-то здесь», а не место. Ячейка на границе
    достаётся району, у которого в ней больше объявлений.
    """
    count: dict[tuple[int, int], Counter[str]] = defaultdict(Counter)
    for item in items:
        center = geo.areas()[item.area_id].center if item.area_id else None
        if item.lat is None or item.lng is None or item.area_id is None or center is None:
            continue
        if (item.lat, item.lng) != center and geo.distance(item.lat, item.lng, *center) <= FAR_M:
            count[cell(item.lat, item.lng)][item.area_id] += 1
    result: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for where in sorted(count):
        owner = min(count[where], key=lambda a: (-count[where][a], a))
        result[owner].append(where)
    return dict(result)


def cell(lat: float, lng: float) -> tuple[int, int]:
    """Осевые координаты шестиугольника (вершиной вверх), в который попала точка."""
    x = (lng - GRID[1]) * math.cos(math.radians(GRID[0])) * 111_195 / CELL_M
    y = (lat - GRID[0]) * 111_195 / CELL_M
    q, r = x * math.sqrt(3) / 3 - y / 3, y * 2 / 3
    a, b, c = round(q), round(r), round(-q - r)
    da, db, dc = abs(a - q), abs(b - r), abs(c + q + r)
    if da > db and da > dc:
        a = -b - c
    elif db > dc:
        b = -a - c
    return a, b
