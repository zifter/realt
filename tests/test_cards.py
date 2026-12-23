from __future__ import annotations

import io

import pytest
from PIL import Image

from realt import cards


def view(photo: bytes | None = None, **over: str) -> cards.CardView:
    base = {
        "badge": "Новый вариант", "tone": "new", "counter": "5 января · 1 из 3", "price": cards.money(310_000),
        "facts": "Квартира · 2 спальни · 85 м²", "place": "Тала, Пафос · место примерное", "why": "Дешевле похожих",
        "footer": "Проверено 5 января",
    }  # fmt: skip
    return cards.CardView(
        **(base | over),
        old_price=None,
        price_note=None,
        stats=(("3 647 €", "за м²"),),
        clarify=None,
        photo=photo,
    )


def jpeg(width: int, height: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), "red").save(out, "JPEG")
    return out.getvalue()


@pytest.mark.parametrize("photo", [None, b"broken", jpeg(80, 60), jpeg(1200, 800)])
def test_card_is_complete_with_any_photo(photo: bytes | None) -> None:
    image = Image.open(io.BytesIO(cards.render(view(photo))))
    assert image.width == cards.WIDTH
    assert 600 < image.height < 2000


def test_long_text_is_cut_with_ellipsis() -> None:
    font = cards._font(38, 500)
    lines = cards.wrap("очень длинное объяснение " * 30, font, 900, 3)
    assert len(lines) == 3
    assert lines[-1].endswith("…")
    assert all(font.getlength(x) <= 900 for x in lines)
    assert cards.wrap("коротко", font, 900, 3) == ["коротко"]
