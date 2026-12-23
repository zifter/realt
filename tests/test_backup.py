from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from realt import backup
from realt.db import connect
from realt.jobs import Skipped, StepFailed, step


def test_snapshot_of_live_database(tmp_path: Path) -> None:
    live = connect(tmp_path / "live.sqlite3")
    live.execute("INSERT INTO run(kind, started_at) VALUES ('collect', 'x')")
    assert backup.snapshot(tmp_path / "live.sqlite3", tmp_path / "copy.sqlite3")["run"] == 1
    live.close()


def test_damaged_copy_is_reported(tmp_path: Path) -> None:
    broken = tmp_path / "broken.sqlite3"
    broken.write_bytes(b"not a database at all" * 100)
    with pytest.raises(StepFailed):
        backup.check(broken)


def test_only_own_old_files_expire() -> None:
    ours = [f"realt-202601{day:02d}T070000Z.sqlite3.zst.age" for day in range(1, 6)]
    foreign = [
        "realt-20260101T070000Z.sqlite3.zst.age.part",
        "other.db",
        "realt-latest.sqlite3.zst.age",
        "../x",
    ]
    assert backup.expired([*ours, *foreign], 3) == ours[:2]
    assert backup.expired(ours[:2], 3) == []


def test_failed_step_is_logged_and_does_not_raise(db: sqlite3.Connection) -> None:
    def boom() -> str:
        raise StepFailed("нет места")

    assert not step(db, "backup", boom)
    assert step(db, "publish", lambda: "готово")
    assert [tuple(r) for r in db.execute("SELECT name, status, detail FROM job")] == [
        ("backup", "failed", "нет места"),
        ("publish", "ok", "готово"),
    ]


def test_only_own_unfinished_upload_is_cleaned() -> None:
    assert backup.abandoned("realt-20260101T070000Z.sqlite3.zst.age.part")
    assert not backup.abandoned("realt-20260101T070000Z.sqlite3.zst.age")
    assert not backup.abandoned("other.part")


def test_skipped_step_is_neither_success_nor_failure(db: sqlite3.Connection) -> None:
    def early() -> str:
        raise Skipped("рано")

    assert step(db, "digest", early)
    assert db.execute("SELECT status FROM job").fetchone()[0] == "skipped"
