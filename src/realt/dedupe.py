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
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from realt import geo
from realt.db import now, tx
from realt.projects import seller
from realt.sources.registry import all_meta, public_ids

# Номер правила. Вырос — прежние склейки один раз проверяются заново по новому правилу.
RULES = 3
SAME, TWIN, MAYBE = 8.0, 7.0, 6.5
PRICE_WINDOW = 0.03
ROUND = 5000  # цены квартир, кратные этой сумме, часто совпадают у чужих объявлений
SAME_M2 = 1.0  # у дублей площадь расходится только на округление
CROWD = 3  # точка, где стоит больше объявлений, — скорее центр района, чем дом
# На досках один объект могут разместить несколько агентств; на сайте самого агентства повторов не ждём.
BOARDS = frozenset(m.id for m in all_meta() if m.kind in ("portal", "telegram"))
# Во многом повторяют другие источники: их объект с вероятным двойником не считаем вторым.
REPEATS = frozenset(m.id for m in all_meta() if m.repeats)
PUBLIC = public_ids()
# Агентство пишет на доске номер объявления со своего сайта. У Vivo на сайте перед ним стоят ещё цифры.
_NUMBER: dict[str, Callable[[str, str], bool]] = {
    "fox": lambda key, ref: key.split("-")[-1] == ref.split("-")[-1],
    "vivo": lambda key, ref: len(ref) == 5 and key.endswith(f"1{ref}"),
    "domus": lambda key, ref: key == ref,
}


@dataclass(frozen=True)
class Card:
    id: int
    source: str
    key: str
    status: str
    object_id: int | None
    fields: dict[str, Any]
    area: str | None
    crowd: int = 1  # сколько объявлений стоит на той же точке карты

    def get(self, name: str) -> Any:
        return self.fields.get(name)


@dataclass(frozen=True)
class Verdict:
    score: float
    reasons: tuple[str, ...]


def _placed_by(card: Card, agency: str) -> bool:
    """Объявление на доске разместило это агентство."""
    name = card.get("seller")
    return bool(name) and seller(card.source, str(name)) == agency


def same_number(a: Card, b: Card) -> bool | None:
    """Совпал ли номер, под которым агентство ведёт объект. None — номера или агентства не знаем."""
    for one, two in ((a, b), (b, a)):
        rule, refs = _NUMBER.get(two.source), one.get("refs")
        if rule and refs and one.key not in refs and one.source in BOARDS and _placed_by(one, two.source):
            return any(rule(two.key, str(ref)) for ref in refs)
    return None


def repost(a: Card, b: Card) -> bool:
    """Тот же вариант опубликован в канале ещё раз другими словами: совпали цена, площадь, спальни, вид и район.

    На сайте агентства такие две карточки — соседние квартиры, а в канале одно предложение повторяют неделями. Без
    площади не судим: под одним шаблоном застройщик предлагает разные квартиры.
    """
    if a.source != b.source or not a.source.startswith("tg_") or "removed" in (a.status, b.status):
        return False
    names = ("price_eur", "covered_m2", "bedrooms", "kind")
    if not a.area or a.area != b.area or any(a.get(n) is None or a.get(n) != b.get(n) for n in names):
        return False
    # Номер лицензии называет агентство: два агентства с одинаковыми квартирами — случай для общих правил.
    x, y = a.get("refs"), b.get("refs")
    return not (x and y and not set(x) & set(y)) and not _apart(a, b)


def conflict(a: Card, b: Card) -> str | None:
    """Признак, при котором это точно разные объекты."""
    if (number := same_number(a, b)) is not None:
        return None if number else "agency number"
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


def _same_size(a: Card, b: Card) -> bool:
    """Площадь та же с точностью до округления. Неизвестная ничему не противоречит. У домов её меряют по-разному."""
    x, y = a.get("covered_m2"), b.get("covered_m2")
    return "house" in (a.get("kind"), b.get("kind")) or not (x and y) or abs(x - y) <= SAME_M2


def _gap(a: Card, b: Card) -> float | None:
    if not (a.get("lat") and a.get("lng") and b.get("lat") and b.get("lng")):
        return None
    return geo.distance(a.get("lat"), a.get("lng"), b.get("lat"), b.get("lng"))


def _title(card: Card) -> str:
    """Заголовок без знаков препинания. Короткие и шаблонные ничего не доказывают."""
    words = re.findall(r"\w+", str(card.get("title") or "").lower())
    return " ".join(words) if len(words) >= 5 else ""


def _proof(a: Card, b: Card) -> str | None:
    """Чем одинаковые цена, спальни и площадь отличаются от случайного совпадения.

    На рынке стандартных новостроек их мало: у квартир с круглой ценой случайна каждая шестая такая пара, и близкий
    год этого не меняет. Признаки ниже оставляют 1–5 % (docs/accuracy.md). Дома совпадают случайно в 1 % случаев.
    """
    plots = a.get("plot_m2"), b.get("plot_m2")
    if "house" in (a.get("kind"), b.get("kind")):
        return None if all(plots) and abs(plots[0] - plots[1]) > 2 else "дом с такой ценой и площадью"
    size, floor, year = ((a.get(n), b.get(n)) for n in ("covered_m2", "floor", "year_built"))
    if a.get("price_eur") % ROUND:
        return "цена некруглая"
    if size[0] and size[0] == size[1] and size[0] % 1:
        return "площадь до десятых"
    if a.get("subtype") == b.get("subtype") == "penthouse":
        return "оба пентхаусы"
    if None not in floor + year and floor[0] == floor[1] and year[0] == year[1]:
        return "этаж и год те же"
    gap = _gap(a, b)
    if gap is not None and gap <= 150 and max(a.crowd, b.crowd) <= CROWD:
        return "на этой точке больше никого"
    return None


def compare(a: Card, b: Card) -> Verdict | None:
    """Очки за совпадения. None — сравнивать нечего или объекты разные."""
    if repost(a, b):
        return Verdict(SAME, ("повтор в том же канале",))
    twins = a.source == b.source and "removed" not in (a.status, b.status)
    if twins and (a.source not in BOARDS or a.get("seller") == b.get("seller")):
        return None  # один продавец дважды: в новостройке это разные квартиры с одной ценой
    if conflict(a, b):
        return None
    if same_number(a, b):
        return Verdict(20, ("номер объявления агентства совпадает",))
    if a.get("bedrooms") is None or b.get("bedrooms") is None:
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
        add(*((3, "площадь совпадает") if abs(ca - cb) <= SAME_M2 else (1, "площадь близкая")))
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
        elif gap > 1500:  # точки агентств приблизительны: в одном районе это ничего не опровергает
            add(0, "точки далеко")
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
    va, vb = a.get("veranda_m2"), b.get("veranda_m2")
    if va and vb:
        far = abs(va - vb)
        if far <= 0.6:
            add(1.5, "веранда совпадает")
        elif far > 1:  # на метр расходится и округление: это ни за, ни против
            add(-2, "веранда расходится")
    for one, two in ((a, b), (b, a)):
        if two.source not in BOARDS and _placed_by(one, two.source):
            add(2, "на доске разместило то же агентство")
    proven = any(w.startswith(("заголовок", "веранда совп", "участок")) for w in why)
    # Близкой цены или площади эти признаки не заменят: соседние квартиры отличаются как раз ими.
    if not proven and not off and _same_size(a, b):
        proven = "на доске разместило то же агентство" in why
        if proof := _proof(a, b):
            proven = True
            add(0, proof)
    if not proven:
        score = min(score, SAME - 0.5)
    return Verdict(round(score, 1), tuple(why))


def load(db: sqlite3.Connection) -> list[Card]:
    cards = []
    rows = [
        (row, json.loads(row["current"]))
        for row in db.execute("SELECT id, source, key, status, object_id, current FROM listing ORDER BY id")
    ]
    crowd = Counter(_point(fields) for _, fields in rows)
    for row, fields in rows:
        area = geo.locate(fields)
        cards.append(
            Card(
                row["id"],
                row["source"],
                row["key"],
                row["status"],
                row["object_id"],
                fields,
                area.id if area else None,
                crowd[_point(fields)],
            )
        )
    return cards


def _point(fields: dict[str, Any]) -> tuple[float, float] | None:
    lat, lng = fields.get("lat"), fields.get("lng")
    return (round(lat, 4), round(lng, 4)) if lat and lng else None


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
    # Цена на доске и на сайте агентства расходится, когда одну из них ещё не обновили: номер важнее.
    numbered = [c for c in cards if c.source in BOARDS and c.get("refs") and c.get("seller")]
    owned = defaultdict(list)
    for card in cards:
        if card.source in _NUMBER:
            owned[card.source, card.key[-5:]].append(card)
    for a in numbered:
        for source in _NUMBER:
            for b in owned[source, str(a.get("refs")[0])[-5:]]:
                if same_number(a, b) and (verdict := compare(a, b)):
                    found[min(a.id, b.id), max(a.id, b.id)] = verdict
    return found


def decide(cards: list[Card], found: dict[tuple[int, int], Verdict]) -> set[tuple[int, int]]:
    """Пары, которые можно объединить: счёт высокий, и ни у одной стороны нет равного второго кандидата.

    Повторы одного предложения в канале друг другу не соперники: это один кандидат.
    """
    source = {c.id: c.source for c in cards}
    again = {pair for pair, verdict in found.items() if "повтор в том же канале" in verdict.reasons}
    rivals: dict[tuple[int, str], list[tuple[float, int]]] = defaultdict(list)
    for (a, b), verdict in found.items():
        rivals[a, source[b]].append((verdict.score, b))
        rivals[b, source[a]].append((verdict.score, a))

    def clear(one: int, other: int, score: float) -> bool:
        best_rival = max(
            (
                s
                for s, i in rivals[one, source[other]]
                if i != other and (min(i, other), max(i, other)) not in again
            ),
            default=-math.inf,
        )
        return score - best_rival >= 1

    return {
        (a, b)
        for (a, b), verdict in found.items()
        if (a, b) in again
        or (verdict.score >= SAME and clear(a, b, verdict.score) and clear(b, a, verdict.score))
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
                if any(conflict(by_id[one], by_id[other]) for one in sorted(group) if one < other):
                    group.discard(other)
                    home[other] = _own_object(db, other, at)
                    members[home[other]] = {other}
                    split += 1

        found = pairs(cards)
        same = decide(cards, found)
        if db.execute("SELECT version FROM dedupe_rules").fetchone()[0] < RULES:
            split += _recheck(db, by_id, members, home, found, same, at)
            db.execute("UPDATE dedupe_rules SET version=?", (RULES,))
        split += _yield_to_number(db, by_id, members, home, found, same, at)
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
        twins = _twins(db, by_id, members, home, found, at)
    return {
        "listings": len(cards),
        "objects": len(members),
        "twins": twins,
        "merged": merged,
        "split": split,
        "maybe": sum(home[a] != home[b] for a, b in found),
    }


def _twins(
    db: sqlite3.Connection,
    by_id: dict[int, Card],
    members: dict[int, set[int]],
    home: dict[int, int],
    found: dict[tuple[int, int], Verdict],
    at: str,
) -> int:
    """Объекты повторяющих источников, у которых есть вероятный двойник: цена и площадь те же, доказать нечем.

    Один объект прячет не больше одного объекта каждого источника: если в доме три одинаковые квартиры, а у
    другого агентства показана одна, две остаются. Связь держится, пока пара похожа, даже если одна цена сменилась.
    """
    known = {r["object_id"]: r for r in db.execute("SELECT * FROM object_twin")}
    live = {
        ident: {by_id[i].source for i in group if by_id[i].status != "removed"}
        for ident, group in members.items()
    }

    def late(ident: int) -> bool:
        return bool(live[ident]) and live[ident] <= REPEATS

    def differ(one: int, two: int) -> bool:
        """Хотя бы одно объявление двойника прямо расходится с нашим, даже если другие об этом молчат.

        Живые объявления одного агентства с обеих сторон — тоже: чаще это соседние квартиры с одной ценой.
        """
        if live[one] & live[two]:
            return True
        return any(_apart(by_id[i], by_id[j]) for i in members[two] for j in members[one])

    options = []
    for two, row in known.items():
        one = row["twin_id"]
        if two in members and one in members and late(two) and live[one] & PUBLIC:
            near = [
                (_probable(by_id[i], by_id[j], v), v.score, v.reasons, v)
                for i in members[two]
                for j in members[one]
                if (v := compare(by_id[i], by_id[j]))
            ]
            if near and not differ(one, two):
                verdict = max(near, key=lambda n: n[:3])[3]
                options.append((False, late(one), -verdict.score, two, one, verdict))
    for (a, b), verdict in found.items():
        one, two = sorted((home[a], home[b]), key=lambda i: (late(i), i))
        if one == two or not late(two) or not live[one] & PUBLIC:
            continue
        if _probable(by_id[a], by_id[b], verdict) and not differ(one, two):
            options.append((True, late(one), -verdict.score, two, one, verdict))
    twins: dict[int, tuple[int, Verdict]] = {}
    shown: set[int] = set()
    taken: set[tuple[int, str]] = set()
    options.sort(key=lambda o: o[5].reasons, reverse=True)  # при равных баллах причина не зависит от порядка
    for *_, two, one, verdict in sorted(options, key=lambda o: o[:5]):
        if two in twins or two in shown or one in twins or any((one, s) in taken for s in live[two]):
            continue
        twins[two] = one, verdict
        shown.add(one)
        taken |= {(one, s) for s in live[two]}
    db.execute("DELETE FROM object_twin")
    db.executemany(
        "INSERT INTO object_twin VALUES (?,?,?,?,?)",
        [
            (
                two,
                one,
                v.score,
                json.dumps(v.reasons, ensure_ascii=False),
                known[two]["at"] if two in known else at,
            )
            for two, (one, v) in twins.items()
        ],
    )
    return len(twins)


def _probable(a: Card, b: Card, verdict: Verdict) -> bool:
    """Цена и площадь те же, и есть опора: точки рядом или этаж тот же.

    Без опоры веранды расходятся у 40–60 % таких пар, с ней — у 16–31 % (docs/accuracy.md).
    """
    return (
        verdict.score >= TWIN
        and "removed" not in (a.status, b.status)
        and a.get("price_eur") == b.get("price_eur")
        and "площадь совпадает" in verdict.reasons
        and any(r in verdict.reasons for r in ("точка на карте та же", "точки рядом", "этаж: совпадает"))
    )


def _apart(a: Card, b: Card) -> bool:
    """Разная веранда, этаж или участок дома: это другое жильё, сколько бы остального ни совпало.

    Пентхаус — верхний этаж: с нижним или первым это разные квартиры. На 1680 парах с общим номером агентства такое
    встретилось дважды. Второй и выше ничего не говорят: в трёхэтажном доме это и есть пентхаус.
    """
    if conflict(a, b):
        return True
    floors = a.get("floor"), b.get("floor")
    if None not in floors and floors[0] != floors[1]:
        return True
    top = [c.get("subtype") == "penthouse" for c in (a, b)]
    if top[0] != top[1] and (floors[1] if top[0] else floors[0]) in (0, 1):
        return True
    limits = {"veranda_m2": 1.0} | ({"plot_m2": 2.0} if a.get("kind") == "house" else {})
    return any((x := a.get(n)) and (y := b.get(n)) and abs(x - y) > limit for n, limit in limits.items())


def _recheck(
    db: sqlite3.Connection,
    by_id: dict[int, Card],
    members: dict[int, set[int]],
    home: dict[int, int],
    found: dict[tuple[int, int], Verdict],
    same: set[tuple[int, int]],
    at: str,
) -> int:
    """Правило изменилось: собираем каждый объект заново. Кто по новому правилу не склеился бы, получает свой."""
    inside: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for a, b in same:
        if home[a] == home[b]:
            inside[home[a]].append((a, b))
    split = 0
    for ident, group in list(members.items()):
        parts = {one: {one} for one in group}
        for a, b in sorted(inside[ident], key=lambda p: (-found[p].score, p)):
            x, y = parts[a], parts[b]
            if x is y or any(_clash(by_id[i], by_id[j], same) for i in x for j in y):
                continue
            x |= y
            for one in y:
                parts[one] = x
        first = parts[min(group)]
        for part in {id(p): p for p in parts.values()}.values():
            if part is first:
                continue
            own = _own_object(db, min(part), at)
            for one in part:
                db.execute("UPDATE listing SET object_id=? WHERE id=?", (own, one))
                home[one] = own
            members[own] = part
            split += 1
        members[ident] = first
    return split


def _yield_to_number(
    db: sqlite3.Connection,
    by_id: dict[int, Card],
    members: dict[int, set[int]],
    home: dict[int, int],
    found: dict[tuple[int, int], Verdict],
    same: set[tuple[int, int]],
    at: str,
) -> int:
    """Номер агентства сильнее догадки: карточка той же доски без такого номера уступает место в группе.

    Номера приходят позже остальных полей, и к этому времени объект агентства мог склеиться с похожей карточкой.
    """
    split = 0
    for a, b in sorted(same):
        if home[a] == home[b] or not same_number(by_id[a], by_id[b]):
            continue
        for one, two in ((a, b), (b, a)):
            if by_id[one].source not in BOARDS:
                continue
            group, joining = members[home[two]], members[home[one]]
            rivals = {i for i in group if any(_clash(by_id[i], by_id[j], same) for j in joining)}
            # Если мешает что-то ещё, пара всё равно не склеится: место зря не освобождаем.
            if any(
                i == two
                or by_id[i].source != by_id[one].source
                or any(same_number(by_id[i], by_id[k]) for k in group)
                for i in rivals
            ):
                continue
            for rival in sorted(rivals):
                group.discard(rival)
                home[rival] = _own_object(db, rival, at)
                members[home[rival]] = {rival}
                split += 1
    return split


def _clash(a: Card, b: Card, same: set[tuple[int, int]]) -> bool:
    """Мешает ли пара объединить группы: прямое противоречие, разная площадь или два живых объявления одного агентства.

    Без этого две разные квартиры соединило бы третье объявление, похожее на обе.
    """
    if conflict(a, b):
        return True
    twins = a.source == b.source and "removed" not in (a.status, b.status)
    return (twins or not _same_size(a, b)) and (min(a.id, b.id), max(a.id, b.id)) not in same


def _own_object(db: sqlite3.Connection, listing_id: int, at: str) -> int:
    ident = db.execute("INSERT INTO object(created_at) VALUES (?)", (at,)).lastrowid
    assert ident
    db.execute("UPDATE listing SET object_id=? WHERE id=?", (ident, listing_id))
    return ident
