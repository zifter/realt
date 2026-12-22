"""Шаги эксплуатации. Каждый записывается в журнал; сбой одного шага не отменяет остальные."""

from __future__ import annotations

import logging
import sqlite3
import subprocess
from collections.abc import Callable
from pathlib import Path

from realt.db import now, tx

log = logging.getLogger("realt.jobs")


class StepFailed(Exception):
    """Понятная причина сбоя шага: попадает в журнал и в проверку здоровья."""


class Skipped(Exception):
    """Шаг не выполнялся: не время или уже сделано. Не успех и не сбой."""


def step(db: sqlite3.Connection, name: str, action: Callable[[], str]) -> bool:
    with tx(db):
        ident = db.execute("INSERT INTO job(name, started_at) VALUES (?,?)", (name, now())).lastrowid
    try:
        status, detail = "ok", action()
    except Skipped as reason:
        status, detail = "skipped", str(reason)
        log.info("%s: %s", name, detail)
    except Exception as error:  # журнал важнее: следующие шаги должны выполниться
        status, detail = (
            "failed",
            str(error) if isinstance(error, StepFailed) else f"{type(error).__name__}: {error}",
        )
        log.error("%s: %s", name, detail, exc_info=not isinstance(error, StepFailed))
    else:
        log.info("%s: %s", name, detail)
    with tx(db):
        db.execute(
            "UPDATE job SET finished_at=?, status=?, detail=? WHERE id=?",
            (now(), status, detail[:500], ident),
        )
    return status != "failed"


def command(
    args: list[str], *, cwd: Path | None = None, timeout: float = 600, env: dict[str, str] | None = None
) -> str:
    """Внешняя программа. В ошибке — только имя программы и хвост вывода, без полной команды."""
    try:
        done = subprocess.run(
            args, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout, check=False
        )
    except FileNotFoundError:
        raise StepFailed(f"нет программы {Path(args[0]).name}") from None
    except subprocess.TimeoutExpired:
        raise StepFailed(f"{Path(args[0]).name}: не уложилась в {timeout:.0f} с") from None
    if done.returncode:
        tail = " ".join((done.stderr or done.stdout).split())[-300:]
        raise StepFailed(f"{Path(args[0]).name}: код {done.returncode}: {tail}")
    return done.stdout
