"""Вежливый HTTP-клиент: по одному запросу, с паузами, robots.txt и отступлением при отказе."""

from __future__ import annotations

import logging
import random
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import httpx

from realt.db import now, tx
from realt.robots import Robots

log = logging.getLogger("realt.http")

# Честное имя без личных данных. Менять его, чтобы пройти чужую блокировку, нельзя (AGENTS.md).
AGENT = "cy-property-monitor/1.0"
USER_AGENT = f"{AGENT} (low-rate personal research)"
MAX_BYTES = 4_000_000
CHALLENGE_MARKERS = ("<title>Just a moment", "Verify you are not a robot", "Sorry, you have been blocked")


class FetchError(Exception):
    """Временная или неизвестная ошибка. Никогда не означает, что объявление снято."""


class Blocked(FetchError):
    """Источник отказал: 403/429, капча или запрет robots.txt. Обход источника прекращается."""

    def __init__(self, message: str, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class BudgetExceeded(FetchError):
    """Исчерпан лимит запросов или времени на прогон."""


@dataclass
class Page:
    url: str
    status: int
    text: str
    not_modified: bool = False
    content: bytes = b""


@dataclass
class Client:
    """Клиент одного источника. Хосты перечислены явно: увести его редиректом на чужой сайт нельзя."""

    db: sqlite3.Connection
    source: str
    hosts: frozenset[str]
    interval: float = 2.0
    max_requests: int = 1000
    max_seconds: float = 3600
    transport: httpx.BaseTransport | None = None
    sleep: Callable[[float], None] = time.sleep
    requests: int = 0
    bytes: int = 0
    _last: float = 0.0
    _robots: dict[str, Robots] = field(default_factory=dict)
    _started: float = field(default_factory=time.monotonic)

    def __post_init__(self) -> None:
        self._http = httpx.Client(
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
            timeout=httpx.Timeout(30, connect=15),
            limits=httpx.Limits(max_connections=1, max_keepalive_connections=1),
            transport=self.transport,
        )

    def close(self) -> None:
        self._http.close()

    # -- публичное ---------------------------------------------------------------

    def get(self, url: str, *, headers: dict[str, str] | None = None, conditional: bool = False) -> Page:
        robots = self.robots(url)
        if not robots.allows(url):
            raise Blocked(f"robots.txt запрещает {urlsplit(url).path}")
        extra = dict(headers or {})
        if conditional:
            extra |= self._validators(url)
        response = self._with_retries(url, extra)
        if conditional and response.status_code == 200:
            self._remember(url, response)
        return Page(
            url=str(response.url),
            status=response.status_code,
            text=response.text,
            not_modified=response.status_code == 304,
            content=response.content,
        )

    def robots(self, url: str) -> Robots:
        host = urlsplit(url).hostname or ""
        if host not in self._robots:
            response = self._with_retries(f"https://{host}/robots.txt", {})
            if response.status_code == 200 and "<html" not in response.text[:500].lower():
                self._robots[host] = Robots(response.text, AGENT)
            elif response.status_code in (200, 404, 410):
                self._robots[host] = Robots("", AGENT)  # RFC 9309: файла нет — ограничений нет
            else:
                raise FetchError(f"robots.txt недоступен: HTTP {response.status_code}")
        return self._robots[host]

    # -- внутреннее --------------------------------------------------------------

    def _pause(self, host: str) -> None:
        robots = self._robots.get(host)
        gap = max(self.interval, (robots.delay or 0) if robots else 0)
        wait = self._last + gap * random.uniform(1.0, 1.25) - time.monotonic()
        if self.requests and wait > 0:
            self.sleep(wait)

    def _once(self, url: str, headers: dict[str, str]) -> httpx.Response:
        for _ in range(6):
            host = urlsplit(url).hostname or ""
            if host not in self.hosts:
                raise FetchError(f"редирект на посторонний хост {host}")
            if self.requests >= self.max_requests:
                raise BudgetExceeded("лимит запросов на прогон")
            if time.monotonic() - self._started > self.max_seconds:
                raise BudgetExceeded("лимит времени на прогон")
            self._pause(host)
            self.requests += 1
            with self._http.stream("GET", url, headers=headers) as response:
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise FetchError("страница слишком большая")
                    chunks.append(chunk)
            self._last = time.monotonic()
            self.bytes += size
            response._content = b"".join(chunks)
            if response.is_redirect and response.has_redirect_location:
                url = str(response.next_request.url) if response.next_request else url
                rules = self._robots.get(urlsplit(url).hostname or "")
                if rules and not rules.allows(url):
                    raise FetchError("robots.txt запрещает адрес перенаправления")
                continue
            return response
        raise FetchError("слишком много редиректов")

    def _with_retries(self, url: str, headers: dict[str, str]) -> httpx.Response:
        for attempt in range(3):
            try:
                response = self._once(url, headers)
            except httpx.HTTPError as error:
                problem = type(error).__name__
                self._last = time.monotonic()
            else:
                code = response.status_code
                if code in (401, 403, 429):
                    raise Blocked(f"HTTP {code}", _retry_after(response))
                if any(marker in response.text[:60_000] for marker in CHALLENGE_MARKERS):
                    raise Blocked("проверка на бота", _retry_after(response))
                if code < 500:
                    return response
                if (_retry_after(response) or 0) > 30:
                    raise Blocked(f"HTTP {code}: сайт просит подождать", _retry_after(response))
                problem = f"HTTP {code}"
            if attempt < 2:
                self.sleep(5 * 3**attempt)
        raise FetchError(problem)

    def _validators(self, url: str) -> dict[str, str]:
        row = self.db.execute("SELECT etag, last_modified FROM http_validator WHERE url=?", (url,)).fetchone()
        if not row:
            return {}
        pairs = {"If-None-Match": row["etag"], "If-Modified-Since": row["last_modified"]}
        return {k: v for k, v in pairs.items() if v}

    def _remember(self, url: str, response: httpx.Response) -> None:
        etag, modified = response.headers.get("etag"), response.headers.get("last-modified")
        if etag or modified:
            with tx(self.db):
                self.db.execute(
                    "INSERT OR REPLACE INTO http_validator VALUES (?,?,?,?)", (url, etag, modified, now())
                )


def _retry_after(response: httpx.Response) -> int | None:
    value = response.headers.get("retry-after", "")
    return int(value) if value.isdigit() else None


# -- отступление между прогонами ----------------------------------------------------


def backoff_left(db: sqlite3.Connection, source: str) -> timedelta | None:
    row = db.execute("SELECT backoff_until FROM source_state WHERE source=?", (source,)).fetchone()
    if not row or not row["backoff_until"]:
        return None
    left = datetime.fromisoformat(row["backoff_until"]) - datetime.now(UTC)
    return left if left.total_seconds() > 0 else None


def set_backoff(db: sqlite3.Connection, source: str, error: Blocked) -> datetime:
    """6 ч, 12 ч, 24 ч … не больше недели; Retry-After источника уважаем, если он длиннее."""
    row = db.execute("SELECT backoff_step FROM source_state WHERE source=?", (source,)).fetchone()
    step = int(row["backoff_step"]) if row else 0
    seconds = max(min(6 * 3600 * 2**step, 7 * 86400), error.retry_after or 0)
    until = datetime.now(UTC) + timedelta(seconds=seconds)
    with tx(db):
        db.execute(
            """INSERT INTO source_state(source, backoff_until, backoff_step, last_error, last_error_at)
               VALUES (?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET backoff_until=excluded.backoff_until,
               backoff_step=excluded.backoff_step, last_error=excluded.last_error,
               last_error_at=excluded.last_error_at""",
            (source, until.isoformat(timespec="seconds"), min(step + 1, 6), str(error), now()),
        )
    return until


def mark_ok(db: sqlite3.Connection, source: str) -> None:
    with tx(db):
        db.execute(
            """INSERT INTO source_state(source, last_ok_at) VALUES (?,?) ON CONFLICT(source)
               DO UPDATE SET last_ok_at=excluded.last_ok_at, backoff_until=NULL, backoff_step=0""",
            (source, now()),
        )
