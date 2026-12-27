"""Топ для ежедневных карточек: чистая функция от объектов, оценок, уже показанного и личных критериев.

Берём только новые, подешевевшие и вернувшиеся с прошлого раза. Балл складывается из пяти видимых частей.
Слабым вариантом до трёх не добираем: лучше одна карточка или ни одной. Отправкой занимается не этот модуль.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from realt import geo
from realt.analytics.items import Item, moment
from realt.analytics.value import MIN_GAP, same_offer

Reason = Literal["new", "price_down", "returned"]
CROWD = 4  # столько таких же за те же деньги рядом — и выгода весит вдвое меньше
TRUST = {"high": 1.0, "medium": 0.8, "low": 0.5}
IMPORTANT = ("price_eur", "covered_m2", "bedrooms", "area_id", "year_built", "condition", "vat", "title_deed")


class Weights(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    price: float = Field(40, ge=0)
    area: float = Field(15, ge=0)
    fit: float = Field(25, ge=0)
    fresh: float = Field(10, ge=0)
    full: float = Field(10, ge=0)


class Criteria(BaseModel):
    """Личные условия. Настоящий файл лежит вне репозитория; неизвестное поле объекта условие не нарушает."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    price_min: int = 0
    price_max: int = 10_000_000
    districts: tuple[Literal["paphos", "limassol"], ...] = ("paphos", "limassol")
    kinds: tuple[Literal["apartment", "house"], ...] = ("apartment", "house")
    bedrooms: tuple[int, ...] = ()  # допустимо; пусто — любое число
    bedrooms_best: tuple[int, ...] = ()
    year_min: int | None = None  # старше не показываем
    year_best: int | None = None
    conditions: tuple[Literal["new", "resale", "under_construction", "off_plan"], ...] = ()
    areas_best: tuple[str, ...] = ()
    areas_skip: tuple[str, ...] = ()
    min_score: float = Field(55, ge=0, le=100)
    repeat_drop_pct: float = Field(3, gt=0)
    repeat_drop_eur: int = Field(10_000, gt=0)
    weights: Weights = Weights()


@dataclass(frozen=True)
class Shown:
    """Последний показ объекта: из digest_shown."""

    at: str
    price_eur: int | None


@dataclass(frozen=True)
class Pick:
    object_id: int
    reason: Reason
    score: float
    parts: dict[str, float]
    price_eur: int  # из объявления
    full_eur: int  # с НДС, если он сверху
    old_price_eur: int | None
    why: str
    clarify: tuple[str, ...]


def load_criteria(path: Path) -> Criteria:
    with path.open("rb") as handle:
        return Criteria.model_validate(tomllib.load(handle))


def select(
    items: Sequence[Item],
    valuations: Mapping[int, Mapping[str, Any]],
    comfort: Mapping[str, float | None],
    shown: Mapping[int, Shown],
    criteria: Criteria,
    since: datetime,
    now: datetime,
    limit: int = 3,
) -> list[Pick]:
    """Не больше limit лучших. Порядок определён полностью: балл, затем номер объекта."""
    # То же предложение под новым номером — не новый вариант: объявление повторили, а склейке не хватило доказательств.
    known = [i for i in items if i.id in shown and i.on_sale(now)]
    found: list[tuple[Pick, Item]] = []
    for item in items:
        reason = why_now(item, since)
        valuation = valuations.get(item.id)
        if reason is None or valuation is None or not suits(item, criteria, now.year):
            continue
        if valuation["verdict"] == "above" or valuation["refusal"] == "outlier":
            continue
        if item.id in shown and not worth_repeating(item, shown[item.id], criteria):
            continue
        if item.id not in shown and reason == "new" and any(same_offer(item, other) for other in known):
            continue
        pick = _pick(item, reason, valuation, comfort, criteria)
        if pick.score >= criteria.min_score:
            found.append((pick, item))
    found.sort(key=lambda x: (-x[0].score, x[0].object_id))
    best: list[tuple[Pick, Item]] = []
    for pick, item in found:
        if len(best) < limit and not any(same_offer(item, other) for _, other in best):
            best.append((pick, item))
    return [pick for pick, _ in best]


def why_now(item: Item, since: datetime) -> Reason | None:
    """Повод показать. Объявления первого обхода — не новинки: у них нет listed_at."""
    if item.status != "active" or item.price_eur is None:
        return None
    if (
        item.price_from is not None
        and item.price_changed_at is not None
        and item.price_eur < item.price_from
        and moment(item.price_changed_at) >= since
    ):
        return "price_down"
    if item.returned_at and moment(item.returned_at) >= since:
        return "returned"
    return "new" if item.listed_at and moment(item.listed_at) >= since else None


def suits(item: Item, c: Criteria, year: int) -> bool:
    """Жёсткие условия. Неизвестное не отсекаем: оно попадёт в «уточнить» и снизит балл."""
    price = item.full_eur or 0  # предел — это сколько придётся заплатить, поэтому с НДС
    state = item.condition
    if item.year_built is not None and item.year_built > year and state != "off_plan":
        state = "under_construction"  # «новое» с годом сдачи в будущем ещё не построено
    return (
        c.price_min <= price <= c.price_max
        and item.district in c.districts
        and (item.kind is None or item.kind in c.kinds)
        and (not c.bedrooms or item.bedrooms is None or item.bedrooms in c.bedrooms)
        and (c.year_min is None or item.year_built is None or item.year_built >= c.year_min)
        and (not c.conditions or state is None or state in c.conditions)
        and item.area_id not in c.areas_skip
    )


def worth_repeating(item: Item, last: Shown, c: Criteria) -> bool:
    if item.returned_at and moment(item.returned_at) > moment(last.at):
        return True
    if last.price_eur is None or item.price_eur is None:
        return False
    drop = last.price_eur - item.price_eur
    return drop >= c.repeat_drop_eur or drop >= last.price_eur * c.repeat_drop_pct / 100


def _pick(
    item: Item,
    reason: Reason,
    valuation: Mapping[str, Any],
    comfort: Mapping[str, float | None],
    c: Criteria,
) -> Pick:
    assert item.price_eur is not None
    old = item.price_from if reason == "price_down" else None
    fall = (1 - item.price_eur / old) * 100 if old else 0.0
    parts = {
        "price": price_points(valuation),
        "area": _area(item, comfort, c),
        "fit": _fit(item, c),
        "fresh": {"new": 100.0, "returned": 50.0, "price_down": min(60 + 4 * fall, 100.0)}[reason],
        "full": 100.0 * sum(getattr(item, name) is not None for name in IMPORTANT) / len(IMPORTANT),
    }
    weights = c.weights.model_dump()
    total = sum(weights.values()) or 1
    score = sum(parts[name] * weights[name] for name in parts) / total
    return Pick(
        object_id=item.id,
        reason=reason,
        score=round(score, 1),
        parts={name: round(value, 1) for name, value in parts.items()},
        price_eur=item.price_eur,
        full_eur=item.full_eur or item.price_eur,
        old_price_eur=old,
        why=_why(item, reason, fall, valuation, c),
        clarify=tuple(questions(item, valuation)),
    )


def price_points(valuation: Mapping[str, Any]) -> float:
    """50 — как у похожих, 100 — на 20 % дешевле. Чем ниже уверенность, тем ближе к 50; без оценки — 35.

    Дешевле больше чем на 30 % — скорее скрытая причина или ошибка в площади, поэтому балл снова падает. Если вывод —
    «как у похожих», большое отличие выгодой не считаем: оно не подтвердилось или меньше обычной ошибки.
    """
    if valuation["diff_pct"] is None:
        return 35.0
    cheaper = -valuation["diff_pct"]
    if valuation["verdict"] == "near":
        cheaper = min(cheaper, 100 * MIN_GAP)
    gain = min(max(cheaper / 20, -1.0), 1.0)
    if cheaper > 30:
        gain = max(1 - (cheaper - 30) / 15, 0.0)
    if gain > 0 and valuation.get("twins"):
        gain *= CROWD / (CROWD + valuation["twins"]["same"])
    return 50.0 + 50.0 * gain * TRUST[valuation["confidence"]]


def _area(item: Item, comfort: Mapping[str, float | None], c: Criteria) -> float:
    if item.area_id is None:
        return 25.0
    if item.area_id in c.areas_best:
        return 100.0
    score = comfort.get(item.area_id)
    return 40.0 if score is None else 0.8 * score


def _fit(item: Item, c: Criteria) -> float:
    marks = []
    if c.bedrooms_best:
        marks.append(40.0 if item.bedrooms is None else 100.0 if item.bedrooms in c.bedrooms_best else 55.0)
    if c.year_best is not None:
        if item.year_built is None:
            marks.append(80.0 if item.new_build else 35.0)
        else:
            floor = c.year_min if c.year_min is not None else c.year_best - 20
            share = (item.year_built - floor) / max(c.year_best - floor, 1)
            marks.append(100.0 * min(max(share, 0.0), 1.0))
    return sum(marks) / len(marks) if marks else 50.0


def _why(item: Item, reason: Reason, fall: float, valuation: Mapping[str, Any], c: Criteria) -> str:
    facts = []
    if reason == "price_down":
        facts.append(f"подешевело на {fall:.0f} %" if fall >= 1 else "немного подешевело")
    elif reason == "returned":
        facts.append("вернулось в продажу")
    diff = valuation["diff_pct"]
    if valuation["verdict"] == "below":
        note = ", но сравнение неточное" if valuation["confidence"] == "low" else ""
        facts.append(cheaper(item, valuation) + note)
    elif "usual_price" in valuation["warnings"]:
        facts.append("цена обычная для района")
    elif diff is not None:
        facts.append(f"цена как у {valuation['n']} похожих")
    if item.area_id in c.areas_best and item.area_id in geo.areas():
        facts.append(f"район «{geo.areas()[item.area_id].name}» из вашего списка")
    if item.bedrooms is not None and item.bedrooms in c.bedrooms_best:
        facts.append(f"спален: {item.bedrooms}")
    if item.year_built and c.year_best and item.year_built >= c.year_best:
        facts.append(f"{item.year_built} год")
    text = ", ".join(facts[:4]) or "подходит под ваши условия"
    return text[0].upper() + text[1:]


def cheaper(item: Item, valuation: Mapping[str, Any]) -> str:
    """Главный довод словами. НДС не назван — говорим, что вывод от него не зависит: иначе его здесь и не было бы."""
    tax = ", даже если НДС добавится" if item.vat_open else ""
    return f"на {abs(valuation['diff_pct']):.0f} % дешевле {valuation['n']} похожих{tax}"


def questions(item: Item, valuation: Mapping[str, Any]) -> list[str]:
    asks = []
    if item.vat is None and item.new_build is not False:  # со вторичного жилья НДС не берут
        asks.append("входит ли НДС в цену")
    elif item.vat_doubtful:
        asks.append("точно ли НДС уже в цене")
    if item.title_deed is None:
        asks.append("есть ли титул")
    elif item.title_deed is False:
        asks.append("когда будет титул: сейчас его нет")
    if item.condition is None:
        asks.append("готово ли жильё")
    elif item.condition in ("under_construction", "off_plan"):
        asks.append("срок сдачи")
    if item.year_built is None:
        asks.append("год постройки")
    if item.covered_m2 is None:
        asks.append("площадь")
    elif item.area_conflict:
        asks.append("какая площадь верная: источники расходятся")
    elif "size_large" in valuation["warnings"]:
        asks.append("какая площадь без веранд")
    if item.area_id is None:
        asks.append("где именно находится")
    if valuation["verdict"] == "below" and valuation["diff_pct"] <= -20:
        asks.append("почему так дёшево")
    return asks
