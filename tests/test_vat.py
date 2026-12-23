"""НДС: полная цена, возможная льгота и пометка именно к показанной цене. Числа придуманы."""

from __future__ import annotations

import pytest

from realt import vat
from realt.vat import Reduced


@pytest.mark.parametrize(
    ("mark", "expected"),
    [
        ("extra", 357_000),  # сверху: 300 000 × 1,19
        ("included", 300_000),
        ("none", 300_000),
        (None, 300_000),  # не сказано — ничего не прибавляем
    ],
)
def test_full_price(mark: str | None, expected: int) -> None:
    assert vat.full(300_000, mark) == expected


def test_full_price_is_whole_euros() -> None:
    assert vat.full(215_950, "extra") == 256_981  # 256 980,5
    assert isinstance(vat.full(215_955, "extra"), int)


@pytest.mark.parametrize(
    ("price", "area", "expected"),
    [
        (300_000, 85.0, Reduced(315_000)),  # целиком под льготой
        (400_000, 100.0, Reduced(427_000)),  # 350 000 × 1,05 + 50 000 × 1,19
        (300_000, 160.0, Reduced(322_875)),  # льготная часть 130/160
        (400_000, 160.0, Reduced(436_188)),  # оба предела сразу: 350 000 × 130/160 по 5 %, остальное по 19 %
        (475_000, 190.0, Reduced(531_724)),  # ровно на границе льгота ещё есть
        (475_001, 100.0, Reduced(None, "over_price")),
        (300_000, 190.5, Reduced(None, "over_area")),
        (300_000, None, Reduced(None, "no_area")),
        (480_000, None, Reduced(None, "over_price")),  # площадь уже не важна
    ],
)
def test_reduced_price_follows_the_limits(price: int, area: float | None, expected: Reduced) -> None:
    assert vat.reduced(price, "extra", area) == expected


@pytest.mark.parametrize("mark", ["included", "none", None])
def test_reduced_price_is_not_guessed_without_tax_on_top(mark: str | None) -> None:
    assert vat.reduced(300_000, mark, 85) is None


@pytest.mark.parametrize("area", [40.0, 130.0, 131.0, 189.0])
def test_reduced_price_stays_between_listed_and_full(area: float) -> None:
    eased = vat.reduced(420_000, "extra", area)
    assert eased and eased.eur and 420_000 < eased.eur < vat.full(420_000, "extra")


@pytest.mark.parametrize(
    ("own", "others", "expected"),
    [
        ("included", [], "included"),
        (None, [(300_000, "extra")], "extra"),  # та же сумма
        (None, [(305_000, "extra")], "extra"),  # здесь чуть дешевле — налога внутри точно нет
        (
            None,
            [(252_000, "extra")],
            None,
        ),  # 300 000 — это 252 000 с налогом, прибавлять его второй раз нельзя
        ("included", [(252_000, "extra")], "included"),
        (None, [(300_000, "included")], "included"),
        (None, [(357_000, "included")], None),  # у нас меньше: налога внутри, может быть, нет
        (None, [(320_000, "none")], "none"),
        ("included", [(300_000, "extra")], "extra"),  # спор об одной сумме: занизить полную цену хуже
        (None, [], None),
    ],
)
def test_mark_belongs_to_the_shown_price(
    own: str | None, others: list[tuple[int, str]], expected: str | None
) -> None:
    assert vat.agree(300_000, own, others) == expected
