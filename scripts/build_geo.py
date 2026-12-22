"""Пересборка геоданных из OSM-экстракта Кипра (нужна редко, раз в несколько месяцев).

    curl -LO https://download.geofabrik.de/europe/cyprus-latest.osm.pbf
    uv run --group geo python scripts/build_geo.py cyprus-latest.osm.pbf

Результат: src/realt/data/areas.json (справочник районов) и poi.json (море, школы, магазины и т. д.).
Данные © OpenStreetMap contributors, ODbL.
"""

from __future__ import annotations

import csv
import json
import math
import sys
from collections import defaultdict
from itertools import pairwise
from pathlib import Path

import osmium
from shapely import wkb
from shapely.geometry import MultiPolygon, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src/realt/data"
WEST, SOUTH, EAST, NORTH = 32.25, 34.55, 33.35, 35.2
PLACES = {"city", "town", "village", "suburb", "neighbourhood", "quarter", "hamlet", "locality"}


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
    # Без фильтров Python перебирал бы миллионы точек без тегов: с ними сборка занимает секунды.
    keys = osmium.filter.KeyFilter(
        "place", "amenity", "healthcare", "shop", "natural", "leisure", "highway", "boundary"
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
                elif kind := category(tags):
                    center = wkb.loads(factory.create_multipolygon(item), hex=True).representative_point()
                    if WEST <= center.x <= EAST and SOUTH <= center.y <= NORTH:
                        poi[kind].add((round(center.y, 5), round(center.x, 5)))
            except RuntimeError:
                continue  # незамкнутая геометрия на краю экстракта
    if set(districts) != {"paphos", "limassol"}:
        raise SystemExit(f"не найдены границы округов: {sorted(districts)}")
    both = unary_union(list(districts.values()))

    def locate(name: str, district: str) -> tuple[float, float] | None:
        hits = [
            p
            for p in places.get(name.lower(), [])
            if districts[district].buffer(0.005).covers(Point(p[1], p[0]))
        ]
        order = ["city", "town", "village", "suburb", "quarter", "neighbourhood", "hamlet", "locality"]
        hits.sort(key=lambda p: order.index(p[2]["place"]))
        return (round(hits[0][0], 5), round(hits[0][1], 5)) if hits else None

    old = (
        {a["id"]: a for a in json.loads((OUT / "areas.json").read_text())["areas"]}
        if (OUT / "areas.json").exists()
        else {}
    )
    areas, used = [], set()
    with (ROOT / "scripts/areas.tsv").open(encoding="utf-8") as handle:
        for row in csv.reader((x for x in handle if not x.startswith("#")), delimiter="\t"):
            ident, district, name, zone, latin, cyrillic, osm = (row + [""] * 7)[:7]
            aliases = [a for a in latin.split("|") if a]
            center = None
            if osm != "-":
                center = next((c for a in [osm, *aliases] if a and (c := locate(a, district))), None)
            center = center or (tuple(old[ident]["center"]) if old.get(ident, {}).get("center") else None)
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
    print({k: len(v) for k, v in poi.items()}, {k: len(thin(v)) for k, v in lines.items()})
    print(
        "без координат:",
        [a["id"] for a in areas if not a["center"]],
        "всего районов:",
        len(areas),
        both.bounds,
    )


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
