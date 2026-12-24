"""Аналитика: из базы (только чтение) — готовые файлы контракта выгрузки и отбор для карточек.

    from realt.analytics import analyse, load_criteria, pick_top
    a = analyse(db, now)
    a.market, a.areas, a.heat, a.trends, a.official, a.method   # содержимое одноимённых файлов
    a.valuations[id], a.brief(id), a.places(id)         # части карточки объекта
    pick_top(a, shown, criteria, since)                 # до трёх карточек дня
    a.feed(items)                                       # лента «Рекомендации» из показанных объектов

Одинаковые база и now дают одинаковый результат.
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property
from importlib import resources
from typing import Any

from realt import geo
from realt.analytics import feed, heat, market, method, picks, quality, trends, value
from realt.analytics.items import Item, load
from realt.analytics.picks import Criteria, Pick, Shown, load_criteria
from realt.sources.registry import CHANGE

__all__ = ["Analysis", "Criteria", "Item", "Pick", "Shown", "analyse", "load_criteria", "pick_top"]


@dataclass(frozen=True)
class Analysis:
    items: dict[int, Item]
    now: datetime
    site: Mapping[int, dict[str, Any]] = field(default_factory=dict)  # оценки, которые показывает сайт

    @cached_property
    def on_sale(self) -> list[Item]:
        """Объекты, которые сейчас на рынке: из них состоят медианы, похожие и отбор карточек."""
        return [i for i in self.items.values() if i.on_sale(self.now)]

    @cached_property
    def _errors(self) -> list[value.Miss]:
        return value.holdout(self.on_sale, self.now.year)

    @cached_property
    def valuations(self) -> dict[int, dict[str, Any]]:
        """Оценка каждого объекта на рынке, в том числе не для публикации. У показанных на сайте — та же, что там."""
        return self._own | {i: v for i, v in self.site.items() if i in self._own}

    @cached_property
    def _own(self) -> dict[int, dict[str, Any]]:
        return value.value_all(self.on_sale, self.now.year, self._errors)

    @cached_property
    def disputed(self) -> frozenset[int]:
        """Объекты, о которых по всем известным фактам вывод другой, чем на сайте."""
        return frozenset(i for i, v in self.valuations.items() if v["verdict"] != self._own[i]["verdict"])

    def brief(self, ident: int) -> dict[str, Any]:
        full = self.valuations[ident]
        return {name: full[name] for name in ("verdict", "confidence", "diff_pct", "n")}

    def places(self, ident: int) -> list[dict[str, Any]]:
        """Что рядом. Считаем от точки, которую показывает сайт: от точной по расстояниям нашли бы дом."""
        place = self.items[ident].place
        return quality.places(place.lat, place.lng) if place else []

    @cached_property
    def market(self) -> dict[str, Any]:
        change = (
            {"day": CHANGE.day.isoformat(), "text": CHANGE.text} if self.now.date() >= CHANGE.day else None
        )
        return {"rows": market.rows(self.items.values(), self.now), "change": change}

    @cached_property
    def areas(self) -> dict[str, Any]:
        inside: dict[str, list[Item]] = defaultdict(list)
        for item in self.on_sale:
            if item.area_id:
                inside[item.area_id].append(item)
        return {
            "areas": [
                {
                    "id": a.id,
                    "district": a.district,
                    "name": a.name,
                    "zone": a.zone,
                    "center": list(a.center) if a.center else None,
                    "construction": market.construction(inside.get(a.id, ()), self.now.year),
                    "quality": quality.quality(a.center),
                }
                for a in geo.areas().values()
            ],
            "quality_weights": dict(quality.WEIGHTS),
        }

    @cached_property
    def heat(self) -> dict[str, Any]:
        return heat.build(self.on_sale, self.now.year)

    @cached_property
    def comfort(self) -> dict[str, float | None]:
        return {a["id"]: a["quality"]["score"] for a in self.areas["areas"]}

    def feed(self, items: Iterable[Item]) -> list[feed.City]:
        return feed.build(items, self.valuations, self.comfort, self.now)

    @cached_property
    def trends(self) -> dict[str, Any]:
        since = CHANGE.day if self.now.date() >= CHANGE.day else None
        return {"series": trends.series(list(self.items.values()), self.now, since)}

    @cached_property
    def official(self) -> dict[str, Any]:
        text = resources.files("realt.analytics").joinpath("official.json").read_text("utf-8")
        data: dict[str, Any] = json.loads(text)
        return data

    @cached_property
    def method(self) -> dict[str, Any]:
        live = [i for i in self.on_sale if i.in_range]
        return {
            "version": method.VERSION,
            "notes": method.notes(sum(not i.public for i in live), len(live)),
            "model_check": value.check(self._errors),
        }


def analyse(db: sqlite3.Connection, now: datetime, public: Collection[str] | None = None) -> Analysis:
    """Прочитать базу один раз; дорогие части считаются при первом обращении."""
    return Analysis({item.id: item for item in load(db, public)}, now)


def pick_top(
    analysis: Analysis, shown: Mapping[int, Shown], criteria: Criteria, since: datetime, limit: int = 3
) -> list[Pick]:
    """До limit карточек из новых, подешевевших и вернувшихся после since. Спорные не берём: сайт сказал бы другое."""
    return picks.select(
        [i for i in analysis.on_sale if i.id not in analysis.disputed],
        analysis.valuations,
        analysis.comfort,
        shown,
        criteria,
        since,
        analysis.now,
        limit,
    )
