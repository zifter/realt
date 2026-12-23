"""НДС при покупке жилья: полная цена и возможная льгота. Правила и источники — docs/methodology.md, раздел «НДС».

Ставки и пределы проверены 23 декабря 2026 года. Меняются они законом, поэтому живут только здесь: сайт получает их
в выгрузке, а не повторяет у себя.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

STANDARD_PCT = 19
REDUCED_PCT = 5
# Льгота на единственное основное жильё: 5 % с первых 130 м² и первых 350 тыс. €, остальное по обычной ставке.
REDUCED_M2, REDUCED_EUR = 130, 350_000
# Больше любого из этих пределов — обычная ставка на всю сумму.
LIMIT_M2, LIMIT_EUR = 190, 475_000
CHECKED_ON = "2026-12-23"
SOURCE_URL = "https://www.gov.cy/mof-tax/documents/f-p-a-kai-akiniti-idioktisia/"

# Пометка из другого объявления того же жилья годится, если его цена отличается не больше чем на столько.
SAME_PRICE = 1.02

WhyNot = Literal["no_area", "over_area", "over_price"]


@dataclass(frozen=True)
class Reduced:
    """Цена с возможной льготой. Имеет ли на неё право покупатель, мы не знаем."""

    eur: int | None
    why_not: WhyNot | None = None


def full(price: int, vat: str | None) -> int:
    """Полная цена. Прибавляем обычную ставку, только если сказано, что НДС сверху; неизвестное не достраиваем."""
    return int(price * (100 + STANDARD_PCT) / 100 + 0.5) if vat == "extra" else price


def reduced(price: int, vat: str | None, area: float | None) -> Reduced | None:
    """Цена, если покупателю положена льгота. None — вопроса нет: НДС не сверху.

    Закон считает площадь по коэффициенту застройки, а у нас крытая площадь из объявления, поэтому сумма примерная.
    Льготная часть берётся пропорционально: 130 м² из 160 — это 130/160 цены в пределах 350 тыс. €.
    """
    if vat != "extra":
        return None
    if price > LIMIT_EUR:
        return Reduced(None, "over_price")
    if area is None:
        return Reduced(None, "no_area")
    if area > LIMIT_M2:
        return Reduced(None, "over_area")
    eased = min(price, REDUCED_EUR) * min(1.0, REDUCED_M2 / area)
    return Reduced(int(price + (eased * REDUCED_PCT + (price - eased) * STANDARD_PCT) / 100 + 0.5))


def agree(price: int, own: str | None, others: list[tuple[int, str]]) -> str | None:
    """Пометка НДС именно к этой цене. others — цены и пометки других объявлений того же жилья.

    Чужая пометка подходит, если говорит о той же сумме: 300 000 € «+ НДС» не относится к 357 000 € в другом
    объявлении, там налог, скорее всего, уже внутри. Источники спорят об одной сумме — берём «сверху»: занизить
    полную цену хуже, чем завысить.
    """
    marks = [own] if own else []
    for other, mark in others:
        if (
            mark == "none"
            or (mark == "extra" and price <= other * SAME_PRICE)
            or (mark == "included" and price * SAME_PRICE >= other)
        ):
            marks.append(mark)
    return "extra" if "extra" in marks else marks[0] if marks else None
