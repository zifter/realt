"""Ежедневная работа: апдейт, проверка здоровья, публикация, перенос истории, миграции. Сети нет."""

from __future__ import annotations

import json
import shutil
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from analytics.helpers import item as flat
from conftest import crawled

from realt import cards, cli, digest, health, publish
from realt.analytics import Analysis, Criteria, Pick, analyse, pick_top
from realt.db import connect, migrate, now
from realt.ingest import REREAD, Ingest
from realt.jobs import Skipped, StepFailed, step
from realt.legacy import import_history
from realt.model import Gone, Observation, Origin
from realt.settings import Settings
from realt.sources.registry import CHANGE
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
        monkeypatch.setattr(digest, "view", lambda *_: SimpleNamespace(price="300 000 €", old_price=None, price_note="НДС не нужен", facts="Квартира", place="Тала", clarify=None))  # fmt: skip
        monkeypatch.setattr(Bot, "load", classmethod(lambda _: Bot("t", "c")))
        monkeypatch.setattr(Bot, "send", lambda _, payload: self.sent.append(payload) or Reply("sent", 7))

    def make(self, moment: datetime) -> tuple[Any, list[Any]]:
        self.asked.append(moment)
        items = {i: flat(i, price_eur=p, vat="none") for i, p in self.prices.items()}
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


def test_wrong_address_is_fixed_the_same_morning(fakes: Fakes, monkeypatch: pytest.MonkeyPatch) -> None:
    good = Bot.send
    monkeypatch.setattr(Bot, "send", lambda *_: Reply("refused", error="HTTP 400: message thread not found"))
    with pytest.raises(StepFailed, match=r"адрес не принят.*thread not found"):
        fakes.run()
    monkeypatch.setattr(Bot, "send", good)
    assert fakes.run() == "отправлено: 3"
    assert len(fakes.asked) == 1  # те же карточки, а не новый отбор


def test_yesterdays_refused_cards_do_not_spoil_today(fakes: Fakes) -> None:
    fakes.db.execute(
        "INSERT INTO outbox(dedupe_key, batch, created_at, expires_at, payload) VALUES ('old', 'old', ?, ?, '{}')",
        ("2020-01-01T07:00:00+00:00", "2020-01-01T09:00:00+00:00"),
    )
    assert fakes.run() == "отправлено: 3"
    assert fakes.db.execute("SELECT status FROM outbox WHERE batch='old'").fetchone()[0] == "expired"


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


def test_telegram_and_site_call_one_object_the_same(db: sqlite3.Connection) -> None:
    """Скрытый источник знает про НДС больше сайта, но вывод о цене у объекта всё равно один."""
    moment = datetime.now(UTC)

    def put(source: str, key: str, price: int, size: int, vat: str | None) -> int:
        obs = Observation(source=source, key=key, url=f"https://example.org/{source}/{key}")
        fields = {
            "district": "paphos", "kind": "apartment", "bedrooms": 2, "covered_m2": size, "area_raw": "Tala",
            "price_eur": price, "vat": vat, "condition": "new", "year_built": moment.year,
        }  # fmt: skip
        for name, value in fields.items():
            obs.add(name, value)
        return Ingest(db, None).observe(obs, now())

    for n in range(60):
        put("offer", str(n), 300_000 + 1_500 * n, 80 + n % 15, "extra")
    same = [put("offer", "mine", 330_000, 86, "included"), put("fox", "mine", 262_000, 86, "extra")]
    db.execute("INSERT INTO object(id, created_at) VALUES (1, 'x')")
    db.executemany("UPDATE listing SET object_id=1 WHERE id=?", [(i,) for i in same])
    site, group = analyse(db, moment), digest.known(db, moment)
    shown = [i for i, x in site.items.items() if x.public]
    assert len(shown) == 61
    assert all(group.valuations[i] == site.valuations[i] for i in shown)
    # Карточка с другим выводом, чем на сайте, не уходит вовсе.
    judged = {i: v["verdict"] for i, v in Analysis(group.items, moment).valuations.items()}
    assert group.disputed == {i for i in shown if judged[i] != site.valuations[i]["verdict"]}
    assert 1 in group.disputed
    early = moment - timedelta(days=1)
    items = {i: replace(x, listed_at=moment.isoformat()) for i, x in group.items.items()}
    alone, agreed = (
        {p.object_id for p in pick_top(a, {}, Criteria(min_score=0), early, limit=100)}
        for a in (Analysis(items, moment), Analysis(items, moment, group.site))
    )
    assert 1 in alone and agreed and 1 not in agreed


def card(verdict: str = "near", price: int = 320_000, **fields: Any) -> tuple[Any, Any, Any]:
    """Объект, отбор и готовая карточка по его полям."""
    subject = flat(1, **({"price_eur": price, "last_seen": "2026-01-05T10:00:00+00:00"} | fields))
    pick = Pick(
        object_id=1, reason="price_down" if subject.price_from else "new", score=70, parts={}, price_eur=price,
        full_eur=subject.full_eur or 0, old_price_eur=subject.price_from, why="Цена как у 20 похожих", clarify=(),
    )  # fmt: skip
    analysis: Any = SimpleNamespace(brief=lambda _: {"verdict": verdict, "diff_pct": -9.6, "n": 20})
    return subject, pick, digest.view(subject, pick, analysis, MORNING, "1 из 1", None)


def test_card_does_not_contradict_itself() -> None:
    fields = {"sources": ("tg_paphos",), "year_built": None, "condition": None, "vat": None, "area_id": None}
    near, below = card("near", **fields)[2], card("below", **fields)[2]
    assert [label for _, label in near.stats] == ["за м²"]
    assert [label for _, label in below.stats] == ["за м²", "к 20 похожим"]
    assert near.footer.startswith("Сообщение от 5 января")


def test_card_shows_full_price_next_to_the_listed_one() -> None:
    subject, pick, shown = card(price=300_000, vat="extra", price_from=310_000, covered_m2=80)
    assert shown.price == cards.money(357_000) and shown.old_price is None
    assert shown.badge == f"Дешевле на {cards.money(10_000)}"
    assert shown.price_note == (
        f"с НДС 19\u00a0% · в объявлении {cards.money(300_000)}, было {cards.money(310_000)}"
    )
    assert shown.stats[0] == (cards.money(4462), "за м² с НДС")
    text = digest.caption(subject, pick, shown)
    assert cards.money(357_000) in text and cards.money(300_000) in text
    assert f"Если вам положена льгота 5\u00a0% на основное жильё: примерно {cards.money(315_000)}." in text


@pytest.mark.parametrize(
    ("fields", "note"),
    [
        ({"vat": "included", "condition": "resale"}, "НДС включён"),
        ({"vat": "none"}, "НДС не нужен"),
        ({"vat": None, "condition": "resale"}, "НДС не указан"),
        (
            {"vat": None, "condition": "off_plan"},
            "НДС не указан: жильё новое, налог, скорее всего, добавится",
        ),
        ({"vat": "included"}, "НДС включён, если верить объявлению: лучше проверить"),
    ],
)
def test_card_adds_nothing_unless_told_the_tax_is_on_top(fields: dict[str, Any], note: str) -> None:
    subject, pick, shown = card(price=300_000, price_from=310_000, **fields)
    assert (shown.price, shown.old_price, shown.price_note) == (
        cards.money(300_000), cards.money(310_000), note,
    )  # fmt: skip
    assert "льгота" not in digest.caption(subject, pick, shown)


def test_undelivered_cards_are_not_reported_as_sent(fakes: Fakes, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Bot, "send", lambda *_: Reply("retry", wait=1_000_000_000))
    with pytest.raises(StepFailed, match="отправка"):
        fakes.run()


def test_week_in_review_counts_only_the_chosen_prices(db: sqlite3.Connection) -> None:
    def item(price: int, **more: Any) -> Any:
        fields = {"district": "paphos", "covered_m2": price / 3000, "vat": "none", "listed_at": None}
        return flat(1, price_eur=price, **(fields | more))

    recent = (MORNING - timedelta(days=1)).astimezone(UTC).isoformat(timespec="seconds")
    live = [item(300_000) for _ in range(9)] + [item(400_000, vat="extra")]
    live += [
        item(280_000, listed_at=recent),
        item(290_000, price_changed_at=recent, price_from=310_000),
        item(600_000, listed_at=recent),
    ]
    sold = [item(350_000, ended_at=recent), item(700_000, ended_at=recent)]
    analysis: Any = SimpleNamespace(on_sale=live, items=dict(enumerate([*live, *sold])))
    text = digest.weekly(db, analysis, MORNING)
    assert text and "450 тыс. €: 12. Новых за неделю: 1, подешевели: 1, сняты: 1." in text
    assert "Вместе с НДС дороже 450 тыс. €: 1." in text  # 400 000 € «+ НДС» — это 476 000 €
    assert "(12 объявл.)" in text
    for days, told in ((-1, False), (3, True), (10, False)):  # объясняем скачок один раз
        moment = datetime.combine(CHANGE.day + timedelta(days=days), MORNING.timetz())
        assert (CHANGE.text in (digest.weekly(db, analysis, moment) or "")) is told


@pytest.mark.parametrize(
    ("hours", "told"),
    [
        ({}, False),
        ({"limassol/house": 38}, False),  # один обход не удался
        ({"limassol/house": 72}, True),  # одна часть каталога не читается, остальные читаются
        (
            dict.fromkeys(("paphos/apartment", "paphos/house", "limassol/apartment", "limassol/house"), 200),
            True,
        ),
    ],
)
def test_week_in_review_admits_gaps(db: sqlite3.Connection, hours: dict[str, int], told: bool) -> None:
    """Агентство не читается несколько дней — обзор говорит, что числа неполные. Неудачные попытки чтением не считаем."""

    def scan(source: str, part: str, ago: float, complete: int) -> None:
        at = (MORNING - timedelta(hours=ago)).astimezone(UTC).isoformat(timespec="seconds")
        run = db.execute("INSERT INTO run(kind, started_at) VALUES ('collect', ?)", (at,)).lastrowid
        db.execute(
            "INSERT INTO segment_scan(source, segment, run_id, started_at, finished_at, complete) VALUES (?,?,?,?,?,?)",
            (source, f"{part}/200000-450000", run, at, at, complete),
        )

    for part in ("paphos/apartment", "paphos/house", "limassol/apartment", "limassol/house"):
        scan("offer", part, 2, 1)
        scan("vivo", part, hours.get(part, 2), 1)
        scan("vivo", part, 1, int(part not in hours))
        scan("buycyprus", part, 500, 1)  # выключен: его молчание обзор не портит
    live = [
        flat(n, district=district, bedrooms=beds, price_eur=300_000, vat="extra", covered_m2=80)
        for n, (district, beds) in enumerate([(d, b) for d in ("paphos", "limassol") for b in (2, 3)] * 10)
    ]
    analysis: Any = SimpleNamespace(on_sale=live, items=dict(enumerate(live)))
    text = digest.weekly(db, analysis, MORNING)
    assert text
    assert (digest.GAPS in text) is told
    if told:  # сразу под числами, о которых речь
        lines = text.split("\n")
        assert "сняты: " in lines[lines.index(digest.GAPS) - 1]
    # Самый длинный обзор, даже с пояснением о новых источниках, короче подписи к картинке, а не только сообщения.
    assert len(text) + len(CHANGE.text) < 1024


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


def test_health_sees_an_interrupted_night(db: sqlite3.Connection, tmp_path: Path) -> None:
    def crawl(hours: float, status: str) -> datetime:
        at = datetime.now(UTC) - timedelta(hours=hours)
        db.execute(
            "INSERT INTO run(kind, started_at, status) VALUES ('collect', ?, ?)",
            (at.isoformat(timespec="seconds"), status),
        )
        return at.astimezone(health.CYPRUS)

    def problems() -> list[str]:
        found: list[str] = health.report(db, Settings(tmp_path))["problems"]
        return found

    for name in health.JOB_LIMITS:
        step(db, name, lambda: "ok")
    crawl(30, "interrupted")  # о позавчерашнем уже сообщили
    crawl(1, "running")  # идёт прямо сейчас
    assert problems() == []
    night = crawl(10, "interrupted")
    crawl(3, "ok")  # утренний обход прошёл, но ночь всё равно не дочитана
    assert problems() == [f"обход, начатый {night:%d.%m в %H:%M}, прерван: часть карточек не прочитана"]
    crawl(9, "running")  # компьютер выключился, а нового обхода ещё не было
    assert len(problems()) == 2


@pytest.mark.parametrize(
    ("runs", "told"),
    [("ok partial", 0), ("partial ok", 0), ("partial partial", 1), ("partial ok partial", 1), ("partial partial ok", 0)],
)  # fmt: skip
def test_health_sees_a_source_read_only_in_part(
    db: sqlite3.Connection, tmp_path: Path, runs: str, told: int
) -> None:
    for name in health.JOB_LIMITS:
        step(db, name, lambda: "ok")
    db.execute("INSERT INTO source_state(source, last_ok_at) VALUES ('offer', ?)", (now(),))
    for status in runs.split():
        run = db.execute(
            "INSERT INTO run(kind, started_at, status) VALUES ('collect', ?, 'ok')", (now(),)
        ).lastrowid
        db.execute(
            "INSERT INTO source_run(run_id, source, started_at, status, error) VALUES (?,'offer',?,?,?)",
            (run, now(), status, None if status == "ok" else "карточки: 8 ошибок подряд"),
        )
    problems = health.report(db, Settings(tmp_path))["problems"]
    assert len(problems) == told
    assert all("источник offer: не прочитан полностью в 2 обходах" in p and "8 ошибок" in p for p in problems)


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
    (tmp_path / "web/dist/assets").mkdir(parents=True)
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


def test_site_keeps_files_of_the_previous_version_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Старая страница ещё минуту живёт в сети и просит свои файлы."""
    settings, assets, sent = Settings(tmp_path), tmp_path / "web/dist/assets", []
    (tmp_path / "export").mkdir()
    manifest = {"synthetic": False, "generated_at": "new", "data_at": "today"}
    (tmp_path / "export/manifest.json").write_text(json.dumps(manifest))
    names: list[str] = []

    def run(args: list[str], **_: object) -> None:
        if args[0].endswith("build.sh"):  # сборка каждый раз начинает с пустого каталога
            shutil.rmtree(assets, ignore_errors=True)
            assets.mkdir(parents=True)
            for name in names:
                (assets / name).write_text(name)
        else:
            sent.append(sorted(f.name for f in assets.iterdir()))

    monkeypatch.setattr(publish, "command", run)
    monkeypatch.setattr(publish.time, "sleep", lambda _: None)
    monkeypatch.setattr(publish, "fetch", lambda _: manifest)
    for names in (["a.js", "font"], ["b.js", "font"], ["b.js", "font"], ["c.js", "font"]):  # noqa: B007
        publish.publish(settings, tmp_path)
    assert sent == [["a.js", "font"], ["a.js", "b.js", "font"], ["b.js", "font"], ["b.js", "c.js", "font"]]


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


def test_offer_own_number_is_dropped_and_the_card_is_read_again(tmp_path: Path) -> None:
    db = connect(tmp_path / "x.sqlite3")
    latest = db.execute("PRAGMA user_version").fetchone()[0]
    for source, key, number in (
        ("offer", "852823", "852823"),
        ("offer", "852824", "85303"),
        ("kadis", "19", "19"),
    ):
        obs = Observation(source=source, key=key, url=f"https://example.org/{key}")
        obs.add("title", "Квартира")
        obs.add("price_eur", 300_000)
        obs.add("refs", [number], number, "detail")
        Ingest(db, None).observe(obs, now(), detail=True)
    events = db.execute("SELECT count(*) FROM event").fetchone()[0]
    db.execute("PRAGMA user_version=15")
    assert migrate(db) == latest
    rows = {r["key"]: r for r in db.execute("SELECT key, detail_at, current FROM listing")}
    assert {k: json.loads(r["current"]).get("refs") for k, r in rows.items()} == {
        "852823": None,
        "852824": ["85303"],
        "19": ["19"],
    }
    assert [k for k, r in rows.items() if r["detail_at"].startswith("2026-01-01")] == ["852823"]
    assert db.execute("SELECT count(*) FROM listing_fact WHERE field='refs'").fetchone()[0] == 2
    assert db.execute("SELECT count(*) FROM event").fetchone()[0] == events
    db.close()


def test_sunshine_gets_right_addresses_and_loses_false_events(tmp_path: Path) -> None:
    db = connect(tmp_path / "x.sqlite3")
    latest = db.execute("PRAGMA user_version").fetchone()[0]
    site = "https://www.sunshineluxuryvillas.com/properties-for-sale-cyprus"
    ingest = Ingest(db, None)
    for key, place in (("LESZV45", "Villa-in-Souni"), ("GIG-1", "Flat-in-"), ("AB-9", "Flat-in-Tala")):
        obs = Observation(source="sunshine", key=key, url=f"{site}/{place}-ref{key}/")
        obs.add("price_eur", 300_000)
        obs.add("district", "limassol")
        ident = ingest.observe(obs, "2026-12-23T10:00:00+00:00")
        ingest.gone(ident, Gone(reason="http_404"), "2026-12-24T05:00:00+00:00")
    db.execute("PRAGMA user_version=17")
    assert migrate(db) == latest
    rows = {r["key"]: (r["status"], r["url"].removeprefix(site)) for r in db.execute("SELECT * FROM listing")}
    assert rows == {
        "LESZV45/2": ("active", "/Villa-in-Souni-refLESZV45/2/"),
        "GIG-1": ("active", "/Flat-in-Limassol-refGIG-1/"),
        "AB-9": ("removed", "/Flat-in-Tala-refAB-9/"),
    }
    events = db.execute("SELECT kind, COUNT(*) FROM event GROUP BY kind").fetchall()
    assert [tuple(e) for e in events] == [("new", 3), ("removed", 1)]
    db.close()


def test_flats_with_unknown_or_guessed_floor_are_read_again(tmp_path: Path) -> None:
    db = connect(tmp_path / "x.sqlite3")
    latest = db.execute("PRAGMA user_version").fetchone()[0]
    ingest = Ingest(db, None)
    flats: dict[str, tuple[int | None, Origin, str | None]] = {
        "unknown": (None, "text", None), "guessed": (1, "text", None), "field": (2, "detail", None),
        "penthouse": (None, "text", "penthouse"),
    }  # fmt: skip
    for source in ("domus", "vivo", "kadis"):
        for key, (floor, origin, subtype) in flats.items():
            obs = Observation(source=source, key=key, url=f"https://example.org/{source}/{key}")
            for name, value in (("kind", "apartment"), ("price_eur", 300_000), ("subtype", subtype)):
                obs.add(name, value)
            obs.add("floor", floor, origin=origin)
            ingest.observe(obs, now(), detail=True)
    db.execute("PRAGMA user_version=18")
    assert migrate(db) == latest
    again = db.execute("SELECT source, key FROM listing WHERE detail_at=? ORDER BY 1", (REREAD,)).fetchall()
    assert [tuple(r) for r in again] == [("domus", "unknown"), ("vivo", "guessed")]
    db.close()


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
