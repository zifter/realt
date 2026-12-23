"""Лента «Рекомендации»: что посмотреть в каждом городе. Личных условий нет, сайт публичный.

Чистая функция: одни и те же объекты, оценки и время дают одну и ту же ленту. Балл каждого варианта складывается из
трёх частей, затем действуют пределы разнообразия. Правила словами — rules(), их показывает сайт.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from realt import geo
from realt.analytics.items import Item, moment
from realt.analytics.market import DROP_DAYS
from realt.analytics.picks import IMPORTANT, price_points, questions
from realt.analytics.stats import MIN_N
from realt.analytics.value import same_offer

Group = Literal["below", "new", "dropped"]
SIZES: dict[Group, int] = {"below": 12, "new": 8, "dropped": 8}
CHECKED_DAYS = 3  # дольше не подтверждали — могли уже продать
NEW_DAYS = 7
TOO_CHEAP = 30  # дешевле похожих больше чем на столько процентов: чаще ошибка или скрытая причина
MIN_DROP = 1.0  # снижение на доли процента — не повод
WEIGHTS = {"price": 70, "full": 15, "area": 15}
NO_COMFORT = 40.0
PER_SPOT = 2
SPOT_M = 150
PER_AREA = 3  # в одной группе
SAME_SIZE = 0.3
# Доли мест, если есть из чего выбрать: вторичке и домам — не меньше, одному продавцу — не больше.
RESALE, HOUSES, SELLER = 3, 6, 3


@dataclass(frozen=True)
class Choice:
    item: Item
    score: float
    why: str
    ask: tuple[str, ...]


@dataclass(frozen=True)
class City:
    district: str
    checked: int  # из скольких вариантов выбирали
    held: dict[str, int]  # выглядели дешевле похожих, но в ленту не взяты: почему и сколько
    groups: tuple[tuple[Group, tuple[Choice, ...]], ...]


def build(
    items: Iterable[Item],
    market: Iterable[Item],
    valuations: Mapping[int, Mapping[str, Any]],
    comfort: Mapping[str, float | None],
    now: datetime,
) -> list[City]:
    """items — что можно показать, market — всё, что сейчас продаётся: с ним сверяем цену."""
    pool = [i for i in items if i.status == "active" and i.price_eur]
    around: dict[tuple[Any, ...], list[Item]] = defaultdict(list)
    for item in market:
        if item.full_ppm2:
            around[_class(item)].append(item)
    return [
        _city(d, [i for i in pool if i.district == d], around, valuations, comfort, now)
        for d in ("paphos", "limassol")
    ]


def _city(
    district: str,
    items: Sequence[Item],
    around: Mapping[tuple[Any, ...], Sequence[Item]],
    valuations: Mapping[int, Mapping[str, Any]],
    comfort: Mapping[str, float | None],
    now: datetime,
) -> City:
    fresh = [i for i in items if moment(i.last_seen) >= now - timedelta(days=CHECKED_DAYS)]
    below = [i for i in items if _verdict(valuations, i) == "below"]
    known = {i.id for i in fresh}
    held = {
        "stale": sum(i.id not in known for i in below),
        "cheap": sum(i.id in known and _too_cheap(valuations[i.id]) for i in below),
        "unsure": sum(
            i.id in known and not _too_cheap(valuations[i.id]) and not _sure(i, valuations[i.id])
            for i in below
        ),
    }
    # Без оценки цену сравнить не с чем, а «дороже похожих» советовать незачем.
    able = [
        i for i in fresh if _verdict(valuations, i) in ("below", "near") and not _too_cheap(valuations[i.id])
    ]
    suits: dict[Group, Callable[[Item], bool]] = {
        "below": lambda i: (
            _verdict(valuations, i) == "below"
            and _sure(i, valuations[i.id])
            and in_cheap_third(i, around.get(_class(i), ()))
        ),
        "new": lambda i: _is_new(i, now),
        "dropped": lambda i: _fall(i, now) >= MIN_DROP,
    }
    taken: list[Choice] = []
    groups: list[tuple[Group, tuple[Choice, ...]]] = []
    for group, size in SIZES.items():
        found = [
            Choice(
                item,
                score(item, valuations[item.id], comfort),
                why(item, valuations[item.id], group, comfort, now),
                tuple(questions(item, valuations[item.id])),
            )
            for item in able
            if suits[group](item)
        ]
        chosen = diverse(sorted(found, key=lambda c: (-c.score, c.item.id)), size, taken)
        taken += chosen
        if chosen:
            groups.append((group, tuple(chosen)))
    return City(district, len(items), held, tuple(groups))


def _class(item: Item) -> tuple[Any, ...]:
    return item.area_id, item.kind, item.new_build


def in_cheap_third(item: Item, around: Iterable[Item]) -> bool:
    """Проверка без модели: дёшево ли это рядом с таким же жильём района. Мало такого жилья — не мешаем."""
    if not item.full_ppm2 or not item.covered_m2:
        return False
    size = item.covered_m2
    near = [
        i.full_ppm2 or 0 for i in around if i.id != item.id and abs((i.covered_m2 or 0) / size - 1) <= SAME_SIZE
    ]
    return len(near) < MIN_N or sum(p < item.full_ppm2 for p in near) * 3 <= len(near)


def _verdict(valuations: Mapping[int, Mapping[str, Any]], item: Item) -> str:
    found = valuations.get(item.id)
    return str(found["verdict"]) if found else "insufficient"


def _sure(item: Item, valuation: Mapping[str, Any]) -> bool:
    """Можно ли назвать цену выгодной. Вторичка без года бывает дешевле просто потому, что старая."""
    aged = item.year_built is not None or item.new_build is not False
    return aged and valuation["confidence"] in ("high", "medium")


def _too_cheap(valuation: Mapping[str, Any]) -> bool:
    return valuation["diff_pct"] is not None and valuation["diff_pct"] < -TOO_CHEAP


def _is_new(item: Item, now: datetime) -> bool:
    return item.listed_at is not None and moment(item.listed_at) >= now - timedelta(days=NEW_DAYS)


def _fall(item: Item, now: datetime) -> float:
    """На сколько процентов подешевело за последние DROP_DAYS дней."""
    if not item.price_from or not item.price_eur or not item.price_changed_at:
        return 0.0
    if moment(item.price_changed_at) < now - timedelta(days=DROP_DAYS):
        return 0.0
    return max((1 - item.price_eur / item.price_from) * 100, 0.0)


def score(item: Item, valuation: Mapping[str, Any], comfort: Mapping[str, float | None]) -> float:
    """Главное — цена против похожих с поправкой на уверенность, затем полнота данных и удобство района."""
    area = comfort.get(item.area_id or "")
    price = price_points(valuation)
    parts = {
        "price": price if _sure(item, valuation) else min(price, 50.0),  # неточное сравнение — не выгода
        "full": 100.0 * sum(getattr(item, name) is not None for name in IMPORTANT) / len(IMPORTANT),
        "area": NO_COMFORT if area is None else area,
    }
    return round(sum(parts[name] * weight for name, weight in WEIGHTS.items()) / sum(WEIGHTS.values()), 1)


def diverse(ranked: Sequence[Choice], size: int, taken: Sequence[Choice] = ()) -> list[Choice]:
    """Лучшие по порядку, но разные.

    Сначала лучшие дома и лучшая вторичка занимают оставленные им места, остальное идёт подряд. Пределы на место и
    район действуют всегда, предел на продавца уступает, когда выбирать больше не из чего.
    """
    chosen: list[Choice] = []
    steps: tuple[tuple[Callable[[Item], bool], int, bool], ...] = (
        (_house, size // HOUSES, True),
        (_resale, size // RESALE, True),
        (lambda _: True, size, True),
        (lambda _: True, size, False),
    )
    for wanted, seats, sellers in steps:
        for choice in ranked:
            if len(chosen) == size or sum(wanted(c.item) for c in chosen) >= seats:
                break
            item, near = choice.item, [c.item for c in (*taken, *chosen)]
            if (
                not wanted(item)
                or choice in chosen
                or any(same_offer(item, other) for other in near)
                or sum(same_spot(item, other) for other in near) >= PER_SPOT
                or sum(c.item.area_id == item.area_id for c in chosen) >= PER_AREA
                or (sellers and sum(_seller(c.item) == _seller(item) for c in chosen) >= size // SELLER)
            ):
                continue
            chosen.append(choice)
    return sorted(chosen, key=lambda c: (-c.score, c.item.id))


def _seller(item: Item) -> str:
    return item.seller or item.sources[0]


def _resale(item: Item) -> bool:
    return item.new_build is False


def _house(item: Item) -> bool:
    return item.kind == "house"


def same_spot(a: Item, b: Item) -> bool:
    """Один дом или комплекс. У кого своей точки нет, тот стоит в центре района: разделить таких нечем."""
    if a.area_id != b.area_id and (a.area_id is None or b.area_id is None):
        return False
    here, there = _own_point(a), _own_point(b)
    if here is None or there is None:
        return here is there and a.area_id == b.area_id
    return geo.distance(*here, *there) <= SPOT_M


def _own_point(item: Item) -> tuple[float, float] | None:
    area = geo.areas().get(item.area_id or "")
    if item.lat is None or item.lng is None or (area and area.center == (item.lat, item.lng)):
        return None
    return item.lat, item.lng


def why(
    item: Item,
    valuation: Mapping[str, Any],
    group: Group,
    comfort: Mapping[str, float | None],
    now: datetime,
) -> str:
    """Одна строка «почему здесь». Повод группы — первым, затем всё, что ещё говорит за этот вариант."""
    fall = _fall(item, now)
    n, diff = valuation["n"], abs(valuation["diff_pct"] or 0)
    if not _sure(item, valuation):
        price = "сравнение цены неточное"
    elif valuation["verdict"] == "below":
        price = f"на {diff:.0f} % дешевле {n} похожих"
    else:
        price = f"цена как у {n} похожих"
    news = "новое" if _is_new(item, now) else None
    drop = f"подешевело на {fall:.0f} %" if fall >= MIN_DROP else None
    first = {"below": [price, drop, news], "new": [news, price, drop], "dropped": [drop, price, news]}[group]
    level = comfort.get(item.area_id or "")
    more = [
        "титул есть" if item.title_deed else None,
        f"удобный район: {level:.0f} из 100" if level is not None and level >= 70 else None,
    ]
    text = ", ".join([fact for fact in (*first, *more) if fact][:4])
    return text[0].upper() + text[1:]


def rules() -> list[str]:
    """Правила словами. Числа берутся из кода, чтобы текст не отстал."""
    return [
        f"Берём варианты, которые источник подтвердил за последние {CHECKED_DAYS} дня. Снятые и давно не "
        "проверенные не показываем.",
        "Цену каждого сравниваем с похожими. Дороже похожих не советуем. Если сравнить не с чем, вариант тоже "
        "не попадает в ленту.",
        "«Дешевле похожих» — только если сравнение надёжное. Когда оно неточное, выгодой это не называем. Вторичное "
        "жильё без года постройки тоже: оно может быть дешевле просто из-за возраста.",
        "Проверяем и по-простому: цена м² должна быть в дешёвой трети среди такого же жилья близкой площади в том же "
        "районе.",
        f"Дешевле похожих больше чем на {TOO_CHEAP} % — чаще ошибка в объявлении или скрытая причина. Такие в ленту "
        "не берём, но в общем списке они есть.",
        f"«Новые» появились за последние {NEW_DAYS} дней. То, что висело до начала наблюдений, новым не считаем. "
        f"«Подешевели» — цена снизилась за последние {DROP_DAYS} дней хотя бы на {MIN_DROP:.0f} %.",
        f"Порядок — по баллу: {WEIGHTS['price']} % — цена против похожих с поправкой на надёжность, "
        f"{WEIGHTS['full']} % — сколько известно о жилье, {WEIGHTS['area']} % — удобство района. В первой группе до "
        f"{SIZES['below']} вариантов, в остальных до {SIZES['new']}.",
        f"Не больше {PER_SPOT} вариантов из одного дома или комплекса и не больше {PER_AREA} из одного района в "
        "группе. Если есть из чего выбрать, треть мест оставляем вторичному жилью, шестую часть — домам, а одному "
        "продавцу отдаём не больше трети.",
        "Каждый вариант стоит в ленте один раз, в первой подходящей группе. Одинаковые предложения не повторяем.",
        "Отбирает программа по этим правилам. Рекламы и личных предпочтений в них нет.",
    ]
