"""Сбор: что обходить сегодня, как понять, что объявление пропало, и сколько можно потратить."""

from __future__ import annotations

import json
import logging
import resource
import sqlite3
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from realt.db import connect, now, tx
from realt.http import Blocked, BudgetExceeded, Client, FetchError, Silent, backoff_left, mark_ok, set_backoff
from realt.ingest import Ingest
from realt.jobs import StepFailed
from realt.model import Gone, Observation, Segment
from realt.sources import telegram
from realt.sources.base import CORE, Source
from realt.sources.registry import WAITING, WEB

log = logging.getLogger("realt.collect")
# Так выглядит неожиданная вёрстка внутри адаптера. Ошибки базы и сети сюда не входят.
PARSER_BUGS = (ValueError, TypeError, AttributeError, LookupError)

DETAIL_REFRESH_DAYS = 45
TELEGRAM_FRESH_DAYS = 45
MAX_DETAIL_ATTEMPTS = 5
MANY_GONE = 8  # столько снятых подряд — повод проверить, не сломался ли сам сайт
MANY_FAILED = 8  # то же про непрочитанные карточки
# Каталог показывал объявление меньше суток назад, а карточка не открылась: это ещё не снятие. Каталог части сайтов
# обходим раз в сутки, и без этого объявление с неработающей ссылкой утром «снималось», а вечером «возвращалось».
CATALOG_HOURS = 24
SERVER_PAUSE = 3.0  # между сайтами одного сервера, как между запросами


@dataclass(frozen=True)
class Limits:
    """Потолки одного прогона. Первый обход запускается вручную с большими значениями."""

    details: int | None = None  # None — сколько разрешает источник
    seconds: float = 3000
    requests: int = 1500
    workers: int = 2
    force: bool = False


@dataclass
class Server:
    """Сайты, которые стоят на одних серверах. Для сервера мы — один посетитель, сколько бы адресов ни обходили."""

    names: list[str]
    silent: str | None = None  # сайт, на котором сервер в этом прогоне перестал отвечать


def collect(path: Path, only: Iterable[str] | None = None, limits: Limits | None = None) -> dict[str, Any]:
    """Один прогон по всем источникам. Источники независимы: отказ одного не мешает остальным."""
    limits = limits or Limits()
    started, clock = now(), time.monotonic()
    wanted = set(only or ())
    if unknown := wanted - {*telegram.GROUPS, *WEB}:
        raise StepFailed(f"нет такого источника: {', '.join(sorted(unknown))}")
    if waiting := wanted & WAITING:
        raise StepFailed(
            f"источник выключен: {', '.join(f'{n} — {WEB[n].meta.policy}' for n in sorted(waiting))}"
        )
    names = [n for n in (*telegram.GROUPS, *WEB) if n not in WAITING and (not wanted or n in wanted)]
    db = connect(path)
    try:
        with tx(db):
            db.execute("UPDATE source_run SET status='failed', error='прерван' WHERE status='running'")
            db.execute(
                "UPDATE run SET status='interrupted', finished_at=? WHERE status='running'", (started,)
            )
            run_id = db.execute(
                "INSERT INTO run(kind, started_at) VALUES ('collect', ?)", (started,)
            ).lastrowid
        assert run_id
        # Разные серверы можно обходить одновременно: каждый всё равно видит по одному запросу с паузами.
        with ThreadPoolExecutor(max_workers=limits.workers) as pool:
            found: dict[str, str] = {}
            for part in pool.map(lambda s: _server(path, run_id, s, limits), _servers(names)):
                found |= part
        results = {name: found[name] for name in names}
        usage = resource.getrusage(resource.RUSAGE_SELF)
        got = set(results.values())  # пауза после отказа — не беда, но и не свежие данные
        status = "failed" if not got & {"ok", "partial"} else "ok" if got <= {"ok", "backoff"} else "partial"
        stats = {
            "sources": results,
            "seconds": round(time.monotonic() - clock, 1),
            "cpu_seconds": round(usage.ru_utime + usage.ru_stime, 1),
            "peak_rss_mb": round(usage.ru_maxrss / 1024 / 1024, 1),  # macOS отдаёт байты
            "requests": db.execute(
                "SELECT SUM(requests) FROM source_run WHERE run_id=?", (run_id,)
            ).fetchone()[0],
        }
        with tx(db):
            db.execute(
                "UPDATE run SET finished_at=?, status=?, stats=? WHERE id=?",
                (now(), status, json.dumps(stats, ensure_ascii=False), run_id),
            )
        return {"run": run_id, "status": status} | stats
    finally:
        db.close()


def _servers(names: Iterable[str]) -> list[Server]:
    groups: dict[str, Server] = {}
    for name in names:
        groups.setdefault(getattr(WEB.get(name), "server", "") or name, Server([])).names.append(name)
    return list(groups.values())


def _server(path: Path, run_id: int, server: Server, limits: Limits) -> dict[str, str]:
    results: dict[str, str] = {}
    for name in server.names:
        if results:
            time.sleep(SERVER_PAUSE)
        results[name] = _one(path, run_id, name, limits, server)
    return results


def _one(path: Path, run_id: int, name: str, limits: Limits, server: Server) -> str:
    db = connect(path)
    try:
        with tx(db):
            row = db.execute(
                "INSERT INTO source_run(run_id, source, started_at) VALUES (?,?,?)", (run_id, name, now())
            ).lastrowid
        ingest = Ingest(db, run_id)
        requests = size = 0
        status, error = "ok", None
        try:
            if left := backoff_left(db, name):
                status, error = "backoff", f"пауза ещё {round(left.total_seconds() / 3600, 1)} ч"
            elif server.silent:  # своей паузы не ставим: в другой раз молчать может только один из сайтов
                status, error = "backoff", f"сервер общий с {server.silent}, и он не отвечает"
            elif name in telegram.GROUPS:
                requests = collect_group(db, ingest, telegram.GROUPS[name])
            else:
                crawl = Crawl(db, WEB[name](), ingest, limits)
                try:
                    crawl.run()
                except BudgetExceeded as problem:
                    if not crawl.useful:
                        raise FetchError(f"{problem}: за прогон ничего не обновлено") from problem
                    status, error = "partial", str(problem)
                finally:
                    crawl.client.close()
                    requests, size = crawl.client.requests, crawl.client.bytes
            if status != "backoff" and requests:
                mark_ok(db, name)
        except Blocked as problem:
            if isinstance(problem, Silent):
                server.silent = name
            until = set_backoff(db, name, problem)
            status, error = "blocked", f"{problem}; пауза до {until.isoformat(timespec='minutes')}"
        except FetchError as problem:
            status, error = "failed", str(problem)
        except Exception as problem:  # один сломанный источник не должен останавливать остальные
            log.exception("%s: непредвиденная ошибка", name)
            status, error = "failed", f"{type(problem).__name__}: {problem}"[:300]
        if status == "ok" and ingest.count.errors:
            status, error = "partial", "; ".join(ingest.count.errors)[:300]
        with tx(db):
            db.execute(
                """UPDATE source_run SET finished_at=?, status=?, requests=?, bytes=?, stats=?, error=?
                   WHERE id=?""",
                (
                    now(),
                    status,
                    requests,
                    size,
                    json.dumps(ingest.count.as_dict(), ensure_ascii=False),
                    error,
                    row,
                ),
            )
            if status == "failed":
                db.execute(
                    """INSERT INTO source_state(source, last_error, last_error_at) VALUES (?,?,?)
                       ON CONFLICT(source) DO UPDATE SET last_error=excluded.last_error,
                       last_error_at=excluded.last_error_at""",
                    (name, error, now()),
                )
        log.info("%s: %s, запросов %s, %s", name, status, requests, ingest.count.as_dict())
        return status
    finally:
        db.close()


class Crawl:
    """Обход одного сайта: каталог, проверка пропавших, карточки."""

    def __init__(
        self,
        db: sqlite3.Connection,
        source: Source,
        ingest: Ingest,
        limits: Limits,
        client: Client | None = None,
    ) -> None:
        self.db, self.source, self.ingest, self.limits = db, source, ingest, limits
        self.name = source.meta.id
        self.client = client or Client(
            db,
            self.name,
            source.hosts,
            interval=source.interval,
            max_requests=limits.requests,
            max_seconds=limits.seconds,
        )
        self.details_left = source.detail_budget if limits.details is None else limits.details
        self.started = self.shown_since = now()
        self.useful = False  # хоть один сегмент обойдён целиком или хоть одна карточка прочитана
        self._trusted = False

    def run(self) -> None:
        started = self.started = now()
        fresh = datetime.fromisoformat(started) - timedelta(hours=CATALOG_HOURS)
        self.shown_since = fresh.isoformat(timespec="seconds")
        segments = self.source.segments()
        due = [s for s in segments if self.limits.force or self._due(s)]
        done: list[Segment] = []
        for segment in due:
            if self._scan(segment):
                done.append(segment)
                self.useful = True
        if due and not done:
            raise FetchError("; ".join(self.ingest.count.errors)[:300] or "каталог не обойдён")
        for segment in done:
            self._check_vanished("segment=?", (segment.id,), started)
        if {s.id for s in segments if s.price_min == CORE[0]} <= {s.id for s in done}:
            # История прежнего монитора без сегмента: обойдены все сегменты — значит, в каталоге её нет.
            self._check_vanished("segment IS NULL", (), started)
        self._details()
        # Каталог сегодня уже обойдён, а из карточек остались одни плохие: это не сбой, если контрольная открывается.
        if not self.useful and self.ingest.count.detail_errors and not self._site_is_fine(again=True):
            raise FetchError("; ".join(self.ingest.count.errors)[:300] or "ни одна карточка не прочитана")

    def _due(self, segment: Segment) -> bool:
        row = self.db.execute(
            """SELECT MAX(started_at) FROM segment_scan
               WHERE source=? AND segment=? AND complete=1""",
            (self.name, segment.id),
        ).fetchone()
        if not row[0]:
            return True
        return datetime.fromisoformat(row[0]) + timedelta(hours=segment.every_hours) <= datetime.now(UTC)

    def _scan(self, segment: Segment) -> bool:
        """True, если сегмент обойдён целиком и отсутствию в нём можно верить."""
        run_id, started = self.ingest.run_id, now()
        with tx(self.db):
            self.db.execute(
                "INSERT OR REPLACE INTO segment_scan(source, segment, run_id, started_at) VALUES (?,?,?,?)",
                (self.name, segment.id, run_id, started),
            )
        seen: set[str] = set()
        cards, total, pages = 0, None, None
        try:
            for page in self.source.scan(self.client, segment):
                total = page.total if page.total is not None else total
                pages = page.pages if page.pages is not None else pages
                cards += page.cards
                at = now()
                with tx(self.db):
                    for obs in page.observations:
                        if not segment.price_min <= (obs.get("price_eur") or 0) <= segment.price_max:
                            self.ingest.count.skipped += 1  # сайт проигнорировал фильтр цены
                            continue
                        if obs.get("district") == "other" or obs.key in seen:
                            continue
                        seen.add(obs.key)
                        self.ingest.observe(obs, at, segment=segment)
        except (Blocked, BudgetExceeded):
            raise
        except FetchError as error:
            self.ingest.count.errors.append(f"{segment.id}: {error}")
            return False
        except PARSER_BUGS as error:
            log.exception("%s: разбор каталога", segment.id)
            self.ingest.count.errors.append(f"{segment.id}: разбор: {type(error).__name__}")
            return False
        complete = total is None or cards >= total * 0.9
        suspicious = complete and self._suspicious(segment, len(seen))
        with tx(self.db):
            self.db.execute(
                """UPDATE segment_scan SET finished_at=?, complete=?, suspicious=?, seen=?, total=?, pages=?
                   WHERE source=? AND segment=? AND run_id=?""",
                (now(), complete, suspicious, len(seen), total, pages, self.name, segment.id, run_id),
            )
        if not complete:
            self.ingest.count.errors.append(f"{segment.id}: получено {cards} карточек из {total}")
        if suspicious:
            self.ingest.count.errors.append(
                f"{segment.id}: каталог резко сократился до {len(seen)}, снятие не считаем"
            )
        return complete and not suspicious

    def _suspicious(self, segment: Segment, seen: int) -> bool:
        """Каталог вдруг сократился больше чем вдвое — скорее сбой. Второй такой же обход принимаем."""
        previous = self.db.execute(
            """SELECT seen, suspicious FROM segment_scan WHERE source=? AND segment=? AND complete=1
               AND run_id<>? ORDER BY run_id DESC LIMIT 1""",
            (self.name, segment.id, self.ingest.run_id),
        ).fetchone()
        if previous is None:
            return False
        if previous["suspicious"] and seen >= previous["seen"] * 0.8:
            return False
        return bool(previous["seen"] >= 10 and seen < previous["seen"] * 0.5)

    def _check_vanished(self, where: str, args: tuple[Any, ...], started: str) -> None:
        rows = self.db.execute(
            f"""SELECT id, key, url FROM listing WHERE source=? AND {where} AND status<>'removed'
                AND last_seen<? AND (next_check_at IS NULL OR next_check_at<=?) ORDER BY last_seen""",
            (self.name, *args, started, started),
        ).fetchall()
        gone: list[tuple[int, Gone]] = []
        try:
            for row in rows:
                if self.details_left <= 0:
                    break
                self.details_left -= 1
                try:
                    answer = self._open(row)
                except (Blocked, BudgetExceeded):
                    raise
                except FetchError as error:
                    self.ingest.unconfirmed(row["id"], now(), str(error)[:200])
                    continue
                self.useful = True
                if isinstance(answer, Gone):
                    gone.append((row["id"], answer))
                    if len(gone) >= MANY_GONE and not self._site_is_fine():
                        gone.clear()
                        self.ingest.count.errors.append(
                            "сайт отвечает «снято» на всё подряд: снятие не считаем"
                        )
                        return
                else:
                    self._keep(row["id"], answer)
        finally:
            for ident, answer in gone:
                self.ingest.gone(ident, answer, now())

    def _open(self, row: sqlite3.Row) -> Observation | Gone:
        """Карточка. Ошибка в разборе одной карточки не должна останавливать весь источник."""
        try:
            return self.source.detail(self.client, row["key"], row["url"])
        except PARSER_BUGS as error:
            log.exception("%s %s: разбор карточки", self.name, row["key"])
            raise FetchError(f"разбор карточки: {type(error).__name__}") from error

    def _site_is_fine(self, *, again: bool = False) -> bool:
        """Контрольный вопрос: карточка, которую мы видели живой только что, должна открываться. Любая из трёх."""
        if self._trusted and not again:
            return True
        self._trusted = False
        rows = self.db.execute(
            """SELECT id, key, url FROM listing WHERE source=? AND status='active'
               ORDER BY last_seen DESC, detail_at IS NULL, id LIMIT 3""",
            (self.name,),
        ).fetchall()
        for row in rows:
            try:
                self._trusted = isinstance(self._open(row), Observation)
            except (Blocked, BudgetExceeded):
                raise
            except FetchError:
                continue
            if self._trusted:
                break
        return self._trusted

    def _keep(self, listing_id: int, obs: Observation) -> None:
        with tx(self.db):
            self.ingest.observe(obs, now(), detail=True)
            self.ingest.still_live(listing_id, now())

    def _details(self) -> None:
        """Карточки: сначала целевые цены — новые, затем давно не открывавшиеся, — и только потом соседние цены."""
        stale = (datetime.now(UTC) - timedelta(days=DETAIL_REFRESH_DAYS)).isoformat(timespec="seconds")
        rows = self.db.execute(
            """SELECT id, key, url, last_seen FROM listing WHERE source=? AND status='active' AND detail_attempts<?
               AND (detail_at IS NULL OR detail_at<?)
               ORDER BY NOT (json_extract(current, '$.price_eur') BETWEEN ? AND ?), detail_at IS NOT NULL,
                 detail_attempts, first_seen DESC, id LIMIT ?""",
            (self.name, MAX_DETAIL_ATTEMPTS, stale, *CORE, max(self.details_left, 0)),
        ).fetchall()
        failures = 0
        for row in rows:
            try:
                answer = self._open(row)
                if isinstance(answer, Gone):
                    if row["last_seen"] >= self.shown_since:
                        raise FetchError(f"каталог показывает, а карточка отвечает «{answer.reason}»")
                    if not self._site_is_fine():
                        raise FetchError("контрольная карточка тоже не открылась")
            except (Blocked, BudgetExceeded):
                raise
            except FetchError as error:
                failures += 1
                self.ingest.count.detail_errors += 1
                with tx(self.db):
                    self.db.execute(
                        "UPDATE listing SET detail_attempts=detail_attempts+1 WHERE id=?", (row["id"],)
                    )
                log.warning("%s %s: %s", self.name, row["key"], error)
                if failures >= MANY_FAILED:
                    if not self._site_is_fine(again=True):  # сломался разбор или сайт: не долбим его дальше
                        self.ingest.count.errors.append(
                            f"карточки: {failures} ошибок подряд, последняя — {error}"
                        )
                        return
                    failures = 0  # дело в самих карточках: остальные не виноваты
                continue
            failures = 0
            self.useful = True
            if isinstance(answer, Gone):
                self.ingest.gone(row["id"], answer, now())
            else:
                self.ingest.observe(answer, now(), detail=True)
                self.ingest.count.details += 1
        bad = self.ingest.count.detail_errors
        if bad >= MANY_FAILED and bad > len(rows) / 2:
            self.ingest.count.errors.append(f"карточки: не прочитано {bad} из {len(rows)}")


def collect_group(db: sqlite3.Connection, ingest: Ingest, group: telegram.Group) -> int:
    """Новые сообщения группы. Старое объявление без повтора — «не подтверждено», а не «снято»."""
    source = group.meta.id
    row = db.execute("SELECT cursor FROM source_state WHERE source=?", (source,)).fetchone()
    cursor = int(row["cursor"]) if row and row["cursor"] else None
    messages = telegram.fetch(group, cursor)
    with tx(db):
        for message in messages:
            obs = telegram.parse_message(group, message)
            if obs is not None:
                at = obs.get("published_at")
                ingest.observe(obs, _utc(at) if at else now())
            if isinstance(message.get("id"), int):
                cursor = max(cursor or 0, message["id"])
        if cursor:
            db.execute(
                """INSERT INTO source_state(source, cursor) VALUES (?,?)
                   ON CONFLICT(source) DO UPDATE SET cursor=excluded.cursor""",
                (source, str(cursor)),
            )
        limit = (datetime.now(UTC) - timedelta(days=TELEGRAM_FRESH_DAYS)).isoformat(timespec="seconds")
        for old in db.execute(
            "SELECT id FROM listing WHERE source=? AND status='active' AND last_seen<?", (source, limit)
        ).fetchall():
            ingest.unconfirmed(old["id"], now(), f"сообщение старше {TELEGRAM_FRESH_DAYS} дней")
    return 1


def _utc(stamp: str) -> str:
    moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).isoformat(timespec="seconds")
