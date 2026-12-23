"""Склейка объявлений одного объекта.

Ошибочная склейка хуже пропущенной: она подменяет цену и историю. Поэтому объединяем, только если совпало
почти всё и нет второго такого же кандидата (в новостройках одинаковые квартиры стоят одинаково).
Сомнительные пары сохраняются с пометкой maybe и на сайте не объединяются.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from realt import geo
from realt.db import now, tx
from realt.sources.registry import all_meta

SAME, MAYBE = 8.0, 6.5
PRICE_WINDOW = 0.03
# На досках один объект могут разместить несколько агентств; на сайте самого агентства повторов не ждём.
BOARDS = frozenset(m.id for m in all_meta() if m.kind in ("portal", "telegram"))
# Слова, которые есть в названиях многих агентств: по ним одно от другого не отличить.
_COMMON = frozenset({"cyprus", "buy", "property", "properties", "estates", "realty", "luxury", "villas"})


def _marker(name: str) -> str | None:
    """Слово, по которому агентство узнаётся в имени продавца на доске: «Cyprus Domus» → «domus»."""
    return next((word for word in name.lower().split() if word not in _COMMON), None)


_AGENCY = {m.id: marker for m in all_meta() if m.kind == "agency" and (marker := _marker(m.name))}


@dataclass(frozen=True)
class Card:
    id: int
    source: str
    status: str
    object_id: int | None
    fields: dict[str, Any]
    area: str | None

    def get(self, name: str) -> Any:
        return self.fields.get(name)


@dataclass(frozen=True)
class Verdict:
    score: float
    reasons: tuple[str, ...]


def conflict(a: Card, b: Card) -> str | None:
    """Признак, при котором это точно разные объекты."""
    for name in ("district", "kind", "bedrooms"):
        x, y = a.get(name), b.get(name)
        if x is not None and y is not None and x != y:
            return name
    for name, limit in (("covered_m2", 0.08), ("plot_m2", 0.15)):
        x, y = a.get(name), b.get(name)
        if x and y and abs(x - y) / max(x, y) > limit:
            return name
    gap = _gap(a, b)
    if gap is not None and gap > 3000 and a.area != b.area:
        return "location"
    return None


def _gap(a: Card, b: Card) -> float | None:
    if not (a.get("lat") and a.get("lng") and b.get("lat") and b.get("lng")):
        return None
    return geo.distance(a.get("lat"), a.get("lng"), b.get("lat"), b.get("lng"))


def _title(card: Card) -> str:
    """Заголовок без знаков препинания. Короткие и шаблонные ничего не доказывают."""
    words = re.findall(r"\w+", str(card.get("title") or "").lower())
    return " ".join(words) if len(words) >= 5 else ""


def compare(a: Card, b: Card) -> Verdict | None:
    """Очки за совпадения. None — сравнивать нечего или объекты разные."""
    twins = a.source == b.source and "removed" not in (a.status, b.status)
    if twins and (a.source not in BOARDS or a.get("seller") == b.get("seller")):
        return None  # один продавец дважды: в новостройке это разные квартиры с одной ценой
    if conflict(a, b) or a.get("bedrooms") is None or b.get("bedrooms") is None:
        return None
    pa, pb = a.get("price_eur"), b.get("price_eur")
    if not pa or not pb:
        return None
    score, why = 0.0, []

    def add(points: float, reason: str) -> None:
        nonlocal score
        score += points
        why.append(reason)

    off = abs(pa - pb) / max(pa, pb)
    if off > PRICE_WINDOW:
        return None
    add(
        *(
            (3, "цена совпадает")
            if off == 0
            else (2, "цена почти та же")
            if off <= 0.01
            else (1, "цена близкая")
        )
    )
    ca, cb = a.get("covered_m2"), b.get("covered_m2")
    if ca and cb:
        add(*((3, "площадь совпадает") if abs(ca - cb) <= 1 else (1, "площадь близкая")))
    ta, tb = _title(a), _title(b)
    if ta and ta == tb:
        add(2, "заголовок слово в слово")
    la, lb = a.get("plot_m2"), b.get("plot_m2")
    if la and lb and abs(la - lb) <= 2 and a.get("kind") == "house":
        add(2, "участок совпадает")
    if a.area and a.area == b.area:
        add(1, "один район")
    gap = _gap(a, b)
    if gap is not None:
        if gap <= 150:
            add(2, "точка на карте та же")
        elif gap <= 600:
            add(1, "точки рядом")
        elif gap > 1500:
            add(-1.5, "точки далеко")
    if not (a.area and a.area == b.area) and (gap is None or gap > 600):
        return None  # цена и площадь без общего места ничего не доказывают
    for name, plus, minus, label in (
        ("bathrooms", 0.5, -1.0, "санузлы"),
        ("floor", 1.0, -3.0, "этаж"),
        ("year_built", 1.0, -1.5, "год"),
    ):
        x, y = a.get(name), b.get(name)
        if x is not None and y is not None:
            close = abs(x - y) <= (1 if name == "year_built" else 0)
            add(plus if close else minus, f"{label}: {'совпадает' if close else 'расходится'}")
    for one, two in ((a, b), (b, a)):
        agency = _AGENCY.get(two.source)
        if agency and agency in str(one.get("seller") or "").lower():
            add(2, "на доске разместило то же агентство")
    return Verdict(round(score, 1), tuple(why))


def load(db: sqlite3.Connection) -> list[Card]:
    cards = []
    for row in db.execute("SELECT id, source, status, object_id, current FROM listing ORDER BY id"):
        fields = json.loads(row["current"])
        area = geo.locate(fields)
        cards.append(
            Card(row["id"], row["source"], row["status"], row["object_id"], fields, area.id if area else None)
        )
    return cards


def pairs(cards: list[Card]) -> dict[tuple[int, int], Verdict]:
    """Все пары, набравшие хотя бы MAYBE. Сравниваем только соседей по цене внутри округа и спален."""
    blocks: dict[tuple[Any, Any], list[Card]] = defaultdict(list)
    for card in cards:
        if card.get("price_eur") and card.get("bedrooms") is not None:
            blocks[card.get("district"), card.get("bedrooms")].append(card)
    found = {}
    for block in blocks.values():
        block.sort(key=lambda c: (c.get("price_eur"), c.id))
        for i, a in enumerate(block):
            ceiling = a.get("price_eur") / (1 - PRICE_WINDOW)
            for b in block[i + 1 :]:
                if b.get("price_eur") > ceiling:
                    break
                verdict = compare(a, b)
                if verdict and verdict.score >= MAYBE:
                    found[min(a.id, b.id), max(a.id, b.id)] = verdict
    return found


def decide(cards: list[Card], found: dict[tuple[int, int], Verdict]) -> set[tuple[int, int]]:
    """Пары, которые можно объединить: счёт высокий, и ни у одной стороны нет равного второго кандидата."""
    source = {c.id: c.source for c in cards}
    rivals: dict[tuple[int, str], list[tuple[float, int]]] = defaultdict(list)
    for (a, b), verdict in found.items():
        rivals[a, source[b]].append((verdict.score, b))
        rivals[b, source[a]].append((verdict.score, a))

    def clear(one: int, other: int, score: float) -> bool:
        best_rival = max((s for s, i in rivals[one, source[other]] if i != other), default=-math.inf)
        return score - best_rival >= 1

    return {
        (a, b)
        for (a, b), verdict in found.items()
        if verdict.score >= SAME and clear(a, b, verdict.score) and clear(b, a, verdict.score)
    }


def run(db: sqlite3.Connection) -> dict[str, int]:
    """Пересчитать пары и склеить новое. Прежние склейки держатся, пока нет прямого противоречия."""
    at = now()
    with tx(db):
        for row in db.execute("SELECT id FROM listing WHERE object_id IS NULL").fetchall():
            _own_object(db, row["id"], at)
        cards = load(db)
        by_id = {c.id: c for c in cards}
        members: dict[int, set[int]] = defaultdict(set)
        home: dict[int, int] = {}
        for card in cards:
            assert card.object_id
            members[card.object_id].add(card.id)
            home[card.id] = card.object_id

        split = 0
        for group in list(members.values()):
            keep = min(group)
            for other in sorted(group - {keep}):
                if conflict(by_id[keep], by_id[other]):
                    group.discard(other)
                    home[other] = _own_object(db, other, at)
                    members[home[other]] = {other}
                    split += 1

        found = pairs(cards)
        same = decide(cards, found)
        merged = 0
        for a, b in sorted(same, key=lambda p: (-found[p].score, p)):
            x, y = sorted((home[a], home[b]))
            if x == y or any(_clash(by_id[i], by_id[j], same) for i in members[x] for j in members[y]):
                continue
            db.execute("UPDATE listing SET object_id=? WHERE object_id=?", (x, y))
            db.execute("UPDATE object_alias SET new_id=? WHERE new_id=?", (x, y))
            db.execute("INSERT OR REPLACE INTO object_alias VALUES (?,?,?)", (y, x, at))
            db.execute("UPDATE OR IGNORE digest_shown SET object_id=? WHERE object_id=?", (x, y))
            for i in members.pop(y):
                members[x].add(i)
                home[i] = x
            merged += 1

        db.execute("DELETE FROM listing_match")
        db.executemany(
            "INSERT INTO listing_match VALUES (?,?,?,?,?,?)",
            [
                (
                    a,
                    b,
                    "same" if home[a] == home[b] else "maybe",
                    v.score,
                    json.dumps(v.reasons, ensure_ascii=False),
                    at,
                )
                for (a, b), v in found.items()
            ],
        )
    return {
        "listings": len(cards),
        "objects": len(members),
        "merged": merged,
        "split": split,
        "maybe": sum(home[a] != home[b] for a, b in found),
    }


def _clash(a: Card, b: Card, same: set[tuple[int, int]]) -> bool:
    """Мешает ли пара объединить группы: прямое противоречие или два живых объявления одного агентства."""
    if conflict(a, b):
        return True
    twins = a.source == b.source and "removed" not in (a.status, b.status)
    return twins and (min(a.id, b.id), max(a.id, b.id)) not in same


def _own_object(db: sqlite3.Connection, listing_id: int, at: str) -> int:
    ident = db.execute("INSERT INTO object(created_at) VALUES (?)", (at,)).lastrowid
    assert ident
    db.execute("UPDATE listing SET object_id=? WHERE id=?", (ident, listing_id))
    return ident
