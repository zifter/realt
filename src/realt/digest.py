"""Ежедневный апдейт для семьи: до трёх карточек, по воскресеньям ещё и обзор недели. Пусто — не пишем."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from html import escape
from pathlib import Path
from statistics import median
from typing import TYPE_CHECKING
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

from realt import cards, geo, vat
from realt.db import last_crawl, now, tx
from realt.http import Client, FetchError
from realt.jobs import Skipped, StepFailed
from realt.publish import SITE, live_object
from realt.settings import Settings
from realt.sources.base import CORE
from realt.sources.registry import CHANGE, WAITING, WEB, all_meta
from realt.telegram_bot import Bot, enqueue, flush

if TYPE_CHECKING:
    from realt.analytics import Analysis, Item, Pick

log = logging.getLogger("realt.digest")
CYPRUS = ZoneInfo("Asia/Nicosia")
OPENS, CLOSES = 9, 11  # карточки нужны утром; позже данные уже не «сегодняшние»
FRESH_HOURS = 5
UNREAD_DAYS = 2  # часть каталогов читаем раз в сутки: один неудачный обход ещё ничего не значит
PHOTO_HOSTS = frozenset({"www.offer.com.cy", "estbd.io"})
MONTHS = [
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
]
KINDS = {"apartment": "Квартира", "house": "Дом"}
SUBTYPES = {
    "penthouse": "Пентхаус", "studio": "Студия", "ground_floor": "Квартира на первом этаже", "maisonette": "Мезонет",
    "bungalow": "Бунгало", "townhouse": "Таунхаус", "semi_detached": "Дом на две семьи", "villa": "Вилла",
    "detached": "Отдельный дом",
}  # fmt: skip
DISTRICTS = {"paphos": "Пафос", "limassol": "Лимассол"}
GAPS = "Числа новых, подешевевших и снятых неполные: часть агентств последние дни не обновлялась."


def plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    return few if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else many


def rooms(n: int | None) -> str | None:
    if n is None:
        return None
    return "без отдельной спальни" if n == 0 else f"{n} {plural(n, 'спальня', 'спальни', 'спален')}"


def size(value: float | None) -> str | None:
    return f"{value:g}".replace(".", ",") + " м²" if value else None


def where(item: Item) -> str:
    area = geo.areas().get(item.area_id or "")
    city = DISTRICTS[item.district]
    name = f"{area.name}, {city}" if area and not area.name.startswith(city) else area.name if area else city
    return f"{name} · {'место примерное' if area else 'район не указан'}"


def known(db: sqlite3.Connection, moment: datetime) -> Analysis:
    """Всё, что известно об объектах: группа закрытая, поэтому факты берём и из источников, скрытых на сайте.

    Иначе карточка пишет «НДС не указан», хотя у второго объявления того же объекта он назван. Но оценка цены у
    объекта одна: если он есть на сайте, берём ту, что там.
    """
    from realt.analytics import Analysis, analyse

    open_ = analyse(db, moment)
    shown = {i for i, x in open_.items.items() if x.public}
    full = analyse(db, moment, [m.id for m in all_meta()]).items
    return Analysis(
        {i: replace(x, public=i in shown) for i, x in full.items()},
        moment,
        {i: v for i, v in open_.valuations.items() if i in shown},
    )


def tax_note(item: Item, pick: Pick) -> str:
    """Строка под полной ценой: что в ней от объявления и что от налога."""
    if item.vat == "extra":
        old = f", было {cards.money(pick.old_price_eur)}" if pick.old_price_eur else ""
        return f"с НДС {vat.STANDARD_PCT}\u00a0% · в объявлении {cards.money(pick.price_eur)}{old}"
    if item.vat_likely:
        return "НДС не указан: жильё новое, налог, скорее всего, добавится"
    if item.vat_doubtful:
        return "НДС включён, если верить объявлению: лучше проверить"
    return {"none": "НДС не нужен", "included": "НДС включён"}.get(item.vat or "", "НДС не указан")


def view(
    item: Item, pick: Pick, analysis: Analysis, day: datetime, counter: str, photo: bytes | None
) -> cards.CardView:
    badge = {"new": "Новый вариант", "returned": "Снова в продаже", "price_down": "Подешевело"}[pick.reason]
    if pick.reason == "price_down" and pick.old_price_eur:
        badge = f"Дешевле на {cards.money(pick.old_price_eur - pick.price_eur)}"
    stats = []
    if item.full_ppm2:
        stats.append((cards.money(round(item.full_ppm2)), "за м² с НДС" if item.vat == "extra" else "за м²"))
    if item.year_built:
        stats.append((str(item.year_built), "год постройки"))
    brief = analysis.brief(item.id)
    if brief["diff_pct"] is not None and brief["verdict"] != "near":  # про «как у похожих» сказано словами
        diff = round(brief["diff_pct"])
        sign = "−" if diff < 0 else "+" if diff > 0 else ""
        stats.append((f"{sign}{abs(diff)}\u00a0%", f"к {brief['n']} похожим"))
    kind = SUBTYPES.get(item.subtype or "") or KINDS.get(item.kind or "", "Жильё")
    plot = f"участок {size(item.plot_m2)}" if item.kind == "house" and item.plot_m2 else None
    # У сообщения есть только его дата: заново его никто не подтверждал.
    seen = "Сообщение от" if all(s.startswith("tg_") for s in item.sources) else "Проверено"
    return cards.CardView(
        badge=badge,
        tone=pick.reason,
        counter=counter,
        price=cards.money(pick.full_eur),
        # Прежняя цена — из объявления. Рядом с суммой, где уже есть налог, её не зачёркиваем: она в строке ниже.
        old_price=cards.money(pick.old_price_eur) if pick.old_price_eur and item.vat != "extra" else None,
        price_note=tax_note(item, pick),
        facts=" · ".join(x for x in (kind, rooms(item.bedrooms), size(item.covered_m2), plot) if x),
        place=where(item),
        stats=tuple(stats),
        why=pick.why,
        clarify=", ".join(pick.clarify[:3]) or None,
        footer=f"{seen} {date(datetime.fromisoformat(item.last_seen))} · цена предложения, не сделки",
        photo=photo,
    )


def date(moment: datetime) -> str:
    local = moment.astimezone(CYPRUS)
    return f"{local.day} {MONTHS[local.month - 1]}"


def caption(item: Item, pick: Pick, card: cards.CardView) -> str:
    """Текст под картинкой: то же главное словами, чтобы находилось поиском и читалось вслух."""
    price = f"<b>{escape(card.price)}</b>" + (f" вместо {escape(card.old_price)}" if card.old_price else "")
    if card.price_note:
        price += f" ({escape(card.price_note)})"
    lines = [price, escape(card.facts), escape(card.place), "", escape(pick.why) + "."]
    eased = vat.reduced(pick.price_eur, item.vat, item.covered_m2)
    if eased and eased.eur:
        lines.append(
            f"Если вам положена льгота {vat.REDUCED_PCT}\u00a0% на основное жильё: примерно {cards.money(eased.eur)}."
        )
    if card.clarify:
        lines.append(f"<i>Уточнить: {escape(card.clarify)}.</i>")
    return "\n".join(lines)[:1000]


def links(db: sqlite3.Connection, ident: int) -> tuple[list[tuple[str, str]], str | None]:
    """Ссылки на живые оригиналы и адрес фото."""
    names = {m.id: m.name for m in all_meta()}
    buttons, photo = [], None
    for row in db.execute(
        "SELECT source, url, current FROM listing WHERE object_id=? AND status='active' ORDER BY id", (ident,)
    ):
        buttons.append((f"Объявление: {names.get(row['source'], row['source'])}", row["url"]))
        photo = photo or json.loads(row["current"]).get("photo_url")
    # В каталоге агентств лежит миниатюра, рядом с тем же именем — нормальный размер.
    return buttons[:3], re.sub(r"(?<=\d)/(?:thumb|medium)/", "/large/", photo) if photo else None


def fetch_photo(db: sqlite3.Connection, url: str | None) -> bytes | None:
    host = urlsplit(url or "").hostname
    if not url or not url.startswith("https://") or host not in PHOTO_HOSTS:
        return None
    client = Client(db, "photo", frozenset({host}), interval=1, max_requests=6, max_seconds=60)
    try:
        page = client.get(url)
        return page.content if page.status == 200 else None
    except (FetchError, httpx.HTTPError):
        return None
    finally:
        client.close()


def build(
    db: sqlite3.Connection,
    analysis: Analysis,
    picks: list[Pick],
    folder: Path,
    day: datetime,
    *,
    site: bool = True,
    sleep: Callable[[float], None] = time.sleep,
) -> list[dict[str, object]]:
    """Картинки и тексты апдейта. Ничего не отправляет: этим же способом делается предпросмотр."""
    folder.mkdir(parents=True, exist_ok=True)
    result: list[dict[str, object]] = []
    # Страница на сайте есть только у открытых источников и цен из выбранного диапазона.
    paged = {
        p.object_id for p in picks if analysis.items[p.object_id].public and CORE[0] <= p.price_eur <= CORE[1]
    }
    if site:
        dead = {i for i in paged if not reachable(i, sleep)}
        picks = [p for p in picks if p.object_id not in dead]
        if dead and not picks:
            raise StepFailed("карточки на сайте не открываются")
    for index, pick in enumerate(picks, 1):
        item = analysis.items[pick.object_id]
        buttons, photo_url = links(db, item.id)
        if site and item.id in paged:
            buttons.append(("Карточка на realt.zifter.dev", f"{SITE}/o/{item.id}"))
        counter = date(day) + (f" · {index} из {len(picks)}" if len(picks) > 1 else "")
        card = view(item, pick, analysis, day, counter, fetch_photo(db, photo_url))
        path = folder / f"{item.id}.jpg"
        path.write_bytes(cards.render(card))
        result.append(
            {
                "method": "sendPhoto", "photo": str(path), "text": caption(item, pick, card), "buttons": buttons,
                "object_id": item.id, "price_eur": pick.price_eur, "reason": pick.reason,
            }
        )  # fmt: skip
    return result


def reachable(ident: int, sleep: Callable[[float], None]) -> bool:
    for attempt in range(3):
        if attempt:
            sleep(20)
        if live_object(ident):
            return True
    log.warning("карточка %s на сайте не открывается, в апдейт не берём", ident)
    return False


def unread(db: sqlite3.Connection, moment: datetime) -> set[str]:
    """Сайты, чей каталог уже несколько дней не удаётся прочитать целиком: их новое и снятое в обзор не попало."""
    since = (moment - timedelta(days=UNREAD_DAYS)).astimezone(UTC).isoformat(timespec="seconds")
    read = {
        (r["source"], r["segment"]): r["at"]
        for r in db.execute(
            """SELECT source, segment, MAX(finished_at) AS at FROM segment_scan WHERE complete=1
               GROUP BY source, segment"""
        )
    }
    return {
        name
        for name in {source for source, _ in read} & (WEB.keys() - WAITING)
        for segment in WEB[name]().segments()
        if segment.price_min == CORE[0] and read.get((name, segment.id), "") < since
    }


def weekly(db: sqlite3.Connection, analysis: Analysis, moment: datetime) -> str | None:
    """Обзор недели одним сообщением. Цифры — цены предложения, рядом размер выборки."""
    since = (moment - timedelta(days=7)).astimezone(UTC).isoformat(timespec="seconds")
    alive = [i for i in analysis.on_sale if i.price_eur is not None and CORE[0] <= i.price_eur <= CORE[1]]
    if not alive:
        return None
    fresh = sum(bool(i.listed_at and i.listed_at >= since) for i in alive)
    cheaper = [
        i
        for i in alive
        if i.price_changed_at
        and i.price_changed_at >= since
        and i.price_from
        and i.price_eur
        and i.price_eur < i.price_from
    ]
    gone = sum(
        bool(i.ended_at and i.ended_at >= since and i.price_eur and CORE[0] <= i.price_eur <= CORE[1])
        for i in analysis.items.values()
    )
    over = sum((i.full_eur or 0) > CORE[1] for i in alive)
    lines = [
        f"<b>Обзор недели · {date(moment)}</b>",
        f"В продаже от 200 до 450 тыс. €: {len(alive)}. Новых за неделю: {fresh}, подешевели: {len(cheaper)}, сняты: {gone}.",
        *([GAPS] if unread(db, moment) else []),
        f"Вместе с НДС дороже 450 тыс. €: {over}.",
        *([CHANGE.text] if since[:10] <= CHANGE.day.isoformat() <= moment.date().isoformat() else []),
        "",
    ]
    for district, name in DISTRICTS.items():
        for beds in (2, 3):
            rates = [
                i.full_ppm2
                for i in alive
                if i.district == district and i.kind == "apartment" and i.bedrooms == beds and i.full_ppm2
            ]
            if len(rates) >= 10:
                lines.append(
                    f"{name}, квартиры, {rooms(beds)}: обычно {cards.money(int(round(median(rates), -1)))} за м² ({len(rates)} объявл.)"
                )
    lines += [
        "",
        "Диапазон — по ценам из объявлений, это не цены сделок. Цена за м² — с НДС там, где он указан сверху.",
    ]
    return "\n".join(lines)


def run(
    settings: Settings,
    db: sqlite3.Connection,
    make: Callable[[datetime], tuple[Analysis, list[Pick]]],
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], datetime] = lambda: datetime.now(CYPRUS),
) -> str:
    """Утренний запуск: дождаться свежих данных, собрать карточки, отправить. Опоздали — молчим."""
    moment = clock()
    batch = moment.date().isoformat()
    closes = moment.replace(hour=CLOSES, minute=0, second=0, microsecond=0)
    if not OPENS <= moment.hour < CLOSES:
        raise Skipped("не время для апдейта: только утром, пока данные сегодняшние")
    queued = [r[0] for r in db.execute("SELECT status FROM outbox WHERE batch=?", (batch,))]
    if queued and not {"pending", "sending"} & set(queued):
        raise Skipped("сегодняшний апдейт уже обработан")
    if not queued:
        while not fresh(db):
            if clock() + timedelta(minutes=3) >= closes:
                raise StepFailed("к 11:00 нет свежего обхода и публикации: апдейт пропущен")
            sleep(180)
        analysis, picks = make(moment)
        messages = build(db, analysis, picks, settings.cards / batch, moment, sleep=sleep)
        review = weekly(db, analysis, moment) if moment.isoweekday() == 7 else None
        with tx(db):
            # Вчерашнее, не ушедшее из-за адреса, не сбой сегодняшней отправки: отбор уже учёл его заново.
            db.execute(
                "UPDATE outbox SET status='expired' WHERE status='pending' AND expires_at<=?", (now(),)
            )
            if review:
                enqueue(db, f"{batch}:week", batch, closes, {"method": "sendMessage", "text": review})
            for message in messages:
                enqueue(db, f"{batch}:{message['object_id']}", batch, closes, message)
        if not messages and not review:
            return "показать нечего, ничего не отправлено"
    result = flush(db, Bot.load(), sleep)
    if "refused" in result:
        error = db.execute("SELECT error FROM outbox WHERE status='pending' ORDER BY id").fetchone()[0]
        raise StepFailed(f"отправка: адрес не принят, карточки ждут исправления до {CLOSES}:00: {error}")
    if set(result) - {"sent"}:
        raise StepFailed(f"отправка: {result}")
    return f"отправлено: {result.get('sent', 0)}"


def fresh(db: sqlite3.Connection) -> bool:
    """Каталоги обойдены сегодня утром, и результат уже опубликован."""
    since = (datetime.now(UTC) - timedelta(hours=FRESH_HOURS)).isoformat(timespec="seconds")
    return (last_crawl(db) or "") >= since and all(
        db.execute(
            "SELECT 1 FROM job WHERE name=? AND status='ok' AND finished_at>=?", (name, since)
        ).fetchone()
        for name in ("collect", "publish")
    )


def preview(db: sqlite3.Connection, analysis: Analysis, picks: list[Pick], folder: Path) -> list[Path]:
    """Те же карточки в каталог, без очереди и без отправки."""
    moment = datetime.now(CYPRUS)
    messages = build(db, analysis, picks, folder, moment, site=False)
    (folder / "messages.json").write_text(json.dumps(messages, ensure_ascii=False, indent=1), "utf-8")
    return [Path(str(m["photo"])) for m in messages]
