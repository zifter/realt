"""Сообщения придуманы: настоящих текстов и контактов в репозитории нет."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from realt.http import FetchError
from realt.sources import telegram

GROUP = telegram.GROUPS["tg_cyprus_prop"]


def message(text: str) -> dict[str, Any]:
    return {"id": 7, "text": text, "date": "2026-01-05T10:00:00+00:00"}


SALE = """Продаётся квартира в районе Гермасойя, Лимассол
2 спальни, площадь 85 м2, веранда 20 м2
Год постройки: построен 2015 год
Цена 310 000 евро, без НДС
Титул в наличии
Пишите @someone или +357 99 000000"""


def test_sale_message_gives_facts_without_contacts() -> None:
    obs = telegram.parse_message(GROUP, message(SALE))
    assert obs
    assert (obs.get("price_eur"), obs.get("bedrooms"), obs.get("covered_m2")) == (310_000, 2, 85)
    assert (obs.get("district"), obs.get("kind"), obs.get("vat"), obs.get("title_deed")) == (
        "limassol",
        "apartment",
        "none",
        True,
    )
    dump = obs.model_dump_json()
    assert "someone" not in dump and "000000" not in dump and "Пишите" not in dump


@pytest.mark.parametrize(
    "text",
    [
        "Сдаётся квартира в Лимассоле, 2 спальни, 1 500 евро в месяц, рядом с морем",
        "Ищу квартиру в Лимассоле до 300 000 евро, продажа без посредников",
        "Продаётся участок земли в Лимассоле 600 м2, цена 250 000 евро, все коммуникации",
        "SALE Plot with Villa Plans for Sale in Limassol, 900 m², price €260,000 + VAT",
        "Продажа! Квартиры в Лимассоле: 250 000 евро, 300 000 евро и 410 000 евро, пишите",
    ],
)
def test_other_messages_are_ignored(text: str) -> None:
    assert telegram.parse_message(GROUP, message(text)) is None


def test_repost_with_new_price_keeps_identity() -> None:
    first = telegram.parse_message(GROUP, message(SALE))
    second = telegram.parse_message(GROUP, message(SALE.replace("310 000", "295 000")))
    assert first and second
    assert first.key == second.key
    assert second.get("price_eur") == 295_000


def test_template_without_area_is_another_flat_when_price_differs() -> None:
    template = "ПРОДАЖА 2-сп. квартира, комплекс у моря, Гермасойя, Лимассол. €410,000 + НДС. От застройщика"
    first, same, other = (
        telegram.parse_message(GROUP, message(t))
        for t in (template, template, template.replace("410", "385"))
    )
    assert first and same and other
    assert first.key == same.key != other.key


@pytest.mark.parametrize(
    ("tail", "year", "state"),
    [
        ("Завершение строительства - март 2027", 2027, "under_construction"),
        ("Плановая дата завершения — 01.02.2026, под ключ", 2026, "new"),
        ("Сдача в 2028, под ключ", 2028, "under_construction"),
        ("Заселение — октябрь 2025", 2025, None),
    ],
)
def test_future_completion_means_not_ready(tail: str, year: int, state: str | None) -> None:
    obs = telegram.parse_message(
        GROUP, message(f"Продажа, Лимассол, Закаки. Квартира 78 м², €335 000 + НДС. {tail}")
    )
    assert obs and (obs.get("year_built"), obs.get("condition")) == (year, state)


def test_only_reading_of_two_groups_is_possible() -> None:
    for tool, chat in (("send_message", GROUP.chat), ("list_messages", "someone_else")):
        with pytest.raises(PermissionError):
            telegram.call(tool, {"chat_id": chat})


def test_pacing_is_respected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(telegram, "config", lambda _: {"reader_url": "http://reader.test/"})
    answers = iter(
        ["Rate limit exceeded: waiting 5 seconds before repeating", json.dumps({"results": [{"id": 1}]})]
    )

    def handle(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, text="data: " + json.dumps({"result": {"content": [{"text": next(answers)}]}})
        )

    pauses: list[float] = []
    reply = telegram.call(
        "list_messages", {"chat_id": GROUP.chat}, httpx.MockTransport(handle), pauses.append
    )
    assert reply == {"results": [{"id": 1}]}
    assert 10.0 in pauses


def test_feed_after_cursor_is_read_to_the_end(monkeypatch: pytest.MonkeyPatch) -> None:
    """Форма ответа get_messages_after: messages и has_more, у сообщений с одним фото нет текста."""
    asked: list[int] = []

    def answer(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        assert tool == "get_messages_after"
        asked.append(args["after_id"])
        rows = [{"id": args["after_id"] + n, "media": "photo"} for n in (1, 2)]
        return {"chat_type": "supergroup", "has_more": len(asked) < 3, "messages": rows}

    monkeypatch.setattr(telegram, "call", answer)
    rows = telegram.fetch(GROUP, 10)
    assert asked == [10, 12, 14]
    assert [r["id"] for r in rows] == [11, 12, 13, 14, 15, 16]
    assert all(telegram.parse_message(GROUP, r) is None for r in rows)


def test_unknown_answer_is_error_not_silence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(telegram, "call", lambda *_: {"items": []})
    with pytest.raises(FetchError):
        telegram.fetch(GROUP, 10)
    monkeypatch.setattr(telegram, "call", lambda *_: {})  # «сообщений нет»
    assert telegram.fetch(GROUP, 10) == []


@pytest.mark.parametrize(
    ("text", "kind", "beds", "size"),
    [
        ("FOR SALE | 2 Bedrooms apartment, Erimi, Limassol\n€250,000 + VAT\n86.33 m² Internal Area\n12.03 m² Covered Veranda", "apartment", 2, 86.3),
        ("Продажа. Лимассол, Закаки\n€420,000\n2сп квартира\n78м крытых плюс 26м крытые балконы\n2-й этаж", "apartment", 2, 78),
        ("7 - ПРОДАЖА - Лимассол, Закаки\nЦена 415 000 € + НДС, заселение весной, вид на море, премиум отделка, кладовая, крытая парковка, лифт\n• 3 спальни\n• Площадь квартиры 80 м + крытая веранда 14 м\nГотовность дома - весна", "apartment", 3, 80),
        ("Продажа 1-сп апартаменты, Закаки, Лимассол, 64 м², 3 этаж, вид на море, 220 000€", "apartment", 1, 64),
        ("Продаётся дом, Эрими, Лимассол, 3 спальни\nУчасток 450 м2\nКладовая 4.65 m²\nЦена 390 000 евро", "house", 3, None),
    ],
)  # fmt: skip
def test_size_and_kind_in_free_text(text: str, kind: str, beds: int, size: float | None) -> None:
    obs = telegram.parse_message(GROUP, message(text))
    assert obs
    assert (obs.get("kind"), obs.get("bedrooms"), obs.get("covered_m2")) == (kind, beds, size)


@pytest.mark.parametrize(
    ("tail", "kind", "year"),
    [
        ("• 2 спальни\n• 2 этаж\n• новый дом 2026\n• кладовая", "apartment", 2026),
        ("🔑готовность - июнь 2027\nпоследние доступные квартиры\nв доме всего 8 квартир", "apartment", 2027),
        ("дом в 2 этажа, 3 спальни, построен 2015 год", "house", 2015),
        ("дом: 1 этаж - кухня, 2 этаж - 3 спальни", "house", None),
        ("Квартира, 1 спальня, рядом новые дома, звоните с 2026 вариантов много", "apartment", None),
    ],
)
def test_building_is_not_a_house(tail: str, kind: str, year: int | None) -> None:
    head = "7 - ПРОДАЖА - Лимассол, Закаки\nцена € 425 000 + НДС\n" + "Вид на море, рядом пляж и порт. " * 5
    obs = telegram.parse_message(GROUP, message(f"{head}\n{tail}"))
    assert obs
    assert (obs.get("kind"), obs.get("year_built")) == (kind, year)
