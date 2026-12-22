"""Удобство района по открытым данным. Формула простая и целиком видна на сайте.

Каждая составляющая — расстояние или количество из OpenStreetMap — переводится в баллы 0..100 по двум
порогам, итог — взвешенное среднее известных составляющих. Веса — наш выбор, посетитель может задать свои.

Пустое место на карте OSM не доказывает, что объекта нет. Поэтому составляющие, которые волонтёры наносят
неполно (аптеки, кафе, садики), при отсутствии отметок рядом становятся неизвестными, а не нулевыми.
Состав жителей района не используется ни прямо, ни через косвенные признаки.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from realt import geo

MIN_COVERAGE = 0.6  # известна меньшая доля веса — общего балла нет
NEARBY = 1000


@dataclass(frozen=True)
class Part:
    code: str
    label: str
    source: str  # вид точек в poi.json
    unit: str  # m — метры до ближайшего, count — сколько в радиусе NEARBY
    best: float  # при этом значении 100 баллов
    worst: float  # при этом 0
    weight: float
    solid: bool  # отметки в OSM достаточно полные, чтобы верить отсутствию
    note: str | None = None


STRAIGHT = "По прямой от центра района, дорога длиннее."
PARTS = (
    Part("sea", "Море", "coast", "m", 500, 10_000, 15, True, STRAIGHT),
    Part("school", "Школа", "school", "m", 500, 5_000, 15, True, "Ближайшая любая школа. Язык, места и плата не учтены."),
    Part("supermarket", "Супермаркет", "supermarket", "m", 400, 4_000, 15, True, STRAIGHT),
    Part("hospital", "Больница", "hospital", "m", 2_000, 20_000, 10, True, "Государственные и частные вместе."),
    Part("motorway_noise", "Тишина: удалённость от трассы", "motorway", "m", 800, 100, 10, True,
         "Только автомагистрали. Шум улиц, строек, баров и самолётов не измерен."),
    Part("motorway_access", "Близость автомагистрали", "motorway", "m", 1_500, 15_000, 5, True,
         "До самой трассы: съезд может быть дальше."),
    Part("bus", "Автобусные остановки", "bus_stop", "count", 15, 0, 5, False, "Сколько в 1 км. Частота рейсов не учтена."),
    Part("pharmacy", "Аптека", "pharmacy", "m", 400, 4_000, 5, False, STRAIGHT),
    Part("clinic", "Поликлиника или клиника", "clinic", "m", 800, 8_000, 5, False, STRAIGHT),
    Part("kindergarten", "Детский сад", "kindergarten", "m", 500, 5_000, 5, False, STRAIGHT),
    Part("food", "Кафе и рестораны", "food", "count", 30, 0, 5, False, "Сколько в 1 км."),
    Part("park", "Парки и детские площадки", "park", "count", 8, 0, 5, False, "Сколько в 1 км."),
)  # fmt: skip
WEIGHTS = {p.code: p.weight for p in PARTS}
GAP = "Рядом в OpenStreetMap ничего не отмечено. Это может быть пробел карты, поэтому балла нет."


def grade(part: Part, value: float) -> float:
    """0..100 между порогами. Расстояния сравниваем в логарифме: 300 и 600 м важнее, чем 9 и 9,3 км."""
    if part.unit == "m":
        place = (math.log(max(value, 1)) - math.log(part.worst)) / (
            math.log(part.best) - math.log(part.worst)
        )
    else:
        place = math.log1p(value) / math.log1p(part.best)
    return round(min(max(place, 0.0), 1.0) * 100, 1)


def measure(part: Part, lat: float, lng: float) -> float | None:
    if part.unit == "count":
        return geo.count_within(part.source, lat, lng, NEARBY)
    return geo.closest(part.source, lat, lng)


def component(part: Part, lat: float, lng: float) -> dict[str, Any]:
    value = measure(part, lat, lng)
    missing = value is None or (
        not part.solid and (value == 0 if part.unit == "count" else value >= part.worst)
    )
    return {
        "code": part.code,
        "label": part.label,
        "value": None if value is None or (missing and part.unit == "count") else round(value),
        "unit": part.unit,
        "score": None if missing or value is None else grade(part, value),
        "weight": part.weight,
        "note": GAP if missing else part.note,
    }


def total(
    components: list[dict[str, Any]], weights: Mapping[str, float] = WEIGHTS
) -> tuple[float | None, float]:
    """(балл, доля известного веса). Та же формула стоит на сайте, когда посетитель двигает веса."""
    known = [(c["score"], weights.get(c["code"], 0.0)) for c in components if c["score"] is not None]
    weight = sum(w for _, w in known)
    whole = sum(weights.get(c["code"], 0.0) for c in components)
    coverage = weight / whole if whole else 0.0
    if not weight or coverage < MIN_COVERAGE:
        return None, round(coverage, 3)
    return round(sum(s * w for s, w in known) / weight, 1), round(coverage, 3)


def quality(center: tuple[float, float] | None) -> dict[str, Any]:
    if center is None:
        return {"score": None, "coverage": 0.0, "components": []}
    components = [component(p, *center) for p in PARTS]
    score, coverage = total(components)
    return {"score": score, "coverage": coverage, "components": components}


def places(lat: float, lng: float) -> list[dict[str, Any]]:
    """Расстояния для карточки объекта: что нашлось, без догадок об остальном."""
    found = []
    for part in PARTS:
        if part.code == "motorway_noise":
            continue  # то же расстояние, что и motorway_access
        meters = geo.closest(part.source, lat, lng)
        if meters is not None:
            found.append({"code": part.code, "meters": round(meters)})
    return found
