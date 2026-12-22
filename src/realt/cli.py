"""Команда realt: всё управление монитором."""

from __future__ import annotations

import argparse
import fcntl
import json
import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from realt.settings import Settings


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="realt", description="Монитор жилья: Пафос и Лимассол")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate", help="создать или обновить базу")
    p = sub.add_parser("import-legacy", help="перенести историю прежнего монитора")
    p.add_argument("path", type=Path)
    p = sub.add_parser("collect", help="обойти источники")
    p.add_argument("sources", nargs="*")
    p.add_argument("--details", type=int, help="сколько карточек открыть у каждого источника")
    p.add_argument("--seconds", type=float, default=3000)
    p.add_argument("--requests", type=int, default=1500)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--force", action="store_true", help="не ждать срока следующего обхода")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stderr)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = Settings.load()

    if args.command == "migrate":
        from realt.db import connect

        connect(settings.db).close()
    elif args.command == "import-legacy":
        from realt.db import connect
        from realt.legacy import import_history

        with single(settings.lock):
            print(json.dumps(import_history(connect(settings.db), args.path), ensure_ascii=False))
    elif args.command == "collect":
        from realt.collect import Limits, collect

        limits = Limits(args.details, args.seconds, args.requests, args.workers, args.force)
        with single(settings.lock):
            result = collect(settings.db, args.sources, limits)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["status"] != "failed" else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
