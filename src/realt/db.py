"""SQLite: подключение и миграции."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def connect(path: Path | str, *, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
    else:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    db.isolation_level = None  # транзакции — только явно, через tx()
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA cache_size=-16000")
    if not readonly:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        migrate(db)
    return db


def migrations() -> list[tuple[int, str, str]]:
    found = []
    for item in resources.files("realt.migrations").iterdir():
        if item.name.endswith(".sql"):
            found.append((int(item.name.split("_", 1)[0]), item.name, item.read_text("utf-8")))
    return sorted(found)


def migrate(db: sqlite3.Connection) -> int:
    """Каждая миграция — одна транзакция; версия читается под блокировкой, чтобы не применить её дважды."""
    for number, name, sql in migrations():
        if number <= _version(db):
            continue
        try:
            with tx(db):
                if number > _version(db):
                    for statement in _statements(sql):
                        db.execute(statement)
                    db.execute(f"PRAGMA user_version={number}")
        except sqlite3.Error as error:
            raise RuntimeError(f"migration {name} failed: {error}") from error
    return _version(db)


def _version(db: sqlite3.Connection) -> int:
    return int(db.execute("PRAGMA user_version").fetchone()[0])


def _statements(sql: str) -> Iterator[str]:
    buffer = ""
    for line in sql.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            yield buffer
            buffer = ""
    if buffer.strip():
        yield buffer


def last_crawl(db: sqlite3.Connection) -> str | None:
    """Конец последнего прогона, который обошёл хоть один кусок каталога. Прогон вхолостую свежести не добавляет."""
    row = db.execute(
        """SELECT MAX(finished_at) FROM run WHERE kind='collect' AND status IN ('ok','partial')
           AND EXISTS (SELECT 1 FROM segment_scan s WHERE s.run_id=run.id AND s.complete=1)"""
    ).fetchone()
    return str(row[0]) if row[0] else None


@contextmanager
def tx(db: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Явная транзакция. Вложенный вызов присоединяется к внешней."""
    if db.in_transaction:
        yield db
        return
    db.execute("BEGIN IMMEDIATE")
    try:
        yield db
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")
