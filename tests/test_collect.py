"""Когда пропажа из каталога считается пропажей: придуманный источник вместо сети."""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from realt import collect as collector
from realt.collect import Crawl, Limits
from realt.db import connect
from realt.http import Client, FetchError, Silent
from realt.ingest import Ingest
from realt.jobs import StepFailed
from realt.model import Gone, ListPage, Observation, Segment, SourceMeta
from realt.sources.base import Source
from realt.sources.registry import WEB


class Shop(Source):
    meta = SourceMeta(
        id="shop", name="Shop", kind="agency", homepage="https://shop.test", public=True, policy="-", checked_on="2026-01-01"
    )  # fmt: skip
    hosts = frozenset({"shop.test"})
    with_context = False
    detail_budget = 100

    def __init__(self) -> None:
        self.catalog: dict[str, int] = {}
        self.details: dict[str, Observation | Gone | Exception] = {}
        self.broken = False
        self.total: int | None = None
        self.opened: list[str] = []
        self.every_hours = 0

    def segments(self) -> list[Segment]:
        return [self._segment("paphos", "apartment", 200_000, 450_000, every_hours=self.every_hours)]

    def card(self, key: str, price: int) -> Observation:
        obs = Observation(source="shop", key=key, url=f"https://shop.test/{key}")
        for name, value in {"price_eur": price, "bedrooms": 2, "district": "paphos"}.items():
            obs.add(name, value)
        return obs

    def scan(self, client: Client, segment: Segment) -> Iterator[ListPage]:
        cards = [self.card(k, p) for k, p in self.catalog.items()]
        yield ListPage(observations=cards[:20], total=self.total or len(cards), cards=len(cards[:20]))
        if self.broken:
            raise FetchError("HTTP 502")
        yield ListPage(observations=cards[20:], cards=len(cards[20:]))

    def detail(self, client: Client, key: str, url: str) -> Observation | Gone:
        self.opened.append(key)
        answer = self.details.get(key, self.card(key, self.catalog.get(key, 300_000)))
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def shop() -> Shop:
    source = Shop()
    source.catalog = {str(n): 300_000 for n in range(12)}
    return source


def crawl(db: sqlite3.Connection, shop: Shop) -> Ingest:
    run = db.execute("INSERT INTO run(kind, started_at) VALUES ('collect', 'x')").lastrowid
    ingest = Ingest(db, run)
    transport = httpx.MockTransport(lambda _: httpx.Response(404))
    client = Client(db, "shop", shop.hosts, transport=transport, sleep=lambda _: None)
    db.execute("UPDATE listing SET last_seen='2020-01-01T00:00:00+00:00', next_check_at=NULL")
    shop.opened.clear()
    Crawl(db, shop, ingest, Limits(), client).run()
    return ingest


def status(db: sqlite3.Connection, key: str) -> str:
    return str(db.execute("SELECT status FROM listing WHERE key=?", (key,)).fetchone()[0])


def test_second_run_finds_nothing_new(db: sqlite3.Connection, shop: Shop) -> None:
    crawl(db, shop)
    before = db.execute("SELECT COUNT(*) FROM event").fetchone()[0]
    again = crawl(db, shop)
    assert (again.count.new, again.count.changed, again.count.details) == (0, 0, 0)
    assert db.execute("SELECT COUNT(*) FROM event").fetchone()[0] == before


def test_vanished_card_is_asked_before_removal(db: sqlite3.Connection, shop: Shop) -> None:
    crawl(db, shop)
    for key in ("0", "1", "2"):
        del shop.catalog[key]
    shop.details = {"0": Gone(reason="http_410"), "1": FetchError("HTTP 503")}
    crawl(db, shop)
    assert [status(db, k) for k in ("0", "1", "2", "3")] == ["removed", "missing", "active", "active"]


def test_removed_card_is_not_asked_again(db: sqlite3.Connection, shop: Shop) -> None:
    crawl(db, shop)
    del shop.catalog["0"]
    shop.details = {"0": Gone(reason="http_404")}
    crawl(db, shop)
    crawl(db, shop)
    assert shop.opened == []


@pytest.mark.parametrize("failure", ["broken", "short"])
def test_incomplete_catalog_proves_nothing(db: sqlite3.Connection, shop: Shop, failure: str) -> None:
    crawl(db, shop)
    del shop.catalog["0"]
    shop.details = {"0": Gone(reason="http_404")}
    if failure == "broken":
        shop.broken = True
    else:
        shop.total = 100
    with pytest.raises(FetchError):  # обойти не удалось ничего — это сбой прогона, а не успех
        crawl(db, shop)
    assert status(db, "0") == "active"


def test_sudden_shrink_is_a_failure_until_confirmed(db: sqlite3.Connection, shop: Shop) -> None:
    crawl(db, shop)
    shop.catalog = {"11": 300_000}
    shop.details = {str(n): Gone(reason="http_404") for n in range(11)}
    with pytest.raises(FetchError, match="сократился"):
        crawl(db, shop)
    assert status(db, "0") == "active"
    crawl(db, shop)
    assert status(db, "0") == "removed"


def test_price_outside_segment_is_not_stored(db: sqlite3.Connection, shop: Shop) -> None:
    shop.catalog["99"] = 900_000
    crawl(db, shop)
    assert db.execute("SELECT 1 FROM listing WHERE key='99'").fetchone() is None


def test_unreadable_cards_do_not_loop_forever(db: sqlite3.Connection, shop: Shop) -> None:
    shop.details = {k: FetchError("разбор") for k in shop.catalog}
    ingest: Any = crawl(db, shop)
    assert len(shop.opened) == 8 + 3  # и три контрольные
    assert ingest.count.errors


def test_card_shown_by_catalog_is_not_removed(db: sqlite3.Connection, shop: Shop) -> None:
    """Каталог показывает, карточка говорит «снято»: верим каталогу и спросим ещё раз позже."""
    shop.details = {"3": Gone(reason="redirect_to_catalog")}
    crawl(db, shop)
    crawl(db, shop)
    assert status(db, "3") == "active"
    assert db.execute("SELECT COUNT(*) FROM event WHERE kind IN ('removed','returned')").fetchone()[0] == 0


def test_site_that_denies_everything_removes_nothing(db: sqlite3.Connection, shop: Shop) -> None:
    shop.catalog = {str(n): 300_000 for n in range(30)}
    crawl(db, shop)
    for n in range(10):
        del shop.catalog[str(n)]
    shop.details = {str(n): Gone(reason="http_404") for n in range(30)}
    ingest = crawl(db, shop)
    assert ingest.count.removed == 0
    assert any("подряд" in e for e in ingest.count.errors)
    # Контрольная карточка открывается — значит, десять снятых настоящие.
    shop.details = {str(n): Gone(reason="http_404") for n in range(10)}
    assert crawl(db, shop).count.removed == 10


def test_bug_in_one_card_does_not_stop_the_source(db: sqlite3.Connection, shop: Shop) -> None:
    shop.details = {"5": AttributeError("новая вёрстка")}
    ingest = crawl(db, shop)
    assert (ingest.count.details, ingest.count.detail_errors) == (11, 1)
    assert db.execute("SELECT detail_attempts FROM listing WHERE key='5'").fetchone()[0] == 1


def test_bad_cards_in_a_row_do_not_stop_the_rest(db: sqlite3.Connection, shop: Shop) -> None:
    """Десять плохих карточек подряд, но контрольная открывается: дело в них, а не в сайте."""
    shop.catalog = {str(n): 300_000 for n in range(40)}
    shop.details = {str(n): FetchError("разбор") for n in range(5, 15)}
    ingest = crawl(db, shop)
    assert (ingest.count.details, ingest.count.detail_errors, ingest.count.errors) == (30, 10, [])


def test_mostly_unreadable_source_is_reported(db: sqlite3.Connection, shop: Shop) -> None:
    shop.catalog = {str(n): 300_000 for n in range(20)}
    shop.details = {str(n): FetchError("разбор") for n in range(20) if n % 2 or n > 9}
    assert crawl(db, shop).count.errors == ["карточки: не прочитано 15 из 20"]


def test_daily_catalog_and_dead_link_do_not_flap(db: sqlite3.Connection, shop: Shop) -> None:
    """Каталог обходим вечером, карточки — и утром. Неработающая ссылка не снимает то, что каталог показал вчера."""
    shop.details = {"3": Gone(reason="http_404")}
    crawl(db, shop)
    morning = Ingest(db, None)
    client = Client(db, "shop", shop.hosts, sleep=lambda _: None)
    evening = (datetime.now(UTC) - timedelta(hours=12)).isoformat(timespec="seconds")
    db.execute("UPDATE listing SET last_seen=?", (evening,))
    db.execute("UPDATE segment_scan SET started_at=?", (evening,))
    shop.every_hours = 22
    Crawl(db, shop, morning, Limits(), client).run()
    assert (status(db, "3"), morning.count.removed, morning.count.detail_errors) == ("active", 0, 1)
    # Каталог не показывал её неделю — тогда ответу карточки верим.
    db.execute("UPDATE listing SET last_seen='2020-01-01T00:00:00+00:00' WHERE key='3'")
    Crawl(db, shop, morning, Limits(), client).run()
    assert status(db, "3") == "removed"


def test_dead_network_is_not_success(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shop: Shop) -> None:
    path = tmp_path / "x.sqlite3"
    monkeypatch.setattr(collector, "WEB", {"shop": lambda: shop})
    monkeypatch.setattr(shop, "scan", lambda *_: (_ for _ in ()).throw(FetchError("ConnectError")))
    assert collector.collect(path, ["shop"])["status"] == "failed"
    db = connect(path)
    row = db.execute("SELECT last_ok_at, last_error FROM source_state WHERE source='shop'").fetchone()
    assert row["last_ok_at"] is None and "ConnectError" in row["last_error"]
    db.close()
    with pytest.raises(StepFailed, match="нет такого источника"):
        collector.collect(path, ["shopp"])


def test_source_waiting_for_permission_is_never_crawled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    monkeypatch.setattr(collector, "_one", lambda _path, _run, name, *_: asked.append(name) or "ok")
    monkeypatch.setattr(collector, "SERVER_PAUSE", 0)
    collector.collect(tmp_path / "x.sqlite3")
    assert "olugio" in asked and "buycyprus" not in asked
    asked.clear()
    with pytest.raises(StepFailed, match="Ждём разрешения"):
        collector.collect(tmp_path / "x.sqlite3", ["buycyprus", "olugio"])
    assert not asked


def test_target_prices_are_refreshed_before_neighbours_are_read(db: sqlite3.Connection, shop: Shop) -> None:
    shop.catalog["6"] = 480_000
    crawl(db, shop)
    db.execute("UPDATE listing SET detail_at=NULL WHERE key='6'")
    db.execute("UPDATE listing SET detail_at='2020-01-01' WHERE key='5'")
    shop.detail_budget = 1
    crawl(db, shop)
    assert shop.opened == ["5"]


def neighbours(monkeypatch: pytest.MonkeyPatch, **servers: str) -> dict[str, Shop]:
    """Несколько придуманных сайтов; одинаковое слово — одни и те же серверы."""
    shops = {}
    for name, server in servers.items():
        made = type(name, (Shop,), {"meta": Shop.meta.model_copy(update={"id": name}), "server": server})
        shops[name] = made()
        monkeypatch.setattr(shops[name], "card", lambda key, price, name=name: card(name, key, price))
        shops[name].catalog = {"1": 300_000}
    monkeypatch.setattr(collector, "WEB", {n: Ready(s) for n, s in shops.items()})
    monkeypatch.setattr(collector, "SERVER_PAUSE", 0)
    return shops


class Ready:
    """Вместо класса источника — уже собранный."""

    def __init__(self, shop: Shop) -> None:
        self.shop, self.server = shop, shop.server

    def __call__(self) -> Shop:
        return self.shop


def card(source: str, key: str, price: int) -> Observation:
    obs = Observation(source=source, key=key, url=f"https://shop.test/{key}")
    for name, value in {"price_eur": price, "bedrooms": 2, "district": "paphos"}.items():
        obs.add(name, value)
    return obs


def silence(*_: Any) -> Iterator[ListPage]:
    raise Silent("сервер не отвечает на соединение (ConnectTimeout)")


def test_silent_server_is_left_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Замолчал один сайт — остальных на том же сервере в этом прогоне не трогаем, а объявления остаются живыми."""
    path = tmp_path / "x.sqlite3"
    shops = neighbours(monkeypatch, one="shared", two="shared", three="shared", other="")
    names = list(shops)
    assert collector.collect(path, names)["sources"] == dict.fromkeys(names, "ok")
    for name in ("two", "three"):
        monkeypatch.setattr(shops[name], "scan", silence)

    first = collector.collect(path, names)
    assert first["sources"] == {"one": "ok", "two": "blocked", "three": "backoff", "other": "ok"}
    # Пауза есть только у того, кого спрашивали; в следующий раз очередь пробовать — у соседа.
    second = collector.collect(path, names)
    assert second["sources"] == {"one": "ok", "two": "backoff", "three": "blocked", "other": "ok"}
    third = collector.collect(path, names)
    assert third["sources"] == {"one": "ok", "two": "backoff", "three": "backoff", "other": "ok"}

    db = connect(path)
    assert [tuple(r) for r in db.execute("SELECT DISTINCT status FROM listing")] == [("active",)]
    assert db.execute("SELECT COUNT(*) FROM event WHERE kind IN ('missing','removed')").fetchone()[0] == 0
    db.close()


def test_sites_on_one_server_are_crawled_in_turn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shops = neighbours(monkeypatch, one="shared", two="shared", three="shared")
    busy: list[int] = [0]
    most: list[int] = []

    def slow(client: Client, segment: Segment, *, shop: Shop) -> Iterator[ListPage]:
        busy[0] += 1
        most.append(busy[0])
        time.sleep(0.05)
        busy[0] -= 1
        yield from Shop.scan(shop, client, segment)

    for shop in shops.values():
        monkeypatch.setattr(shop, "scan", lambda c, s, shop=shop: slow(c, s, shop=shop))
    result = collector.collect(tmp_path / "x.sqlite3", list(shops), Limits(workers=3))
    assert set(result["sources"].values()) == {"ok"}
    assert most == [1, 1, 1]


def test_platform_sites_share_one_server() -> None:
    shared = {name for name, source in WEB.items() if source.server == "labify"}
    assert shared == {"vivo", "option", "purple", "fox", "domus", "cyprusproperties"}
    assert [s.names for s in collector._servers(["kadis", "vivo", "offer", "fox"])] == [
        ["kadis"],
        ["vivo", "fox"],
        ["offer"],
    ]
