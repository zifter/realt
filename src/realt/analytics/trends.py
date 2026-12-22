"""Собственная история рынка. Рост медианы и рост цен — разные вещи, поэтому считаем их раздельно.

* median_ppm2 — медиана по всем объявлениям, живым в этот день: меняется и от цен, и от состава выборки;
* matched_index — цепной индекс по одним и тем же объявлениям: состав на него не влияет;
* mix_effect_pct — разница между ними: вклад смены состава (новые источники, новые районы, снятые объекты).
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any

from realt.analytics.items import Item, Track
from realt.analytics.stats import median
from realt.analytics.value import PLAUSIBLE_PPM2

NEED_DAYS = 90
MIN_POINT = 20  # меньше объявлений в точке — медиану не показываем
STEP = 7


def series(items: Sequence[Item], now: datetime) -> list[dict[str, Any]]:
    result = []
    for district in ("paphos", "limassol"):
        for kind in (None, "apartment", "house"):
            part = [i for i in items if i.district == district and kind in (None, i.kind) and i.in_range]
            result.append({"district": district, "kind": kind} | _series(part, now.date()))
    return result


def price_on(track: Track, day: date) -> int | None:
    """Цена объявления в конце дня. До первой и после последней встречи её не знаем."""
    stamp = day.isoformat()
    if not track.first_seen[:10] <= stamp <= track.last_seen[:10]:
        return None
    place = bisect_right([at[:10] for at, _ in track.prices], stamp)
    return track.prices[place - 1][1] if place else None


def _series(items: Sequence[Item], today: date) -> dict[str, Any]:
    tracks = [(t, i.covered_m2) for i in items for t in i.tracks]
    first = min((t.first_seen[:10] for t, _ in tracks), default=None)
    start = date.fromisoformat(first) if first else today
    have = (today - start).days
    days = sorted({today - timedelta(days=k) for k in range(0, have + 1, STEP)}) if tracks else []
    points = []
    level: float | None = 100.0
    before: dict[int, int] = {}
    base: float | None = None
    low, high = PLAUSIBLE_PPM2
    for day in days:
        prices = {t.listing_id: p for t, _ in tracks if (p := price_on(t, day)) is not None}
        sized = [
            prices[t.listing_id] / size
            for t, size in tracks
            if t.listing_id in prices and size and low <= prices[t.listing_id] / size <= high
        ]
        middle = median(sized) if len(sized) >= MIN_POINT else None
        same = [math.log(price / before[k]) for k, price in prices.items() if k in before]
        if before:
            # Среднее, а не медиана: цены меняются редко, и медиана изменений почти всегда ноль.
            level = level * math.exp(sum(same) / len(same)) if level and len(same) >= MIN_POINT else None
        mix = None
        if middle is not None and level is not None:
            if base is None:
                base = middle / level
            mix = round((middle / level / base - 1) * 100, 1)
        points.append({
            "day": day.isoformat(), "n": len(prices),
            "median_ppm2": None if middle is None else round(middle),
            "matched_index": None if level is None else round(level, 2),
            "mix_effect_pct": mix,
        })  # fmt: skip
        before = prices
    solid = sum(p["median_ppm2"] is not None and p["matched_index"] is not None for p in points)
    enough = have >= NEED_DAYS and solid >= NEED_DAYS // STEP
    return {
        "status": "ok" if enough else "insufficient",
        "need_days": NEED_DAYS,
        "have_days": have,
        "points": points,
    }
