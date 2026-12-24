"""Объекты для расчётов: значения из нескольких объявлений одного жилья, сведённые в одну строку.

База открывается только на чтение. Правила сведения:
* поле берём из самого надёжного места (structured > detail > list > text > legacy), при равенстве —
  из живого и более свежего объявления;
* цена — из живого объявления, которое источник подтвердил последним, при равенстве меньшая;
* НДС — к той цене, которую показываем: пометка из другого объявления подходит, только если говорит о той же сумме;
* объявления закрытых источников не участвуют, если есть хотя бы одно публичное; объект только из закрытых
  помечен public=False: он годится для медиан и сравнений, но не для выгрузки;
* неизвестное остаётся None, ничего не достраиваем.
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from realt import geo, vat
from realt.model import ORIGIN_RANK
from realt.sources.base import CORE
from realt.sources.registry import public_ids
from realt.sources.text import bedrooms_before_plus, shares_wall

ALIVE = {"active": 2, "missing": 1, "removed": 0}
# Площадь у разных источников расходится сильнее — вероятно, где-то крытая, а где-то общая.
AREA_CONFLICT = 0.08

UNCONFIRMED_DAYS = 21  # пропало из каталога и столько дней не удаётся проверить — на сайте его уже нет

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
    vat: str | None  # относится к price_eur, а не к жилью вообще
    bedrooms: int | None
    covered_m2: float | None
    size_source: str | None  # чья это площадь: источники понимают «крытую» по-разному
    plot_m2: float | None
    year_built: int | None
    condition: str | None
    title_deed: bool | None
    # Точка для показа, если место известно точнее района. Точная догадка о жилье от собственника сюда не
    # попадает: она остаётся в object_place (см. shown).
    lat: float | None
    lng: float | None
    # Когда объявление появилось; None — висело уже при первом обходе. Дату доски (published_at) не берём:
    # агентства обновляют её автоматически, и она не говорит, когда объявление появилось.
    listed_at: str | None
    first_seen: str
    last_seen: str
    ended_at: str | None
    price_from: int | None  # предыдущая цена, если менялась
    price_changed_at: str | None
    returned_at: str | None
    area_conflict: bool
    public: bool
    shares_wall: bool = False  # так сказано в заголовке; вид дома — в attached
    named_areas: tuple[str, ...] = ()  # другие районы, названные в заголовках объявлений
    seller: str | None = None  # кто разместил: нужно для разнообразия подборки, в выгрузку не идёт
    tracks: tuple[Track, ...] = field(repr=False, default=())
    place: geo.Place | None = None  # то же место с уровнем, способом и радиусом; для района — его центр

    @property
    def ppm2(self) -> float | None:
        return self.price_eur / self.covered_m2 if self.price_eur and self.covered_m2 else None

    @property
    def full_eur(self) -> int | None:
        """Полная цена: с НДС, если он сверху. Когда НДС не указан, ничего не прибавляем — см. vat_likely."""
        return vat.full(self.price_eur, self.vat) if self.price_eur else None

    @property
    def full_from(self) -> int | None:
        """Прежняя цена в тех же условиях: само снижение от налога не зависит."""
        return vat.full(self.price_from, self.vat) if self.price_from else None

    @property
    def full_ppm2(self) -> float | None:
        return self.full_eur / self.covered_m2 if self.full_eur and self.covered_m2 else None

    @property
    def vat_likely(self) -> bool:
        """НДС не указан, а жильё новое: налог, скорее всего, добавится."""
        return self.vat is None and self.new_build is True

    @property
    def vat_doubtful(self) -> bool:
        """«НДС включён» у новостройки: обычно это ошибка. Из 10 таких пометок, которые было с чем сверить, 8 разошлись
        с «+ НДС» у других источников при той же цене, а цены таких объектов стоят на уровне цен без налога.
        """
        return self.vat == "included" and self.new_build is True

    @property
    def vat_open(self) -> bool:
        """Неясно, добавится ли к цене НДС: о нём не сказано, а жильё не заведомо вторичное, или пометка сомнительна."""
        return self.vat_doubtful or (self.vat is None and self.new_build is not False)

    @property
    def attached(self) -> bool | None:
        """Дом с общей стеной. None — не сказано или это квартира."""
        if self.kind != "house":
            return None
        if self.shares_wall or self.subtype in ("maisonette", "townhouse", "semi_detached"):
            return True
        return False if self.subtype in ("detached", "villa", "bungalow") else None

    @property
    def in_range(self) -> bool:
        """В целевом диапазоне сбора: по цене из объявления, как ищут источники. Соседние цены собираются реже и нужны только для сравнения."""
        return self.price_eur is not None and CORE[0] <= self.price_eur <= CORE[1]

    def on_sale(self, now: datetime) -> bool:
        """Есть ли объект на рынке: не снят и не пропал надолго. Так же отбирает объекты выгрузка сайта."""
        lost = self.status == "missing" and moment(self.last_seen) < now - timedelta(days=UNCONFIRMED_DAYS)
        return self.status != "removed" and not lost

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
    listings = {
        int(r["id"]): dict(r)
        for r in db.execute(
            """SELECT * FROM listing WHERE object_id IS NULL
               OR object_id NOT IN (SELECT object_id FROM object_twin) ORDER BY id"""
        )
    }
    facts: dict[int, list[Fact]] = defaultdict(list)
    for r in db.execute("SELECT listing_id, field, origin, value, last_at FROM listing_fact"):
        facts[int(r["listing_id"])].append((r["field"], r["origin"], json.loads(r["value"]), r["last_at"]))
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
    spots = {int(r["object_id"]): spot(r) for r in db.execute("SELECT * FROM object_place")}
    groups: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for ident, row in listings.items():
        groups[int(row["object_id"]) if row["object_id"] else -ident].append(row)
    found = (
        merge(key, rows, facts, prices, returned, baseline, shown) for key, rows in sorted(groups.items())
    )
    return [located(item, spots.get(item.id)) for item in found if item is not None]


def spot(row: sqlite3.Row) -> geo.Place:
    names = ("lat", "lng", "level", "radius_m", "method", "confidence", "source")
    return geo.Place(**{name: row[name] for name in names}, evidence=json.loads(row["evidence"]))


def located(item: Item, found: geo.Place | None) -> Item:
    """Место для показа. Ещё не посчитано — центр района: шаг locate мог не удаться, выгрузке это не помеха."""
    place = shown(found, item.new_build) if found else geo.area_place(geo.areas().get(item.area_id or ""))
    exact = place if place and place.level != "area" else None
    return replace(item, place=place, lat=exact.lat if exact else None, lng=exact.lng if exact else None)


def shown(place: geo.Place, new_build: bool | None) -> geo.Place:
    """Новостройки и комплексы, названные в самом объявлении, показываем как есть. Жильё от собственника —
    не точнее квартала: источник рисует круг, и вычисленный нами дом раскрывать нельзя."""
    if new_build or place.level in ("street", "area") or place.method == "name":
        return place
    return geo.blur(place)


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
    marks = {r["id"]: mark for r in rows if (mark := _best(facts.get(r["id"], ()), "vat"))}
    others = [
        (prices[i][-1][1], mark) for i, mark in marks.items() if prices.get(i) and lead and i != lead["id"]
    ]
    district, area = place({name: get(name) for name in ("area_raw", "title", "district", "lat", "lng")})
    if district is None:
        return None
    titles = [str(v) for r in rows for name, _, v, _ in facts.get(r["id"], ()) if name == "title"]
    named = {hit.id for title in titles if area and (hit := geo.titled(title, area.district))}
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
        vat=vat.agree(history[-1][1], marks.get(lead["id"]), others) if lead else get("vat"),
        bedrooms=_bedrooms(get("bedrooms"), titles),
        covered_m2=get("covered_m2"),
        size_source=size_source,
        plot_m2=get("plot_m2"),
        year_built=get("year_built"),
        condition=get("condition"),
        title_deed=get("title_deed"),
        lat=None,
        lng=None,
        listed_at=min(s for s in seen if s) if all(seen) else None,
        first_seen=min(r["first_seen"] for r in rows),
        last_seen=max(r["last_seen"] for r in rows),
        ended_at=None if alive else max(r["status_at"] for r in rows),
        price_from=history[-2][1] if len(history) > 1 else None,
        price_changed_at=history[-1][0] if len(history) > 1 else None,
        returned_at=max((returned[r["id"]] for r in rows if r["id"] in returned), default=None),
        area_conflict=bool(sizes) and max(sizes) > min(sizes) * (1 + AREA_CONFLICT),
        public=rows[0]["source"] in public,
        shares_wall=any(map(shares_wall, titles)),
        named_areas=tuple(sorted(named - {area.id})) if area else (),
        seller=get("seller"),
        tracks=tuple(
            Track(r["id"], r["source"], r["status"], r["first_seen"], r["last_seen"], tuple(prices[r["id"]]))
            for r in sorted(rows, key=lambda r: r["id"])
            if prices.get(r["id"])
        ),
    )


def _bedrooms(said: int | None, titles: Iterable[str]) -> int | None:
    """«1+1» источники пишут в поле то как одну спальню, то как две. Считаем одинаково: комната после плюса — не спальня."""
    return next((n for t in titles if (n := bedrooms_before_plus(t)) is not None and n + 1 == said), said)


def _best(facts: Iterable[Fact], name: str) -> Any:
    """Значение поля у одного объявления из самого надёжного места."""
    found = [(ORIGIN_RANK[origin], value) for field_, origin, value, _ in facts if field_ == name]
    return max(found, key=lambda x: x[0])[1] if found else None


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
