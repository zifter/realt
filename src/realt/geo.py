"""Районы и расстояния. Справочник и точки собраны из OpenStreetMap (scripts/build_geo.py)."""

from __future__ import annotations

import json
import math
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field, replace
from functools import cache
from importlib import resources
from itertools import pairwise
from typing import Any, Literal, NamedTuple

# «Paphos» и «Limassol» в адресе чаще означают весь округ, а не центр города.
TOO_BROAD = frozenset({"paphos", "pafos", "limassol", "lemesos"})
# «City Center» есть в каждом городе: годится, только если адрес состоит из этих слов и округ известен.
NEEDS_CITY = frozenset(
    {"town center", "town centre", "city center", "city centre", "old town", "old city", "green area"}
)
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


Level = Literal["complex", "street", "quarter", "area"]
Method = Literal["name", "agree", "street", "source", "project", "area"]
AREA_RADIUS_M = 1500  # район без границ и без измеренных мест


@dataclass(frozen=True)
class Place:
    """Точка и круг, в котором стоит дом. Способы и уровни объясняет locate.py."""

    lat: float
    lng: float
    level: Level
    radius_m: int
    method: Method
    confidence: str
    source: str | None = None  # чьи данные: источники объявлений или открытая карта
    evidence: dict[str, Any] = field(default_factory=dict)
    blurred: bool = False  # огрублена нарочно: точный адрес жилья от собственника не раскрываем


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


# Греческие буквы по ELOT 743, затем частые расхождения записи: Germasoyia, Germasogeia и Γερμασόγεια — одно имя.
_GREEK = str.maketrans(
    {"α": "a", "β": "v", "γ": "g", "δ": "d", "ε": "e", "ζ": "z", "η": "i", "θ": "th", "ι": "i", "κ": "k", "λ": "l",
     "μ": "m", "ν": "n", "ξ": "x", "ο": "o", "π": "p", "ρ": "r", "σ": "s", "ς": "s", "τ": "t", "υ": "y", "φ": "f",
     "χ": "ch", "ψ": "ps", "ω": "o"}
)  # fmt: skip
_SOUNDS = (
    ("ph", "f"), ("ou", "u"), ("oo", "u"), ("ee", "i"), ("ei", "i"), ("oi", "i"), ("ai", "e"), ("ch", "h"),
    ("ck", "k"), ("c", "k"), ("q", "k"), ("y", "i"), ("w", "v"), ("b", "v"), ("nd", "nt"), ("gi", "i"), ("ii", "i"),
)  # fmt: skip


@cache
def name_key(name: str) -> str:
    """Имя места, приведённое к звучанию: чтобы сравнивать греческую, английскую и вольную запись."""
    plain = unicodedata.normalize("NFKD", name.lower())
    plain = "".join(c for c in plain if not unicodedata.combining(c)).translate(_GREEK)
    for old, new in _SOUNDS:
        plain = plain.replace(old, new)
    words = re.sub(r"[^a-z0-9]+", " ", plain.replace("'", "").replace("’", "")).split()
    return " ".join(re.sub(r"(.)\1+", r"\1", word) for word in words)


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


# «Kato Paphos - Universal», «Peyia - Sea Caves»: после крупного района доски через тире называют его часть.
_WIDE = frozenset({"kato-paphos", "peyia", "limassol-center"})
_DETAIL = re.compile(r"\s+[-–]\s+(?P<place>[^,]+)")


def titled(title: str | None, district: str | None) -> Area | None:
    """Район из заголовка. Доски часто пишут в адресе только «Limassol», а район — в заголовке."""
    if not title:
        return None
    if hit := find_area(title, district):
        start = title.find(hit.raw)
        if is_landmark(title, start):
            return None
        rest = _DETAIL.match(title, start + len(hit.raw)) if hit.area.id in _WIDE else None
        closer = find_area(rest["place"], district) if rest else None
        return closer.area if closer and rest and rest["place"].startswith(closer.raw) else hit.area
    tail = _TAIL.search(title)
    key = _norm(tail["place"]) if tail else ""
    return _exact().get((district, key)) if district and key not in TOO_BROAD else None


def locate(fields: dict[str, Any]) -> Area | None:
    """Район объявления: адрес источника, затем заголовок, затем ближайший центр к точке на карте."""
    district = fields.get("district")
    district = district if district in DISTRICTS else None
    if area := resolve(fields.get("area_raw"), district) or titled(fields.get("title"), district):
        return area
    lat, lng = fields.get("lat"), fields.get("lng")
    return nearest(lat, lng, district) if lat and lng else None


# -- газетир: границы, комплексы, улицы -----------------------------------------------


class Site(NamedTuple):
    """Место из открытой карты: середина и радиус, внутри которого лежит весь комплекс или вся улица."""

    lat: float
    lng: float
    radius_m: int


def _in_ring(ring: list[list[float]], lat: float, lng: float) -> bool:
    hit = False
    for (a, b), (c, d) in pairwise([*ring, ring[0]]):
        if (a > lat) != (c > lat) and lng < (d - b) * (lat - a) / (c - a) + b:
            hit = not hit
    return hit


def outside(area_id: str, lat: float, lng: float) -> float | None:
    """На сколько метров точка вышла за границу района; 0 — внутри, None — граница неизвестна."""
    ring = _load("gazetteer.json")["outlines"].get(area_id)
    if ring is None:
        return None
    if _in_ring(ring, lat, lng):
        return 0.0
    kx = math.cos(math.radians(lat))
    best = math.inf
    for (a, b), (c, d) in pairwise([*ring, ring[0]]):
        ax, ay, bx, by = (b - lng) * kx, a - lat, (d - lng) * kx, c - lat
        dx, dy = bx - ax, by - ay
        length = dx * dx + dy * dy
        t = min(max(-(ax * dx + ay * dy) / length, 0.0), 1.0) if length else 0.0
        best = min(best, math.hypot(ax + t * dx, ay + t * dy))
    return best * 111_195


def reach(area_id: str) -> int | None:
    """Радиус вокруг центра района, накрывающий 80 % его площади."""
    value = _load("gazetteer.json")["reach"].get(area_id)
    return int(value) if value else None


def area_place(area: Area | None, radius_m: int | None = None) -> Place | None:
    """Центр района: точнее места не знаем."""
    if area is None or area.center is None:
        return None
    return Place(*area.center, "area", radius_m or reach(area.id) or AREA_RADIUS_M, "area", "low", "osm")


BLUR_M = 300


def blur(place: Place) -> Place:
    """Точка, сдвинутая в узел сетки: по ней виден квартал, но не дом. Узел постоянный, поэтому усреднить
    сдвиг по нескольким выгрузкам нельзя."""
    down, across = BLUR_M / 111_195, BLUR_M / (111_195 * math.cos(math.radians(34.8)))
    lat, lng = round(place.lat / down) * down, round(place.lng / across) * across
    radius = math.ceil((place.radius_m + BLUR_M * 0.71) / 50) * 50
    return replace(
        place,
        lat=round(lat, 5),
        lng=round(lng, 5),
        level="quarter",
        radius_m=radius,
        evidence={},
        blurred=True,
    )


@cache
def _complexes() -> tuple[re.Pattern[str], dict[tuple[str, str], Site]]:
    sites = {
        (key, district): Site(lat, lng, radius)
        for key, district, lat, lng, radius in _load("gazetteer.json")["complexes"]
    }
    names = sorted({key for key, _ in sites}, key=len, reverse=True)
    return re.compile(rf"(?<!\S)(?:{'|'.join(map(re.escape, names))})(?!\S)"), sites


def find_complex(text: str | None, district: str | None) -> tuple[str, Site] | None:
    """Комплекс, названный в тексте целиком. «Рядом с Elysia Park» — ориентир, такое не считается."""
    pattern, _ = _complexes()
    key = name_key(text or "")
    found = {m.group(0) for m in pattern.finditer(key) if not is_landmark(key, m.start())}
    hits = [(name, site) for name in found if (site := complex_site(name, district))]
    return hits[0] if len(hits) == 1 else None


def complex_site(key: str | None, district: str | None) -> Site | None:
    """Место комплекса по имени, которое дал find_complex."""
    return _complexes()[1].get((key, district)) if key and district else None


@cache
def _streets() -> dict[str, list[Site]]:
    found: dict[str, list[Site]] = defaultdict(list)
    for key, lat, lng, half in _load("gazetteer.json")["streets"]:
        found[key].append(Site(lat, lng, half))
    return dict(found)


def find_street(name: str | None, area_id: str | None) -> Site | None:
    """Улица внутри района. Без района или при двух одноимённых улицах места не называем."""
    if not name or not area_id:
        return None
    hits = [s for s in _streets().get(name_key(name), ()) if (outside(area_id, s.lat, s.lng) or 0) <= 300]
    area = areas()[area_id]
    if outside(area_id, 0, 0) is None:  # границы нет: держимся ближе к центру
        hits = [s for s in hits if area.center and distance(s.lat, s.lng, *area.center) <= 2000]
    return hits[0] if len(hits) == 1 else None
