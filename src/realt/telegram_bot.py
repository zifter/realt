"""Отправка карточек в одну группу или её топик. Бот общий с другой программой, поэтому доступны только методы отправки."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import httpx

from realt.db import now, tx
from realt.jobs import StepFailed

SEND_METHODS = frozenset({"sendPhoto", "sendMessage"})
MAX_ATTEMPTS = 6
SECRETS = "~/.config/realt/secrets.env"

# Отказ из-за адреса или прав бота: карточка ни при чём, и следующую ждёт то же самое.
_ADDRESS = re.compile(
    r"chat not found|thread not found|topic_|upgraded to a supergroup|not enough rights|no rights|forbidden",
    re.I,
)

Outcome = Literal["sent", "retry", "failed", "unknown", "refused"]


@dataclass(frozen=True)
class Reply:
    outcome: Outcome
    message_id: int | None = None
    error: str | None = None
    wait: int = 60


@dataclass(frozen=True)
class Bot:
    token: str
    chat_id: str
    transport: httpx.BaseTransport | None = None
    thread_id: int | None = None  # топик группы; нет — общая лента

    def __repr__(self) -> str:  # токен не должен попасть в журнал даже случайно
        return "Bot(***)"

    @classmethod
    def load(cls) -> Bot:
        path = Path(os.environ.get("REALT_SECRETS", SECRETS)).expanduser()
        if not path.exists():
            raise StepFailed("отправка в Telegram не настроена")
        if path.stat().st_mode & 0o077:
            raise StepFailed("файл секретов доступен другим пользователям: нужны права 0600")
        pairs = dict(
            x.split("=", 1) for x in path.read_text("utf-8").splitlines() if "=" in x and x[0] != "#"
        )
        thread = pairs.get("REALT_THREAD_ID")
        if thread is not None and not re.fullmatch(r"[1-9]\d*", thread.strip()):
            # Пустое или испорченное значение не должно тихо увести карточки в общую ленту.
            raise StepFailed("REALT_THREAD_ID в файле секретов — не номер топика")
        try:
            return cls(
                pairs["REALT_BOT_TOKEN"].strip(),
                pairs["REALT_CHAT_ID"].strip(),
                thread_id=int(thread) if thread else None,
            )
        except KeyError as error:
            raise StepFailed(f"в файле секретов нет {error}") from None

    def send(self, payload: dict[str, Any]) -> Reply:
        """Одна отправка. Если ответ не дошёл, исход неизвестен и повторять нельзя: возможен дубль."""
        method = payload["method"]
        if method not in SEND_METHODS:
            raise PermissionError(f"метод {method} запрещён")
        data = {"chat_id": self.chat_id, "parse_mode": "HTML", "link_preview_options": '{"is_disabled":true}'}
        if self.thread_id is not None:
            data["message_thread_id"] = str(self.thread_id)
        if payload.get("buttons"):
            data["reply_markup"] = json.dumps(
                {"inline_keyboard": [[{"text": t, "url": u}] for t, u in payload["buttons"]]},
                ensure_ascii=False,
            )
        files = None
        if method == "sendPhoto":
            photo = Path(payload["photo"])
            if not photo.exists():
                return Reply("failed", error="нет файла карточки")
            data |= {"caption": payload["text"]}
            data.pop("link_preview_options")
            files = {"photo": (photo.name, photo.read_bytes(), "image/jpeg")}
        else:
            data |= {"text": payload["text"]}
        try:
            with httpx.Client(timeout=httpx.Timeout(90, connect=15), transport=self.transport) as client:
                response = client.post(
                    f"https://api.telegram.org/bot{self.token}/{method}", data=data, files=files
                )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as error:
            return Reply("retry", error=type(error).__name__)
        except httpx.HTTPError as error:  # текст ошибки содержит адрес с токеном — берём только имя
            return Reply("unknown", error=type(error).__name__)
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.status_code == 200 and body.get("ok"):
            return Reply("sent", message_id=int(body["result"]["message_id"]))
        note = f"HTTP {response.status_code}: {str(body.get('description', ''))[:150]}"
        if response.status_code == 429:
            return Reply("retry", error=note, wait=int(body.get("parameters", {}).get("retry_after", 60)))
        if response.status_code in (401, 403, 404) or (response.status_code == 400 and _ADDRESS.search(note)):
            return Reply("refused", error=note)
        return Reply("retry" if response.status_code >= 500 else "failed", error=note)


def enqueue(
    db: sqlite3.Connection, key: str, batch: str, expires_at: datetime, payload: dict[str, Any]
) -> bool:
    """Поставить в очередь. Повторный запуск с тем же ключом ничего не добавит."""
    cursor = db.execute(
        "INSERT OR IGNORE INTO outbox(dedupe_key, batch, created_at, expires_at, payload) VALUES (?,?,?,?,?)",
        (
            key,
            batch,
            now(),
            expires_at.astimezone(UTC).isoformat(timespec="seconds"),
            json.dumps(payload, ensure_ascii=False),
        ),
    )
    return cursor.rowcount == 1


def flush(
    db: sqlite3.Connection, bot: Bot, sleep: Callable[[float], None] = time.sleep, spacing: float = 3
) -> dict[str, int]:
    """Отправить всё, что ждёт. Статус sending пишется до запроса: сбой посередине не даст второй отправки.

    Адрес берётся из настроек в момент отправки, в очереди и в истории показанного его нет: после смены адреса ждущие
    карточки уйдут по новому, а показанные не повторятся. Если адрес не принят, очередь ждёт исправления.
    """
    done: dict[str, int] = {}
    with tx(db):
        for row in db.execute("SELECT id, payload FROM outbox WHERE status='sending'").fetchall():
            db.execute(
                "UPDATE outbox SET status='unknown', error='прервано во время отправки' WHERE id=?",
                (row["id"],),
            )
            _shown(db, json.loads(row["payload"]))  # могло дойти: второй раз не показываем
            done["unknown"] = done.get("unknown", 0) + 1
    for row in db.execute("SELECT * FROM outbox WHERE status='pending' ORDER BY id").fetchall():
        payload = json.loads(row["payload"])
        if row["expires_at"] <= now():
            with tx(db):
                db.execute("UPDATE outbox SET status='expired' WHERE id=?", (row["id"],))
            done["expired"] = done.get("expired", 0) + 1
            continue
        for attempt in range(row["attempts"] + 1, MAX_ATTEMPTS + 1):
            with tx(db):
                db.execute("UPDATE outbox SET status='sending', attempts=? WHERE id=?", (attempt, row["id"]))
            reply = bot.send(payload)
            if reply.outcome == "refused":
                with tx(db):
                    db.execute(
                        "UPDATE outbox SET status='pending', attempts=?, error=? WHERE id=?",
                        (attempt - 1, reply.error, row["id"]),
                    )
                return done | {"refused": 1}
            wait = min(reply.wait * attempt, 900)
            late = (datetime.now(UTC) + timedelta(seconds=wait)).isoformat() >= row["expires_at"]
            status: str = reply.outcome
            if status == "retry":
                status = "expired" if late else "failed" if attempt == MAX_ATTEMPTS else "pending"
            with tx(db):
                db.execute(
                    "UPDATE outbox SET status=?, sent_at=?, message_id=?, error=? WHERE id=?",
                    (status, now() if status == "sent" else None, reply.message_id, reply.error, row["id"]),
                )
                if status in ("sent", "unknown"):
                    _shown(db, payload)
            if status != "pending":
                break
            sleep(wait)
        done[status] = done.get(status, 0) + 1
        sleep(spacing)
    return done


def _shown(db: sqlite3.Connection, payload: dict[str, Any]) -> None:
    if payload.get("object_id"):
        db.execute(
            "INSERT OR REPLACE INTO digest_shown VALUES (?,?,?,?)",
            (payload["object_id"], now(), payload.get("price_eur"), payload.get("reason", "")),
        )
