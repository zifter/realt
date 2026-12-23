"""Районы и расстояния. Справочник и точки собраны из OpenStreetMap (scripts/build_geo.py)."""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import cache
from importlib import resources
from itertools import pairwise
from typing import Any, NamedTuple

# «Paphos» и «Limassol» в адресе чаще означают весь округ, а не центр города.
TOO_BROAD = frozenset({"paphos", "pafos", "limassol", "lemesos"})
# «City Center» есть в каждом городе: годится, только если адрес состоит из этих слов и округ известен.
NEEDS_CITY = frozenset({"town center", "town centre", "city center", "city centre", "old town", "old city"})
DISTRICTS = ("paphos", "limassol")
_CELL = 0.02


@dataclass(frozen=True)
class Area:
    id: str
    district: str
    name: str
    zone: str
    aliases: tuple[str, ...]
    stems: tuple[str, ...]
    center: tuple[float, float] | None


class AreaHit(NamedTuple):
    raw: str
    area: Area


@cache
def _load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(resources.files("realt.data").joinpath(name).read_text("utf-8"))
    return data


@cache
def areas() -> dict[str, Area]:
    result = {}
    for item in _load("areas.json")["areas"]:
        center = item["center"]
        result[item["id"]] = Area(
            id=item["id"],
            district=item["district"],
            name=item["name"],
            zone=item["zone"],
            aliases=tuple(item["aliases"]),
            stems=tuple(item["stems"]),
            center=(center[0], center[1]) if center else None,
        )
    return result


def geo_source() -> str:
    data = _load("poi.json")
    return f"{data['source']}, {str(data['extract'])[:10]}"


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower().replace("'", "")).split())


@cache
def _exact() -> dict[tuple[str, str], Area]:
    index: dict[tuple[str, str], Area] = {}
    for area in areas().values():
        for alias in area.aliases:
            index.setdefault((area.district, _norm(alias)), area)
    return index


@cache
def _patterns() -> list[tuple[re.Pattern[str], Area]]:
    """Длинные имена раньше: «Agios Athanasios» важнее, чем «Agios»."""
    items: list[tuple[int, re.Pattern[str], Area]] = []
    for area in areas().values():
        for alias in area.aliases:
            if _norm(alias) in TOO_BROAD | NEEDS_CITY or len(alias) < 4:
                continue
            body = r"[\s\-]+".join(re.escape(part) for part in alias.split())
            items.append((len(alias), re.compile(rf"\b{body}\b", re.I), area))
        for stem in area.stems:
            items.append((len(stem), re.compile(rf"\b{stem}\w*", re.I), area))
    return [(p, a) for _, p, a in sorted(items, key=lambda x: -x[0])]


def resolve(place: str | None, district: str | None) -> Area | None:
    """Район по адресной строке источника: точное имя, затем самое длинное вхождение."""
    if not place:
        return None
    key = _norm(place)
    if key in TOO_BROAD:
        return None
    for name in (district,) if district else ("paphos", "limassol"):
        if name and (area := _exact().get((name, key))):
            return area
    hit = find_area(place, district)
    return hit.area if hit else None


def find_area(text: str, district: str | None = None) -> AreaHit | None:
    """Первый названный в тексте район. Имя, вложенное в более длинное, не считается."""
    found: list[tuple[int, int, str, Area]] = []
    for pattern, area in _patterns():
        if district and area.district != district:
            continue
        match = pattern.search(text)
        if match and not any(s <= match.start() and match.end() <= e for s, e, _, _ in found):
            found.append((match.start(), match.end(), match.group(0), area))
    if not found:
        return None
    first = min(found, key=lambda x: (x[0], -x[1]))
    return AreaHit(first[2], first[3])


def nearest(lat: float, lng: float, district: str | None = None, limit_m: float = 1800) -> Area | None:
    """Ближайший центр района — запасной способ, когда адрес слишком общий."""
    best: tuple[float, Area] | None = None
    for area in areas().values():
        if area.center is None or (district and area.district != district):
            continue
        gap = distance(lat, lng, *area.center)
        if gap <= limit_m and (best is None or gap < best[0]):
            best = (gap, area)
    return best[1] if best else None


def distance(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Метры по прямой. На расстояниях до десятков километров плоского приближения достаточно."""
    x = (lng2 - lng1) * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(lat2 - lat1, x) * 111_195


def inside(district: str, lat: float, lng: float) -> bool:
    """Лежит ли точка в округе (контур с запасом около 1,5 км)."""
    ring = _load("poi.json")["districts"][district]
    hit = False
    for (a, b), (c, d) in pairwise([*ring, ring[0]]):
        if (a > lat) != (c > lat) and lng < (d - b) * (lat - a) / (c - a) + b:
            hit = not hit
    return hit


def true_district(claimed: str | None, lat: float, lng: float) -> str | None:
    """Округ, если точка явно противоречит адресу источника; None — противоречия нет."""
    if claimed in DISTRICTS and inside(claimed, lat, lng):
        return None
    return next((d for d in DISTRICTS if inside(d, lat, lng)), "other")


@cache
def _grid(kind: str) -> dict[tuple[int, int], list[tuple[float, float]]]:
    data = _load("poi.json")
    cells: dict[tuple[int, int], list[tuple[float, float]]] = defaultdict(list)
    for lat, lng in data["points"].get(kind) or data["lines"].get(kind) or []:
        cells[int(lat / _CELL), int(lng / _CELL)].append((lat, lng))
    return dict(cells)


def closest(kind: str, lat: float, lng: float, max_rings: int = 12) -> float | None:
    """Расстояние до ближайшей точки вида kind (море, школа, магазин …), метры."""
    grid = _grid(kind)
    row, col = int(lat / _CELL), int(lng / _CELL)
    best = math.inf
    for ring in range(max_rings + 1):
        for i in range(row - ring, row + ring + 1):
            for j in range(col - ring, col + ring + 1):
                if max(abs(i - row), abs(j - col)) == ring:
                    for point in grid.get((i, j), ()):
                        best = min(best, distance(lat, lng, *point))
        # Дальше кольца ring ближе, чем ring ячеек по долготе, точек уже быть не может.
        if best <= ring * _CELL * 111_195 * 0.81:
            break
    return None if best is math.inf else round(best)


def count_within(kind: str, lat: float, lng: float, meters: float) -> int:
    grid = _grid(kind)
    reach = int(meters / (_CELL * 111_195 * 0.81)) + 1
    row, col = int(lat / _CELL), int(lng / _CELL)
    return sum(
        distance(lat, lng, *point) <= meters
        for i in range(row - reach, row + reach + 1)
        for j in range(col - reach, col + reach + 1)
        for point in grid.get((i, j), ())
    )


# «Близко к марине», «5 минут до Корал-Бэй» — это ориентир, а не место самого жилья.
_NEARBY = re.compile(
    r"(?:\b(?:near(?:by)?|close|closer|next|opposite|walk|walking|minutes?|mins?|km|metres?|meters?|from|before|"
    r"towards?|proximity|via|access|behind|overlooking|views? (?:of|to)|klose|kloser|opposit|valk|valking)\b"
    r"|\d\s*m\b)[^.,;|–-]{0,30}$",
    re.I,
)


def is_landmark(text: str, start: int) -> bool:
    return bool(_NEARBY.search(text[:start]))


# «2 Bedroom Apartment in City Center, Paphos for Sale»: место стоит в конце, перед городом.
_TAIL = re.compile(
    r"\bin (?:the )?(?P<place>[^,()]{4,40}?)(?:[\s,(]+(?:paphos|pafos|limassol|lemesos)\b[)\s]*)*(?:for sale)?\W*$",
    re.I,
)


def titled(title: str | None, district: str | None) -> Area | None:
    """Район из заголовка. Доски часто пишут в адресе только «Limassol», а район — в заголовке."""
    if not title:
        return None
    if hit := find_area(title, district):
        return None if is_landmark(title, title.find(hit.raw)) else hit.area
    tail = _TAIL.search(title)
    key = _norm(tail["place"]) if tail else ""
    return _exact().get((district, key)) if district and key not in TOO_BROAD else None


def locate(fields: dict[str, Any]) -> Area | None:
    """Район объявления: по адресу источника, а если адрес слишком общий — по точке на карте."""
    district = fields.get("district")
    district = district if district in ("paphos", "limassol") else None
    if area := resolve(fields.get("area_raw"), district):
        return area
    lat, lng = fields.get("lat"), fields.get("lng")
    return nearest(lat, lng, district) if lat and lng else None
