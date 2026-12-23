from __future__ import annotations

import sqlite3
from collections.abc import Iterator

import pytest

from realt.db import connect


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    connection = connect(":memory:")
    yield connection
    connection.close()


def crawled(db: sqlite3.Connection, start: str, end: str) -> None:
    """Завершённый прогон, который обошёл кусок каталога целиком."""
    run = db.execute(
        "INSERT INTO run(kind, started_at, finished_at, status) VALUES ('collect', ?, ?, 'ok')", (start, end)
    ).lastrowid
    db.execute(
        "INSERT INTO segment_scan(source, segment, run_id, started_at, finished_at, complete) VALUES ('offer', 's', ?, ?, ?, 1)",
        (run, start, end),
    )
