"""Выгрузка по контракту contracts/export.schema.json: каталог готовых JSON.

Отдельный слой: он не знает, как данные попадут на сайт. Файлы можно выложить статикой, отправить в API
или хранилище — меняется только publish.py. Несовместимое изменение формата — новый номер CONTRACT, новые необязательные поля — новый REVISION.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from realt import geo, vat
from realt.analytics.feed import City, rules
from realt.db import last_crawl
from realt.jobs import StepFailed
from realt.model import ORIGIN_RANK
from realt.sources.base import CORE
from realt.sources.registry import all_meta, newcomers, public_ids

if TYPE_CHECKING:
    from realt.analytics import Analysis, Item

CONTRACT, REVISION = 1, 7  # revision растёт, когда появляются необязательные поля
STALE_HOURS = 30
KEEP_REMOVED_DAYS = 180
ACTIVITY_DAYS = 90
MAX_PAGES = 16_000
UNCONFIRMED_DAYS = 21  # столько показываем объявление, которое не удаётся проверить
FACT_FIELDS = (
    "price_eur", "vat", "kind", "subtype", "bedrooms", "bathrooms", "covered_m2", "plot_m2", "year_built",
    "condition", "title_deed", "furnished", "pool", "floor", "energy",
)  # fmt: skip
# Снятое с продажи не оцениваем: сравнивать его с сегодняшними ценами нечестно.
NOT_VALUED: dict[str, Any] = {
    "verdict": "insufficient", "confidence": None, "diff_pct": None, "expected_eur": None, "range_eur": None, "n": 0,
    "level": None, "peers": [], "factors": [], "reasons": [], "warnings": [], "refusal": "removed",
    "expected_full_eur": None, "range_full_eur": None,
}  # fmt: skip
_ALIVE = {"active": 2, "missing": 1, "removed": 0}
_PROBLEMS = {
    "partial": "Последний обход прошёл не полностью: часть карточек обновится в следующий раз.",
    "blocked": "Сайт отказал в доступе или не отвечает. Мы остановились и попробуем позже.",
    "backoff": "Сайт недавно отказал в доступе или не ответил, ждём и не обращаемся к нему.",
    "failed": "Последний обход не удался, показаны прежние данные.",
}


class Exporter:
    def __init__(self, db: sqlite3.Connection, analysis: Analysis, moment: datetime) -> None:
        self.db, self.analysis, self.moment = db, analysis, moment
        self.public = public_ids()
        self.listings: dict[int, list[sqlite3.Row]] = defaultdict(list)
        self.owner: dict[int, int] = {}
        for row in db.execute("SELECT * FROM listing WHERE object_id IS NOT NULL ORDER BY id"):
            if row["source"] in self.public:
                self.listings[row["object_id"]].append(row)
                self.owner[row["id"]] = row["object_id"]
        self.twins: dict[int, list[sqlite3.Row]] = defaultdict(list)
        for link in db.execute("SELECT object_id, twin_id FROM object_twin ORDER BY object_id"):
            self.twins[link["twin_id"]] += [
                r for r in self.listings.get(link["object_id"], ()) if r["status"] == "active"
            ]
        self.facts = self._group("SELECT * FROM listing_fact")
        self.prices = self._group("SELECT * FROM price_point ORDER BY at")
        self.events = self._group("SELECT * FROM event ORDER BY at, id")

    def _group(self, sql: str) -> dict[int, list[sqlite3.Row]]:
        rows: dict[int, list[sqlite3.Row]] = defaultdict(list)
        for row in self.db.execute(sql):
            if row["listing_id"] in self.owner:
                rows[row["listing_id"]].append(row)
        return rows

    # -- файлы --------------------------------------------------------------------

    def write(self, folder: Path) -> dict[str, int]:
        """Собрать каталог рядом и подменить целиком: читатель не увидит половину выгрузки."""
        building = folder.with_name(folder.name + ".new")
        shutil.rmtree(building, ignore_errors=True)
        (building / "objects").mkdir(parents=True)
        removed_after = (self.moment - timedelta(days=KEEP_REMOVED_DAYS)).isoformat()
        unconfirmed_after = (self.moment - timedelta(days=UNCONFIRMED_DAYS)).isoformat()
        shown = {r[0] for r in self.db.execute("SELECT DISTINCT object_id FROM digest_shown")}
        objects, live, past = [], [], []
        for ident, item in self.analysis.items.items():
            if ident <= 0 or not item.public or item.kind is None or not self.listings.get(ident):
                continue
            in_range = item.price_eur is not None and CORE[0] <= item.price_eur <= CORE[1]
            lost = item.status == "missing" and item.last_seen < unconfirmed_after
            if item.status != "removed" and in_range and not lost:
                objects.append(self.object(item))
                live.append(item)
            elif (  # живой, но не показанный в списке (цена ушла из диапазона, давно не подтверждён) страницы не имеет
                item.status == "removed"
                and (item.ended_at or removed_after) >= removed_after
                and self._was_in_range(ident)
            ):
                past.append(item)
        if not objects:
            raise StepFailed("в выгрузке нет объектов")
        # У хостинга есть предел числа файлов. Первыми уступают давно снятые, кроме показанных в Telegram.
        past.sort(key=lambda i: (i.id in shown, i.ended_at or "9"), reverse=True)
        pages = live + past[: max(MAX_PAGES - len(live), 0)]
        for item in pages:
            dump(building / "objects" / f"{item.id}.json", self.card(item, self.object(item)))
        written = {item.id for item in pages}
        # Спрятанный двойник тоже ведёт на оставшийся объект: его страница уже могла быть в закладках.
        twins = dict(self.db.execute("SELECT object_id, twin_id FROM object_twin").fetchall())
        moved = twins | dict(self.db.execute("SELECT old_id, new_id FROM object_alias").fetchall())
        aliases = {
            str(old): kept for old, new in sorted(moved.items()) if (kept := twins.get(new, new)) in written
        }
        dump(building / "objects.json", {"objects": objects, "aliases": aliases})
        for name in ("areas", "market", "heat", "trends", "official", "method"):
            dump(building / f"{name}.json", getattr(self.analysis, name))
        dump(building / "feed.json", self.feed(self.analysis.feed(live), {o["id"]: o for o in objects}))
        dump(building / "sources.json", {"sources": self.sources(), "activity": self.activity()})
        dump(building / "manifest.json", self.manifest())
        old = folder.with_name(folder.name + ".old")
        shutil.rmtree(old, ignore_errors=True)
        if folder.exists():
            folder.rename(old)
        building.rename(folder)
        shutil.rmtree(old, ignore_errors=True)
        return {"objects": len(objects), "files": len(pages)}

    def manifest(self) -> dict[str, Any]:
        finished = last_crawl(self.db)
        if not finished:
            raise StepFailed("нет ни одного завершённого обхода")
        return {
            "contract": CONTRACT,
            "revision": REVISION,
            "synthetic": False,
            "generated_at": stamp(self.moment.isoformat()),
            "data_at": stamp(finished),
            "stale_after_hours": STALE_HOURS,
            "geo_source": geo.geo_source(),
            "vat": {
                "standard_pct": vat.STANDARD_PCT,
                "reduced_pct": vat.REDUCED_PCT,
                "reduced_m2": vat.REDUCED_M2,
                "reduced_eur": vat.REDUCED_EUR,
                "limit_m2": vat.LIMIT_M2,
                "limit_eur": vat.LIMIT_EUR,
                "checked_on": vat.CHECKED_ON,
                "source_url": vat.SOURCE_URL,
            },
        }

    # -- объект -------------------------------------------------------------------

    def _was_in_range(self, ident: int) -> bool:
        return any(
            CORE[0] <= p["price_eur"] <= CORE[1] for r in self.listings[ident] for p in self.prices[r["id"]]
        )

    def object(self, item: Item) -> dict[str, Any]:
        rows = self.listings[item.id]
        alive = [r for r in rows if r["status"] != "removed"] or rows
        return {
            "id": item.id,
            "status": item.status,
            "kind": item.kind,
            "subtype": item.subtype,
            "district": item.district,
            "area_id": item.area_id,
            "geo": place(item),
            "price_eur": item.price_eur,
            "vat": item.vat,
            "full_eur": item.full_eur,
            "vat_likely": item.vat_likely,
            "price_change": {
                "at": stamp(item.price_changed_at),
                "from_eur": item.price_from,
                "from_full_eur": item.full_from,
            }
            if item.price_from and item.price_changed_at
            else None,
            "bedrooms": item.bedrooms,
            "covered_m2": item.covered_m2,
            "plot_m2": item.plot_m2,
            "ppm2": round(item.ppm2) if item.ppm2 else None,
            "full_ppm2": round(item.full_ppm2) if item.full_ppm2 else None,
            "year_built": item.year_built,
            "condition": item.condition,
            "listed_at": stamp(item.listed_at),
            "first_seen": stamp(item.first_seen),
            "checked_at": stamp(item.last_seen),
            "sources": sorted({r["source"] for r in alive}),
            "valuation": self.valuation(item, brief=True),
        }

    def valuation(self, item: Item, *, brief: bool) -> dict[str, Any]:
        full: dict[str, Any] = self.analysis.valuations.get(item.id) or NOT_VALUED
        return {k: full[k] for k in ("verdict", "confidence", "diff_pct", "n")} if brief else full

    def card(self, item: Item, brief: dict[str, Any]) -> dict[str, Any]:
        rows = sorted(self.listings[item.id], key=lambda r: (-_ALIVE[r["status"]], r["id"]))
        by_time = [(r["source"], r["id"]) for r in rows]
        eased = vat.reduced(item.price_eur, item.vat, item.covered_m2) if item.price_eur else None
        return {
            "object": brief,
            "reduced": {"eur": eased.eur, "why_not": eased.why_not} if eased else None,
            "listings": [self.listing(r) for r in rows],
            "maybe_same": [self.listing(r) for r in self.twins.get(item.id, ())],
            "prices": sorted(
                (
                    {"at": stamp(p["at"]), "price_eur": p["price_eur"], "source": source}
                    for source, ident in by_time
                    for p in self.prices[ident]
                ),
                key=lambda p: (p["at"], p["source"]),
            ),
            "events": sorted(
                (e for source, ident in by_time for row in self.events[ident] if (e := event(row, source))),
                key=lambda e: e["at"],
            ),
            "facts": self.object_facts(item, rows),
            "valuation": self.valuation(item, brief=False),
            "places": self.analysis.places(item.id),
        }

    def listing(self, row: sqlite3.Row) -> dict[str, Any]:
        prices = self.prices[row["id"]]
        return {
            "source": row["source"],
            "url": row["url"],
            "status": row["status"],
            "price_eur": prices[-1]["price_eur"] if prices else None,
            "vat": json.loads(row["current"]).get("vat"),
            "first_seen": stamp(row["first_seen"]),
            "checked_at": stamp(row["last_seen"]),
        }

    def object_facts(self, item: Item, rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
        """Действующее значение каждого поля, его источник и расхождения с другими источниками."""
        found: dict[str, list[tuple[tuple[int, int, str], str, str, Any]]] = defaultdict(list)
        for row in rows:
            best: dict[str, tuple[int, str, Any]] = {}
            for f in self.facts[row["id"]]:
                rank = ORIGIN_RANK[f["origin"]]
                if f["field"] in FACT_FIELDS and rank > best.get(f["field"], (-1, "", None))[0]:
                    best[f["field"]] = (rank, f["origin"], json.loads(f["value"]))
            for name, (rank, origin, value) in best.items():
                order = (rank, _ALIVE[row["status"]], row["last_seen"])
                found[name].append((order, row["source"], origin, value))
        result = []
        for name in FACT_FIELDS:
            options = sorted(found.get(name, ()), key=lambda x: x[0], reverse=True)
            if not options:
                continue
            chosen = options[0]
            # Цена берётся по свежести, а не по месту на странице, и НДС — тот, что относится к этой цене.
            if name in ("price_eur", "vat"):
                chosen = next((o for o in options if o[3] == getattr(item, name)), chosen)
            if name == "bedrooms" and item.bedrooms is not None and item.bedrooms != chosen[3]:
                chosen = (chosen[0], chosen[1], "text", item.bedrooms)  # в заголовке «1+1», а в поле 2
            others = {(o[1], o[3]) for o in options if o[3] != chosen[3]}
            result.append(fact(name, chosen[3], chosen[1], chosen[2], sorted(others, key=str)))
        if item.area_id:
            source = next((r["source"] for r in rows if _area(r) == item.area_id), rows[0]["source"])
            others = {(r["source"], a) for r in rows if (a := _area(r)) and a != item.area_id}
            result.append(fact("area_id", item.area_id, source, "list", sorted(others)))
        return result

    # -- рекомендации -------------------------------------------------------------

    def feed(self, cities: list[City], objects: dict[int, dict[str, Any]]) -> dict[str, Any]:
        """Отбор делает analytics/feed.py; здесь к нему добавляются сами объекты и ссылки на источник.

        Один объект бывает в нескольких срезах, поэтому сами карточки лежат отдельно, а в срезах — их номера.
        """
        cards = {
            c.item.id: {"object": objects[c.item.id], "ask": list(c.ask), **self.offer(c.item)}
            for city in cities
            for part in city.slices
            for _, choices in part.groups
            for c in choices
        }
        return {
            "rules": rules(),
            "cards": [cards[ident] for ident in sorted(cards)],
            "cities": [
                {
                    "district": city.district,
                    "slices": [
                        {
                            "kind": part.kind,
                            "beds": part.beds,
                            "checked": part.checked,
                            "held": part.held,
                            "groups": [
                                {"code": code, "items": [{"id": c.item.id, "why": c.why} for c in choices]}
                                for code, choices in part.groups
                            ],
                        }
                        for part in city.slices
                    ],
                }
                for city in cities
            ],
        }

    def offer(self, item: Item) -> dict[str, str]:
        """Объявление, из которого взята цена: на него и ведёт ссылка."""

        def order(row: sqlite3.Row) -> tuple[bool, bool, str, int]:
            prices = self.prices[row["id"]]
            same = bool(prices) and prices[-1]["price_eur"] == item.price_eur
            return row["status"] == "active", same, row["last_seen"], -row["id"]

        best = max(self.listings[item.id], key=order)
        return {"source": best["source"], "url": best["url"]}

    # -- источники ----------------------------------------------------------------

    def sources(self) -> list[dict[str, Any]]:
        last = {
            r["source"]: r
            for r in self.db.execute(
                """SELECT source, status FROM source_run WHERE id IN
                   (SELECT MAX(id) FROM source_run WHERE status<>'running' GROUP BY source)"""
            )
        }
        good = {
            r["source"]: r["last_ok_at"]
            for r in self.db.execute("SELECT source, last_ok_at FROM source_state")
        }
        live: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in self.db.execute("SELECT source, current FROM listing WHERE status='active'"):
            live[row["source"]].append(json.loads(row["current"]))
        result = []
        for meta in all_meta():
            health = None
            if meta.status == "connected":
                health = last[meta.id]["status"] if meta.id in last else "never"
            result.append(
                {
                    "id": meta.id,
                    "name": meta.name,
                    "kind": meta.kind,
                    "homepage": meta.homepage,
                    "status": meta.status,
                    "policy": meta.policy,
                    "checked_on": meta.checked_on,
                    "health": health,
                    "last_ok_at": stamp(good.get(meta.id)),
                    "problem": _PROBLEMS.get(health or ""),
                    "active": len(live[meta.id]),
                    "coverage": coverage(live[meta.id]),
                }
            )
        return result

    def activity(self) -> list[dict[str, Any]]:
        """События по дням. Первый обход каталога — не новинки, поэтому его «new» не считаем.

        Источник, которого в начале окна не было, пропускаем целиком: дни сравнивают между собой. По той же причине
        берём только целевые цены: соседние обходим раз в неделю, и всё накопленное пришлось бы на один день.
        """
        since = (self.moment - timedelta(days=ACTIVITY_DAYS)).date().isoformat()
        days: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for row in self.db.execute(
            """SELECT substr(e.at,1,10) AS day, e.kind, COUNT(*) AS n FROM event e JOIN listing l ON l.id=e.listing_id
               LEFT JOIN (SELECT source, segment, MIN(finished_at) AS at FROM segment_scan WHERE complete=1
                          GROUP BY source, segment) b ON b.source=l.source AND b.segment=l.segment
               WHERE e.at>=? AND e.kind IN ('new','price_down','price_up','removed','returned')
                 AND l.source NOT IN (SELECT value FROM json_each(?))
                 AND json_extract(l.current, '$.price_eur') BETWEEN ? AND ?
                 AND (e.kind<>'new' OR l.source LIKE 'tg\\_%' ESCAPE '\\' OR e.at>b.at)
               GROUP BY 1, 2""",
            (since, json.dumps(sorted(newcomers(since))), *CORE),
        ):
            days[row["day"]][row["kind"]] = row["n"]
        kinds = ("new", "price_down", "price_up", "removed", "returned")
        return [{"day": day} | {k: days[day][k] for k in kinds} for day in sorted(days)]


def fact(name: str, value: Any, source: str, origin: str, others: list[tuple[str, Any]]) -> dict[str, Any]:
    return {
        "field": name,
        "value": value,
        "source": source,
        "origin": origin,
        "others": [{"source": s, "value": v} for s, v in others],
    }


def event(row: sqlite3.Row, source: str) -> dict[str, Any] | None:
    """Событие для показа. Причина снятия и служебные пометки остаются внутри."""
    name, old, new = row["field"], None, None
    if row["kind"] in ("price_down", "price_up", "changed"):
        old = json.loads(row["old"]) if row["old"] else None
        new = json.loads(row["new"]) if row["new"] else None
        if name == "area_raw":
            name, old, new = "area_id", _area_id(old), _area_id(new)
            if old == new or new is None:
                return None
    else:
        name = None
    return {
        "at": stamp(row["at"]),
        "kind": row["kind"],
        "source": source,
        "field": name,
        "old": old,
        "new": new,
    }


def _area_id(place_name: str | None) -> str | None:
    area = geo.resolve(place_name, None)
    return area.id if area else None


def _area(row: sqlite3.Row) -> str | None:
    area = geo.locate(json.loads(row["current"]))
    return area.id if area else None


def place(item: Item) -> dict[str, Any] | None:
    spot = item.place
    if spot is None:
        return None
    return {
        "lat": round(spot.lat, 4),
        "lng": round(spot.lng, 4),
        "precision": "area" if spot.level == "area" else "approx",
        "radius_m": spot.radius_m,
        "level": spot.level,
        "method": spot.method,
        "confidence": spot.confidence,
        "blurred": spot.blurred,
    }


def coverage(rows: list[dict[str, Any]]) -> dict[str, float]:
    if not rows:
        return {}
    known = {
        "area_id": lambda f: geo.locate(f) is not None,
        "geo": lambda f: f.get("lat") is not None,
    }
    names = ("price_eur", "area_id", "geo", "bedrooms", "covered_m2", "year_built", "condition", "vat")
    return {
        n: round(sum(bool(known[n](f)) if n in known else f.get(n) is not None for f in rows) / len(rows), 3)
        for n in names
    }


def stamp(value: str | None) -> str | None:
    """Время контракта: UTC с точностью до секунды."""
    if not value:
        return None
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    moment = moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)
    return moment.isoformat(timespec="seconds")


def dump(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False), "utf-8")
