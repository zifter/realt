"""Срезы рынка: диапазоны, медианы, срок экспозиции, снижения и доля стройки.

Все числа — о ценах предложения в целевом диапазоне сбора. Диапазон обрезан поиском, поэтому медиана цены
говорит о выборе в этом бюджете, а не обо всём рынке округа.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any

from realt.analytics.items import Item, Track, moment
from realt.analytics.stats import MIN_N, median, spread
from realt.analytics.value import PLAUSIBLE_PPM2

AGES = ("new_build", "y0_5", "y6_15", "y16_30", "y31_plus", "unknown")
MIN_DROPS = 20  # меньше отслеженных объектов — долю снижений не считаем
MAX_REFRESHED = 0.2  # доля объявлений с автоматически обновлённой датой, при которой срок ещё можно считать
MIN_KNOWN = 0.5  # состояние известно реже — доля новостроек не показательна


def age_group(item: Item, year: int) -> str:
    if item.new_build or (item.year_built is not None and item.year_built > year):
        return "new_build"
    if item.year_built is None:
        return "unknown"
    age = year - item.year_built
    return "y0_5" if age <= 5 else "y6_15" if age <= 15 else "y16_30" if age <= 30 else "y31_plus"


Key = tuple[str, str | None, str | None, int | None, str | None]


def rows(items: Iterable[Item], now: datetime) -> list[dict[str, Any]]:
    """Все непустые срезы контракта: округ и район, с типом, спальнями и возрастом."""
    live: dict[Key, list[Item]] = defaultdict(list)
    past: dict[Key, list[Item]] = defaultdict(list)
    for item in items:
        if not item.in_range:
            continue
        for key in keys(item, now.year):
            (past if item.status == "removed" else live)[key].append(item)
    order = sorted(
        live, key=lambda k: (k[0], k[1] or "", k[2] or "", -1 if k[3] is None else k[3], k[4] or "")
    )
    return [_row(key, live[key], past.get(key, []), now) for key in order]


def keys(item: Item, year: int) -> list[Key]:
    d, a, k, b = item.district, item.area_id, item.kind, item.bedrooms
    found: list[Key] = [(d, None, None, None, None)]
    if k is not None:
        found += [(d, None, k, None, None), (d, None, k, None, age_group(item, year))]
        if b is not None:
            found.append((d, None, k, b, None))
    if a is not None:
        found.append((d, a, None, None, None))
        if k is not None:
            found.append((d, a, k, None, None))
            if b is not None:
                found.append((d, a, k, b, None))
    return found


def _row(key: Key, live: Sequence[Item], past: Sequence[Item], now: datetime) -> dict[str, Any]:
    enough = len(live) >= MIN_N
    low, high = PLAUSIBLE_PPM2
    return {
        "district": key[0],
        "area_id": key[1],
        "kind": key[2],
        "bedrooms": key[3],
        "age": key[4],
        "n": len(live),
        "status": "ok" if enough else "insufficient",
        "reason": None if enough else f"Объявлений {len(live)}, для медианы нужно хотя бы {MIN_N}.",
        "price": spread(i.price_eur for i in live if i.price_eur),
        "ppm2": spread(i.ppm2 for i in live if i.ppm2 and low <= i.ppm2 <= high),
        "covered_m2": spread(i.covered_m2 for i in live if i.covered_m2),
        "exposure": exposure([*live, *past], now),
        "drops": drops([*live, *past]),
    }


def exposure(items: Sequence[Item], now: datetime) -> dict[str, Any]:
    """Сколько дней объявления на рынке. Неизвестное начало не заменяем датой первого обхода."""
    ours = [i for i in items if i.listed_at]
    theirs = [i for i in items if i.published_at]
    if sum(i.refreshed for i in items) > MAX_REFRESHED * (len(theirs) + sum(i.refreshed for i in items)):
        theirs = []  # остались бы в основном забытые объявления, и срок вышел бы завышенным
    # Своя дата точнее, но пока её почти нет: берём то, чего больше, и не смешиваем две основы.
    chosen, basis = (ours, "first_seen") if len(ours) >= len(theirs) else (theirs, "published")
    days = []
    for item in chosen:
        start = item.listed_at if basis == "first_seen" else item.published_at
        end = moment(item.ended_at) if item.ended_at else now
        days.append(max((end - moment(start or "")).days, 0))
    if not days:
        return {"n": 0, "median_days": None, "basis": None, "censored": None}
    middle = median(days) if len(days) >= MIN_N else None
    return {
        "n": len(days),
        "median_days": None if middle is None else round(middle),
        "basis": basis,
        "censored": round(sum(i.ended_at is None for i in chosen) / len(chosen), 3),
    }


def change(track: Track) -> float | None:
    """Во сколько раз изменилась цена одного объявления за время наблюдения. None — видели один день."""
    return track.prices[-1][1] / track.prices[0][1] if track.watched else None


def drops(items: Sequence[Item]) -> dict[str, Any]:
    """Доля объектов, где цена объявления стала ниже, чем при первом наблюдении."""
    tracked, falls = 0, []
    for item in items:
        moves = [m for t in item.tracks if (m := change(t)) is not None]
        if moves:
            tracked += 1
            if min(moves) < 1:
                falls.append((min(moves) - 1) * 100)
    middle = median(falls) if len(falls) >= MIN_N else None
    return {
        "n": len(falls),
        "tracked": tracked,
        "share": round(len(falls) / tracked, 3) if tracked >= MIN_DROPS else None,
        "median_pct": None if middle is None else round(middle, 1),
    }


def construction(items: Iterable[Item], year: int) -> dict[str, Any]:
    """Стройка по объявлениям. Год сдачи в будущем считаем стройкой, даже если состояние не названо."""
    count = dict.fromkeys(("new", "under_construction", "off_plan", "resale"), 0)
    n = 0
    for item in items:
        if item.status == "removed" or not item.in_range:
            continue
        n += 1
        state = item.condition
        if state is None and item.year_built is not None and item.year_built > year:
            state = "under_construction"
        if state is not None:
            count[state] += 1
    known = sum(count.values())
    enough = known >= MIN_N and known >= n * MIN_KNOWN
    return {
        "n": n,
        "known": known,
        **count,
        "share_new_build": round((known - count["resale"]) / known, 3) if enough else None,
        "status": "ok" if enough else "insufficient",
    }
