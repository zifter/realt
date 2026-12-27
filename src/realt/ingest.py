"""Приём наблюдений: история каждого поля и жизненный цикл объявления.

Инварианты (проверяются тестами):
* ошибка загрузки никогда не меняет статус объявления;
* снятым объявление становится только после явного ответа источника (Gone);
* повторное наблюдение без изменений не создаёт событий;
* появление более точного источника поля и новый разбор старой карточки — уточнение, а не изменение объявления.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from realt import geo
from realt.db import tx
from realt.model import ORIGIN_RANK, Fact, Gone, Observation, Origin, Segment

# Изменения этих полей попадают в историю. Фото, заголовок и координаты — нет: в них много шума.
TRACKED = (
    "vat", "bedrooms", "bathrooms", "covered_m2", "plot_m2", "year_built", "condition", "title_deed", "kind",
    "area_raw", "furnished",
)  # fmt: skip
# Для цены важна свежесть, а не место: последнее наблюдение заменяет прежние.
FRESHEST = frozenset({"price_eur"})
# Такое время чтения ставит миграция, когда разбор карточек поумнел. Отличия при первом перечитывании — его
# заслуга, а не правка в объявлении, поэтому событий, кроме цены, нет.
REREAD = "2026-01-01T00:00:00+00:00"


@dataclass
class Counters:
    seen: int = 0
    new: int = 0
    price: int = 0
    changed: int = 0
    returned: int = 0
    removed: int = 0
    missing: int = 0
    details: int = 0
    detail_errors: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v}


# Места, которые страница заменяет целиком: каталог — свою строку, карточка — всё остальное.
LIST: tuple[Origin, ...] = ("list",)
DETAIL: tuple[Origin, ...] = ("structured", "detail", "text")


@dataclass
class Ingest:
    db: sqlite3.Connection
    run_id: int | None
    count: Counters = field(default_factory=Counters)

    def observe(
        self,
        obs: Observation,
        at: str,
        *,
        segment: Segment | None = None,
        detail: bool = False,
        full: Collection[Origin] = (),
    ) -> int:
        """Записать наблюдение живого объявления. Возвращает id.

        full — места, которые мы сейчас прочитали целиком: чего в них больше нет, то источник убрал.
        """
        _check_place(obs)
        if detail:
            full = DETAIL
        elif segment:
            full = LIST
        with tx(self.db):
            row = self.db.execute(
                "SELECT * FROM listing WHERE source=? AND key=?", (obs.source, obs.key)
            ).fetchone()
            self.count.seen += 1
            if row is None:
                listing_id = self._insert(obs, at)
                before: dict[str, Any] = {}
                self.count.new += 1
            else:
                listing_id = int(row["id"])
                before = json.loads(row["current"])
                if at < row["last_seen"]:
                    self._fill(listing_id, obs, before, at)
                    return listing_id
                # Из «не подтверждено» объявление не возвращается: оно и не уходило.
                if row["status"] == "removed":
                    self._event(listing_id, at, "returned", old=row["status"])
                    self.count.returned += 1
            if (obs.get("kind") or before.get("kind")) == "apartment":
                obs.facts.pop("plot_m2", None)  # у квартиры агентства пишут так общую площадь, а не участок
            same_origin_changed = self._store_facts(listing_id, obs, at, full)
            if detail and row and row["detail_at"] == REREAD:
                same_origin_changed.clear()
            after = self._effective(listing_id)
            self._diff(listing_id, at, before, after, same_origin_changed, is_new=row is None)
            self.db.execute(
                """UPDATE listing SET url=?, current=?, last_seen=?, status='active', status_reason=NULL,
                   status_at=CASE WHEN status='active' THEN status_at ELSE ? END, missing_scans=0,
                   next_check_at=NULL, segment=COALESCE(?, segment),
                   detail_at=CASE WHEN ? THEN ? ELSE detail_at END,
                   detail_attempts=CASE WHEN ? THEN 0 ELSE detail_attempts END WHERE id=?""",
                (
                    obs.url,
                    json.dumps(after, ensure_ascii=False, sort_keys=True),
                    at,
                    at,
                    segment.id if segment else None,
                    detail,
                    at,
                    detail,
                    listing_id,
                ),
            )
        return listing_id

    def gone(self, listing_id: int, gone: Gone, at: str) -> None:
        """Источник подтвердил снятие. Если объявление пропало из каталога раньше, датой считаем день пропажи."""
        with tx(self.db):
            row = self.db.execute(
                "SELECT status, status_at FROM listing WHERE id=?", (listing_id,)
            ).fetchone()
            if row["status"] == "removed":
                return
            if row["status"] == "missing":
                at = row["status_at"]
            self.db.execute(
                """UPDATE listing SET status='removed', status_reason=?, status_at=?, next_check_at=NULL
                   WHERE id=?""",
                (gone.reason, at, listing_id),
            )
            self._event(listing_id, at, "removed", new=gone.reason)
            self.count.removed += 1

    def unconfirmed(self, listing_id: int, at: str, reason: str) -> None:
        """Из каталога пропало, а карточку проверить не удалось. Это ещё не снятие."""
        with tx(self.db):
            row = self.db.execute("SELECT status FROM listing WHERE id=?", (listing_id,)).fetchone()
            if row["status"] == "active":
                self.db.execute(
                    "UPDATE listing SET status='missing', status_reason=?, status_at=? WHERE id=?",
                    (reason, at, listing_id),
                )
                self._event(listing_id, at, "missing", new=reason)
                self.count.missing += 1
            # Чем дольше карточка не отвечает, тем реже спрашиваем: 20 часов, 40, 80 … до десяти дней.
            misses = self.db.execute(
                "SELECT missing_scans FROM listing WHERE id=?", (listing_id,)
            ).fetchone()[0]
            self.db.execute(
                "UPDATE listing SET missing_scans=missing_scans+1, next_check_at=? WHERE id=?",
                (_later(at, hours=min(20 * 2 ** min(misses, 5), 240)), listing_id),
            )

    def still_live(self, listing_id: int, at: str) -> None:
        """Карточка жива, но в каталоге её нет: проверяем реже, чтобы не тратить лимит каждый день."""
        with tx(self.db):
            self.db.execute(
                "UPDATE listing SET next_check_at=?, missing_scans=missing_scans+1 WHERE id=?",
                (_later(at, hours=72), listing_id),
            )

    # -- внутреннее --------------------------------------------------------------

    def _insert(self, obs: Observation, at: str) -> int:
        cursor = self.db.execute(
            "INSERT INTO listing(source, key, url, status_at, first_seen, last_seen) VALUES (?,?,?,?,?,?)",
            (obs.source, obs.key, obs.url, at, at, at),
        )
        assert cursor.lastrowid
        self._event(cursor.lastrowid, at, "new")
        return cursor.lastrowid

    def _fill(self, listing_id: int, obs: Observation, known: dict[str, Any], at: str) -> None:
        """Наблюдение старше последнего (группу читаем заново): дополняет пустые поля, историю не трогает."""
        obs.facts = {name: facts for name, facts in obs.facts.items() if name not in known}
        self._store_facts(listing_id, obs, at, ())
        current = json.dumps(self._effective(listing_id), ensure_ascii=False, sort_keys=True)
        self.db.execute("UPDATE listing SET current=? WHERE id=?", (current, listing_id))

    def _store_facts(self, listing_id: int, obs: Observation, at: str, full: Collection[Origin]) -> set[str]:
        """Поля, где тот же источник поля теперь говорит другое."""
        known = {
            (r["field"], r["origin"]): r["value"]
            for r in self.db.execute(
                "SELECT field, origin, value FROM listing_fact WHERE listing_id=?", (listing_id,)
            )
        }
        changed = set()
        present = {(name, fact.origin) for name, facts in obs.facts.items() for fact in facts}
        self.db.executemany(
            "DELETE FROM listing_fact WHERE listing_id=? AND field=? AND origin=?",
            [
                (listing_id, name, origin)
                for name, origin in known
                if origin in full and (name, origin) not in present
            ],
        )
        for name, facts in obs.facts.items():
            for fact in facts:
                if name == "kind" and fact.origin == "list" and (name, fact.origin) in known:
                    continue  # часть домов каталог показывает и среди квартир: вид из каталога берём один раз
                value = json.dumps(fact.value, ensure_ascii=False)
                previous = known.get((name, fact.origin))
                if previous == value:
                    continue
                if previous is not None:
                    changed.add(name)
                self.db.execute(
                    """INSERT INTO listing_fact VALUES (?,?,?,?,?,?,?) ON CONFLICT(listing_id, field, origin)
                       DO UPDATE SET value=excluded.value, raw=excluded.raw, last_at=excluded.last_at""",
                    (listing_id, name, fact.origin, value, fact.raw, at, at),
                )
            if name in FRESHEST:
                best = max(facts, key=lambda f: ORIGIN_RANK[f.origin])
                self.db.execute(
                    "DELETE FROM listing_fact WHERE listing_id=? AND field=? AND origin<>?",
                    (listing_id, name, best.origin),
                )
        return changed

    def _effective(self, listing_id: int) -> dict[str, Any]:
        best: dict[str, tuple[int, Any]] = {}
        for row in self.db.execute(
            "SELECT field, origin, value FROM listing_fact WHERE listing_id=?", (listing_id,)
        ):
            rank = ORIGIN_RANK[row["origin"]]
            if row["field"] not in best or rank > best[row["field"]][0]:
                best[row["field"]] = (rank, json.loads(row["value"]))
        return {name: value for name, (_, value) in best.items()}

    def _diff(
        self,
        listing_id: int,
        at: str,
        before: dict[str, Any],
        after: dict[str, Any],
        same_origin_changed: set[str],
        *,
        is_new: bool,
    ) -> None:
        old, new = before.get("price_eur"), after.get("price_eur")
        if new is not None and new != old:
            self.db.execute(
                "INSERT OR REPLACE INTO price_point VALUES (?,?,?,?)", (listing_id, at, new, after.get("vat"))
            )
            if old is not None:
                self._event(listing_id, at, "price_down" if new < old else "price_up", "price_eur", old, new)
                self.count.price += 1
        if is_new:
            return
        for name in TRACKED:
            a, b = before.get(name), after.get(name)
            if a is not None and b is not None and a != b and name in same_origin_changed:
                self._event(listing_id, at, "changed", name, a, b)
                self.count.changed += 1

    def _event(
        self, listing_id: int, at: str, kind: str, field: str | None = None, old: Any = None, new: Any = None
    ) -> None:
        self.db.execute(
            "INSERT INTO event(listing_id, run_id, at, kind, field, old, new) VALUES (?,?,?,?,?,?,?)",
            (
                listing_id,
                self.run_id,
                at,
                kind,
                field,
                None if old is None else json.dumps(old, ensure_ascii=False),
                None if new is None else json.dumps(new, ensure_ascii=False),
            ),
        )


def _check_place(obs: Observation) -> None:
    """Агентства путают округ в каталоге. Если точка карточки явно в другом месте, верим точке."""
    lat, lng = obs.get("lat"), obs.get("lng")
    if lat is None or lng is None:
        return
    district = geo.true_district(obs.get("district"), lat, lng)
    if district and district != obs.get("district"):
        obs.facts["district"] = [Fact(value=district, raw=f"точка {lat:.4f}, {lng:.4f}", origin="structured")]


def _later(at: str, *, hours: int) -> str:
    return (datetime.fromisoformat(at) + timedelta(hours=hours)).isoformat(timespec="seconds")
