"""Извлечение полей из текста. Правила консервативные: противоречие или сомнение даёт «неизвестно»."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date
from typing import NamedTuple

from selectolax.lexbor import LexborHTMLParser, LexborNode

NOISE = "script, style, noscript, svg, form, select, nav, header, footer"


class Hit(NamedTuple):
    value: str | bool | int
    raw: str


def soup(html: str) -> LexborHTMLParser:
    return LexborHTMLParser(html)


def parts(node: LexborNode | None) -> list[str]:
    """Непустые куски текста узла по порядку."""
    if node is None:
        return []
    text = node.text(deep=True, separator="\n", strip=False)
    return [" ".join(chunk.split()) for chunk in text.split("\n") if chunk.strip()]


def clean(node: LexborNode | None) -> str:
    return " ".join(parts(node))


_MONEY = re.compile(r"€\s*([\d][\d.,\s\u00a0]*)|([\d][\d.,\s\u00a0]*)\s*(?:€|евро|euro?s?\b)", re.I)


def _amount(match: re.Match[str]) -> int | None:
    raw = re.sub(r"[\s\u00a0]+", " ", (match.group(1) or match.group(2)).strip(" .,"))
    if re.fullmatch(r"\d{1,3}(?:([., ])\d{3})(?:\1\d{3})*", raw) or re.fullmatch(r"\d{4,9}", raw):
        return int(re.sub(r"\D", "", raw))
    return None


def euros(text: str | None) -> int | None:
    """Целые евро: «€415,000», «€429.000», «330 000». Дробные и диапазоны не угадываем."""
    match = _MONEY.search(text) if text else None
    return _amount(match) if match else None


def all_euros(text: str) -> set[int]:
    """Все суммы текста: если цен несколько, выбирать одну из них нельзя."""
    return {value for match in _MONEY.finditer(text) if (value := _amount(match))}


def number(text: str | None) -> float | None:
    """Первое число строки вида «109 m²», «1,250.5 m²»."""
    if not text:
        return None
    match = re.search(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", text)
    return float(match.group(0).replace(",", "")) if match else None


def whole(text: str | None) -> int | None:
    value = number(text)
    return int(value) if value is not None and value == int(value) else None


def square(text: str | None) -> float | None:
    value = number(text)
    if value is None or (text and re.search(r"(ft|acre|donum)", text, re.I)):
        return None
    return int(value) if value == int(value) else round(value, 1)


def _single(text: str, rules: Iterable[tuple[str | bool, str]]) -> Hit | None:
    """Значение, если сработало ровно одно правило. Совпадения вырезаются по порядку правил."""
    found: dict[str | bool, str] = {}
    for value, pattern in rules:
        match = re.search(pattern, text, re.I)
        if match:
            found.setdefault(value, " ".join(match.group(0).split())[:80])
            text = re.sub(pattern, " ", text, flags=re.I)
    if len(found) != 1:
        return None
    value, raw = next(iter(found.items()))
    return Hit(value, raw)


def vat(text: str) -> Hit | None:
    return _single(
        text,
        (
            (
                "none",
                r"\bno\s+v\.?a\.?t\b|v\.?a\.?t\.?[\s:–-]*(?:exempt|free|not applicable)|\bwithout v\.?a\.?t\b|без\s+НДС",
            ),
            # «not including VAT» содержит «including VAT», поэтому сначала «сверху».
            (
                "extra",
                r"(?:\+|plus|excl(?:\.|uding|usive|udes)?(?:\s+of)?|not incl(?:\.|uding|uded))\s*(?:\d+\s*%\s*)?v\.?a\.?t\b|v\.?a\.?t\.?\s*(?:is\s+)?(?:extra|not included|excluded)|(?:\+|плюс)\s*НДС",
            ),
            (
                "included",
                r"(?:incl(?:\.|uding|usive|udes)?(?:\s+of)?\s+(?:the\s+)?v\.?a\.?t\b)|v\.?a\.?t\.?\s*(?:is\s+)?incl(?:uded|\.)?|НДС\s+включ[её]н|включая\s+НДС",
            ),
        ),
    )


class Completion(NamedTuple):
    """Срок сдачи: год, если он назван, и главное — впереди этот срок или уже прошёл."""

    year: int | None
    future: bool | None  # None — этот год, но месяц не назван
    raw: str


_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_DONE = r"\b(?:complet(?:ion|ed)|compeltion|deliver(?:y|ed)|hand(?:ed)?[\s-]?over|move[\s-]in ready|ready (?:by|in|from))\b"
_DUE = re.compile(
    _DONE
    + r"(?P<when>[^.!?€%]{0,45}?(?:\d{1,2}[./-]){0,2})\b(?P<year>20[0-4]\d)\b(?!\s*(?:sq|m²|m2|€|euro))",
    re.I,
)
_TERM = re.compile(
    r"\b(?:complet(?:ion|ed)|compeltion|deliver(?:y|ed))\b[^.!?€%]{0,30}?\b\d{1,2}(?:\s*[–-]\s*\d{1,2})?\s*months?\b(?!\s+ago)",
    re.I,
)
# Сдают не дом, а что-то рядом или ремонт.
_OTHER = re.compile(
    r"renovat|refurb|\bmall\b|casino|marina|golf|universit|highway|hospital|school|payment", re.I
)


def completion(text: str, today: date) -> Completion | None:
    """«Completion date: Q1 2028», «scheduled for completion in October 2027», «Delivery: 18 months»."""
    for match in _DUE.finditer(text):
        around = text[max(match.start() - 60, 0) : match.end()]
        if _OTHER.search(re.split(r"[.!?]\s", around)[-1]):
            continue
        when, year = match["when"].lower(), int(match["year"])
        month = next((n for n, name in enumerate(_MONTHS, 1) if re.search(rf"\b{name}", when)), None)
        if quarter := re.search(r"\bq([1-4])\b", when):
            month = int(quarter[1]) * 3
        elif digits := re.search(r"\b(\d{1,2})[./-]$", when):
            month = int(digits[1]) if int(digits[1]) <= 12 else None
        elif re.search(r"\bend of\b", when):
            month = month or 12
        if year != today.year:
            future: bool | None = year > today.year
        else:
            future = month > today.month if month else None
        return Completion(year, future, " ".join(match[0].split())[:80])
    if (term := _TERM.search(text)) and not _OTHER.search(term[0]):
        return Completion(None, True, " ".join(term[0].split())[:80])
    return None


_CONDITIONS: tuple[tuple[str, str], ...] = (
    ("off_plan", r"\boff[\s-]?plan\b|\bpre[\s-]?sales?\b|\bstatus:? starting soon\b"),
    ("under_construction", r"\bunder[\s-]construction\b|\bстроящ\w+|\bв стадии строительства"),
    # «strong rental and resale potential» — это про выгоду, а не про вторичное жильё.
    (
        "resale",
        r"(?<!and )(?<!or )\bre-?sale\b(?!\s+(?:potential|value|prospect|opportunit|market|and\b|or\b))|\bвторичк\w+",
    ),
    ("new", r"\bkey[\s-]?ready\b|\bready key\b|\bпод ключ\b"),
)
# «Brand-new» пишут и про дом, которого ещё нет: слово решает, только если о стройке не сказано.
_BRAND_NEW = r"\bbrand[\s-]new\b|\bnewly built\b"


def condition(text: str, *, status_field: bool = False, due: Completion | None = None) -> Hit | None:
    """Состояние. Для явного поля «Status» достаточно одного слова, для описания нужна однозначность."""
    if status_field and re.fullmatch(r"\s*(new|completed|ready)\s*", text, re.I):
        return Hit("new", text.strip())
    found = {value: m.group(0) for value, pattern in _CONDITIONS if (m := re.search(pattern, text, re.I))}
    building = found.keys() & {"off_plan", "under_construction"}
    if due and due.future and "resale" not in found:
        found.pop("new", None)  # «под ключ» со сдачей через год — обещание, а не состояние
        if not building:
            return Hit("under_construction", due.raw)
    elif not building and (brand := re.search(_BRAND_NEW, text, re.I)):
        found.setdefault("new", brand.group(0))
    if building == found.keys() and "under_construction" in found:
        return Hit("under_construction", found["under_construction"])
    return Hit(*next(iter(found.items()))) if len(found) == 1 else None


def title_deed(text: str) -> Hit | None:
    return _single(
        text,
        (
            (
                False,
                r"\b(?:no|without)\s+(?:separate\s+)?title\s*deeds?\b"
                r"|title\s*deeds?\s*[:\-–(]?\s*(?:no\b(?!\s+(?:v\.?a\.?t|commission|agent))|not\s+(?:yet|available|issued)|pending|in\s+process|under\s+issu\w+|will\s+be)",
            ),
            (
                True,
                r"title\s*deeds?\s*[:\-–(]?\s*(?:are\s+|is\s+)?(?:yes\b|available|ready|issued|in\s+(?:hand|place))"
                r"|\b(?:with|ready|separate|clean|clear|full|available|individual)\s+title\s*deeds?\b"
                r"|титул\s+(?:в наличии|есть|готов)|есть\s+титул|\bс\s+титулом\b|^\s*титул\s*$",
            ),
        ),
    )


def year_built(text: str) -> Hit | None:
    match = re.search(
        r"(?:built|constructed|construction year|year built|year of construction|building of)\s*(?:in|:)?\s*"
        r"((?:19[5-9]|20[0-3])\d)\b",
        text,
        re.I,
    )
    return Hit(int(match.group(1)), match.group(0)[:80]) if match else None


# Пишут и «Semi- Detached», и «semi - detached», и с опечаткой: «semi-derached».
_SEMI = r"\b(?:semi|link(?:ed)?)[\s-]*de[rt]ac\w+"

SUBTYPES: tuple[tuple[str, str, str], ...] = (
    # (подтип, вид, правило). Порядок важен: более узкие раньше.
    ("penthouse", "apartment", r"\bpent[\s-]?house\b|пентхаус"),
    ("studio", "apartment", r"\bstudio\b|студи[яюи]"),
    ("ground_floor", "apartment", r"\bground[\s-]floor (?:apartment|flat)\b"),
    ("maisonette", "house", r"\bmaisonn?ette\b|мезонет"),
    ("bungalow", "house", r"\bbungalow\b|бунгало"),
    ("townhouse", "house", r"\btown[\s-]?house\b|таунхаус"),
    ("semi_detached", "house", _SEMI),
    ("villa", "house", r"\bvilla\b|вилл[аыу]"),
    ("detached", "house", r"\bdetached\b"),
)


def subtype(text: str, kind: str | None = None) -> Hit | None:
    for name, of_kind, pattern in SUBTYPES:
        match = re.search(pattern, text, re.I)
        if match and (kind is None or kind == of_kind):
            return Hit(name, match.group(0))
    return None


def shares_wall(title: str) -> bool:
    """Дом с общей стеной: половина, таунхаус, мезонет. «Semi-detached villa» — тоже, хотя вид у неё «вилла»."""
    pattern = rf"{_SEMI}|\bmaisonn?ette|\btown[\s-]?house|\bterraced\b|мезонет|таунхаус"
    return re.search(pattern, title, re.I) is not None


def bedrooms_before_plus(title: str) -> int | None:
    """«1+1», «2 + 1 Bedroom»: спальни и ещё одна комната без окна или кабинет. Число спален — до плюса."""
    match = re.search(r"(?<![\d+/.])(\d)\s*\+\s*1(?![\d.])", title)
    return int(match.group(1)) if match else None


_BED_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def bedrooms(text: str) -> Hit | None:
    # «2+1 Bed»: две спальни и кабинет, поэтому число — до плюса.
    match = re.search(
        r"(?<![\d+])\b(\d|one|two|three|four|five|six)(?:\s*\+\s*\d)?[\s-]*(?:bed(?:room)?s?|br|b/r)\b",
        text,
        re.I,
    )
    if match:
        token = match.group(1).lower()
        return Hit(_BED_WORDS.get(token) or int(token), match.group(0))
    match = re.search(r"\bstudio\b", text, re.I)
    return Hit(0, match.group(0)) if match else None


def studio(body: str) -> Hit | None:
    """Заголовок не назвал спальни: «contemporary third-floor studio apartment» в начале описания — студия."""
    match = re.search(r"\bstudio (?:apartment|flat)\b(?!s)", body[:600], re.I)
    return Hit(0, match.group(0)) if match and not bedrooms(body[:600].replace(match.group(0), "")) else None


_ORDINALS = {"ground": 0, "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6}
_FLOOR = re.compile(
    r"\b(?:on|occupying)\s+(?:the\s+)?(?P<a>first|second|third|fourth|fifth|sixth|\d{1,2}(?:st|nd|rd|th))[\s-]+floor\b(?!\s+of\s+the\s+maisonette)"
    r"|\b(?P<b>ground|first|second|third|fourth|fifth|sixth|\d{1,2}(?:st|nd|rd|th))[\s-]+floor\s+(?:[\w-]+\s+){0,3}?"
    r"(?:apartment|flat|unit|residence|penthouse|studio)\b",
    re.I,
)
_VERANDA = re.compile(
    r"(?<!un)(?<!un-)\bcovered\s+verandas?(?:\s+area)?\s*[:\-–]?\s*(?:of\s+)?(?P<a>\d{1,3}(?:[.,]\d{1,2})?)\s*(?:m2|m²|sq\.?\s?m)"
    r"|(?P<b>\d{1,3}(?:[.,]\d{1,2})?)\s*(?:m2|m²|sq\.?\s?m\.?|sqm)\s+covered\s+veranda(?!s?(?:\s+area)?\s*[:\-–]?\s*(?:of\s+)?\d)",
    re.I,
)


def floor(body: str) -> Hit | None:
    """Этаж квартиры, если в описании назван ровно один. «Three-floor building» этажом не считается."""
    found = {}
    for match in _FLOOR.finditer(body):
        word = (match["a"] or match["b"]).lower()
        found[_ORDINALS[word] if word in _ORDINALS else int(re.sub(r"\D", "", word))] = match[0][:80]
    if not found:  # строка списка «3rd floor»: годится, если другой этаж не упомянут вовсе
        for match in re.finditer(
            r"\b(ground|first|second|third|fourth|fifth|sixth|\d{1,2}(?=st|nd|rd|th))(?:st|nd|rd|th)?[\s-]+floors?\b",
            body,
            re.I,
        ):
            word = match[1].lower()
            found[_ORDINALS[word] if word in _ORDINALS else int(word)] = match[0]
        found = {} if 0 in found else found  # на первом уровне чаще парковка, чем квартира
    return Hit(*next(iter(found.items()))) if len(found) == 1 else None


def veranda(body: str) -> tuple[float, str] | None:
    found = {float((m["a"] or m["b"]).replace(",", ".")): m[0][:80] for m in _VERANDA.finditer(body)}
    return next(iter(found.items())) if len(found) == 1 else None


def label_values(chunks: list[str], labels: Iterable[str]) -> dict[str, str]:
    """«Bedrooms» / «3», «Bedrooms:» / «3» и «Bedrooms: 3» -> словарь. Берётся первое вхождение."""
    wanted = {label.lower() for label in labels}
    result: dict[str, str] = {}
    for index, chunk in enumerate(chunks):
        name, sep, rest = chunk.partition(":")
        key = name.strip().lower()
        if key not in wanted or key in result:
            continue
        if sep and rest.strip():
            result[key] = rest.strip()
        elif index + 1 < len(chunks) and (sep or len(chunk) == len(name)):
            following = chunks[index + 1]
            if following.rstrip(":").lower() not in wanted:
                result[key] = following
    return result


def district(text: str) -> str | None:
    """Район по тексту. Два разных округа в одной строке — неизвестно."""
    found = {
        name
        for name, pattern in (
            ("paphos", r"\bpa(?:ph|f)os\b|\bпафос\w*"),
            ("limassol", r"\blimassol\b|\blemes[oó]s\b|\bлимас+ол\w*"),
            (
                "other",
                r"\b(?:larnaca|larnaka|nicosia|lefkosia|famagusta|ammochostos|paralimni|ayia napa)\b|\bларнак\w*|\bникоси\w*|\bпротарас\w*|\bайя[- ]нап\w*",
            ),
        )
        if re.search(pattern, text, re.I)
    }
    return next(iter(found)) if len(found) == 1 else None
