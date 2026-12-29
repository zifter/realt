from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl

import httpx
import pytest

from realt.jobs import StepFailed
from realt.telegram_bot import SEND_METHODS, Bot, enqueue, flush

LATER = datetime.now(UTC) + timedelta(hours=2)
TEXT: dict[str, Any] = {
    "method": "sendMessage",
    "text": "привет",
    "object_id": 5,
    "price_eur": 1,
    "reason": "new",
}


def bot(handler: Callable[[httpx.Request], httpx.Response]) -> Bot:
    return Bot("111:secret", "-1", httpx.MockTransport(handler))


def ok(_: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"ok": True, "result": {"message_id": 42}})


def rows(db: sqlite3.Connection) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in db.execute("SELECT status, attempts, message_id FROM outbox ORDER BY id")]


def test_sent_once_even_if_run_twice(db: sqlite3.Connection) -> None:
    calls: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path.rsplit("/", 1)[1])
        return ok(request)

    assert enqueue(db, "day:5", "day", LATER, TEXT)
    assert not enqueue(db, "day:5", "day", LATER, TEXT)
    flush(db, bot(handle), lambda _: None)
    flush(db, bot(handle), lambda _: None)
    assert calls == ["sendMessage"]
    assert rows(db) == [("sent", 1, 42)]
    assert db.execute("SELECT object_id FROM digest_shown").fetchone()[0] == 5


def test_temporary_error_is_retried(db: sqlite3.Connection) -> None:
    answers = iter([httpx.Response(502), httpx.Response(429, json={"parameters": {"retry_after": 7}})])
    pauses: list[float] = []
    enqueue(db, "k", "day", LATER, TEXT)
    flush(db, bot(lambda r: next(answers, None) or ok(r)), pauses.append)
    assert rows(db) == [("sent", 3, 42)]
    assert pauses[:2] == [60, 14]


def test_lost_answer_is_not_resent(db: sqlite3.Connection) -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("нет ответа", request=request)

    enqueue(db, "k", "day", LATER, TEXT)
    flush(db, bot(handle), lambda _: None)
    flush(db, bot(handle), lambda _: None)
    assert calls == 1
    assert rows(db)[0][0] == "unknown"


def test_crash_while_sending_is_not_resent(db: sqlite3.Connection) -> None:
    enqueue(db, "k", "day", LATER, TEXT)
    db.execute("UPDATE outbox SET status='sending'")
    flush(db, bot(ok), lambda _: None)
    assert rows(db)[0][0] == "unknown"


def test_stale_card_is_dropped(db: sqlite3.Connection) -> None:
    enqueue(db, "k", "day", datetime.now(UTC) - timedelta(minutes=1), TEXT)
    assert flush(db, bot(ok), lambda _: None) == {"expired": 1}
    assert rows(db)[0][0] == "expired"


def test_errors_do_not_reveal_token(db: sqlite3.Connection) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    enqueue(db, "k", "day", LATER, TEXT)
    b = bot(handle)
    flush(db, b, lambda _: None)
    assert "secret" not in str([tuple(r) for r in db.execute("SELECT * FROM outbox")])
    assert "secret" not in repr(b)


@pytest.mark.parametrize("method", ["getUpdates", "setWebhook", "deleteWebhook", "logOut", "deleteMessage"])
def test_only_sending_methods(method: str) -> None:
    with pytest.raises(PermissionError):
        bot(ok).send({"method": method, "text": "x"})


def test_card_interrupted_while_sending_is_not_shown_again(db: sqlite3.Connection) -> None:
    enqueue(db, "k", "day", LATER, TEXT)
    db.execute("UPDATE outbox SET status='sending'")
    assert flush(db, bot(ok), lambda _: None) == {"unknown": 1}
    assert db.execute("SELECT object_id FROM digest_shown").fetchone()[0] == 5


def fields(request: httpx.Request) -> dict[str, str]:
    """Поля запроса, чем бы он ни был: обычной формой или формой с файлом."""
    body = request.read()
    if request.headers["content-type"].startswith("application/x-www-form-urlencoded"):
        return dict(parse_qsl(body.decode()))
    return {
        name.decode(): value.decode()
        for name, value in re.findall(rb'name="(\w+)"\r\n\r\n(.*?)\r\n--', body, re.S)
    }


@pytest.mark.parametrize("thread", [None, 77])
def test_every_method_and_retry_goes_to_the_topic(
    db: sqlite3.Connection, tmp_path: Path, thread: int | None
) -> None:
    photo = tmp_path / "card.jpg"
    photo.write_bytes(b"jpg")
    seen: list[tuple[str, str, str | None]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent = fields(request)
        seen.append((request.url.path.rsplit("/", 1)[1], sent["chat_id"], sent.get("message_thread_id")))
        return httpx.Response(502) if len(seen) == 1 else ok(request)

    enqueue(db, "photo", "day", LATER, TEXT | {"method": "sendPhoto", "photo": str(photo)})
    enqueue(db, "text", "day", LATER, TEXT)
    flush(db, replace(bot(handle), thread_id=thread), lambda _: None)
    topic = str(thread) if thread else None
    assert seen == [("sendPhoto", "-1", topic), ("sendPhoto", "-1", topic), ("sendMessage", "-1", topic)]
    assert {method for method, _, _ in seen} == SEND_METHODS


def test_new_address_gets_only_what_was_waiting(db: sqlite3.Connection) -> None:
    seen: list[tuple[str, str]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent = fields(request)
        seen.append((sent["chat_id"], sent["text"]))
        return ok(request)

    enqueue(db, "day:5", "day", LATER, TEXT)
    flush(db, bot(handle), lambda _: None)
    enqueue(db, "day:6", "day", LATER, TEXT | {"object_id": 6, "text": "ждёт"})
    moved = replace(bot(handle), chat_id="-2", thread_id=77)
    assert not enqueue(db, "day:5", "day", LATER, TEXT)
    flush(db, moved, lambda _: None)
    flush(db, moved, lambda _: None)
    assert seen == [("-1", "привет"), ("-2", "ждёт")]
    assert [r[0] for r in db.execute("SELECT object_id FROM digest_shown ORDER BY 1")] == [5, 6]


@pytest.mark.parametrize(
    ("code", "text"),
    [
        (400, "Bad Request: chat not found"),
        (400, "Bad Request: message thread not found"),
        (400, "Bad Request: TOPIC_CLOSED"),
        (400, "Bad Request: group chat was upgraded to a supergroup chat"),
        (400, "Bad Request: not enough rights to send photos to the chat"),
        (403, "Forbidden: bot is not a member of the supergroup chat"),
    ],
)
def test_refused_address_keeps_the_queue(db: sqlite3.Connection, code: int, text: str) -> None:
    calls = 0

    def refuse(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(code, json={"ok": False, "description": text})

    enqueue(db, "a", "day", LATER, TEXT)
    enqueue(db, "b", "day", LATER, TEXT | {"object_id": 6})
    assert flush(db, bot(refuse), lambda _: None) == {"refused": 1}
    assert calls == 1  # вторую карточку ждёт то же самое
    assert rows(db) == [("pending", 0, None), ("pending", 0, None)]
    assert not db.execute("SELECT 1 FROM digest_shown").fetchone()
    assert flush(db, bot(ok), lambda _: None) == {"sent": 2}


def test_bad_card_does_not_stop_the_others(db: sqlite3.Connection) -> None:
    answers = iter([httpx.Response(400, json={"description": "Bad Request: can't parse entities"})])
    enqueue(db, "a", "day", LATER, TEXT)
    enqueue(db, "b", "day", LATER, TEXT | {"object_id": 6})
    assert flush(db, bot(lambda r: next(answers, None) or ok(r)), lambda _: None) == {"failed": 1, "sent": 1}


@pytest.mark.parametrize(
    ("line", "thread"), [("", None), ("REALT_THREAD_ID=77\n", 77), ("REALT_THREAD_ID= 77 \n", 77)]
)
def test_topic_comes_from_private_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, line: str, thread: int | None
) -> None:
    secrets = tmp_path / "secrets.env"
    secrets.write_text("REALT_BOT_TOKEN=1:x\nREALT_CHAT_ID=-1\n" + line, "utf-8")
    secrets.chmod(0o600)
    monkeypatch.setenv("REALT_SECRETS", str(secrets))
    assert (Bot.load().chat_id, Bot.load().thread_id) == ("-1", thread)


@pytest.mark.parametrize("value", ["", "abc", "-5", "0"])
def test_broken_topic_does_not_fall_back_to_the_common_feed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    secrets = tmp_path / "secrets.env"
    secrets.write_text(f"REALT_BOT_TOKEN=1:x\nREALT_CHAT_ID=-1\nREALT_THREAD_ID={value}\n", "utf-8")
    secrets.chmod(0o600)
    monkeypatch.setenv("REALT_SECRETS", str(secrets))
    with pytest.raises(StepFailed, match="REALT_THREAD_ID"):
        Bot.load()
