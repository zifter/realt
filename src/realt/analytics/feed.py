"""Лента «Рекомендации»: что посмотреть в каждом городе. Личных условий нет, сайт публичный.

Чистая функция: одни и те же объекты, оценки и время дают одну и ту же ленту. Балл каждого варианта складывается из
трёх частей, затем действуют пределы разнообразия. Правила словами — rules(), их показывает сайт.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from realt import geo
from realt.analytics.items import Item, moment
from realt.analytics.market import DROP_DAYS
from realt.analytics.picks import IMPORTANT, cheaper, price_points, questions
from realt.analytics.value import USUAL, same_offer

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
BEDS = (1, 2, 3, 4)
# Доли мест, если есть из чего выбрать: вторичке и домам — не меньше трети, одному продавцу — не больше трети,
# одинаковым по виду и спальням — не больше половины.
RESALE, HOUSES, SELLER, ALIKE = 3, 3, 3, 2


@dataclass(frozen=True)
class Choice:
    item: Item
    score: float
    why: str
    ask: tuple[str, ...]


@dataclass(frozen=True)
class Slice:
    """Лента для одного выбора на сайте. None — любой вид или любое число спален."""

    kind: str | None
    beds: int | None
    checked: int  # из скольких вариантов выбирали
    held: dict[str, int]  # выглядели дешевле похожих, но в ленту не взяты: почему и сколько
    groups: tuple[tuple[Group, tuple[Choice, ...]], ...]


@dataclass(frozen=True)
class City:
    district: str
    slices: tuple[Slice, ...]


def build(
    items: Iterable[Item],
    valuations: Mapping[int, Mapping[str, Any]],
    comfort: Mapping[str, float | None],
    now: datetime,
) -> list[City]:
    pool = [i for i in items if i.status == "active" and i.price_eur]
    return [
        City(d, tuple(_slices([i for i in pool if i.district == d], valuations, comfort, now)))
        for d in ("paphos", "limassol")
    ]


def _slices(
    items: Sequence[Item],
    valuations: Mapping[int, Mapping[str, Any]],
    comfort: Mapping[str, float | None],
    now: datetime,
) -> Iterator[Slice]:
    fresh = [i for i in items if moment(i.last_seen) >= now - timedelta(days=CHECKED_DAYS)]
    known = {i.id for i in fresh}
    held: dict[str, list[Item]] = {"stale": [], "cheap": [], "unsure": [], "usual": []}
    for item in items:
        if reason := _held(valuations.get(item.id), item.id in known):
            held[reason].append(item)
    # Без оценки цену сравнить не с чем, а «дороже похожих» советовать незачем.
    able = [
        i for i in fresh if _verdict(valuations, i) in ("below", "near") and not _too_cheap(valuations[i.id])
    ]
    suits: dict[Group, Callable[[Item], bool]] = {
        "below": lambda i: bargain(valuations[i.id]),
        "new": lambda i: _is_new(i, now),
        "dropped": lambda i: _fall(i, now) >= MIN_DROP,
    }
    found: dict[Group, list[Choice]] = {}
    for group, suit in suits.items():
        choices = [
            Choice(
                item,
                score(item, valuations[item.id], comfort),
                why(item, valuations[item.id], group, comfort, now),
                ask(item, valuations[item.id]),
            )
            for item in able
            if suit(item)
        ]
        found[group] = sorted(choices, key=lambda c: (-c.score, c.item.id))
    for kind in (None, "apartment", "house"):
        for beds in (None, *BEDS):

            def fits(item: Item, kind: str | None = kind, beds: int | None = beds) -> bool:
                return kind in (None, item.kind) and beds in (None, _beds(item))

            taken: list[Choice] = []
            groups: list[tuple[Group, tuple[Choice, ...]]] = []
            for group, size in SIZES.items():
                chosen = diverse([c for c in found[group] if fits(c.item)], size, taken)
                taken += chosen
                if chosen:
                    groups.append((group, tuple(chosen)))
            counts = {reason: sum(map(fits, those)) for reason, those in held.items()}
            yield Slice(kind, beds, sum(map(fits, items)), counts, tuple(groups))


def _held(valuation: Mapping[str, Any] | None, checked: bool) -> str | None:
    """Почему дешёвый с виду вариант выгодным не называем. None — называем или он и не выглядит дешёвым."""
    if valuation is None:
        return None
    if "usual_price" in valuation["warnings"]:
        return "usual"
    if valuation["verdict"] != "below" or (checked and bargain(valuation)):
        return None
    return "stale" if not checked else "cheap" if _too_cheap(valuation) else "unsure"


def bargain(valuation: Mapping[str, Any]) -> bool:
    """Можно ли назвать цену выгодной. Решает оценка, та же, что в карточке объекта; своих поправок у ленты нет."""
    return valuation["verdict"] == "below" and _sure(valuation) and not _too_cheap(valuation)


def _beds(item: Item) -> int | None:
    """Число спален для выбора на сайте: студия идёт к одной спальне, больше четырёх — к четырём."""
    return None if item.bedrooms is None else min(max(item.bedrooms, BEDS[0]), BEDS[-1])


def _verdict(valuations: Mapping[int, Mapping[str, Any]], item: Item) -> str:
    found = valuations.get(item.id)
    return str(found["verdict"]) if found else "insufficient"


def _sure(valuation: Mapping[str, Any]) -> bool:
    return valuation["confidence"] in ("high", "medium")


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
        "price": price
        if bargain(valuation)
        else min(price, 50.0),  # не доказано, что выгодно, — баллов за это нет
        "full": 100.0 * sum(getattr(item, name) is not None for name in IMPORTANT) / len(IMPORTANT),
        "area": NO_COMFORT if area is None else area,
    }
    return round(sum(parts[name] * weight for name, weight in WEIGHTS.items()) / sum(WEIGHTS.values()), 1)


def ask(item: Item, valuation: Mapping[str, Any]) -> tuple[str, ...]:
    """Что уточнить у продавца."""
    more = []
    if item.kind == "house" and (
        item.attached is None or (item.attached and item.subtype in ("detached", "villa"))
    ):
        more.append("отдельный ли это дом")
    if item.area_id and item.named_areas:
        names = geo.areas()
        more.append(
            "какой это район: " + " или ".join(names[a].name for a in (item.area_id, *item.named_areas))
        )
    return (*questions(item, valuation), *more)


def diverse(ranked: Sequence[Choice], size: int, taken: Sequence[Choice] = ()) -> list[Choice]:
    """Лучшие по порядку, но разные.

    Сначала лучшие дома и лучшая вторичка занимают оставленные им места, остальное идёт подряд. Пределы на место и
    район действуют всегда. Пределы на продавца и на одинаковые по виду и спальням уступают, когда выбирать больше
    не из чего.
    """
    chosen: list[Choice] = []
    steps: tuple[tuple[Callable[[Item], bool], int, bool, bool], ...] = (
        (_house, size // HOUSES, True, True),
        (_resale, size // RESALE, True, True),
        (lambda _: True, size, True, True),
        (lambda _: True, size, False, True),
        (lambda _: True, size, False, False),
    )
    for wanted, seats, sellers, alike in steps:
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
                or (alike and sum(_look(c.item) == _look(item) for c in chosen) >= size // ALIKE)
            ):
                continue
            chosen.append(choice)
    return sorted(chosen, key=lambda c: (-c.score, c.item.id))


def _look(item: Item) -> tuple[str | None, int | None]:
    return item.kind, _beds(item)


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
    n = valuation["n"]
    if not _sure(valuation):
        price = "сравнение цены неточное"
    elif valuation["verdict"] == "below":
        price = cheaper(item, valuation)
    elif "usual_price" in valuation["warnings"]:
        price = "цена обычная для района"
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
        "Сравниваем полные цены, с НДС. Если о налоге не сказано, а жильё новое или может быть новым, «дешевле "
        "похожих» пишем, только когда цена ниже и с налогом.",
        "Дороже похожих не советуем. Если сравнить не с чем, вариант тоже не попадает в ленту. Половину дома с "
        "отдельными домами не сравниваем. Если "
        "такой же дом рядом назван половиной, сравнение считаем неточным.",
        "«Дешевле похожих» — только если сравнение надёжное. Когда оно неточное, выгодой это не называем. Вторичное "
        "жильё без года постройки тоже: оно может быть дешевле просто из-за возраста.",
        "Если в заголовке назван другой район, чем в поле адреса, сравниваем с обоими. Выводы разошлись — сравнение "
        "неточное.",
        f"Вывод о цене тот же, что в карточке объекта. Если почти за те же деньги рядом продают хотя бы каждое "
        f"{round(1 / USUAL[0])}-е такое же или более просторное жильё, это обычная цена, а не выгода.",
        f"Дешевле похожих больше чем на {TOO_CHEAP} % — чаще ошибка в объявлении или скрытая причина. Такие в ленту "
        "не берём, но в общем списке они есть.",
        f"«Новые» появились за последние {NEW_DAYS} дней. То, что висело до начала наблюдений, новым не считаем. "
        f"«Подешевели» — цена снизилась за последние {DROP_DAYS} дней хотя бы на {MIN_DROP:.0f} %.",
        f"Порядок — по баллу: {WEIGHTS['price']} % — цена против похожих с поправкой на надёжность, "
        f"{WEIGHTS['full']} % — сколько известно о жилье, {WEIGHTS['area']} % — удобство района. В первой группе до "
        f"{SIZES['below']} вариантов, в остальных до {SIZES['new']}.",
        f"Не больше {PER_SPOT} вариантов из одного дома или комплекса и не больше {PER_AREA} из одного района в "
        "группе. Если есть из чего выбрать, треть мест оставляем домам и треть вторичному жилью, одному продавцу "
        "отдаём не больше трети, а жильё одного вида с одинаковым числом спален занимает не больше половины.",
        "Вид жилья и число спален меняют сам отбор: места считаются заново внутри выбранного.",
        "Каждый вариант стоит в ленте один раз, в первой подходящей группе. Одинаковые предложения не повторяем.",
        "Отбирает программа по этим правилам. Рекламы и личных предпочтений в них нет.",
    ]
