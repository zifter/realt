"""Доставка выгрузки на сайт: сборка статики и публикация в Cloudflare.

Единственное место, которое знает способ доставки. Чтобы перейти на API, заменяется этот модуль, а не экспорт.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

import realt
from realt.jobs import StepFailed, command
from realt.settings import Settings

SITE = "https://realt.zifter.dev"
APP = Path(realt.__file__).resolve().parents[2]


def export(settings: Settings, db: sqlite3.Connection) -> str:
    from realt.analytics import analyse
    from realt.export import Exporter

    moment = datetime.now(UTC)
    result = Exporter(db, analyse(db, moment), moment).write(settings.home / "export")
    return f"объектов {result['objects']}, карточек {result['files']}"


def publish(settings: Settings, app: Path = APP) -> str:
    folder = settings.home / "export"
    expected = json.loads((folder / "manifest.json").read_text("utf-8"))
    if expected["synthetic"]:
        raise StepFailed("тестовый набор публиковать нельзя")
    env = os.environ | {"CI": "1", "WRANGLER_SEND_METRICS": "false"}
    command([str(app / "web/build.sh"), str(folder)], cwd=app, timeout=900, env=env)
    wrangler = app / "deploy/node_modules/.bin/wrangler"
    command(
        [str(wrangler), "deploy", "--config", str(app / "deploy/wrangler.jsonc")],
        cwd=app / "deploy",
        timeout=1200,
        env=env,
    )
    live = None
    for _ in range(12):  # новая версия расходится по сети не мгновенно
        live = fetch("manifest.json")
        if live and live.get("generated_at") == expected["generated_at"]:
            return f"на сайте данные от {live['data_at']}"
        time.sleep(10)
    raise StepFailed("после публикации сайт " + ("отдаёт прежние данные" if live else "не открывается"))


def fetch(name: str) -> dict[str, Any] | None:
    """Файл выгрузки с настоящего сайта. SPA отвечает 200 на любой адрес, поэтому проверяем сам JSON."""
    try:
        response = httpx.get(f"{SITE}/data/{name}", timeout=20, headers={"Cache-Control": "no-cache"})
        data = response.json() if response.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def live_object(ident: int) -> bool:
    found = fetch(f"objects/{ident}.json")
    return bool(found and found.get("object", {}).get("id") == ident)
