"""Команда realt: всё управление монитором."""

from __future__ import annotations

import argparse
import fcntl
import json
import logging
import os
import shutil
import sqlite3
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from realt import backup, dedupe, health, locate, publish
from realt.collect import Limits, collect
from realt.db import connect
from realt.jobs import StepFailed, step
from realt.legacy import import_history
from realt.settings import Settings, config
from realt.sources.registry import HELD


@contextmanager
def single(path: Path) -> Iterator[None]:
    """Второй одновременный запуск выходит сразу. Блокировку держит ядро: после сбоя она снимается сама."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("уже работает другой запуск", file=sys.stderr)
            raise SystemExit(75) from None
        yield


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="realt", description="Монитор жилья: Пафос и Лимассол")
    sub = parser.add_subparsers(dest="command", required=True, metavar="команда")
    sub.add_parser("migrate", help="создать или обновить базу")
    p = sub.add_parser("import-legacy", help="перенести историю прежнего монитора")
    p.add_argument("path", type=Path)
    for name, text in (
        ("collect", "только обойти источники"),
        ("run", "обход, склейка, места, публикация, копия — как по расписанию"),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument("sources", nargs="*", help="по умолчанию все")
        p.add_argument("--details", type=int, help="сколько карточек открыть у каждого источника")
        p.add_argument("--seconds", type=float, default=2400, help="потолок времени на источник")
        p.add_argument("--requests", type=int, default=1500, help="потолок запросов на источник")
        p.add_argument("--workers", type=int, default=3, help="сколько разных сайтов обходить одновременно")
        p.add_argument("--force", action="store_true", help="не ждать срока следующего обхода каталога")
    sub.add_parser("dedupe", help="склеить объявления одного объекта")
    sub.add_parser("locate", help="определить место каждого объекта")
    sub.add_parser("export", help="собрать выгрузку для сайта")
    sub.add_parser("publish", help="выгрузить, собрать сайт и опубликовать")
    sub.add_parser("backup", help="зашифрованная копия базы на сервер")
    p = sub.add_parser("restore", help="восстановить копию в отдельный файл")
    p.add_argument("destination", type=Path)
    p.add_argument("--name", help="имя копии, по умолчанию последняя")
    p.add_argument("--local", action="store_true", help="взять локальную копию вместо серверной")
    p = sub.add_parser("digest", help="утренние карточки в Telegram")
    p.add_argument(
        "--preview", type=Path, metavar="КАТАЛОГ", help="только собрать картинки, ничего не отправлять"
    )
    p.add_argument("--days", type=int, default=7, help="для предпросмотра: за сколько дней искать варианты")
    sub.add_parser("health", help="проверить, что всё обновляется")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stderr)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = Settings.load()
    if args.command == "health":  # эти две команды нужны как раз тогда, когда база сломана
        result = health.check(settings)
        _print(result)
        return int(not result["ok"])
    if args.command == "restore":
        return _guard(lambda: _print(backup.restore(settings, args.destination, args.name, local=args.local)))
    db = connect(settings.db)
    try:
        return _guard(lambda: _dispatch(args, settings, db))
    finally:
        db.close()


def _guard(action: Callable[[], int | None]) -> int:
    try:
        return action() or 0
    except StepFailed as error:
        print(f"ошибка: {error}", file=sys.stderr)
        return 1


def _dispatch(args: argparse.Namespace, settings: Settings, db: sqlite3.Connection) -> int:
    match args.command:
        case "migrate":
            print("база готова")
        case "import-legacy":
            with single(settings.lock):
                _print(import_history(db, args.path))
        case "collect":
            with single(settings.lock):
                result = collect(settings.db, args.sources, _limits(args))
            _print(result)
            return int(result["status"] == "failed")
        case "run":
            with single(settings.lock):
                return daily(settings, db, args)
        case "dedupe":
            with single(settings.lock):
                _print(dedupe.run(db))
        case "locate":
            with single(settings.lock):
                return int(not step(db, "locate", lambda: json.dumps(locate.run(db))))
        case "export":
            with single(settings.lock):
                print(publish.export(settings, db))
        case "publish":
            with single(settings.lock):
                ok = step(db, "export", lambda: publish.export(settings, db))
                return int(not (ok and step(db, "publish", lambda: publish.publish(settings))))
        case "backup":
            return int(not step(db, "backup", lambda: backup.create(settings)))
        case "digest":
            return _digest(args, settings, db)
    return 0


def daily(settings: Settings, db: sqlite3.Connection, args: argparse.Namespace) -> int:
    """Полный цикл. Если обход не удался целиком, прежний сайт остаётся как есть."""

    def crawl() -> str:
        result = collect(settings.db, args.sources, _limits(args))
        if result["status"] == "failed":
            raise StepFailed("ни один источник не ответил")
        return json.dumps(result, ensure_ascii=False)

    rotate(settings.home / "logs")
    good = step(db, "collect", crawl)
    good = good and step(db, "dedupe", lambda: json.dumps(dedupe.run(db)))
    if good:  # сбой этого шага оставляет прежние места и публикацию не отменяет; его покажет health
        step(db, "locate", lambda: json.dumps(locate.run(db)))
    good = good and step(db, "export", lambda: publish.export(settings, db))
    good = good and step(db, "publish", lambda: publish.publish(settings))
    since = (datetime.now(UTC) - timedelta(hours=20)).isoformat(timespec="seconds")
    if not db.execute(
        "SELECT 1 FROM job WHERE name='backup' AND status='ok' AND finished_at>?", (since,)
    ).fetchone():
        step(db, "backup", lambda: backup.create(settings))  # сбой копии не отменяет обход и публикацию
    health.check(settings)
    return int(not good)


def _digest(args: argparse.Namespace, settings: Settings, db: sqlite3.Connection) -> int:
    from realt import digest
    from realt.analytics import Analysis, Pick, Shown, load_criteria, pick_top

    def make(moment: datetime, days: int | None = None) -> tuple[Analysis, list[Pick]]:
        row = db.execute("SELECT MAX(started_at) FROM job WHERE name='digest' AND status='ok'").fetchone()
        weekly = moment.isoweekday() == 7
        since = (
            moment - timedelta(days=days or 7)
            if days or weekly or not row[0]
            else datetime.fromisoformat(row[0])
        )
        shown = {
            r["object_id"]: Shown(r["shown_at"], r["price_eur"])
            for r in db.execute(
                "SELECT object_id, MAX(shown_at) AS shown_at, price_eur FROM digest_shown GROUP BY object_id"
            )
        }
        analysis = digest.known(db, moment.astimezone(UTC))
        path = Path(config("digest").get("criteria", "~/.config/realt/criteria.toml")).expanduser()
        # Только прочитанные целиком: по одной строке каталога не видно, готово ли жильё.
        opened = {
            r[0]
            for r in db.execute(
                """SELECT DISTINCT object_id, source FROM listing
                   WHERE detail_at IS NOT NULL OR source LIKE 'tg\\_%' ESCAPE '\\'"""
            )
            if r["source"] not in HELD
        }
        picks = pick_top(analysis, shown, load_criteria(path), since, limit=40)
        # Без числа спален вариант не сравнить с пожеланиями: чаще всего это студия.
        return analysis, [
            p for p in picks if p.object_id in opened and analysis.items[p.object_id].bedrooms is not None
        ][:3]

    if args.preview:
        analysis, picks = make(datetime.now(digest.CYPRUS), args.days)
        for path in digest.preview(db, analysis, picks, args.preview):
            print(path)
        return 0
    with single(settings.home / "digest.lock"):
        return int(not step(db, "digest", lambda: digest.run(settings, db, make)))


def rotate(folder: Path, limit: int = 5_000_000) -> None:
    """Журналы launchd растут без конца: большой обрезаем, прежний держим рядом."""
    for path in folder.glob("*.log"):
        if path.stat().st_size > limit:
            shutil.copyfile(path, path.with_suffix(".log.1"))
            os.truncate(path, 0)


def _limits(args: argparse.Namespace) -> Limits:
    return Limits(args.details, args.seconds, args.requests, args.workers, args.force)


def _print(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False))


if __name__ == "__main__":
    raise SystemExit(main())
