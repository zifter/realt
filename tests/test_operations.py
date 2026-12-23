"""Ежедневная работа: апдейт, проверка здоровья, публикация, перенос истории, миграции. Сети нет."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import crawled

from realt import cli, digest, health, publish
from realt.db import connect, migrate, now
from realt.ingest import Ingest
from realt.jobs import Skipped, StepFailed, step
from realt.legacy import import_history
from realt.model import Observation
from realt.settings import Settings
from realt.telegram_bot import Bot, Reply

_NOW = datetime.now(digest.CYPRUS)
# Ближайший будущий понедельник: срок годности очереди сверяется с настоящими часами.
MORNING = (_NOW + timedelta(days=8 - _NOW.isoweekday())).replace(hour=9, minute=0, second=0, microsecond=0)


class Fakes:
    """Подставные аналитика, сайт и бот."""

    def __init__(self, db: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self.db, self.settings = db, Settings(tmp_path)
        self.dead: set[int] = set()
        self.sent: list[dict[str, Any]] = []
        self.asked: list[datetime] = []
        self.prices = {1: 300_000, 2: 310_000, 3: 480_000}
        monkeypatch.setattr(digest, "live_object", lambda ident: ident not in self.dead)
        monkeypatch.setattr(digest, "fetch_photo", lambda *_: None)
        monkeypatch.setattr(digest.cards, "render", lambda _: b"jpg")
        monkeypatch.setattr(digest, "view", lambda *_: SimpleNamespace(price="300 000 €", old_price=None, facts="Квартира", place="Тала", clarify=None))  # fmt: skip
        monkeypatch.setattr(Bot, "load", classmethod(lambda _: Bot("t", "c")))
        monkeypatch.setattr(Bot, "send", lambda _, payload: self.sent.append(payload) or Reply("sent", 7))

    def make(self, moment: datetime) -> tuple[Any, list[Any]]:
        self.asked.append(moment)
        items = {i: SimpleNamespace(id=i, public=True) for i in self.prices}
        picks = [
            SimpleNamespace(object_id=i, price_eur=p, reason="new", why="Дешевле похожих", old_price_eur=None)
            for i, p in self.prices.items()
        ]
        return SimpleNamespace(items=items), picks

    def run(self, moment: datetime = MORNING) -> str:
        return digest.run(self.settings, self.db, self.make, sleep=lambda _: None, clock=lambda: moment)


@pytest.fixture
def fakes(db: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Fakes:
    for name in ("collect", "publish"):
        step(db, name, lambda: "ok")
    crawled(db, now(), now())
    return Fakes(db, monkeypatch, tmp_path)


def test_digest_is_sent_once_a_day(fakes: Fakes) -> None:
    assert fakes.run() == "отправлено: 3"
    with pytest.raises(Skipped):
        fakes.run()
    assert len(fakes.sent) == 3
    links = [[url for _, url in m["buttons"]] for m in fakes.sent]
    assert links == [[f"{publish.SITE}/o/1"], [f"{publish.SITE}/o/2"], []]  # дороже диапазона — страницы нет


def test_page_that_does_not_open_costs_one_card(fakes: Fakes) -> None:
    fakes.dead = {2}
    assert fakes.run() == "отправлено: 2"
    fakes.db.execute("DELETE FROM outbox")
    fakes.dead = {1, 2}
    fakes.prices.pop(3)
    with pytest.raises(StepFailed):
        fakes.run()


@pytest.mark.parametrize("hour", [3, 8, 11, 20])
def test_digest_keeps_silent_at_wrong_time(fakes: Fakes, hour: int) -> None:
    with pytest.raises(Skipped):
        fakes.run(MORNING.replace(hour=hour))
    assert not fakes.asked and not fakes.sent


def test_digest_waits_for_fresh_data_and_gives_up(fakes: Fakes) -> None:
    fakes.db.execute("UPDATE job SET finished_at='2020-01-01T00:00:00+00:00' WHERE name='publish'")
    with pytest.raises(StepFailed, match="пропущен"):
        fakes.run(MORNING.replace(hour=10, minute=58))
    assert not fakes.sent


def test_run_without_a_crawl_is_not_fresh_data(fakes: Fakes) -> None:
    fakes.db.execute("UPDATE run SET finished_at='2020-01-01T00:00:00+00:00'")
    fakes.db.execute(
        "INSERT INTO run(kind, started_at, finished_at, status) VALUES ('collect', ?, ?, 'ok')",
        (now(), now()),
    )
    with pytest.raises(StepFailed, match="пропущен"):
        fakes.run(MORNING.replace(hour=10, minute=58))
    assert not fakes.sent


def test_cards_use_facts_hidden_on_the_site(db: sqlite3.Connection) -> None:
    for source, key, vat, price in (("offer", "1", None, 300_000), ("fox", "2", "extra", 300_000), ("fox", "3", "extra", 410_000)):  # fmt: skip
        obs = Observation(source=source, key=key, url=f"https://example.org/{source}/{key}")
        fields = {"district": "paphos", "kind": "apartment", "bedrooms": 2, "covered_m2": 85, "area_raw": "Tala", "price_eur": price, "vat": vat}  # fmt: skip
        for name, value in fields.items():
            obs.add(name, value)
        Ingest(db, None).observe(obs, now())
    db.executemany("INSERT INTO object(id, created_at) VALUES (?, 'x')", [(1,), (2,)])
    db.execute("UPDATE listing SET object_id=CASE key WHEN '3' THEN 2 ELSE 1 END")
    items = digest.known(db, datetime.now(UTC)).items.values()
    assert sorted((i.price_eur, i.vat, i.public, len(i.sources)) for i in items) == [
        (300_000, "extra", True, 2),
        (410_000, "extra", False, 1),
    ]


def test_card_does_not_contradict_itself() -> None:
    item: Any = SimpleNamespace(
        id=1, sources=("tg_paphos",), ppm2=4000.0, year_built=None, subtype=None, kind="apartment", plot_m2=None,
        bedrooms=2, covered_m2=80.0, vat=None, area_id=None, district="paphos", lat=None, lng=None,
        last_seen="2026-01-05T10:00:00+00:00",
    )  # fmt: skip
    pick: Any = SimpleNamespace(
        reason="new", old_price_eur=None, price_eur=320_000, why="Цена как у 20 похожих", clarify=()
    )

    def card(verdict: str) -> Any:
        analysis: Any = SimpleNamespace(brief=lambda _: {"verdict": verdict, "diff_pct": -9.6, "n": 20})
        return digest.view(item, pick, analysis, MORNING, "1 из 1", None)

    assert [label for _, label in card("near").stats] == ["за м²"]
    assert [label for _, label in card("below").stats] == ["за м²", "к 20 похожим"]
    assert card("near").footer.startswith("Сообщение от 5 января")


def test_undelivered_cards_are_not_reported_as_sent(fakes: Fakes, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Bot, "send", lambda *_: Reply("retry", wait=1_000_000_000))
    with pytest.raises(StepFailed, match="отправка"):
        fakes.run()


def test_week_in_review_counts_only_the_chosen_prices(db: sqlite3.Connection) -> None:
    def item(price: int, **more: Any) -> Any:
        fields = {
            "district": "paphos",
            "kind": "apartment",
            "bedrooms": 2,
            "ppm2": 3000.0,
            "price_eur": price,
        }
        empty = dict.fromkeys(("listed_at", "ended_at", "price_changed_at", "price_from"))
        return SimpleNamespace(**(empty | fields | more))

    recent = (MORNING - timedelta(days=1)).astimezone(UTC).isoformat(timespec="seconds")
    live = [item(300_000) for _ in range(10)]
    live += [
        item(280_000, listed_at=recent),
        item(290_000, price_changed_at=recent, price_from=310_000),
        item(600_000, listed_at=recent),
    ]
    sold = [item(350_000, ended_at=recent), item(700_000, ended_at=recent)]
    analysis: Any = SimpleNamespace(on_sale=live, items=dict(enumerate([*live, *sold])))
    text = digest.weekly(db, analysis, MORNING)
    assert text and "450 тыс. €: 12. Новых за неделю: 1, подешевели: 1, сняты: 1." in text
    assert "(12 объявл.)" in text


def test_health_sees_stale_and_broken_steps(db: sqlite3.Connection, tmp_path: Path) -> None:
    settings = Settings(tmp_path)
    assert len(health.report(db, settings)["problems"]) == len(health.JOB_LIMITS)
    db.execute("INSERT INTO run(kind, started_at) VALUES ('import', ?)", (now(),))
    assert health.report(db, settings)["ok"]  # только что установили: шагам ещё рано
    for name in health.JOB_LIMITS:
        step(db, name, lambda: "ok")
    assert health.report(db, settings)["ok"]
    old = (datetime.now(UTC) - timedelta(hours=60)).isoformat(timespec="seconds")
    db.execute("UPDATE job SET finished_at=? WHERE name='digest'", (old,))
    [problem] = health.report(db, settings)["problems"]
    assert problem == "digest: нет успеха больше 50 ч"

    def broken() -> str:
        raise StepFailed("контракт")

    step(db, "publish", broken)
    assert "publish: последний запуск не удался: контракт" in health.report(db, settings)["problems"]


def test_health_and_restore_work_without_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "realt.sqlite3").write_bytes(b"not a database at all" * 200)
    monkeypatch.setenv("REALT_HOME", str(tmp_path))
    monkeypatch.setenv("REALT_CONFIG", str(tmp_path / "none.toml"))
    monkeypatch.setattr(health.subprocess, "run", lambda *_, **__: None)
    assert cli.main(["health"]) == 1
    assert "база не читается" in capsys.readouterr().out
    assert cli.main(["restore", str(tmp_path / "copy.sqlite3")]) == 1
    assert "не настроено" in capsys.readouterr().err


def test_site_is_published_even_when_places_fail(
    db: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    done: list[str] = []
    monkeypatch.setattr(cli, "collect", lambda *_: {"status": "ok"})
    monkeypatch.setattr(cli.dedupe, "run", lambda _: {})
    monkeypatch.setattr(cli.locate, "run", lambda _: 1 / 0)
    for module, name in ((cli.publish, "export"), (cli.publish, "publish"), (cli.backup, "create")):
        monkeypatch.setattr(module, name, lambda *_, name=name: done.append(name) or "ok")
    monkeypatch.setattr(health, "check", lambda _: {})
    args = cli._parser().parse_args(["run"])
    assert cli.daily(Settings(tmp_path), db, args) == 0
    assert done == ["export", "publish", "create"]
    assert any(p.startswith("locate: последний") for p in health.report(db, Settings(tmp_path))["problems"])


def test_one_run_at_a_time(tmp_path: Path) -> None:
    lock = tmp_path / "run.lock"
    with cli.single(lock), pytest.raises(SystemExit) as caught, cli.single(lock):
        pass
    assert caught.value.code == 75


def test_publish_believes_only_the_live_site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(tmp_path)
    (tmp_path / "export").mkdir()
    manifest = {"synthetic": False, "generated_at": "new", "data_at": "today"}
    (tmp_path / "export/manifest.json").write_text(json.dumps(manifest))
    commands: list[str] = []
    monkeypatch.setattr(publish, "command", lambda args, **_: commands.append(Path(args[0]).name))
    monkeypatch.setattr(publish.time, "sleep", lambda _: None)
    monkeypatch.setattr(publish, "fetch", lambda _: {"generated_at": "old"})
    with pytest.raises(StepFailed, match="прежние"):
        publish.publish(settings, tmp_path)
    monkeypatch.setattr(publish, "fetch", lambda _: None)
    with pytest.raises(StepFailed, match="не открывается"):
        publish.publish(settings, tmp_path)
    monkeypatch.setattr(publish, "fetch", lambda _: manifest)
    assert "today" in publish.publish(settings, tmp_path)
    assert commands[:2] == ["build.sh", "wrangler"]


def test_old_history_goes_only_into_empty_database(db: sqlite3.Connection, tmp_path: Path) -> None:
    source = sqlite3.connect(tmp_path / "old.sqlite3")
    source.execute("CREATE TABLE observations(id INTEGER PRIMARY KEY, ts TEXT, url TEXT, data TEXT)")
    url = "https://www.kadis.com.cy/property-123"
    for day, price in ((1, 300_000), (2, 280_000)):
        data = json.dumps({"price": price, "bedrooms": 2, "location": "Tala, Paphos", "title": "Flat"})
        source.execute(
            "INSERT INTO observations(ts, url, data) VALUES (?,?,?)",
            (f"2026-01-0{day}T09:00:00+02:00", url.replace("www.", ""), data),
        )
    source.commit()
    source.close()
    assert import_history(db, tmp_path / "old.sqlite3")["observations"] == 2
    assert import_history(db, tmp_path / "old.sqlite3") == {"skipped": 1}
    kinds = [r[0] for r in db.execute("SELECT kind FROM event ORDER BY id")]
    assert kinds == ["new", "price_down"]
    db.execute("DELETE FROM event")
    db.execute("DELETE FROM run")
    with pytest.raises(StepFailed, match="пустую"):
        import_history(db, tmp_path / "old.sqlite3")


def test_migrations_apply_once_from_any_version(tmp_path: Path) -> None:
    path = tmp_path / "x.sqlite3"
    db = connect(path)
    latest = db.execute("PRAGMA user_version").fetchone()[0]
    obs = Observation(source="vivo", key="1", url="https://example.org/1")
    obs.add("title", "Квартира 2+1 Bed")
    obs.add("price_eur", 300_000)
    obs.add("bedrooms", 1)
    Ingest(db, None).observe(obs, now(), detail=True)
    db.execute("PRAGMA user_version=4")
    assert migrate(db) == latest == migrate(db)
    row = db.execute("SELECT detail_at, current FROM listing").fetchone()
    assert row["detail_at"] is None and "bedrooms" not in json.loads(row["current"])
    db.close()
