"""Придуманный рынок для проверок. Ни одного настоящего объявления здесь нет."""

from __future__ import annotations

import math
import random
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from realt.analytics.items import Item, Track

NOW = datetime(2026, 12, 22, 9, tzinfo=UTC)
DAY = "2026-12-22T09:00:00+00:00"
BASE = Item(
    id=1, status="active", sources=("offer",), district="limassol", area_id="germasogeia", zone="suburb",
    kind="apartment", subtype=None, price_eur=300_000, vat="extra", bedrooms=2, covered_m2=80, size_source="offer",
    plot_m2=None, year_built=2026, condition="new", title_deed=None, lat=34.7, lng=33.1, listed_at=None,
    published_at=None, refreshed=False, first_seen="2026-12-01T09:00:00+00:00", last_seen=DAY, ended_at=None,
    price_from=None, price_changed_at=None, returned_at=None, area_conflict=False, public=True,
)  # fmt: skip


def item(ident: int = 1, **changes: Any) -> Item:
    return replace(BASE, id=ident, **changes)


def track(prices: list[tuple[str, int]], first: str, last: str, ident: int = 1) -> Track:
    return Track(ident, "offer", "active", first, last, tuple(prices))


def town(n: int = 240, seed: int = 7, noise: float = 0.05) -> list[Item]:
    """Рынок с известными правилами: м² €4000, в Zakaki на 20 % дешевле, вторичка дешевле на 1 % за год."""
    dice = random.Random(seed)
    result = []
    for ident in range(1, n + 1):
        cheap = ident % 3 == 0
        old = ident % 2 == 0
        size = dice.uniform(55, 125)
        year = dice.randint(1995, 2020) if old else 2026
        level = math.log(4000) - 0.25 * math.log(size / 100) + (math.log(0.8) if cheap else 0)
        level -= 0.01 * (2026 - year)
        price = math.exp(level + dice.gauss(0, noise)) * size
        result.append(
            item(
                ident,
                area_id="zakaki" if cheap else "germasogeia",
                covered_m2=round(size, 1),
                bedrooms=1 if size < 70 else 2 if size < 100 else 3,
                year_built=year,
                condition="resale" if old else "new",
                vat="none" if old else "extra",
                price_eur=int(price),
            )
        )
    return result
