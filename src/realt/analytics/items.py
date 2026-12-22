"""Объекты для расчётов: значения из нескольких объявлений одного жилья, сведённые в одну строку.

База открывается только на чтение. Правила сведения:
* поле берём из самого надёжного места (structured > detail > list > text > legacy), при равенстве —
  из живого и более свежего объявления;
* цена — из живого объявления, которое источник подтвердил последним, при равенстве меньшая;
* объявления закрытых источников не участвуют, если есть хотя бы одно публичное; объект только из закрытых
  помечен public=False: он годится для медиан и сравнений, но не для выгрузки;
* неизвестное остаётся None, ничего не достраиваем.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from realt import geo
from realt.model import ORIGIN_RANK
from realt.sources.base import CORE
from realt.sources.registry import public_ids

ALIVE = {"active": 2, "missing": 1, "removed": 0}
# Площадь у разных источников расходится сильнее — вероятно, где-то крытая, а где-то общая.
AREA_CONFLICT = 0.08
# Столько объявлений источника с одной минутой публикации — автоматическое обновление, а не новые объявления.
BATCH = 5
SAME_DAY = timedelta(hours=18)

Fact = tuple[str, str, Any, str]  # поле, место, значение, когда подтверждено


@dataclass(frozen=True)
class Track:
    """Цена одного объявления во времени. Цены разных источников в одну историю не смешиваем."""

    listing_id: int
    source: str
    status: str
    first_seen: str
    last_seen: str
    prices: tuple[tuple[str, int], ...]

    @property
    def watched(self) -> bool:
        """Видели хотя бы в два разных дня: только тогда можно сказать, менялась ли цена."""
        return moment(self.last_seen) - moment(self.first_seen) >= SAME_DAY


@dataclass(frozen=True)
class Item:
    id: int
    status: str
    sources: tuple[str, ...]
    district: str
    area_id: str | None
    zone: str | None
    kind: str | None
    subtype: str | None
    price_eur: int | None
    vat: str | None
    bedrooms: int | None
    covered_m2: float | None
    size_source: str | None  # чья это площадь: источники понимают «крытую» по-разному
    plot_m2: float | None
    year_built: int | None
    condition: str | None
    title_deed: bool | None
    lat: float | None
    lng: float | None
    listed_at: str | None  # когда объявление появилось; None — висело уже при первом обходе
    published_at: str | None  # дата самого источника; доска могла обновить её, поэтому срок «не меньше»
    refreshed: bool  # своей даты нет: объявление обновили автоматически, в одну минуту со многими другими
    first_seen: str
    last_seen: str
    ended_at: str | None
    price_from: int | None  # предыдущая цена, если менялась
    price_changed_at: str | None
    returned_at: str | None
    area_conflict: bool
    public: bool
    tracks: tuple[Track, ...] = field(repr=False, default=())

    @property
    def ppm2(self) -> float | None:
        return self.price_eur / self.covered_m2 if self.price_eur and self.covered_m2 else None

    @property
    def in_range(self) -> bool:
        """В целевом диапазоне сбора. Соседние цены собираются реже и нужны только для сравнения."""
        return self.price_eur is not None and CORE[0] <= self.price_eur <= CORE[1]

    @property
    def new_build(self) -> bool | None:
        """Новостройка: готовая новая, строится или продаётся по проекту. None — не сказано.

        НДС сверху берут только при первой продаже нового жилья, поэтому «+ НДС» без указанного
        состояния тоже означает новостройку. Без НДС решает год: сдача в этом году
        или позже — новостройка, три года назад и раньше — вторичка, между ними неизвестно.
        """
        if self.condition is not None:
            return self.condition != "resale"
        if self.vat == "extra":
            return True
        if self.year_built is None:
            return None
        age = int(self.last_seen[:4]) - self.year_built
        return True if age <= 0 else False if age >= 3 else None


def moment(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def load(db: sqlite3.Connection, public: Collection[str] | None = None) -> list[Item]:
    """Все объекты Пафоса и Лимассола по возрастанию id. Без object_id объявление само себе объект (id < 0)."""
    shown = public_ids() if public is None else frozenset(public)
    listings = {int(r["id"]): dict(r) for r in db.execute("SELECT * FROM listing ORDER BY id")}
    facts: dict[int, list[Fact]] = defaultdict(list)
    for r in db.execute("SELECT listing_id, field, origin, value, last_at FROM listing_fact"):
        facts[int(r["listing_id"])].append((r["field"], r["origin"], json.loads(r["value"]), r["last_at"]))
    _mark_batches(listings, facts)
    prices: dict[int, list[tuple[str, int]]] = defaultdict(list)
    for r in db.execute("SELECT listing_id, at, price_eur FROM price_point ORDER BY listing_id, at"):
        prices[int(r["listing_id"])].append((r["at"], int(r["price_eur"])))
    returned = {
        int(r["listing_id"]): str(r["at"])
        for r in db.execute(
            "SELECT listing_id, MAX(at) AS at FROM event WHERE kind='returned' GROUP BY listing_id"
        )
    }
    baseline = {
        (r["source"], r["segment"]): str(r["at"])
        for r in db.execute(
            """SELECT source, segment, MIN(finished_at) AS at FROM segment_scan
               WHERE complete=1 GROUP BY source, segment"""
        )
    }
    groups: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for ident, row in listings.items():
        groups[int(row["object_id"]) if row["object_id"] else -ident].append(row)
    found = (
        merge(key, rows, facts, prices, returned, baseline, shown) for key, rows in sorted(groups.items())
    )
    return [item for item in found if item is not None]


def _mark_batches(listings: Mapping[int, dict[str, Any]], facts: dict[int, list[Fact]]) -> None:
    """Агентства обновляют на доске сотни объявлений одной минутой. Такая дата не говорит, когда оно появилось."""
    stamps: Counter[tuple[str, str]] = Counter()
    for ident, row in listings.items():
        stamps.update((row["source"], str(v)) for n, _, v, _ in facts.get(ident, ()) if n == "published_at")
    batches = {key for key, n in stamps.items() if n >= BATCH and not key[0].startswith("tg_")}
    for ident, row in listings.items():
        facts[ident] = [
            ("refreshed_at", *f[1:])
            if f[0] == "published_at" and (row["source"], str(f[2])) in batches
            else f
            for f in facts.get(ident, ())
        ]


def merge(
    ident: int,
    rows: list[dict[str, Any]],
    facts: dict[int, list[Fact]],
    prices: dict[int, list[tuple[str, int]]],
    returned: dict[int, str],
    baseline: dict[tuple[str, str], str],
    public: Collection[str],
) -> Item | None:
    rows = [r for r in rows if r["source"] in public] or rows
    rows = sorted(rows, key=lambda r: (ALIVE[r["status"]], r["last_seen"], -r["id"]), reverse=True)
    top = ALIVE[rows[0]["status"]]
    best: dict[str, tuple[tuple[int, int, str], Any]] = {}
    size_source = None
    sizes = []
    for row in rows:
        for name, origin, value, _ in facts.get(row["id"], ()):
            rank = (ORIGIN_RANK[origin], ALIVE[row["status"]], row["last_seen"])
            if name not in best or rank > best[name][0]:
                best[name] = (rank, value)
                size_source = row["source"] if name == "covered_m2" else size_source
            if name == "covered_m2" and ALIVE[row["status"]] == top:
                sizes.append(float(value))

    def get(name: str) -> Any:
        return best[name][1] if name in best else None

    lead = min(
        (r for r in rows if ALIVE[r["status"]] == top and prices.get(r["id"])),
        key=lambda r: (_reverse(r["last_seen"][:10]), prices[r["id"]][-1][1], r["id"]),
        default=None,
    )
    history = prices[lead["id"]] if lead else []
    district, area = place({name: get(name) for name in ("area_raw", "district", "lat", "lng")})
    if district is None:
        return None
    published = [_utc(str(v)) for r in rows for n, _, v, _ in facts.get(r["id"], ()) if n == "published_at"]
    seen = [_appeared(r, facts.get(r["id"], ()), baseline) for r in rows]
    alive = [r for r in rows if r["status"] != "removed"]
    return Item(
        id=ident,
        status=rows[0]["status"],
        sources=tuple(sorted({r["source"] for r in rows})),
        district=district,
        area_id=area.id if area else None,
        zone=area.zone if area else None,
        kind=get("kind"),
        subtype=get("subtype"),
        price_eur=history[-1][1] if history else None,
        vat=get("vat"),
        bedrooms=get("bedrooms"),
        covered_m2=get("covered_m2"),
        size_source=size_source,
        plot_m2=get("plot_m2"),
        year_built=get("year_built"),
        condition=get("condition"),
        title_deed=get("title_deed"),
        lat=get("lat"),
        lng=get("lng"),
        listed_at=min(s for s in seen if s) if all(seen) else None,
        published_at=min(published, default=None),
        refreshed=not published and any(f[0] == "refreshed_at" for r in rows for f in facts.get(r["id"], ())),
        first_seen=min(r["first_seen"] for r in rows),
        last_seen=max(r["last_seen"] for r in rows),
        ended_at=None if alive else max(r["status_at"] for r in rows),
        price_from=history[-2][1] if len(history) > 1 else None,
        price_changed_at=history[-1][0] if len(history) > 1 else None,
        returned_at=max((returned[r["id"]] for r in rows if r["id"] in returned), default=None),
        area_conflict=bool(sizes) and max(sizes) > min(sizes) * (1 + AREA_CONFLICT),
        public=rows[0]["source"] in public,
        tracks=tuple(
            Track(r["id"], r["source"], r["status"], r["first_seen"], r["last_seen"], tuple(prices[r["id"]]))
            for r in sorted(rows, key=lambda r: r["id"])
            if prices.get(r["id"])
        ),
    )


def place(fields: dict[str, Any]) -> tuple[str | None, geo.Area | None]:
    """Округ и район. Другой округ — не наш объект; округ без района — объект без района."""
    district = fields["district"]
    if district is not None and district not in ("paphos", "limassol"):
        return None, None
    area = geo.locate(fields)
    return (area.district if area else district), area


def _appeared(row: dict[str, Any], facts: Iterable[Fact], baseline: dict[tuple[str, str], str]) -> str | None:
    """Дата появления: у Telegram — дата сообщения, у сайтов — первая встреча после полного обхода каталога."""
    if row["source"].startswith("tg_"):
        return next((_utc(str(v)) for n, _, v, _ in facts if n == "published_at"), None)
    first = baseline.get((row["source"], row["segment"]))
    return row["first_seen"] if first and moment(row["first_seen"]) > moment(first) else None


def _utc(stamp: str) -> str:
    when = moment(stamp)
    when = when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)
    return when.isoformat(timespec="seconds")


def _reverse(day: str) -> tuple[int, ...]:
    return tuple(-int(x) for x in day.split("-"))
