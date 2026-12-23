"""Пересборка геоданных из OSM-экстракта Кипра (нужна редко, раз в несколько месяцев).

    curl -LO https://download.geofabrik.de/europe/cyprus-latest.osm.pbf
    uv run --group geo python scripts/build_geo.py cyprus-latest.osm.pbf

Результат: src/realt/data/areas.json (справочник районов), poi.json (море, школы, магазины и т. д.)
и gazetteer.json (границы районов, жилые комплексы и улицы — по ним работает locate.py без обращений в сеть).
Данные © OpenStreetMap contributors, ODbL.
"""

from __future__ import annotations

import csv
import json
import math
import sys
from collections import defaultdict
from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path
from typing import Any

import osmium
from shapely import affinity, prepare, wkb
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union
from shapely.prepared import prep

from realt.geo import TOO_BROAD, name_key

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src/realt/data"
WEST, SOUTH, EAST, NORTH = 32.25, 34.55, 33.35, 35.2
PLACES = {"city", "town", "village", "suburb", "neighbourhood", "quarter", "hamlet", "locality"}


# Приставки официальных названий: «Κοινότητα Τάλας», «Germasogeia Municipality».
OFFICIAL = {"community", "municipality", "koinotita", "koinotha", "dimos", "pafou", "lemesou", "paphou"}
ROADS = {"primary", "secondary", "tertiary", "unclassified", "residential", "living_street", "pedestrian"}
# Слова, которых мало, чтобы узнать комплекс: «Sea View Villas» может быть где угодно.
COMMON = set(
    [
        "apartment",
        "apartments",
        "apts",
        "residence",
        "residences",
        "villa",
        "villas",
        "house",
        "houses",
        "home",
        "homes",
        "garden",
        "gardens",
        "park",
        "court",
        "tower",
        "towers",
        "complex",
        "resort",
        "view",
        "views",
        "sea",
        "beach",
        "hill",
        "hills",
        "heights",
        "village",
        "the",
        "of",
        "and",
        "by",
        "block",
        "building",
        "new",
        "sunset",
        "sunrise",
        "blue",
        "green",
        "golden",
        "royal",
        "paradise",
        "center",
        "centre",
        "city",
        "luxury",
    ]
)


def category(tags: dict[str, str]) -> str | None:
    amenity, shop = tags.get("amenity"), tags.get("shop")
    if amenity == "school":
        return "school"
    if amenity == "kindergarten":
        return "kindergarten"
    if amenity in ("hospital", "clinic") or tags.get("healthcare") in ("hospital", "clinic"):
        return "hospital" if amenity == "hospital" or tags.get("healthcare") == "hospital" else "clinic"
    if amenity == "pharmacy":
        return "pharmacy"
    if shop == "supermarket":
        return "supermarket"
    if tags.get("natural") == "beach":
        return "beach"
    if tags.get("leisure") in ("park", "playground"):
        return "park"
    if amenity in ("restaurant", "cafe"):
        return "food"
    if tags.get("highway") == "bus_stop":
        return "bus_stop"
    return None


def main(path: str) -> None:
    factory = osmium.geom.WKBFactory()
    places: dict[str, list[tuple[float, float, dict[str, str]]]] = defaultdict(list)
    poi: dict[str, set[tuple[float, float]]] = defaultdict(set)
    lines: dict[str, list[tuple[float, float]]] = defaultdict(list)
    districts = {}
    borders: list[tuple[set[str], BaseGeometry]] = []
    complexes: list[tuple[str, BaseGeometry]] = []
    roads: dict[str, list[LineString]] = defaultdict(list)
    # Без фильтров Python перебирал бы миллионы точек без тегов: с ними сборка занимает секунды.
    keys = osmium.filter.KeyFilter(
        "place",
        "amenity",
        "healthcare",
        "shop",
        "natural",
        "leisure",
        "highway",
        "boundary",
        "landuse",
        "building",
    )
    of_area = osmium.filter.KeyFilter("amenity", "healthcare", "shop", "natural", "leisure", "admin_level")
    reader = osmium.FileProcessor(path).with_areas(of_area).with_filter(keys)
    stamp = reader.header.get("osmosis_replication_timestamp", "")
    for item in reader:
        tags = dict(item.tags)
        if not tags:
            continue
        if item.is_node():
            lat, lng = item.location.lat, item.location.lon
            if not (WEST <= lng <= EAST and SOUTH <= lat <= NORTH):
                continue
            if tags.get("place") in PLACES and "name" in tags:
                for name in {tags["name"], tags.get("name:en", "")} - {""}:
                    places[name.lower()].append((lat, lng, tags))
            if kind := category(tags):
                poi[kind].add((round(lat, 5), round(lng, 5)))
        elif item.is_way():
            line = "coast" if tags.get("natural") == "coastline" else None
            if tags.get("highway") in ("motorway", "trunk"):
                line = "motorway"
            if "name" in tags and is_complex(tags) and item.is_closed() and len(item.nodes) > 3:
                shape = Polygon([(n.lon, n.lat) for n in item.nodes if n.location.valid()])
                for key in {name_key(tags["name"]), name_key(tags.get("name:en", ""))}:
                    if shape.is_valid and distinctive(key):
                        complexes.append((key, shape))
            if tags.get("highway") in ROADS and "name" in tags:
                points = [(n.lon, n.lat) for n in item.nodes if n.location.valid()]
                if len(points) > 1 and WEST <= points[0][0] <= EAST and SOUTH <= points[0][1] <= NORTH:
                    for key in {street_key(tags["name"]), street_key(tags.get("name:en", ""))} - {""}:
                        roads[key].append(LineString(points))
            if line:
                nodes = [(n.lat, n.lon) for n in item.nodes if n.location.valid()]
                lines[line].extend(
                    densify([(a, b) for a, b in nodes if WEST <= b <= EAST and SOUTH <= a <= NORTH])
                )
        elif item.is_area():
            level = tags.get("admin_level")
            name = tags.get("name:en", "")
            try:
                if (
                    tags.get("boundary") == "administrative"
                    and level == "5"
                    and name in ("Paphos District", "Limassol District")
                ):
                    districts[name.split()[0].lower()] = wkb.loads(
                        factory.create_multipolygon(item), hex=True
                    )
                elif tags.get("boundary") == "administrative" and level in ("8", "9"):
                    names = {plain(tags.get(k, "")) for k in ("name", "name:en", "int_name")} - {""}
                    borders.append((names, wkb.loads(factory.create_multipolygon(item), hex=True)))
                if kind := category(tags):
                    center = wkb.loads(factory.create_multipolygon(item), hex=True).representative_point()
                    if WEST <= center.x <= EAST and SOUTH <= center.y <= NORTH:
                        poi[kind].add((round(center.y, 5), round(center.x, 5)))
            except RuntimeError:
                continue  # незамкнутая геометрия на краю экстракта
    if set(districts) != {"paphos", "limassol"}:
        raise SystemExit(f"не найдены границы округов: {sorted(districts)}")
    both = unary_union(list(districts.values()))
    nearby = {name: shape.buffer(0.005) for name, shape in districts.items()}
    for shape in nearby.values():
        prepare(shape)

    def locate(name: str, district: str) -> tuple[float, float] | None:
        hits = [p for p in places.get(name.lower(), []) if nearby[district].covers(Point(p[1], p[0]))]
        order = ["city", "town", "village", "suburb", "quarter", "neighbourhood", "hamlet", "locality"]
        hits.sort(key=lambda p: order.index(p[2]["place"]))
        return (round(hits[0][0], 5), round(hits[0][1], 5)) if hits else None

    areas, used = [], set()
    with (ROOT / "scripts/areas.tsv").open(encoding="utf-8") as handle:
        for row in csv.reader((x for x in handle if not x.startswith("#")), delimiter="\t"):
            ident, district, name, zone, latin, cyrillic, osm, manual = (row + [""] * 8)[:8]
            aliases = [a for a in latin.split("|") if a]
            center = tuple(float(x) for x in manual.split(",")) if manual else None
            if center is None and osm != "-":
                center = next((c for a in [osm, *aliases] if a and (c := locate(a, district))), None)
            areas.append({
                "id": ident, "district": district, "name": name, "zone": zone, "aliases": aliases,
                "stems": [s for s in cyrillic.split("|") if s], "center": center,
            })  # fmt: skip
            used |= {(district, a.lower()) for a in [osm, *aliases]}
    # Остальные деревни округов добавляем из OSM: иначе редкие адреса остались бы без района.
    for name, hits in sorted(places.items()):
        for lat, lng, tags in hits:
            if tags["place"] not in ("village", "town") or not name.isascii():
                continue
            district = next((d for d, shape in districts.items() if shape.covers(Point(lng, lat))), None)
            english = tags.get("name:en") or tags["name"]
            ident = "-".join(english.lower().replace("'", "").replace("(", "").replace(")", "").split())
            if not district or (district, english.lower()) in used or any(a["id"] == ident for a in areas):
                continue
            used.add((district, english.lower()))
            areas.append({
                "id": ident, "district": district, "name": tags.get("name:ru") or english, "zone": "village",
                "aliases": [english], "stems": [], "center": (round(lat, 5), round(lng, 5)),
            })  # fmt: skip
    source = {"source": "OpenStreetMap contributors, ODbL 1.0", "extract": stamp}
    write("areas.json", source | {"areas": areas})
    # Контуры с запасом около 1,5 км: точки в объявлениях примерные, спорить нужно только с явной ошибкой.
    outlines = {
        name: [
            (round(y, 3), round(x, 3))
            for x, y in largest(shape.buffer(0.015)).simplify(0.003).exterior.coords
        ]
        for name, shape in districts.items()
    }
    write(
        "poi.json",
        source
        | {
            "points": {k: sorted(v) for k, v in sorted(poi.items())},
            "lines": {k: thin(v) for k, v in sorted(lines.items())},
            "districts": outlines,
        },
    )
    shapes_ = {a["id"]: shape for a in areas if (shape := border(a, borders, nearby)) is not None}
    write(
        "gazetteer.json",
        source
        | {
            "outlines": {k: ring(v) for k, v in shapes_.items()},
            "reach": {
                a["id"]: reach(a["center"], shapes_[a["id"]])
                for a in areas
                if a["center"] and a["id"] in shapes_
            },
            "complexes": sorted(sites(complexes, districts)),
            "streets": sorted(streets(roads, both)),
        },
    )
    print(
        "районов с границами:",
        len(shapes_),
        "без границ:",
        [a["id"] for a in areas if a["id"] not in shapes_],
    )
    print({k: len(v) for k, v in poi.items()}, {k: len(thin(v)) for k, v in lines.items()})
    print(
        "без координат:",
        [a["id"] for a in areas if not a["center"]],
        "всего районов:",
        len(areas),
        both.bounds,
    )


def plain(name: str) -> str:
    return " ".join(w for w in name_key(name).split() if w not in OFFICIAL_KEYS)


def street_key(name: str) -> str:
    """«Λεωφόρος Μακαρίου» и «Makariou Avenue» — одно имя."""
    return " ".join(w for w in name_key(name).split() if w not in STREET_WORDS)


OFFICIAL_KEYS = {name_key(w) for w in OFFICIAL}
STREET_WORDS = {name_key(w) for w in ("street", "avenue", "road", "odos", "leoforos", "str", "ave", "lane")}


def is_complex(tags: dict[str, str]) -> bool:
    return tags.get("landuse") == "residential" or tags.get("building") in ("apartments", "residential")


def distinctive(key: str) -> bool:
    if NOT_HOMES & set(key.split()):
        return False
    words = [w for w in key.split() if w not in COMMON_KEYS and len(w) > 2 and not w.isdigit()]
    return len(key.split()) >= 2 and bool(words)


COMMON_KEYS = {name_key(w) for w in COMMON}
# Гостиницы и учреждения попадают в те же теги, а в объявлениях служат ориентиром. Последние два — просто слова.
NOT_HOMES = {
    name_key(w)
    for w in (
        "hotel", "hotels", "resort", "resorts", "suites", "university", "restaurant", "department", "insurance",
        "center", "centre", "area", "wall", "lighthouse",
    )
}  # fmt: skip


def border(
    area: dict[str, Any], borders: list[tuple[set[str], BaseGeometry]], nearby: dict[str, BaseGeometry]
) -> BaseGeometry | None:
    """Граница района: то же имя, тот же округ, рядом с известным центром. Из двух одноимённых — меньшая."""
    # Город целиком — не район: «Limassol» и «Paphos» в адресе ничего не уточняют.
    names = {plain(a) for a in area["aliases"]} - {name_key(x) for x in TOO_BROAD} - {""}
    here = Point(area["center"][1], area["center"][0]) if area["center"] else None
    found = [
        shape
        for titles, shape in borders
        if titles & names
        and nearby[area["district"]].covers(shape.representative_point())
        and (here is None or shape.distance(here) < 0.01)
    ]
    return min(found, key=lambda s: s.area, default=None)


def ring(shape: BaseGeometry) -> list[tuple[float, float]]:
    return [(round(y, 4), round(x, 4)) for x, y in largest(shape).simplify(0.0005).exterior.coords]


def reach(center: tuple[float, float], shape: BaseGeometry) -> int:
    """Радиус круга вокруг центра, который накрывает 80 % площади района, метры."""
    whole, radius = shape.area, 200
    while radius < 5000:
        circle = affinity.scale(Point(center[1], center[0]).buffer(1), radius / 91_300, radius / 111_195)
        if shape.intersection(circle).area >= 0.8 * whole:
            break
        radius += 100
    return radius


def sites(
    found: list[tuple[str, BaseGeometry]], districts: dict[str, BaseGeometry]
) -> Iterator[tuple[str, str, float, float, int]]:
    """Комплексы с именем, которое встречается в округе один раз (части одного комплекса рядом — это он же)."""
    named: dict[tuple[str, str], list[BaseGeometry]] = defaultdict(list)
    for key, shape in found:
        for name, border_ in districts.items():
            if border_.covers(shape.representative_point()):
                named[key, name].append(shape)
    for (key, district), shapes in named.items():
        whole = unary_union(shapes)
        middle = whole.centroid
        radius = max(meters(middle, Point(p)) for s in shapes for p in largest(s).exterior.coords)
        if radius <= 600:
            yield key, district, round(middle.y, 5), round(middle.x, 5), max(50, math.ceil(radius / 50) * 50)


def streets(
    roads: dict[str, list[LineString]], both: BaseGeometry
) -> Iterator[tuple[str, float, float, int]]:
    """Улица одним куском: середина и половина длины. Одноимённые в разных местах — разные."""
    inside = prep(both.simplify(0.001))
    for key, parts in roads.items():
        clusters: list[list[LineString]] = []
        for part in (p for p in parts if inside.contains(Point(p.coords[0]))):
            near = [c for c in clusters if any(part.distance(o) < 0.003 for o in c)]
            clusters = [c for c in clusters if c not in near] + [[part, *(o for c in near for o in c)]]
        for cluster in clusters:
            whole = unary_union(cluster)
            middle = whole.interpolate(0.5, normalized=True) if len(cluster) == 1 else whole.centroid
            half = max(meters(middle, Point(p)) for line in cluster for p in line.coords)
            yield key, round(middle.y, 5), round(middle.x, 5), math.ceil(half / 10) * 10


def meters(a: Point, b: Point) -> float:
    return math.hypot(a.y - b.y, (a.x - b.x) * math.cos(math.radians(a.y))) * 111_195


def largest(shape: BaseGeometry) -> Polygon:
    parts = list(shape.geoms) if isinstance(shape, MultiPolygon) else [shape]
    return max((p for p in parts if isinstance(p, Polygon)), key=lambda p: p.area)


def densify(nodes: list[tuple[float, float]], step: float = 0.001) -> list[tuple[float, float]]:
    result = []
    for (a, b), (c, d) in pairwise(nodes):
        count = max(1, math.ceil(max(abs(c - a), abs(d - b)) / step))
        result += [(a + (c - a) * i / count, b + (d - b) * i / count) for i in range(count)]
    return result


def thin(nodes: list[tuple[float, float]]) -> list[tuple[float, float]]:
    return sorted({(round(a, 3), round(b, 3)) for a, b in nodes})


def write(name: str, data: dict[str, object]) -> None:
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", "utf-8")


if __name__ == "__main__":
    main(sys.argv[1])
