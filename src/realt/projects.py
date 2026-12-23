"""Какие объявления продают один и тот же проект (комплекс). Чистая функция, координаты не участвуют.

Агентства не пишут название комплекса, но продают одни и те же квартиры по одному прайсу. Связь строится так:
1. подача — объявления одного продавца в одном районе с соседними номерами: агентство заводит комплекс целиком;
2. две подачи разных продавцов (или одного на двух сайтах) — один проект, если в них совпали одинаковые квартиры: две любые или одна,
   но с той же площадью и редкая: с некруглой ценой или больше почти ни у кого в районе. Одна только круглая
   цена (250 000 €) ничего не доказывает.

Проект не то же самое, что объект: в нём много разных квартир. Общими для него бывают место, год и состояние,
но не цена и не площадь.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from functools import cache
from itertools import combinations

from realt.sources.registry import all_meta

STEP = 3  # номера объявлений одной подачи отстоят не больше чем на столько
YEARS = 1  # у разных агентств год сдачи одного проекта расходится на год
SAME_M2 = 0.6  # площадь округляют до целого
RARE = 3  # квартира не больше чем у стольких подач района — примета и с круглой ценой
CROWD = 6  # у большего числа подач это типовая цена, а не примета
LARGE = 45  # больше объявлений в проекте не бывает: дальше цепочка совпадений склеивает разные стройки
COMMON = frozenset(
    {"buy", "cyprus", "the"}
)  # по этим словам агентство не узнать: Cyprus Domus и Cyprus Homes — разные


Flat = tuple[str, int, int]  # вид, спальни, цена
Flats = dict[Flat, float | None]  # с площадью


@dataclass(frozen=True)
class Unit:
    """Объявление глазами связи проектов."""

    id: int
    source: str
    key: str
    seller: str
    area: str | None
    kind: str | None
    bedrooms: int | None
    price: int | None
    size: float | None
    year: int | None


def seller(source: str, name: str | None) -> str:
    """Кто продаёт. Агентство на доске и на своём сайте — один продавец, его офисы — тоже."""
    if not name:
        return source
    words = re.findall(r"\w+", name.lower())
    known = _agencies(tuple((m.id, m.name) for m in all_meta() if m.kind == "agency"))
    return next((ident for start, ident in known if tuple(words[: len(start)]) == start), " ".join(words))


@cache
def _agencies(names: tuple[tuple[str, str], ...]) -> list[tuple[tuple[str, ...], str]]:
    """Начало названия до первого отличительного слова: («cyprus», «domus»), («vivo»,)."""
    found = []
    for ident, name in names:
        words = re.findall(r"\w+", name.lower())
        own = next((i for i, word in enumerate(words) if word not in COMMON), len(words) - 1)
        found.append((tuple(words[: own + 1]), ident))
    return sorted(found, key=lambda x: (-len(x[0]), x))


def batches(units: Iterable[Unit]) -> list[list[Unit]]:
    """Подачи: соседние номера одного продавца в одном районе с одним годом сдачи."""
    rows: dict[tuple[str, str, str | None, str | None], list[Unit]] = defaultdict(list)
    found = []
    for unit in units:
        if unit.key.isdigit():
            rows[unit.source, unit.seller, unit.area, unit.kind].append(unit)
        else:
            found.append([unit])
    for row in rows.values():
        row.sort(key=lambda u: (int(u.key), u.id))
        batch: list[Unit] = []
        for unit in row:
            near = batch and int(unit.key) - int(batch[-1].key) <= STEP
            if not near or not _same_year({u.year for u in batch}, {unit.year}):
                batch = []
                found.append(batch)
            batch.append(unit)
    return found


def link(units: Iterable[Unit]) -> dict[int, int]:
    """Объявление -> номер проекта (наименьший id в нём). Без пары объявление само себе проект."""
    groups = batches(units)
    flats = [_flats(g) for g in groups]
    holders: dict[tuple[str | None, str, int, int], set[int]] = defaultdict(set)
    for index, group in enumerate(groups):
        for flat in flats[index]:
            holders[group[0].area, *flat].add(index)
    pairs = {
        pair
        for found in holders.values()
        if len(found) <= CROWD
        for pair in combinations(sorted(found), 2)
        if _origin(groups[pair[0]]) != _origin(groups[pair[1]])
    }
    rare: dict[str | None, set[Flat]] = defaultdict(set)
    for (area, kind, bedrooms, price), found in holders.items():
        if len(found) <= RARE:
            rare[area].add((kind, bedrooms, price))
    parent, size = list(range(len(groups))), [len(g) for g in groups]
    years = [{u.year for u in g} for g in groups]

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a, b in sorted(pairs, key=lambda p: (-len(flats[p[0]].keys() & flats[p[1]].keys()), p)):
        x, y = root(a), root(b)
        if x == y or size[x] + size[y] > LARGE or not _same_year(years[x], years[y]):
            continue
        if proven(flats[a], flats[b], rare[groups[a][0].area]):
            parent[y] = x
            size[x] += size[y]
            years[x] |= years[y]
    members: dict[int, list[int]] = defaultdict(list)
    for index, group in enumerate(groups):
        members[root(index)] += [u.id for u in group]
    return {ident: min(ids) for ids in members.values() for ident in ids}


def proven(a: Flats, b: Flats, rare: Collection[Flat]) -> bool:
    """Хватает ли общих квартир, чтобы считать подачи одним проектом."""
    alike = [f for f in a.keys() & b.keys() if _comparable(a[f], b[f])]
    exact = [f for f in alike if a[f] and b[f] and abs((a[f] or 0) - (b[f] or 0)) <= SAME_M2]
    if len(alike) >= 2:
        return bool(exact) or any(price % 5000 for _, _, price in alike)
    return any(flat[2] % 5000 or flat in rare for flat in exact)


def _origin(group: list[Unit]) -> tuple[str, str]:
    """Одно агентство на своём сайте и на доске — две подачи одного проекта; дважды на одной доске — разные."""
    return group[0].source, group[0].seller


def _comparable(a: float | None, b: float | None) -> bool:
    """Одни пишут площадь без веранд, другие вместе с ними: разница в полтора раза возможна, вдвое — нет."""
    return not (a and b) or max(a, b) / min(a, b) <= 1.6


def _flats(group: list[Unit]) -> Flats:
    return {
        (u.kind or "", u.bedrooms, u.price): u.size
        for u in group
        if u.price and u.bedrooms is not None and u.area
    }


def _same_year(a: set[int | None], b: set[int | None]) -> bool:
    known = (a | b) - {None}
    return not known or max(y for y in known if y) - min(y for y in known if y) <= YEARS
