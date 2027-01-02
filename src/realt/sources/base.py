"""Общий вид адаптера источника."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from realt.http import Client, FetchError
from realt.model import District, Gone, Kind, ListPage, Observation, Origin, Segment, SourceMeta
from realt.sources import text
from realt.sources.place import add_place

CORE = (200_000, 450_000)
# Соседние цены нужны только для честного сравнения: без них дорогие районы выглядят дешевле.
CONTEXT = ((120_000, 199_999), (450_001, 700_000))
DISTRICTS: tuple[District, ...] = ("paphos", "limassol")
KINDS: tuple[Kind, ...] = ("apartment", "house")


class ParseError(FetchError):
    """Страница загрузилась, но выглядит не так, как ожидалось. Это не снятие с продажи."""


class Source(ABC):
    meta: SourceMeta
    hosts: frozenset[str]
    server: str = ""  # общие серверы нескольких сайтов: такие обходим по очереди; пусто — сервер свой
    interval: float = 2.0
    detail_budget: int = 200

    districts: tuple[District | None, ...] = DISTRICTS
    # Меньше промежутка между запусками: опоздавший вечерний обход не должен отменять утренний.
    core_hours = 6
    with_context = True

    def segments(self) -> list[Segment]:
        """Целевые цены — каждый прогон, соседние — раз в неделю."""
        bands = [(CORE, self.core_hours)] + (
            [(band, 6 * 24) for band in CONTEXT] if self.with_context else []
        )
        return [
            self._segment(district, kind, *band, every_hours=hours)
            for band, hours in bands
            for district in self.districts
            for kind in KINDS
        ]

    @staticmethod
    def _segment(
        district: District | None, kind: Kind | None, low: int, high: int, every_hours: int
    ) -> Segment:
        return Segment(
            id=f"{district or 'all'}/{kind or 'all'}/{low}-{high}",
            district=district,
            kind=kind,
            price_min=low,
            price_max=high,
            every_hours=every_hours,
        )

    @abstractmethod
    def scan(self, client: Client, segment: Segment) -> Iterator[ListPage]:
        """Страницы сегмента по порядку. Первая страница сообщает total или pages."""

    @abstractmethod
    def detail(self, client: Client, key: str, url: str) -> Observation | Gone:
        """Карточка объекта либо явный ответ источника, что её больше нет."""


def json_ld(html: str) -> list[dict[str, Any]]:
    """Все объекты JSON-LD страницы, развёрнутые из @graph."""
    result: list[dict[str, Any]] = []
    for node in text.soup(html).css('script[type="application/ld+json"]'):
        try:
            data = json.loads(node.text(), strict=False)
        except ValueError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict):
                graph = item.get("@graph")
                result.extend(
                    x for x in (graph if isinstance(graph, list) else [item]) if isinstance(x, dict)
                )
    return result


def describe(obs: Observation, title: str, body: str, origin: Origin = "text") -> None:
    """Поля, которые источник не вынес отдельно, — из заголовка и описания, с фрагментом-доказательством."""
    kind = obs.get("kind")
    scope = f"{title}\n{body}"
    due = text.completion(scope, datetime.now(UTC).date())
    built = text.year_built(scope) or (text.Hit(due.year, due.raw) if due and due.year else None)
    for name, hit in (
        ("subtype", text.subtype(title, kind)),
        ("bedrooms", text.bedrooms(title) or (text.studio(body) if obs.get("bedrooms") is None else None)),
        ("vat", text.vat(scope)),
        ("condition", text.condition(scope, due=due)),
        ("title_deed", text.title_deed(scope)),
        ("year_built", built),
    ):
        if hit:
            obs.add(name, hit.value, hit.raw, origin)
    if kind == "apartment" and (storey := text.floor(body)):
        obs.add("floor", storey.value, storey.raw, origin)
    if size := text.veranda(body):
        obs.add("veranda_m2", *size, origin)
    add_place(obs, title, body, origin)


def first_int(pattern: str, value: str) -> int | None:
    match = re.search(pattern, value)
    return int(match.group(1).replace(",", "")) if match else None
