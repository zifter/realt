"""Место из текста объявления: комплекс, улица, расстояние до моря.

Сам текст не сохраняется — только имя места. Номера домов и квартир отбрасываем. Точку по этим словам ищет
locate.py; здесь только разбор, без догадок.
"""

from __future__ import annotations

import re

from realt import geo
from realt.model import Observation, Origin

_STREET = re.compile(
    r"\b((?:[A-Z][\w'’]+\s+){1,4})(?:Street|STREET|Str\.|Avenue|AVENUE)(?!\w)(?!\s+(?i:shopping|mall))"
)
_NOT_NAME = frozenset(
    [
        "a",
        "an",
        "and",
        "apartment",
        "area",
        "at",
        "bedroom",
        "business",
        "commercial",
        "for",
        "house",
        "in",
        "main",
        "of",
        "off",
        "on",
        "opposite",
        "prime",
        "quiet",
        "road",
        "sale",
        "the",
    ]
)
_SEA = r"(?:the\s+)?(?:sea|beach|seafront|seaside|coast|моря|пляжа)"
_FAR = r"(\d{1,2}(?:[.,]\d{1,2})?|\d{2,4})\s*(km|m|met(?:er|re)s?|км|м|метр\w*)"
_TO_SEA = re.compile(rf"\b{_FAR}\.?\s+(?:away\s+)?(?:from|to|до|от)\s+{_SEA}\b", re.I)
_SEA_ROW = re.compile(rf"\bSea\s*:?\s*{_FAR}\b", re.I)  # строка «Distances» у сайтов Estatebud


def street(text: str) -> str | None:
    """Улица самого дома. «Рядом с проспектом Макариоса» — ориентир, его не берём."""
    for match in _STREET.finditer(text):
        words = match.group(1).split()
        last = max((i for i, w in enumerate(words) if w.lower() in _NOT_NAME), default=-1)
        words = words[last + 1 :]
        if words and not geo.is_landmark(text, match.start()):
            return " ".join(words)
    return None


def sea(text: str) -> tuple[int, str] | None:
    """Метры до моря, как их назвал продавец. Разные числа в одном тексте — не верим ни одному."""
    found = {}
    for pattern in (_TO_SEA, _SEA_ROW):
        for match in pattern.finditer(text):
            number = float(match.group(1).replace(",", "."))
            far = number * 1000 if match.group(2).lower() in ("km", "км") else number
            found[round(far)] = match.group(0)
    return next(iter(found.items())) if len(found) == 1 else None


def add_place(obs: Observation, title: str, body: str, origin: Origin) -> None:
    for text in (title, body):
        if hit := geo.find_complex(text, obs.get("district")):
            obs.add("complex", hit[0], origin=origin)
        if name := street(text):
            obs.add("street", name, origin=origin)
    if far := sea(f"{title}\n{body}"):
        obs.add("sea_m", far[0], far[1], origin)
