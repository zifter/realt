"""Лента «Рекомендации»: что посмотреть в каждом городе. Личных условий нет, сайт публичный.

Чистая функция: одни и те же объекты, оценки и время дают одну и ту же ленту. Балл каждого варианта складывается из
трёх частей, затем действуют пределы разнообразия. Правила словами — rules(), их показывает сайт.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from realt import geo
from realt.analytics.items import Item, moment
from realt.analytics.market import DROP_DAYS
from realt.analytics.picks import IMPORTANT, price_points, questions
from realt.analytics.stats import MIN_N
from realt.analytics.value import offer_key, other_walls, same_offer
from realt.vat import STANDARD_PCT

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
# «Такое же рядом»: столько же спален, близкие площадь и возраст, цена м² та же или ниже. Просторнее за те же
# деньги — тоже довод, что цена обычная.
TWINS, TWIN_SIZE, TWIN_AGE, TWIN_PRICE = 2, 0.1, 7, 1.02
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


Around = Mapping[tuple[Any, ...], Sequence[Item]]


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
        City(d, tuple(_slices([i for i in pool if i.district == d], around, valuations, comfort, now)))
        for d in ("paphos", "limassol")
    ]


def _slices(
    items: Sequence[Item],
    around: Around,
    valuations: Mapping[int, Mapping[str, Any]],
    comfort: Mapping[str, float | None],
    now: datetime,
) -> Iterator[Slice]:
    fresh = [i for i in items if moment(i.last_seen) >= now - timedelta(days=CHECKED_DAYS)]
    known = {i.id for i in fresh}
    held: dict[str, list[Item]] = {"stale": [], "cheap": [], "unsure": [], "usual": []}
    bargains = set()
    for item in items:
        if _verdict(valuations, item) == "below":
            reason = _held(item, valuations[item.id], item.id in known, around)
            if reason:
                held[reason].append(item)
            else:
                bargains.add(item.id)
    # Без оценки цену сравнить не с чем, а «дороже похожих» советовать незачем.
    able = [
        i for i in fresh if _verdict(valuations, i) in ("below", "near") and not _too_cheap(valuations[i.id])
    ]
    suits: dict[Group, Callable[[Item], bool]] = {
        "below": lambda i: i.id in bargains,
        "new": lambda i: _is_new(i, now),
        "dropped": lambda i: _fall(i, now) >= MIN_DROP,
    }
    found: dict[Group, list[Choice]] = {}
    for group, suit in suits.items():
        choices = [
            Choice(
                item,
                score(item, valuations[item.id], comfort, bargain=item.id in bargains),
                why(item, valuations[item.id], group, comfort, now, bargain=item.id in bargains),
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


def _held(item: Item, valuation: Mapping[str, Any], checked: bool, around: Around) -> str | None:
    """Почему дешёвый с виду вариант выгодным не называем. None — называем."""
    if not checked:
        return "stale"
    if _too_cheap(valuation):
        return "cheap"
    near = around.get(_class(item), ())
    if not _sure(item, valuation) or half_elsewhere(item, near):
        return "unsure"
    return "usual" if usual_here(item, near) else None


def half_elsewhere(item: Item, around: Iterable[Item]) -> bool:
    """Дом назван отдельным, а такой же рядом — половиной: сравнивали, возможно, не с тем."""
    size = item.covered_m2
    if item.attached is not False or not size:
        return False
    return any(
        i.attached
        and i.bedrooms == item.bedrooms
        and abs((i.covered_m2 or 0) / size - 1) <= 0.01
        and abs((i.price_eur or 0) / (item.price_eur or 1) - 1) <= 0.1
        for i in around
    )


def _class(item: Item) -> tuple[Any, ...]:
    return item.area_id, item.kind, item.new_build


def _beds(item: Item) -> int | None:
    """Число спален для выбора на сайте: студия идёт к одной спальне, больше четырёх — к четырём."""
    return None if item.bedrooms is None else min(max(item.bedrooms, BEDS[0]), BEDS[-1])


def usual_here(item: Item, around: Iterable[Item]) -> bool:
    """Обычная ли это цена для района. Проверка без модели, по самим предложениям.

    Модель сравнивает с поправками и может назвать выгодной цену, по которой рядом продают ещё несколько таких же
    квартир. Поэтому смотрим на них прямо: сколько стоят так же или дешевле и в дешёвой ли трети эта цена.
    """
    mine = _ppm2(item)
    if not mine or not item.covered_m2:
        return True
    size = item.covered_m2
    # Одинаковые квартиры одного проекта — одно предложение, а свои двойники сами себе не конкуренты.
    # «Вилла» не доказывает, что дом отдельный, поэтому её сверяем и с половинами домов.
    offers = {
        offer_key(i): i
        for i in around
        if i.id != item.id and ("villa" in (i.subtype, item.subtype) or not other_walls(i, item))
    }
    offers.pop(offer_key(item), None)
    near = [i for i in offers.values() if abs((i.covered_m2 or 0) / size - 1) <= SAME_SIZE]
    if len(near) >= MIN_N and sum(_ppm2(i) < mine for i in near) * 3 > len(near):
        return True
    alike = same = 0
    for other in near:
        ratio = (other.covered_m2 or 0) / size
        aged = item.new_build or not item.year_built or not other.year_built
        if other.bedrooms != item.bedrooms or ratio < 1 - TWIN_SIZE:
            continue
        if not aged and abs((other.year_built or 0) - (item.year_built or 0)) > TWIN_AGE:
            continue
        alike += 1
        # Близкую площадь сверяем по цене м², заметно большую — по цене целиком.
        same += _ppm2(other) * (ratio if ratio > 1 + TWIN_SIZE else 1) <= mine * TWIN_PRICE
    return same >= TWINS or same * 2 >= alike >= 2


def _ppm2(item: Item) -> float:
    """Полная цена м². Новостройка молчит о налоге или пишет «включён» — считаем, что он добавится: так и есть."""
    if (item.vat_likely or item.vat_doubtful) and item.ppm2:
        return item.ppm2 * (100 + STANDARD_PCT) / 100
    return item.full_ppm2 or 0.0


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


def score(
    item: Item, valuation: Mapping[str, Any], comfort: Mapping[str, float | None], *, bargain: bool
) -> float:
    """Главное — цена против похожих с поправкой на уверенность, затем полнота данных и удобство района."""
    area = comfort.get(item.area_id or "")
    price = price_points(valuation)
    parts = {
        "price": price if bargain else min(price, 50.0),  # не доказано, что выгодно, — баллов за это нет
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
    *,
    bargain: bool,
) -> str:
    """Одна строка «почему здесь». Повод группы — первым, затем всё, что ещё говорит за этот вариант."""
    fall = _fall(item, now)
    n, diff = valuation["n"], abs(valuation["diff_pct"] or 0)
    if not _sure(item, valuation):
        price = "сравнение цены неточное"
    elif valuation["verdict"] == "below":
        price = (
            f"на {diff:.0f} % дешевле {n} похожих"
            if bargain
            else f"похожие дороже на {diff:.0f} %, но рядом есть такое же за те же деньги"
        )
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
        "Сравниваем полные цены, с НДС. Дороже похожих не советуем. Если сравнить не с чем, вариант тоже не "
        "попадает в ленту. Половину дома с отдельными домами не сравниваем. Если "
        "такой же дом рядом назван половиной, сравнение считаем неточным.",
        "«Дешевле похожих» — только если сравнение надёжное. Когда оно неточное, выгодой это не называем. Вторичное "
        "жильё без года постройки тоже: оно может быть дешевле просто из-за возраста.",
        "Если в заголовке назван другой район, чем в поле адреса, сравниваем с обоими. Выводы разошлись — сравнение "
        "неточное.",
        f"Если в районе есть хотя бы {TWINS} таких же или более просторных предложения за те же деньги, это "
        "обычная цена, а не выгода. Такие же — столько же спален, близкие возраст и площадь. Ещё цена м² должна "
        "быть в дешёвой трети среди жилья похожей площади.",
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
