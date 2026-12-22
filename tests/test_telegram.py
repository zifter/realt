"""Сообщения придуманы: настоящих текстов и контактов в репозитории нет."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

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
    rows = telegram.call("list_messages", {"chat_id": GROUP.chat}, httpx.MockTransport(handle), pauses.append)
    assert rows == [{"id": 1}]
    assert 10.0 in pauses
