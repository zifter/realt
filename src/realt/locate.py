"""Где стоит объект: одна точка с уровнем, способом, радиусом и уверенностью.

Обычный код без сети: база, геосправочники из пакета и связь проектов. Способы от точного к грубому:

    name     комплекс назван в объявлении и есть на открытой карте           -> complex
    agree    точки двух независимых агентств для одного проекта сошлись       -> complex
    street   улица названа как адрес и нашлась на карте внутри района         -> street
    source   точка агентства, которой можно верить                            -> quarter
    project  точка другого агентства для того же проекта                      -> quarter
    area     центр названного района, радиус измерен по известным местам      -> area

Точке агентства верим, только если она заметно лучше центра района: это проверяется при каждом запуске
по проектам, которые продают несколько агентств (calibrate). Сомневаемся — берём уровень грубее.
"""

from __future__ import annotations

import json
import math
import sqlite3
import statistics
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, NamedTuple

from realt import geo, projects
from realt.analytics.items import load
from realt.db import now, tx
from realt.geo import Place
from realt.jobs import StepFailed
from realt.sources.place import sea, street
from realt.sources.registry import public_ids

Point = tuple[float, float]

AGREE_M = 300  # точки ближе — одно место
QUARTER_M = 750  # меньше радиус точки агентства не бывает
PROJECT_M = 1000  # и точки, взятой у другого агентства: связь с проектом тоже может ошибаться
CENTER_M = 30  # точка в самом центре района — геокод его названия
CROWDED = 4  # столько разных проектов на одной точке не стоит
STREET_M = 500  # длиннее — не улица, а направление
STRAY_M = 300  # на столько точка может выйти за границу названного района
AREA_M = (300, 5000)  # границы разумного радиуса района
TRUST = 0.65  # точка агентства должна быть хотя бы в полтора раза ближе к месту, чем центр района
KEEP = 0.8  # кому уже верим, того вычёркиваем только здесь: иначе сотни точек прыгали бы от обхода к обходу
MIN_PROJECTS = 12  # меньше общих проектов — продавца не проверить, точке не верим
MIN_AREA = 10  # столько известных мест нужно, чтобы измерить радиус района


@dataclass(frozen=True)
class Row:
    """Объявление: всё, что в нём сказано о месте."""

    id: int
    object_id: int
    source: str
    seller: str
    district: str | None
    area: geo.Area | None
    project: int
    pin: Point | None  # None — точки нет или она общая для многих разных объектов
    shared: bool
    complex: str | None
    street: str | None
    sea_m: int | None


class Score(NamedTuple):
    """Насколько точка продавца близка к точкам других и насколько близок к ним центр района."""

    projects: int
    median_m: int
    p90_m: int
    center_m: int

    @property
    def ratio(self) -> float:
        return self.median_m / max(self.center_m, 1)

    @property
    def reach(self) -> int:
        """Радиус точки продавца: 90 % расхождений с другими. Шаг крупный, чтобы не менялся каждый день."""
        return round(self.p90_m / 250) * 250


def read(db: sqlite3.Connection, public: Collection[str] | None = None) -> list[Row]:
    """Объявления открытых источников: место из закрытого нельзя переносить на публичный сайт."""
    shown = public_ids() if public is None else public
    raw = []
    for row in db.execute("SELECT id, object_id, source, key, status, current FROM listing ORDER BY id"):
        if row["source"] in shown and row["object_id"]:
            raw.append((row, json.loads(row["current"])))
    units = {}
    for row, f in raw:
        area = geo.locate(f)
        units[row["id"]] = projects.Unit(
            id=row["id"],
            source=row["source"],
            key=row["key"],
            seller=projects.seller(row["source"], f.get("seller")),
            area=area.id if area else None,
            kind=f.get("kind"),
            bedrooms=f.get("bedrooms"),
            price=f.get("price_eur"),
            size=f.get("covered_m2"),
            year=f.get("year_built"),
        )
    project = projects.link(units.values())
    pins = {row["id"]: (f["lat"], f["lng"]) for row, f in raw if f.get("lat") and f.get("lng")}
    common = shared_points(((units[i], p) for i, p in pins.items()), project)
    return [
        Row(
            id=row["id"],
            object_id=row["object_id"],
            source=row["source"],
            seller=units[row["id"]].seller,
            district=f.get("district"),
            area=geo.areas().get(units[row["id"]].area or ""),
            project=project[row["id"]],
            pin=pins.get(row["id"]),
            shared=row["id"] in common,
            # Карточки прочитаны до того, как разбор научился искать место: заголовок сохранён, смотрим и в него.
            complex=f.get("complex") or _named(f),
            street=f.get("street") or street(f.get("title") or ""),
            sea_m=f.get("sea_m") or _to_sea(f.get("title") or ""),
        )
        for row, f in raw
    ]


def _named(f: dict[str, Any]) -> str | None:
    hit = geo.find_complex(f.get("title"), f.get("district"))
    return hit[0] if hit else None


def _to_sea(title: str) -> int | None:
    far = sea(title)
    return far[0] if far else None


def shared_points(pins: Iterable[tuple[projects.Unit, Point]], project: Mapping[int, int]) -> set[int]:
    """Объявления на «общих» точках: столько разных домов в одном месте не стоит, это геокод названия района."""
    cells: dict[Point, list[projects.Unit]] = defaultdict(list)
    for unit, (lat, lng) in pins:
        cells[round(lat, 5), round(lng, 5)].append(unit)
    centers = [a.center for a in geo.areas().values() if a.center]
    found = set()
    for point, units in cells.items():
        years = {u.year for u in units if u.year}
        if (
            len({u.seller for u in units}) >= 3
            or len({project[u.id] for u in units}) >= CROWDED
            or (years and max(years) - min(years) > projects.YEARS)
            or any(geo.distance(*point, *center) <= CENTER_M for center in centers)
        ):
            found |= {u.id for u in units}
    return found


class Locator:
    """Все известные места одного снимка базы и правила выбора."""

    def __init__(
        self,
        rows: Iterable[Row],
        hidden: Collection[int] = (),
        trusted: frozenset[str] | None = None,
        before: Collection[str] = (),
    ) -> None:
        """hidden — объявления, у которых точку надо забыть, trusted — готовый список вместо калибровки:
        так проверяется ошибка способов. before — кому верили в прошлый раз."""
        self.rows = list(rows)
        self.hidden = frozenset(hidden)
        self.known: dict[int, dict[str, Point]] = defaultdict(dict)
        self.origin: dict[tuple[int, str], set[str]] = defaultdict(set)
        spots: dict[tuple[int, str], list[Point]] = defaultdict(list)
        for row in self.rows:
            if row.pin and row.id not in self.hidden and not row.shared and not stray(row):
                spots[row.project, row.seller].append(row.pin)
                self.origin[row.project, row.seller].add(row.source)
        for (project, seller), points in spots.items():
            self.known[project][seller] = _middle(points)
        self.center = {r.project: r.area.center for r in self.rows if r.area and r.area.center}
        self.trusted, self.scores = calibrate(self.known, self.center, before)
        if trusted is not None:
            self.trusted = trusted
        self.reach = self._reach()

    def _reach(self) -> dict[str, int]:
        """Радиус района: внутри него лежат 90 % проверенных мест этого района."""
        area = {r.project: r.area for r in self.rows if r.area}
        gaps: dict[str, list[float]] = defaultdict(list)
        for project, points in self.known.items():
            good = [p for seller, p in points.items() if seller in self.trusted]
            home = area.get(project)
            if good and home and home.center:
                gaps[home.id].append(geo.distance(*good[0], *home.center))
        found = {}
        for home in geo.areas().values():
            measured = sorted(gaps.get(home.id, ()))
            size = (
                _part(measured, 0.9) if len(measured) >= MIN_AREA else geo.reach(home.id) or geo.AREA_RADIUS_M
            )
            found[home.id] = _round(min(max(size, AREA_M[0]), AREA_M[1]))
        return found

    def place(self, rows: list[Row], area: geo.Area | None) -> Place | None:
        """Лучшее место объекта по всем его объявлениям."""
        for found in (self._by_name(rows, area), self._by_street(rows, area), self._by_pins(rows)):
            if found and not contradicts(found, rows):
                return found
        return self.by_area(area)

    def by_area(self, area: geo.Area | None) -> Place | None:
        return geo.area_place(area, self.reach[area.id] if area else None)

    def _by_name(self, rows: list[Row], area: geo.Area | None) -> Place | None:
        found = {r.complex: r for r in rows if r.complex}
        if len(found) != 1:
            return None
        name, row = next(iter(found.items()))
        site = geo.complex_site(name, row.district)
        if site is None or (area and _far(area, site, self.reach[area.id])):
            return None
        return Place(site.lat, site.lng, "complex", site.radius_m, "name", "high", "osm", {"name": name})

    def _by_street(self, rows: list[Row], area: geo.Area | None) -> Place | None:
        sites = {s for r in rows if (s := geo.find_street(r.street, area.id if area else None))}
        if len(sites) != 1 or (site := sites.pop()).radius_m > STREET_M:
            return None
        return Place(site.lat, site.lng, "street", street_radius(site), "street", "medium", "osm")

    def _by_pins(self, rows: list[Row]) -> Place | None:
        votes: dict[str, Point] = {}
        origin: dict[str, str] = {}
        for row in rows:
            for seller, point in self.known.get(row.project, {}).items():
                if seller in self.trusted and seller not in votes:
                    votes[seller] = point
                    origin[seller] = ",".join(sorted(self.origin[row.project, seller]))
        if not votes:
            return None
        group = max(
            ([s for s in votes if geo.distance(*votes[s], *votes[one]) <= AGREE_M] for one in sorted(votes)),
            key=len,
        )
        evidence = {"sellers": len(votes), "agree": len(group)}
        if len(group) >= 2 and len(group) * 2 > len(votes):
            lat, lng = _mean([votes[s] for s in group])
            source = ",".join(sorted({origin[s] for s in group}))
            return Place(lat, lng, "complex", AGREE_M, "agree", "high", source, evidence)
        if len(votes) > 1:  # проверенные агентства спорят, и большинства нет: точного места не знаем
            return None
        seller, (lat, lng) = next(iter(votes.items()))
        own = any(r.pin and not r.shared and r.id not in self.hidden and r.seller == seller for r in rows)
        method: geo.Method = "source" if own else "project"
        radius = max(
            QUARTER_M if own else PROJECT_M, self.scores[seller].reach if seller in self.scores else 0
        )
        return Place(lat, lng, "quarter", radius, method, "medium", origin[seller], evidence)


def street_radius(site: geo.Site) -> int:
    return max(_round(site.radius_m + 50), 100)


def stray(row: Row) -> bool:
    """Точка вне округа или далеко за границей района, названного в том же объявлении: где-то ошибка, не верим."""
    if row.pin is None:
        return False
    if not any(geo.inside(d, *row.pin) for d in geo.DISTRICTS if row.district in (d, None)):
        return True
    gap = geo.outside(row.area.id, *row.pin) if row.area else None
    return gap is not None and gap > STRAY_M


def contradicts(place: Place, rows: Iterable[Row]) -> bool:
    """Продавец называет расстояние до моря, а точка стоит совсем не там. Само расстояние точку не создаёт."""
    claims = [r.sea_m for r in rows if r.sea_m is not None]
    if not claims or place.method == "name":
        return False
    sea = geo.closest("coast", place.lat, place.lng)
    claim = statistics.median(claims)
    return sea is not None and abs(sea - claim) > place.radius_m + max(300, 0.5 * claim)


def calibrate(
    known: dict[int, dict[str, Point]], center: dict[int, Point], before: Collection[str] = ()
) -> tuple[frozenset[str], dict[str, Score]]:
    """Чьим точкам верить. Убираем по одному тех, чья точка не лучше центра района, пока такие есть."""
    trusted = {s for points in known.values() for s in points}

    def score(seller: str) -> Score | None:
        gaps, base = [], []
        for project, points in known.items():
            if seller not in points or project not in center:
                continue
            for other, point in points.items():
                if other != seller and other in trusted:
                    gaps.append(geo.distance(*points[seller], *point))
                    base.append(geo.distance(*center[project], *point))
        if len(gaps) < MIN_PROJECTS:
            return None
        return Score(
            len(gaps),
            round(statistics.median(gaps)),
            round(_part(sorted(gaps), 0.9)),
            round(statistics.median(base)),
        )

    while True:
        scores = {s: score(s) for s in sorted(trusted)}
        unknown = {s for s, v in scores.items() if v is None}
        excess = {s: v.ratio - (KEEP if s in before else TRUST) for s, v in scores.items() if v}
        if unknown:
            trusted -= unknown
        elif excess and max(excess.values()) > 0:
            trusted.discard(max(excess, key=lambda s: (excess[s], s)))
        else:
            break
    everyone = sorted({s for points in known.values() for s in points})
    return frozenset(trusted), {s: v for s in everyone if (v := score(s))}


def everywhere(db: sqlite3.Connection, locator: Locator) -> dict[int, Place]:
    """Место каждого объекта открытых источников. Район берём тот же, что показывает сайт."""
    objects: dict[int, list[Row]] = defaultdict(list)
    for row in locator.rows:
        objects[row.object_id].append(row)
    found = {}
    for item in load(db):
        place = (
            locator.place(objects[item.id], geo.areas().get(item.area_id or ""))
            if item.id in objects
            else None
        )
        if place:
            found[item.id] = place
    return found


def run(db: sqlite3.Connection) -> dict[str, int]:
    """Пересчитать места и записать изменившиеся. До записи ничего не трогаем: при сбое остаются прежние."""
    before = {str(r["seller"]) for r in db.execute("SELECT seller FROM seller_pin WHERE trusted=1")}
    locator = Locator(read(db), before=before)
    found, at = everywhere(db, locator), now()
    if not found:
        raise StepFailed("не нашлось места ни одному объекту")
    fresh = {
        ident: (p.lat, p.lng, p.level, p.radius_m, p.method, p.confidence, p.source, json.dumps(p.evidence))
        for ident, p in found.items()
    }
    with tx(db):
        old = {r["object_id"]: tuple(r)[1:-1] for r in db.execute("SELECT * FROM object_place")}
        changed = [(ident, *row, at) for ident, row in fresh.items() if old.get(ident) != row]
        db.executemany("INSERT OR REPLACE INTO object_place VALUES (?,?,?,?,?,?,?,?,?,?)", changed)
        db.executemany(
            "DELETE FROM object_place WHERE object_id=?", [(i,) for i in old.keys() - fresh.keys()]
        )
        db.execute("DELETE FROM seller_pin")
        db.executemany(
            "INSERT INTO seller_pin VALUES (?,?,?,?,?,?,?)",
            [(seller, seller in locator.trusted, *score, at) for seller, score in locator.scores.items()],
        )
    levels = Counter(p.level for p in found.values())
    return {level: levels[level] for level in ("complex", "street", "quarter", "area")} | {
        "changed": len(changed)
    }


def _far(area: geo.Area, site: geo.Site, reach: int) -> bool:
    return area.center is not None and geo.distance(site.lat, site.lng, *area.center) > reach + 1000


def _middle(points: list[Point]) -> Point:
    """Точка, ближайшая ко всем остальным: одна ошибка среди десятка объявлений её не сдвинет."""
    unique = sorted(set(points))
    return min(unique, key=lambda p: sum(geo.distance(p[0], p[1], q[0], q[1]) for q in points))


def _mean(points: list[Point]) -> Point:
    return (
        round(sum(p[0] for p in points) / len(points), 6),
        round(sum(p[1] for p in points) / len(points), 6),
    )


def _part(ordered: list[float], share: float) -> float:
    return ordered[min(int(share * len(ordered)), len(ordered) - 1)]


def _round(meters: float) -> int:
    step = 50 if meters < 1000 else 100
    return math.ceil(meters / step) * step
