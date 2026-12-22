"""Проверка здоровья: что не обновилось вовремя. Сообщает уведомлением на Маке, кодом выхода и файлом."""

from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
from datetime import UTC, datetime, timedelta
from typing import Any

from realt.db import now
from realt.settings import Settings, config

# Шаг -> через сколько часов без успеха это проблема.
JOB_LIMITS = {"collect": 26, "publish": 26, "backup": 36}
SOURCE_HOURS = 50


def report(db: sqlite3.Connection, settings: Settings) -> dict[str, Any]:
    problems: list[str] = []
    moment = datetime.now(UTC)

    def stale(stamp: str | None, hours: float) -> bool:
        return not stamp or moment - datetime.fromisoformat(stamp) > timedelta(hours=hours)

    jobs = {}
    for name, hours in JOB_LIMITS.items():
        last = db.execute(
            "SELECT status, detail FROM job WHERE name=? AND status<>'running' ORDER BY id DESC LIMIT 1",
            (name,),
        ).fetchone()
        good = db.execute(
            "SELECT MAX(finished_at) FROM job WHERE name=? AND status='ok'", (name,)
        ).fetchone()[0]
        jobs[name] = {"last_ok": good, "status": last["status"] if last else None}
        if stale(good, hours):
            reason = f": {last['detail']}" if last and last["status"] == "failed" else ""
            problems.append(f"{name}: нет успеха больше {hours} ч{reason}")

    sources = {}
    for row in db.execute(
        """SELECT r.source, r.status, r.error, s.last_ok_at FROM source_run r
           LEFT JOIN source_state s ON s.source=r.source
           WHERE r.id IN (SELECT MAX(id) FROM source_run WHERE status<>'running' GROUP BY source)"""
    ):
        sources[row["source"]] = {"status": row["status"], "last_ok": row["last_ok_at"]}
        if stale(row["last_ok_at"], SOURCE_HOURS):
            problems.append(f"источник {row['source']}: {row['status']}: {row['error'] or 'нет данных'}")

    for row in db.execute(
        "SELECT status, COUNT(*) AS n FROM outbox WHERE status IN ('failed','unknown') AND created_at>? GROUP BY status",
        ((moment - timedelta(days=2)).isoformat(),),
    ):
        problems.append(f"Telegram: карточек со статусом {row['status']}: {row['n']}")
    free = shutil.disk_usage(settings.home).free
    if free < 5_000_000_000:
        problems.append("на диске меньше 5 ГБ")
    return {"at": now(), "ok": not problems, "problems": problems, "jobs": jobs, "sources": sources}


def check(db: sqlite3.Connection, settings: Settings) -> dict[str, Any]:
    result = report(db, settings)
    settings.health.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", "utf-8")
    if result["problems"] and config("health").get("notify", True):
        text = "; ".join(result["problems"])[:200].replace("\\", " ").replace('"', "'")
        subprocess.run(
            ["/usr/bin/osascript", "-e", f'display notification "{text}" with title "Realt: монитор требует внимания"'],
            check=False, capture_output=True, timeout=20,
        )  # fmt: skip
    return result
