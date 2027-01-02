from __future__ import annotations

import sqlite3
from collections.abc import Callable

import httpx
import pytest

from realt.http import (
    AGENT,
    Blocked,
    BudgetExceeded,
    Client,
    FetchError,
    Silent,
    backoff_left,
    mark_ok,
    set_backoff,
)
from realt.robots import Robots

Handler = Callable[[httpx.Request], httpx.Response]


def client(db: sqlite3.Connection, handler: Handler, pauses: list[float] | None = None, **kw: int) -> Client:
    log = pauses if pauses is not None else []
    return Client(
        db, "demo", frozenset({"example.org"}), transport=httpx.MockTransport(handler), sleep=log.append, **kw
    )


def site(status: int = 200, robots: str = "", **kw: str) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=robots)
        return httpx.Response(
            status, text=kw.get("text", "ok"), headers={"location": kw["to"]} if "to" in kw else {}
        )

    return handle


@pytest.mark.parametrize("status", [401, 403, 429])
def test_refusal_stops_source(db: sqlite3.Connection, status: int) -> None:
    with pytest.raises(Blocked):
        client(db, site(status)).get("https://example.org/a")


def test_challenge_page_is_refusal(db: sqlite3.Connection) -> None:
    with pytest.raises(Blocked):
        client(db, site(text="<title>Just a moment...</title>")).get("https://example.org/a")


def test_robots_is_obeyed(db: sqlite3.Connection) -> None:
    c = client(db, site(robots="User-agent: *\nDisallow: /private\n"))
    assert c.get("https://example.org/open").status == 200
    with pytest.raises(Blocked):
        c.get("https://example.org/private/1")


def test_foreign_redirect_is_not_followed(db: sqlite3.Connection) -> None:
    with pytest.raises(FetchError, match="посторонний"):
        client(db, site(302, to="https://evil.example.com/")).get("https://example.org/a")


def test_server_error_is_retried_then_reported(db: sqlite3.Connection) -> None:
    pauses: list[float] = []
    with pytest.raises(FetchError, match="503"):
        client(db, site(503), pauses).get("https://example.org/a")
    assert [p for p in pauses if p >= 5] == [5, 15]


def test_pauses_between_requests(db: sqlite3.Connection) -> None:
    pauses: list[float] = []
    c = client(db, site(robots="User-agent: *\nCrawl-delay: 7\n"), pauses)
    c.get("https://example.org/a")
    c.get("https://example.org/b")
    assert len(pauses) == 2
    assert all(p > 6 for p in pauses)


def test_request_budget(db: sqlite3.Connection) -> None:
    c = client(db, site(), max_requests=2)
    c.get("https://example.org/a")
    with pytest.raises(BudgetExceeded):
        c.get("https://example.org/b")


def test_backoff_grows_and_resets(db: sqlite3.Connection) -> None:
    hours = []
    for _ in range(3):
        set_backoff(db, "demo", Blocked("HTTP 403"))
        left = backoff_left(db, "demo")
        assert left
        hours.append(round(left.total_seconds() / 3600))
    assert hours == [6, 12, 24]
    mark_ok(db, "demo")
    assert backoff_left(db, "demo") is None


def test_robots_longest_rule_wins() -> None:
    robots = Robots(
        "User-agent: *\nDisallow: /wp-admin/\nAllow: /wp-admin/admin-ajax.php\nDisallow: /*?secret=\n", AGENT
    )
    assert robots.allows("https://example.org/wp-admin/admin-ajax.php?action=x")
    assert not robots.allows("https://example.org/wp-admin/options.php")
    assert not robots.allows("https://example.org/a?secret=1")


def test_robots_is_checked_after_redirect(db: sqlite3.Connection) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private\n")
        return httpx.Response(302, headers={"location": "/private/1"})

    with pytest.raises(FetchError, match=r"robots\.txt"):
        client(db, handle).get("https://example.org/a")


def test_long_retry_after_stops_the_source(db: sqlite3.Connection) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(503, headers={"retry-after": "3600"})

    with pytest.raises(Blocked) as caught:
        client(db, handle).get("https://example.org/a")
    assert caught.value.retry_after == 3600


@pytest.mark.parametrize(
    ("failure", "silent"),
    [(httpx.ConnectTimeout, True), (httpx.ConnectError, False), (httpx.ReadTimeout, False)],
)
def test_silence_is_treated_as_refusal(
    db: sqlite3.Connection, failure: type[httpx.TransportError], silent: bool
) -> None:
    """Сервер молчит — отступаем. Нет сети у нас (ConnectError) или оборвался ответ — обычная ошибка без паузы."""
    asked: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        raise failure("-")

    with pytest.raises(FetchError) as caught:
        client(db, handle).get("https://example.org/a")
    assert isinstance(caught.value, Silent) is isinstance(caught.value, Blocked) is silent
    assert asked == ["/robots.txt"] * 3


def test_one_lost_connection_is_not_silence(db: sqlite3.Connection) -> None:
    answers = iter([httpx.ConnectTimeout("-"), None, httpx.ConnectTimeout("-"), None])

    def handle(request: httpx.Request) -> httpx.Response:
        if (failure := next(answers)) is not None:
            raise failure
        return httpx.Response(200, text="ok")

    assert client(db, handle).get("https://example.org/a").status == 200
