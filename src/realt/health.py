"""Проверка здоровья: что не обновилось вовремя. Сообщает уведомлением на Маке, кодом выхода и файлом."""

from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from realt.db import connect, now
from realt.settings import Settings, config

# Шаг -> через сколько часов без успеха это проблема.
JOB_LIMITS = {"collect": 26, "locate": 26, "publish": 26, "backup": 36, "digest": 50}
SOURCE_HOURS = 50
# Последний обход источника неполный, и до него один из двух был таким же: уже не случайность. Два подряд сюда входят, а
# «через раз» бывает у сайтов с каталогом раз в сутки: вечером он не дочитан, утром читаются только карточки.
LAST_RUNS, BAD_RUNS = 3, 2
CRAWL_HOURS = 6  # дольше обход не идёт: если не закончился, его уже никто не ведёт
CYPRUS = ZoneInfo("Asia/Nicosia")


def report(db: sqlite3.Connection, settings: Settings) -> dict[str, Any]:
    problems: list[str] = []
    moment = datetime.now(UTC)

    def stale(stamp: str | None, hours: float) -> bool:
        return not stamp or moment - datetime.fromisoformat(stamp) > timedelta(hours=hours)

    # У только что установленного монитора шаги ещё не успели выполниться — это не поломка.
    born = db.execute("SELECT MIN(started_at) FROM run").fetchone()[0]
    jobs = {}
    for name, hours in JOB_LIMITS.items():
        last = db.execute(
            """SELECT status, detail FROM job WHERE name=? AND status NOT IN ('running','skipped')
               ORDER BY id DESC LIMIT 1""",
            (name,),
        ).fetchone()
        good = db.execute(
            "SELECT MAX(finished_at) FROM job WHERE name=? AND status='ok'", (name,)
        ).fetchone()[0]
        jobs[name] = {"last_ok": good, "status": last["status"] if last else None}
        if last and last["status"] == "failed":
            problems.append(f"{name}: последний запуск не удался: {last['detail']}")
        elif stale(good or born, hours):
            problems.append(f"{name}: нет успеха больше {hours} ч")

    sources = {}
    for row in db.execute(
        """SELECT r.source, r.status, r.error, s.last_ok_at FROM source_run r
           LEFT JOIN source_state s ON s.source=r.source
           WHERE r.id IN (SELECT MAX(id) FROM source_run WHERE status<>'running' GROUP BY source)"""
    ):
        sources[row["source"]] = {"status": row["status"], "last_ok": row["last_ok_at"]}
        if stale(row["last_ok_at"], SOURCE_HOURS):
            problems.append(f"источник {row['source']}: {row['status']}: {row['error'] or 'нет данных'}")
            continue
        recent = db.execute(
            "SELECT status, error FROM source_run WHERE source=? AND status<>'running' ORDER BY id DESC LIMIT ?",
            (row["source"], LAST_RUNS),
        ).fetchall()
        bad = [r for r in recent if r["status"] != "ok"]
        if len(bad) >= BAD_RUNS and bad[0] is recent[0]:
            problems.append(
                f"источник {row['source']}: не прочитан полностью в {len(bad)} обходах из {len(recent)}: "
                f"{bad[0]['error'] or bad[0]['status']}"
            )

    # Следующий удачный обход закрывает прерванный по срокам, но недочитанные карточки от этого не появились.
    day, crawl = (moment - timedelta(hours=h) for h in (24, CRAWL_HOURS))
    for row in db.execute(
        """SELECT started_at FROM run WHERE kind='collect' AND started_at>?
           AND (status='interrupted' OR (status='running' AND started_at<?)) ORDER BY id""",
        (day.isoformat(timespec="seconds"), crawl.isoformat(timespec="seconds")),
    ):
        local = datetime.fromisoformat(row["started_at"]).astimezone(CYPRUS)
        problems.append(f"обход, начатый {local:%d.%m в %H:%M}, прерван: часть карточек не прочитана")

    for row in db.execute(
        "SELECT status, COUNT(*) AS n FROM outbox WHERE status IN ('failed','unknown') AND created_at>? GROUP BY status",
        ((moment - timedelta(days=2)).isoformat(),),
    ):
        problems.append(f"Telegram: карточек со статусом {row['status']}: {row['n']}")
    free = shutil.disk_usage(settings.home).free
    if free < 5_000_000_000:
        problems.append("на диске меньше 5 ГБ")
    return {"at": now(), "ok": not problems, "problems": problems, "jobs": jobs, "sources": sources}


def check(settings: Settings) -> dict[str, Any]:
    """База открывается только на чтение: проверка работает и тогда, когда база повреждена."""
    try:
        db = connect(settings.db, readonly=True)
        try:
            if (state := db.execute("PRAGMA quick_check(1)").fetchone()[0]) != "ok":
                raise sqlite3.DatabaseError(state)
            result = report(db, settings)
        finally:
            db.close()
    except sqlite3.Error as error:
        problem = f"база не читается: {error}"[:200]
        result = {"at": now(), "ok": False, "problems": [problem], "jobs": {}, "sources": {}}
    settings.home.mkdir(parents=True, exist_ok=True, mode=0o700)
    settings.health.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", "utf-8")
    if result["problems"] and config("health").get("notify", True):
        text = "; ".join(result["problems"])[:200].replace("\\", " ").replace('"', "'")
        subprocess.run(
            ["/usr/bin/osascript", "-e", f'display notification "{text}" with title "Realt: монитор требует внимания"'],
            check=False, capture_output=True, timeout=20,
        )  # fmt: skip
    return result
