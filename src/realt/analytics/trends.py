"""Собственная история рынка. Рост медианы и рост цен — разные вещи, поэтому считаем их раздельно.

* median_ppm2 — медиана по всем объявлениям, живым в этот день: меняется и от цен, и от состава выборки;
* matched_index — цепной индекс по одним и тем же объявлениям: состав на него не влияет;
* mix_effect_pct — разница между ними: вклад смены состава (новые источники, новые районы, снятые объекты).

Ряд — непрерывная цепочка сравнимых недель. Если выборка резко выросла, сжалась или почти не пересекается с прошлой
неделей, старые точки отбрасываем и копим историю заново: сравнивать их с новыми нельзя.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any

from realt.analytics.items import Item, Track
from realt.analytics.stats import median
from realt.analytics.value import PLAUSIBLE_PPM2
from realt.sources.base import CORE

DISTRICTS = ("paphos", "limassol")
NEED_DAYS = 90
MIN_POINT = 20  # меньше объявлений в точке — медиану не показываем
STEP = 7
JUMP = 3  # во столько раз изменилась выборка за неделю — это уже другая выборка


def series(items: Sequence[Item], now: datetime, since: date | None = None) -> list[dict[str, Any]]:
    """since — день, с которого набор источников не менялся: точки до него с нынешними несравнимы."""
    today = now.date()
    tracks = [t for i in items for t in i.tracks]
    first = min((date.fromisoformat(t.first_seen[:10]) for t in tracks), default=today)
    first = max(first, since) if since else first
    days = [today - timedelta(days=k) for k in range(0, (today - first).days + 1, STEP)][::-1]
    book = [
        (day, {t.listing_id: price for t in tracks if (price := price_on(t, day)) is not None})
        for day in days
    ]
    result = []
    for district in DISTRICTS:
        for kind in (None, "apartment", "house"):
            part = [i for i in items if i.district == district and kind in (None, i.kind)]
            sizes = {t.listing_id: i.covered_m2 for i in part for t in i.tracks}
            result.append({"district": district, "kind": kind} | _series(sizes, book, today))
    return result


def price_on(track: Track, day: date) -> int | None:
    """Цена объявления в конце дня. До первой встречи её не знаем, после последней — тоже.

    Живое объявление обходим не каждый день, поэтому его цена остаётся в силе ещё неделю.
    """
    stamp = day.isoformat()
    end = date.fromisoformat(track.last_seen[:10]) + timedelta(days=STEP if track.status == "active" else 0)
    if stamp < track.first_seen[:10] or day > end:
        return None
    place = bisect_right([at[:10] for at, _ in track.prices], stamp)
    return track.prices[place - 1][1] if place else None


def _series(
    sizes: Mapping[int, float | None], book: Sequence[tuple[date, Mapping[int, int]]], today: date
) -> dict[str, Any]:
    points: list[dict[str, Any]] = []
    before: dict[int, int] = {}
    level = base = 0.0
    low, high = PLAUSIBLE_PPM2
    for day, known in book:
        # Диапазон проверяем по цене того дня: иначе подешевевшее попадало бы в выборку, а подорожавшее выпадало.
        prices = {k: known[k] for k in sizes if k in known and CORE[0] <= known[k] <= CORE[1]}
        sized = [p / size for k, p in prices.items() if (size := sizes[k]) and low <= p / size <= high]
        middle = median(sized) if len(sized) >= MIN_POINT else None
        if middle is None:
            points, before = [], {}
            continue
        same = [math.log(known[k] / p) for k, p in before.items() if k in known]
        if len(same) >= MIN_POINT and len(before) / JUMP <= len(prices) <= len(before) * JUMP:
            # Среднее, а не медиана: цены меняются редко, и медиана изменений почти всегда ноль.
            level *= math.exp(sum(same) / len(same))
        else:
            points, level, base = [], 100.0, middle
        points.append({
            "day": day.isoformat(), "n": len(prices), "median_ppm2": round(middle),
            "matched_index": round(level, 2), "mix_effect_pct": round((middle / base / (level / 100) - 1) * 100, 1),
        })  # fmt: skip
        before = prices
    have = (today - date.fromisoformat(points[0]["day"])).days if points else 0
    return {
        "status": "ok" if have >= NEED_DAYS else "insufficient",
        "need_days": NEED_DAYS,
        "have_days": have,
        "points": points,
    }
