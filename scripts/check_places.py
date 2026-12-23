"""Насколько ошибаются способы определения места. Запускать на копии базы, не на рабочей.

    uv run python scripts/check_places.py копия.sqlite3

По очереди прячем точки каждого проверенного агентства, восстанавливаем их остальными способами и сравниваем
со спрятанными. Спрятанная точка сама неточна, поэтому числа — оценка ошибки сверху.
"""

from __future__ import annotations

import sys
from collections import defaultdict

from realt import geo, locate
from realt.db import connect


def show(name: str, gaps: list[tuple[float, float, int]]) -> None:
    if not gaps:
        print(f"{name:28s} нет данных")
        return
    error, center = sorted(g[0] for g in gaps), sorted(g[1] for g in gaps)
    half, most = (int(len(gaps) * share) for share in (0.5, 0.9))
    fits = sum(g[0] <= g[2] for g in gaps) / len(gaps)
    print(
        f"{name:28s} мест {len(gaps):4d}  половина ≤ {error[half]:5.0f} м  90 % ≤ {error[most]:5.0f} м  "
        f"в радиусе {fits:4.0%}  центр района: {center[half]:5.0f} / {center[most]:5.0f} м"
    )


def main(path: str) -> None:
    db = connect(path, readonly=True)
    rows = locate.read(db)
    full = locate.Locator(rows)
    print("верим точкам:", ", ".join(sorted(full.trusted)))
    for seller, s in sorted(full.scores.items(), key=lambda x: x[1].ratio):
        print(
            f"  {seller:40s} {s.ratio:4.2f}  общих проектов {s.projects:3d}, точка {s.median_m} м, центр {s.center_m} м"
        )
    found: dict[str, dict[tuple[int, str], tuple[float, float, int]]] = defaultdict(dict)
    for seller in sorted(full.trusted):
        mine = [r for r in rows if r.seller == seller and r.area and r.area.center]
        blind = locate.Locator(rows, {r.id for r in mine}, full.trusted)
        for row in mine:
            truth = full.known.get(row.project, {}).get(seller)
            if truth is None or row.area is None or row.area.center is None:
                continue
            here, home = (row.project, seller), geo.distance(*row.area.center, *truth)
            found["area: центр района"][here] = (home, home, full.reach[row.area.id])
            place = blind.place([row], row.area)
            if place and place.method != "area":
                gap = geo.distance(place.lat, place.lng, *truth)
                found[f"{place.method}: {place.level}"][here] = (gap, home, place.radius_m)
    for name, gaps in sorted(found.items()):
        show(name, list(gaps.values()))
    show("street: адреса OSM", street_addresses())


def street_addresses() -> list[tuple[float, float, int]]:
    """Сам геокодер улиц: адреса домов из OSM (строки «улица, район, широта, долгота» во втором аргументе)."""
    if len(sys.argv) < 3:
        return []
    gaps = []
    with open(sys.argv[2], encoding="utf-8") as lines:
        for line in lines:
            name, area_id, lat, lng = line.rstrip("\n").split("\t")
            site = geo.find_street(name, area_id)
            area = geo.areas()[area_id]
            if site and site.radius_m <= locate.STREET_M and area.center:
                point = float(lat), float(lng)
                radius = locate.street_radius(site)
                gaps.append(
                    (geo.distance(site.lat, site.lng, *point), geo.distance(*area.center, *point), radius)
                )
    return gaps


if __name__ == "__main__":
    main(sys.argv[1])
