"""Срезы рынка: диапазоны, медианы, срок экспозиции, снижения и доля стройки.

Все числа — о ценах предложения в целевом диапазоне сбора. Диапазон обрезан поиском, поэтому медиана цены
говорит о выборе в этом бюджете, а не обо всём рынке округа.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta
from typing import Any

from realt.analytics.items import Item, moment
from realt.analytics.stats import MIN_N, median, spread
from realt.analytics.trends import DISTRICTS, price_on
from realt.analytics.value import PLAUSIBLE_PPM2
from realt.sources.base import CORE

AGES = ("new_build", "y0_5", "y6_15", "y16_30", "y31_plus", "unknown")
DROP_DAYS = 30
MIN_DROPS = 20  # меньше отслеженных объектов — долю снижений не считаем
MIN_COHORT = 20  # меньше объявлений с известным появлением — срок не считаем
MIN_SHARED = 0.05  # доля источника среди новых объявлений округа, с которой он годится для сравнения округов
MIN_KNOWN = 0.5  # признак известен реже — доля по нему не показательна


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
    chosen = [i for i in items if i.in_range]
    sources = shared_sources(chosen)
    for item in chosen:
        for key in keys(item, now.year):
            (live if item.on_sale(now) else past)[key].append(item)
    order = sorted(
        live, key=lambda k: (k[0], k[1] or "", k[2] or "", -1 if k[3] is None else k[3], k[4] or "")
    )
    return [_row(key, live[key], past.get(key, []), now, sources) for key in order]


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


def _row(
    key: Key, live: Sequence[Item], past: Sequence[Item], now: datetime, sources: frozenset[str]
) -> dict[str, Any]:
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
        "exposure": exposure([*live, *past], sources),
        "drops": drops([*live, *past], now),
    }


def shared_sources(items: Iterable[Item]) -> frozenset[str]:
    """Сайты, у которых новые объявления есть в обоих округах: только на них сроки округов можно сравнить.

    Сайты по-разному быстро убирают проданное. Telegram не подходит: там объявления не снимают.
    """
    known: Counter[str] = Counter()
    count: Counter[tuple[str, str]] = Counter()
    for item in items:
        if item.listed_at:
            known[item.district] += 1
            count.update((item.district, s) for s in item.sources if not s.startswith("tg_"))
    return frozenset(
        source
        for _, source in count
        if all(count[d, source] and count[d, source] >= MIN_SHARED * known[d] for d in DISTRICTS)
    )


def exposure(items: Iterable[Item], sources: frozenset[str]) -> dict[str, Any]:
    """Через сколько дней снимают половину объявлений: оценка Каплана — Мейера.

    Берём только объявления, появление которых видели сами. Ещё живое — незавершённое наблюдение: известно, что
    срок не меньше прожитого. Так же с пропавшим, которое не удалось проверить: знаем срок до последней встречи.
    Поэтому медиана появляется, только когда половина и правда снята.
    """
    cohort = []
    for item in items:
        if item.listed_at and sources & set(item.sources):
            end = moment(item.ended_at or item.last_seen)
            cohort.append((max((end - moment(item.listed_at)).days, 0), item.ended_at is not None))
    if not cohort:
        return {"n": 0, "median_days": None, "basis": None, "censored": None}
    gone = Counter(days for days, ended in cohort if ended)
    middle, left, removed = None, 1.0, 0
    for days in sorted(gone):
        at_risk = sum(d >= days for d, _ in cohort)
        left *= 1 - gone[days] / at_risk
        removed += gone[days]
        if left <= 0.5:
            # Конец кривой держится на единицах объявлений: такую медиану не показываем.
            middle = days if at_risk >= MIN_N and removed >= MIN_N and len(cohort) >= MIN_COHORT else None
            break
    return {
        "n": len(cohort),
        "median_days": middle,
        "basis": "first_seen",
        "censored": round(sum(not ended for _, ended in cohort) / len(cohort), 3),
    }


def drops(items: Iterable[Item], now: datetime) -> dict[str, Any]:
    """Доля объектов, подешевевших за последние 30 дней. Окно одно для всех: за месяц снижений больше, чем за день."""
    day = now.date() - timedelta(days=DROP_DAYS)
    tracked, live, live_tracked, falls = 0, 0, 0, []
    for item in items:
        moves = [
            t.prices[-1][1] / then
            for t in item.tracks
            if (then := price_on(t, day)) is not None and CORE[0] <= then <= CORE[1]
        ]
        live += item.on_sale(now)
        if moves:
            tracked += 1
            live_tracked += item.on_sale(now)
            if min(moves) < 1:
                falls.append((min(moves) - 1) * 100)
    middle = median(falls) if len(falls) >= MIN_N else None
    # Пока месяц видели лишь малую часть, доля говорит об одном источнике, а не о рынке.
    enough = tracked >= MIN_DROPS and live_tracked >= MIN_KNOWN * live
    return {
        "n": len(falls),
        "tracked": tracked,
        "share": round(len(falls) / tracked, 3) if enough else None,
        "median_pct": None if middle is None or not enough else round(middle, 1),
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
