from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from realt.telegram_bot import Bot, enqueue, flush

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
