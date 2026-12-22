"""Перенос истории прежнего монитора. Исходный файл открывается только на чтение."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from realt.db import now, tx
from realt.ingest import Ingest
from realt.jobs import StepFailed
from realt.model import Gone, Observation
from realt.sources import text

KEYS = {
    "foxrealty.eu": ("fox", re.compile(r"/([\w-]+)/?$")),
    "purpleinternational.eu": ("purple", re.compile(r"/property/(\d+)")),
    "vivorealty.com.cy": ("vivo", re.compile(r"/property-(\d+)")),
    "kadis.com.cy": ("kadis", re.compile(r"/property-(\d+)")),
    "optionestates.com": ("option", re.compile(r"/property-(\d+)")),
}
_VAT = {"extra": "extra"}  # included_or_exempt объединяет два разных случая — оставляем неизвестным


def identify(url: str) -> tuple[str, str] | None:
    parts = urlsplit(url)
    rule = KEYS.get(parts.hostname or "")
    match = rule[1].search(parts.path) if rule else None
    return (rule[0], match.group(1)) if rule and match else None


def to_observation(data: dict[str, Any]) -> Observation | None:
    ident = identify(str(data.get("url", "")))
    if ident is None:
        return None
    obs = Observation(source=ident[0], key=ident[1], url=data["url"])
    obs.add("title", data.get("title"), origin="legacy")
    obs.add("price_eur", data.get("price"), origin="legacy")
    obs.add("bedrooms", data.get("bedrooms"), origin="legacy")
    obs.add("year_built", data.get("year"), origin="legacy")
    obs.add("vat", _VAT.get(str(data.get("vat"))), data.get("vat"), "legacy")
    obs.add("covered_m2", data.get("area"), origin="legacy")
    obs.add("photo_url", data.get("photo_url"), origin="legacy")
    place = str(data.get("location") or "")
    obs.add("district", text.district(place), place, "legacy")
    chunks = [c.strip() for c in place.split(",") if not re.fullmatch(r"\s*(limassol|paphos)\s*", c, re.I)]
    obs.add("area_raw", chunks[0] if chunks else None, place, "legacy")
    title = f"{data.get('title') or ''} {data['url']}"
    if hit := text.subtype(title):
        house = hit.value in {"maisonette", "bungalow", "townhouse", "semi_detached", "villa", "detached"}
        obs.add("kind", "house" if house else "apartment", hit.raw, "legacy")
    elif match := re.search(r"\bapartment\b|\bhouse\b", title, re.I):
        obs.add("kind", match.group(0).lower(), match.group(0), "legacy")
    return obs


def import_history(db: sqlite3.Connection, path: Path) -> dict[str, int]:
    """Повторный запуск ничего не дублирует: после первого импорта в базе есть завершённый прогон."""
    if db.execute("SELECT 1 FROM run WHERE kind='import' AND status='ok'").fetchone():
        return {"skipped": 1}
    if db.execute("SELECT 1 FROM listing").fetchone():
        raise StepFailed("историю переносят только в пустую базу: иначе старые цены заменят сегодняшние")
    old = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
    old.row_factory = sqlite3.Row
    skipped = observations = 0
    with tx(db):
        run_id = db.execute("INSERT INTO run(kind, started_at) VALUES ('import', ?)", (now(),)).lastrowid
        ingest = Ingest(db, run_id)
        for row in old.execute("SELECT ts, url, data FROM observations ORDER BY ts, id"):
            data = json.loads(row["data"]) | {"url": row["url"]}
            obs = to_observation(data)
            if obs is None:
                skipped += 1
                continue
            at = datetime.fromisoformat(row["ts"]).astimezone(UTC).isoformat(timespec="seconds")
            known = db.execute(
                "SELECT id FROM listing WHERE source=? AND key=?", (obs.source, obs.key)
            ).fetchone()
            if data.get("status") == "unavailable":
                if known:
                    ingest.gone(int(known["id"]), Gone(reason="not_exists"), at)
                continue
            if obs.get("price_eur") is None:
                skipped += 1
                continue
            ingest.observe(obs, at)
            observations += 1
        stats = ingest.count.as_dict() | {"observations": observations, "skipped": skipped}
        db.execute(
            "UPDATE run SET finished_at=?, status='ok', stats=? WHERE id=?",
            (now(), json.dumps(stats, ensure_ascii=False), run_id),
        )
    old.close()
    return {k: v for k, v in stats.items() if isinstance(v, int)}
