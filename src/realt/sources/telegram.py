"""Публичные Telegram-группы: только чтение через локальный сервис владельца (адрес — в личном конфиге).

Сервис держит единственную сессию владельца; новую мы не создаём. Вызвать можно лишь перечисленные
ниже инструменты чтения и лишь для двух групп. Имена, телефоны и полный текст не сохраняются.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from realt.http import FetchError
from realt.model import Observation, SourceMeta
from realt.settings import config
from realt.sources import text

READ_TOOLS = frozenset({"get_messages_after", "list_messages"})
CONTACTS = re.compile(r"https?://\S+|www\.\S+|[\w.+-]+@[\w.-]+|@\w+|\+?\d[\d\s()\-]{8,}\d")


class Group:
    def __init__(self, source: str, chat: str, name: str, district: str | None, policy: str) -> None:
        self.chat = chat
        self.district = district
        self.meta = SourceMeta(
            id=source,
            name=name,
            kind="telegram",
            homepage=f"https://t.me/{chat}",
            public=True,
            policy=policy,
            checked_on="2026-12-22",
        )


GROUPS = {
    group.meta.id: group
    for group in (
        Group(
            "tg_cyprus_prop",
            "Cyprus_Prop",
            "Telegram: CypRus Недвижка",
            None,
            "Публичная группа. Продажа и аренда вперемешку, берём только продажу. "
            "Показываем факты и ссылку на сообщение, без текста, имён и телефонов.",
        ),
        Group(
            "tg_paphos",
            "arenda_cy",
            "Telegram: Paphos Property",
            "paphos",
            "Публичная группа. Почти вся лента — аренда и поиск жилья; "
            "продажа встречается редко. Показываем факты и ссылку, без текста, имён и телефонов.",
        ),
    )
}


_turn = threading.Lock()
PAUSE = 6.0  # аккаунт общий с другими программами: одиночные вызовы не чаще раза в несколько секунд
_last = 0.0


def call(
    tool: str,
    arguments: dict[str, Any],
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Один вызов локального сервиса. Всё, кроме чтения двух групп, запрещено кодом."""
    global _last
    if tool not in READ_TOOLS or arguments.get("chat_id") not in {g.chat for g in GROUPS.values()}:
        raise PermissionError(f"вызов {tool} не разрешён")
    endpoint = config("telegram").get("reader_url")
    if not endpoint:
        raise FetchError("чтение Telegram не настроено")
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments},
    }
    with _turn:
        for _ in range(4):
            sleep(max(0.0, _last + PAUSE - time.monotonic()))
            answer = _post(str(endpoint), body, transport)
            _last = time.monotonic()
            wait = re.search(r"Rate limit exceeded.*?waiting (\d+) seconds", answer)
            if not wait:
                return _reply(answer)
            sleep(int(wait.group(1)) + 5.0)
    raise FetchError("Telegram-сервис просит подождать")


def _post(endpoint: str, body: dict[str, Any], transport: httpx.BaseTransport | None) -> str:
    try:
        with httpx.Client(timeout=90, transport=transport) as client:
            response = client.post(
                endpoint, json=body, headers={"Accept": "application/json, text/event-stream"}
            )
            response.raise_for_status()
        line = next(x for x in response.text.splitlines() if x.startswith("data: "))
        result = json.loads(line[6:])["result"]
        if result.get("isError"):
            raise FetchError("локальный Telegram-сервис вернул ошибку")
        return str(result["content"][0]["text"])
    except httpx.HTTPError as error:
        raise FetchError(f"локальный Telegram-сервис недоступен: {type(error).__name__}") from None
    except (StopIteration, KeyError, IndexError, TypeError, ValueError):
        raise FetchError("ответ Telegram-сервиса не разобран") from None


def _reply(answer: str) -> dict[str, Any]:
    if answer.startswith("No messages found"):
        return {}
    try:
        data = json.loads(answer)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise FetchError("ответ Telegram-сервиса не разобран")
    return data


def _rows(reply: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """Сообщения из ответа. Другая форма ответа — ошибка, а не «сообщений нет»."""
    rows = reply.get(key, [] if not reply else None)
    if not isinstance(rows, list):
        raise FetchError("ответ Telegram-сервиса не разобран")
    return [row for row in rows if isinstance(row, dict) and isinstance(row.get("id"), int)]


def fetch(group: Group, after_id: int | None, days: int = 40, pages: int = 30) -> list[dict[str, Any]]:
    """Новые сообщения после курсора; при первом запуске — предложения за последние недели."""
    if after_id:
        return _after(group, after_id, pages)
    found: dict[int, dict[str, Any]] = {}
    end = datetime.now(UTC).date() + timedelta(days=1)
    for _ in range(-(-days // 10)):
        start = end - timedelta(days=10)
        for query in ("продажа", "продается", "продаётся", "for sale"):
            reply = call(
                "list_messages",
                {
                    "chat_id": group.chat,
                    "limit": 400,
                    "search_query": query,
                    "from_date": start.isoformat(),
                    "to_date": end.isoformat(),
                },
            )
            found |= {row["id"]: row for row in _rows(reply, "results")}
        end = start
    return [found[key] for key in sorted(found)]


def _after(group: Group, after_id: int, pages: int) -> list[dict[str, Any]]:
    """Лента после курсора. Сервис отдаёт не больше сотни сообщений; остаток дочитает следующий прогон."""
    found: list[dict[str, Any]] = []
    for _ in range(pages):
        reply = call("get_messages_after", {"chat_id": group.chat, "after_id": after_id, "limit": 100})
        rows = _rows(reply, "messages")
        found += rows
        newest = max((row["id"] for row in rows), default=after_id)
        if not reply.get("has_more") or newest <= after_id:
            break
        after_id = newest
    return found


SALE = re.compile(r"\bпрода[юётжм]\w*|\bна продажу\b|\bfor sale\b|\bselling\b", re.I)
NOT_SALE = re.compile(
    r"\b(?:аренд\w*|сда[юмёе]\w*|снять|сниму|ищу|ищем|ищет|куплю|купим|rent(?:al)?|to let|looking for)\b",
    re.I,
)
NOT_HOME = re.compile(
    r"\b(?:земельн\w+|земл[яию]|участ(?:ок|ка) под|плот\b|офис\w*|магазин помещен\w*|коммерческ\w+|отел[ьяе]|"
    r"бизнес\w*|авто\w*|мебел[ьи] б/?у|plot of land|sale (?:of )?(?:a )?(?:plot|land)|(?:plot|land) for sale|"
    r"(?:plot|land) with (?:\w+ )?(?:plans?|permits?|project)|office|shop for sale)\b",
    re.I,
)
HOUSE = re.compile(
    r"\b(?:дом|дома|вилл\w+|таунхаус\w*|бунгало|мезонет\w*|house|villa|townhouse|bungalow|maisonette)\b", re.I
)
FLAT = re.compile(
    r"\b(?:квартир\w*|апартамент\w*|пентхаус\w*|студи\w+|apartment|flat|penthouse|studio)\b", re.I
)


STOREY = re.compile(r"\b\d{1,2}(?:-?й)?\s+этаж\b|\b\d(?:st|nd|rd|th) floor\b", re.I)
# «2015 год», «готовность — июнь 2027», «новый дом 2026»
YEAR = re.compile(
    r"\b((?:19[6-9]|20[0-3])\d)\s*(?:г\b|год)"
    r"|(?:готовност|сдач|заселени|завершени|новый дом|постройк|completion|delivery)[^\d\n]{0,25}(?:\d\d?\.){0,2}\b(20[0-3]\d)\b",
    re.I,
)


def parse_message(group: Group, message: dict[str, Any]) -> Observation | None:
    """Факты из одного сообщения или None, если это не предложение жилья на продажу."""
    raw_text = message.get("text")
    ident = message.get("id")
    if not isinstance(raw_text, str) or not isinstance(ident, int) or len(raw_text) < 40:
        return None
    body = CONTACTS.sub(" ", raw_text)
    flat = " ".join(body.split())
    head = flat[:160]
    if not SALE.search(flat) or NOT_SALE.search(head) or NOT_HOME.search(head):
        return None
    obs = Observation(source=group.meta.id, key=fingerprint(flat), url=f"https://t.me/{group.chat}/{ident}")
    kind = None
    # Начало сообщения важнее. Дальше «дом» часто означает здание: «готовность дома», «2 этаж, новый дом 2026».
    # Один этаж — это квартира, а «1 этаж — кухня, 2 этаж — спальни» пишут про дом.
    one_storey = len(set(STOREY.findall(flat))) == 1
    for value, words, part in (
        ("apartment", FLAT, head),
        ("apartment", STOREY, flat if one_storey else ""),
        ("house", HOUSE, head),
        ("apartment", FLAT, flat),
        ("house", HOUSE, flat),
    ):
        if named := words.search(part):
            kind = value
            obs.add("kind", kind, named.group(0), "text")
            break
    prices = {value for line in body.splitlines() for value in text.all_euros(line) if value >= 50_000}
    if len(prices) == 1:
        price = prices.pop()
        obs.add("price_eur", price, price, "text")
    beds = re.search(r"\b(\d)\s*[-‑]?\s*х?\s*(?:спал\w*|сп\b|bed\w*)", flat, re.I)
    if beds:
        obs.add("bedrooms", int(beds.group(1)), beds.group(0), "text")
    elif hit := re.search(r"\bстуди\w+|\bstudio\b", head, re.I):
        obs.add("bedrooms", 0, hit.group(0), "text")
    area = _covered(body, kind)
    if area:
        obs.add("covered_m2", text.square(area), area, "text")
    plot = re.search(r"(?:участок|plot)\D{0,12}(\d[\d ]{1,6})\s*(?:м2|м²|кв|m2|m²|sqm)", flat, re.I)
    if plot:
        obs.add("plot_m2", text.square(plot.group(1).replace(" ", "")), plot.group(0), "text")
    stamp = message.get("date")
    state = text.condition(flat)
    if year := YEAR.search(flat):
        built = int(year.group(1) or year.group(2))
        obs.add("year_built", built, year.group(0), "text")
        if isinstance(stamp, str) and stamp[:4].isdigit() and built > int(stamp[:4]):
            state = text.Hit("under_construction", year.group(0))  # сдача в будущем важнее слов «под ключ»
    for field, hit_ in (
        ("vat", text.vat(flat)),
        ("condition", state),
        ("title_deed", text.title_deed(body) or _titul(flat)),
        ("subtype", text.subtype(head, kind)),
    ):
        if hit_:
            obs.add(field, hit_.value, hit_.raw, "text")
    place = text.district(flat) or group.district
    obs.add("district", place, place, "text")
    from realt.geo import find_area  # геосправочник нужен только здесь

    area_hit = find_area(flat, place if place in ("paphos", "limassol") else None)
    if area_hit:
        obs.add("area_raw", area_hit.raw, area_hit.raw, "text")
        obs.add("district", area_hit.area.district, area_hit.raw, "text")
    if isinstance(stamp, str):
        obs.add("published_at", stamp, stamp, "text")
    refs = re.findall(r"\bL\.?N?\.?\s?\d{2,4}(?:/E)?\b", flat)
    obs.add("refs", sorted(set(refs))[:3], origin="text")
    if not obs.get("price_eur") or obs.get("district") not in ("paphos", "limassol") or not kind:
        return None
    if not obs.get("covered_m2") and not obs.get("plot_m2"):
        # Без площади это шаблон застройщика: под одним текстом идут разные квартиры комплекса.
        # Другая цена здесь — другое предложение, а не скидка.
        obs.key = f"{obs.key}-{obs.get('price_eur')}"
    return obs


_SIZE = r"(?<![\d.,])(\d{2,3}(?:[.,]\d{1,2})?)\s*"
_AREAS = tuple(
    re.compile(pattern, re.I)
    for pattern in (
        _SIZE + r"(?:м2|м²|м\.?\s?кв|кв\.?\s?м|m2|m²|sq\.?\s?m)",
        r"(?:площад\w*|internal|covered)\D{0,30}" + _SIZE + r"[мm]\b",  # «площадь квартиры 80 м»
        _SIZE + r"[мm]\.?\s+(?:крыт|внутр)",  # «78м крытых»
    )
)


def _covered(body: str, kind: str | None) -> str | None:
    """Площадь самого жилья: участок, веранда и терраса не считаются."""
    for line in re.split(r"[\n•▪✅]", body):
        if re.search(r"участ|веранд|террас|плот|plot|veranda|terrace|балкон|патио", line, re.I):
            line = re.split(r"[+(]|плюс|веранд|террас|балкон|veranda|terrace", line, flags=re.I)[0]
            if re.search(r"участ|плот|plot", line, re.I):
                continue
        for pattern in _AREAS:
            if match := pattern.search(line):
                return match.group(1).replace(",", ".")
    return None


def _titul(flat: str) -> text.Hit | None:
    match = re.search(r"\bтитул\b(?!\s*(?:нет|в процессе|ожида|не ))", flat, re.I)
    return text.Hit(True, match.group(0)) if match else None


def fingerprint(flat: str) -> str:
    """Ключ повторных публикаций: текст без цены. Чем дополняется ключ шаблонов — см. parse_message."""
    base = re.sub(r"\d{1,3}(?:[., ]\d{3})+|\d{5,}", "#", flat.lower())
    base = re.sub(r"[^a-zа-яё0-9#]+", "", base)
    return hashlib.sha256(base.encode()).hexdigest()[:16]
