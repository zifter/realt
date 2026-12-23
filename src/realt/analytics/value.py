"""«Выше или ниже рынка»: сравнение с похожими объявлениями.

Как у оценщика: берём похожие объекты рядом, каждую цену м² приводим к параметрам нашего объекта
и смотрим, где среди них стоит его цена. Поправки (площадь, возраст, состояние, участок, район)
считаются по всей выборке линейной моделью и видны в ответе. Сравниваем полные цены: где НДС сверху, он прибавлен,
иначе 300 000 € «+ НДС» выглядели бы дешевле 340 000 € с налогом внутри. Новостройку без ясной пометки сравниваем так,
как если бы налог ещё добавился, а такие же среди похожих поднимаем до полной цены на измеренную разницу. «Дешевле
похожих» не может держаться на неуказанном НДС. Мало похожих или слишком большой разброс — честный отказ.
Это сравнение цен предложения, а не оценка стоимости и не цена сделки.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Any, NamedTuple

from realt import geo
from realt.analytics.items import Item
from realt.analytics.stats import MIN_N, median, quantile, solve, weighted_quantile
from realt.vat import STANDARD_PCT

MIN_PEERS = 8  # меньше независимых похожих — оценки нет
MAX_PEERS = 24
SIZE_REACH = 0.45  # похожая площадь: от −36 % до +57 %
BED_REACH = 1
PLAUSIBLE_PPM2 = (500.0, 15_000.0)  # вне границ — почти наверняка ошибка в цене или площади
MAX_SPREAD = 0.60  # ширина «обычных» цен относительно середины, при которой сравнение бессмысленно
OUTLIER = 0.55  # отклонение, при котором вероятнее ошибка в данных, чем выгодная цена
MIN_GAP = 0.07  # отличие меньше 7 % — «как у похожих», даже если диапазон узкий
NOISY = (11.0, 16.0)  # обычная ошибка, %: выше первой нет высокой уверенности, выше второй — и средней
STRETCH = (0.18, 0.25)  # сумма поправок: больше первой — не высокая уверенность, больше второй — низкая
BIG_GAP = 0.25  # при таком отличии чаще всего есть причина, которой нет в данных
# Проверка без модели, по самим предложениям района. «Такое же»: столько же спален, площадь не меньше на 10 % и не
# больше на 30 %, вторичка близкого возраста. TWIN_PRICE — «почти за те же деньги».
TWIN_SIZE, TWIN_REACH, TWIN_AGE, TWIN_PRICE = 0.1, 0.3, 7, 1.05
USUAL = (0.2, 0.8)  # обычные цены — середина без пятой части с каждого края
ROOMY = 1.4  # площадь во столько раз больше обычной для своего числа спален: вероятно, с верандами
MAX_REASONS = 8  # предел контракта
UNSAID = "Не сказано ни про НДС, ни новое ли жильё: у новостройки налог добавится к цене."
MIN_CHECK = 20  # меньше проверенных объектов — ошибку не называем
MIN_MODEL = 40  # меньше объектов с площадью — поправки не считаем
SHRINK = 6.0  # сколько объектов нужно району, чтобы его уровень цен учитывался наполовину
SOURCE_SHRINK = 20.0
SOURCE_ODD = 0.10  # цены источника отличаются от похожих сильнее — говорим об этом в пояснении
SIZE_ODD = 0.12  # площадь у источника отличается от остальных сильнее — он иначе её считает
KINDS = {"apartment": "квартир", "house": "домов"}
FACTORS = {
    "size": ("size",),
    "bedrooms": ("beds",),
    "age": ("age", "age_unknown"),
    "condition": ("new_build", "building", "build_unknown", "vat_silent"),
    "plot": ("plot", "plot_unknown"),
    "kind": ("attached", "penthouse"),
}
NAMES = tuple(name for names in FACTORS.values() for name in names)
SHIFTS = (*FACTORS, "vat", "area")


@dataclass(frozen=True)
class Model:
    """Поправки одного типа жилья: логарифм цены м² = уровень района + сумма(признак × коэффициент)."""

    kind: str
    n: int
    year: int
    beta: dict[str, float]
    areas: dict[str, float]
    zones: dict[str, float]
    districts: dict[str, float]
    sources: dict[str, float]  # у кого цены систематически выше или ниже при прочих равных

    def level(self, item: Item) -> float:
        base = self.districts.get(item.district, 0.0)
        zone = self.zones.get(f"{item.district}/{item.zone}", base) if item.zone else base
        return self.areas.get(item.area_id, zone) if item.area_id else zone

    def oddity(self, source: str | None) -> float:
        """Насколько цена м² у источника отличается от остальных при прочих равных, логарифм."""
        others = [effect for name, effect in self.sources.items() if name != source]
        if source not in self.sources or not others:
            return 0.0
        return self.sources[source] - sum(others) / len(others)


def features(item: Item, year: int) -> dict[str, float]:
    """Признаки, которые сдвигают цену м². Неизвестное — отдельный признак, а не догадка."""
    size = item.covered_m2 or 100.0
    age = min(max(year - item.year_built, 0), 45) if item.year_built else None
    if age is None and item.new_build:
        age = 0
    return {
        "size": math.log(size / 100),
        "beds": float(min(item.bedrooms, 6) - 2) if item.bedrooms is not None else 0.0,
        "age": (age or 0) / 10,
        "age_unknown": float(age is None),
        "new_build": float(item.new_build is True),
        "building": float(item.condition in ("under_construction", "off_plan")),
        "build_unknown": float(item.new_build is None),
        "plot": math.log(item.plot_m2 / 300) if item.kind == "house" and item.plot_m2 else 0.0,
        "plot_unknown": float(item.kind == "house" and not item.plot_m2),
        "attached": float(item.attached is True),
        "penthouse": float(item.subtype == "penthouse"),
        "vat_silent": float(item.vat_likely or item.vat_doubtful),
    }


def usable(item: Item) -> bool:
    low, high = PLAUSIBLE_PPM2
    return item.kind in KINDS and item.ppm2 is not None and low <= item.ppm2 <= high


def inflation(items: Iterable[Item]) -> dict[tuple[str, str], float]:
    """Во сколько раз (логарифм) площадь источника больше, чем у других на такое же число спален.

    Сравниваем сами площади, а не цену м²: иначе дешёвое жильё источника выглядело бы ошибкой в площади. Когда
    источник пишет площадь как все, поправка исчезает сама.
    """
    groups: dict[tuple[Any, ...], dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for i in items:
        if i.covered_m2 and i.size_source and i.bedrooms is not None:
            groups[i.kind, i.district, i.bedrooms, i.new_build][i.size_source].append(math.log(i.covered_m2))
    gaps: dict[tuple[str, str], list[float]] = defaultdict(list)
    for key, sources in groups.items():
        for name, sizes in sources.items():
            others = [size for other, values in sources.items() if other != name for size in values]
            if len(others) >= MIN_N:
                usual = median(others) or 0.0
                gaps[key[0], name] += [size - usual for size in sizes]
    found = {k: (median(v) or 0.0) * len(v) / (len(v) + SOURCE_SHRINK) for k, v in gaps.items()}
    return {k: gap for k, gap in found.items() if abs(gap) > SIZE_ODD}


def fit(items: Iterable[Item], kind: str, year: int, rounds: int = 12, ridge: float = 2.0) -> Model | None:
    """Поочерёдно уточняем уровни районов и поправки. Маленький район притягивается к своему поясу."""
    data = [i for i in items if i.kind == kind and usable(i)]
    if len(data) < MIN_MODEL:
        return None
    y = [math.log(i.full_ppm2 or 1) for i in data]
    size = len(NAMES) + 1  # последний столбец — свободный член, он нужен только внутри шага
    x = []
    for item in data:
        row = features(item, year)
        x.append([(k, row[name]) for k, name in enumerate(NAMES) if row[name]] + [(size - 1, 1.0)])
    beta = [0.0] * size
    keep = [1.0] * len(data)
    model = _levels(kind, year, beta, data, y, keep, {})
    for _ in range(rounds):
        level = [model.level(i) + model.sources.get(i.size_source or "", 0.0) for i in data]
        xtx = [[ridge * (a == b < size - 1) for b in range(size)] for a in range(size)]
        xty = [0.0] * size
        for line, target, base, w in zip(x, y, level, keep, strict=True):
            for a, v in line:
                xty[a] += w * v * (target - base)
                for b, other in line:
                    xtx[a][b] += w * v * other
        beta = [*solve(xtx, xty)[:-1], 0.0]
        rest = [t - sum(v * beta[k] for k, v in line) for line, t in zip(x, y, strict=True)]
        model = _levels(kind, year, beta, data, rest, keep, model.sources)
        gaps = [
            abs(r - model.level(i) - model.sources.get(i.size_source or "", 0.0))
            for r, i in zip(rest, data, strict=True)
        ]
        scale = max((quantile(gaps, 0.5) or 0.0) * 1.48, 0.02)
        # Далёкие от модели объекты (ошибки площади, цена за долю) влияют на поправки слабее.
        keep = [1.0 if g <= 2 * scale else 2 * scale / g for g in gaps]
    return model


def _levels(
    kind: str,
    year: int,
    beta: Sequence[float],
    data: Sequence[Item],
    rest: Sequence[float],
    keep: Sequence[float],
    sources: dict[str, float],
) -> Model:
    def pooled(
        keys: Sequence[str | None], values: Sequence[float], parents: Sequence[float], shrink: float
    ) -> dict[str, float]:
        total: dict[str, float] = defaultdict(float)
        weight: dict[str, float] = defaultdict(float)
        base: dict[str, float] = {}
        for key, parent, v, w in zip(keys, parents, values, keep, strict=True):
            if key is not None:
                total[key] += w * (v - parent)
                weight[key] += w
                base[key] = parent
        return {k: base[k] + total[k] / (weight[k] + shrink) for k in total}

    none = [0.0] * len(data)
    clean = [v - sources.get(i.size_source or "", 0.0) for v, i in zip(rest, data, strict=True)]
    districts = pooled([i.district for i in data], clean, none, 0.0)
    by_district = [districts[i.district] for i in data]
    zones = pooled([f"{i.district}/{i.zone}" if i.zone else None for i in data], clean, by_district, SHRINK)
    by_zone = [zones.get(f"{i.district}/{i.zone}", d) for i, d in zip(data, by_district, strict=True)]
    areas = pooled([i.area_id for i in data], clean, by_zone, SHRINK)
    named = dict(zip(NAMES, beta, strict=False))
    model = Model(kind, len(data), year, named, areas, zones, districts, {})
    left = [v - model.level(i) for v, i in zip(rest, data, strict=True)]
    return replace(model, sources=pooled([i.size_source for i in data], left, none, SOURCE_SHRINK))


@dataclass(frozen=True)
class Ready:
    """Объект с заранее посчитанными поправками: сравнение пар сводится к вычитанию."""

    item: Item
    size: float
    age: float
    age_unknown: bool
    shifts: tuple[float, ...]  # по порядку SHIFTS, последний — источник: о нём говорим только словами

    @classmethod
    def of(cls, item: Item, model: Model) -> Ready:
        row = features(item, model.year)
        shifts = {code: sum(model.beta[n] * row[n] for n in names) for code, names in FACTORS.items()}
        # Новостройка дороже вторички отчасти потому, что с неё берут НДС. Налог известен точно: показываем отдельно.
        shifts["vat"] = math.log(item.full_eur / item.price_eur) if item.full_eur and item.price_eur else 0.0
        shifts["condition"] -= shifts["vat"]
        shifts["area"] = model.level(item)
        return cls(
            item,
            math.log(item.covered_m2 or 1),
            row["age"],
            bool(row["age_unknown"]),
            (*(shifts[code] for code in SHIFTS), model.sources.get(item.size_source or "", 0.0)),
        )


@dataclass(frozen=True)
class Peer:
    item: Item
    weight: float
    ppm2: float  # полная цена м², приведённая к параметрам оцениваемого объекта
    shifts: tuple[float, ...]


class Pool:
    """Живые объекты одного снимка, разложенные по районам и поясам."""

    def __init__(self, items: Iterable[Item], year: int) -> None:
        self.shown = {i.id: i for i in items if i.status != "removed" and usable(i)}
        self.sizes = inflation(self.shown.values())
        self.items = [self.trim(i) for i in self.shown.values()]
        self.rooms = usual_sizes(self.items)
        self.models = {kind: fit(self.items, kind, year) for kind in KINDS}
        self.shelves: dict[tuple[str, ...], list[Ready]] = defaultdict(list)
        for item in self.items:
            model = self.models[item.kind or ""]
            if model is None:
                continue
            ready = Ready.of(item, model)
            for _, key in self.places(item):
                self.shelves[key].append(ready)

    def extra(self, item: Item) -> float:
        """Насколько площадь объекта завышена относительно других источников, логарифм."""
        return self.sizes.get((item.kind or "", item.size_source or ""), 0.0)

    def trim(self, item: Item) -> Item:
        """Площадь, приведённая к общему пониманию. Показываем всегда исходную, она остаётся в shown."""
        extra = self.extra(item)
        return (
            replace(item, covered_m2=item.covered_m2 / math.exp(extra)) if extra and item.covered_m2 else item
        )

    def around(self, item: Item) -> list[Item]:
        """Что продают в том же районе из того же: квартиры с квартирами, новое с новым."""
        shelf = self.shelves.get(("area", item.kind or "", item.district, item.area_id or ""), ())
        return [r.item for r in shelf if r.item.id != item.id and r.item.new_build == item.new_build]

    def roomy(self, item: Item) -> bool:
        """Площадь слишком велика для своего числа спален: на отложенных объектах ошибка у таких в полтора-два раза больше."""
        usual = self.rooms.get(rooms_key(item))
        return usual is not None and (item.covered_m2 or 0) >= ROOMY * usual

    @staticmethod
    def places(item: Item) -> list[tuple[str, tuple[str, ...]]]:
        kind, district = item.kind or "", item.district
        found: list[tuple[str, tuple[str, ...]]] = []
        if item.area_id:
            found.append(("area", ("area", kind, district, item.area_id)))
        if item.zone:
            found.append(("zone", ("zone", kind, district, item.zone)))
        return found

    def similar(self, item: Item, model: Model) -> tuple[str, list[Peer]]:
        """Сначала тот же район, если похожих мало — тот же пояс. Весь округ слишком разный: лучше отказ."""
        mine = Ready.of(item, model)
        level, peers = "area", []
        for place, key in self.places(item):
            level = place
            peers = _distinct(p for other in self.shelves[key] if (p := _peer(mine, other)))
            if len(peers) >= MIN_PEERS:
                break
        return level, sorted(peers, key=lambda p: (-p.weight, p.item.id))[:MAX_PEERS]


def rooms_key(item: Item) -> tuple[str | None, int | None]:
    return item.kind, None if item.bedrooms is None else min(item.bedrooms, 5)


def usual_sizes(items: Iterable[Item]) -> dict[tuple[str | None, int | None], float]:
    """Обычная площадь квартиры или дома с таким числом спален."""
    groups: dict[tuple[str | None, int | None], list[float]] = defaultdict(list)
    for item in items:
        if item.covered_m2 and item.bedrooms is not None:
            groups[rooms_key(item)].append(item.covered_m2)
    return {key: median(sizes) or 0.0 for key, sizes in groups.items() if len(sizes) >= MIN_CHECK}


def same_offer(a: Item, b: Item) -> bool:
    """Вероятно, то же жильё или соседняя квартира того же проекта: сравнение с ней ничего не добавляет."""
    if not (a.price_eur and b.price_eur and a.covered_m2 and b.covered_m2):
        return False
    # Один продавец пишет «+ НДС», другой ничего или сумму с налогом: равенства любой из двух цен достаточно.
    prices = ((a.price_eur, b.price_eur), (a.full_eur or 0, b.full_eur or 0))
    return (
        a.area_id == b.area_id
        and a.bedrooms == b.bedrooms
        and any(abs(x - y) <= 0.01 * x for x, y in prices)
        and abs(a.covered_m2 - b.covered_m2) <= 0.02 * a.covered_m2
    )


def other_walls(a: Item, b: Item) -> bool:
    """Половина дома и отдельный дом — разный товар. Где вид дома не назван, не судим."""
    return None not in (a.attached, b.attached) and a.attached != b.attached


def _peer(mine: Ready, other: Ready) -> Peer | None:
    """Похожий ли это объект и насколько. Вес падает с каждым отличием."""
    a, b = mine.item, other.item
    gap = abs(other.size - mine.size)
    if gap > SIZE_REACH or a.id == b.id:
        return None
    if a.bedrooms is not None and b.bedrooms is not None and abs(a.bedrooms - b.bedrooms) > BED_REACH:
        return None
    if other_walls(a, b) or same_offer(a, b):
        return None
    far = 1.2 * gap / SIZE_REACH + 0.6 * abs(mine.age - other.age)
    far += 0.4 * (a.bedrooms != b.bedrooms) + 0.3 * (mine.age_unknown != other.age_unknown)
    far += 0.5 * (bool(a.attached) != bool(b.attached))
    far += 1.0 * (a.new_build != b.new_build) + 0.2 * (a.vat != b.vat) + 1.0 * (a.area_id != b.area_id)
    shifts = tuple(x - y for x, y in zip(mine.shifts, other.shifts, strict=True))
    return Peer(b, math.exp(-far), (b.full_ppm2 or 0) * math.exp(sum(shifts)), shifts)


def _distinct(peers: Iterable[Peer]) -> list[Peer]:
    """Десять одинаковых квартир одного проекта — одно мнение о цене, а не десять."""
    kept: dict[tuple[Any, ...], Peer] = {}
    for peer in sorted(peers, key=lambda p: p.item.id):
        kept.setdefault(offer_key(peer.item), peer)
    return list(kept.values())


def offer_key(i: Item) -> tuple[Any, ...]:
    return i.area_id, i.bedrooms, round((i.covered_m2 or 0) / 3), round((i.price_eur or 0) / 5000)


def likely_ppm2(item: Item) -> float:
    """Полная цена м². Новостройка молчит о налоге или пишет «включён» — считаем, что он добавится: так и есть."""
    if (item.vat_likely or item.vat_doubtful) and item.ppm2:
        return item.ppm2 * (100 + STANDARD_PCT) / 100
    return item.full_ppm2 or 0.0


class Twins(NamedTuple):
    """Такое же или просторнее в том же районе, сравнение без поправок."""

    same: int  # сколько стоят почти столько же или меньше
    all: int

    @property
    def usual(self) -> bool:
        """Обычная ли это цена. Граница та же, что у модели: ниже обычного — значит, дешевле четырёх пятых."""
        return self.same > 0 and self.same >= USUAL[0] * self.all


def twins(item: Item, around: Iterable[Item]) -> Twins:
    """Модель сравнивает с поправками и может назвать выгодной цену, по которой в районе продают ещё несколько таких
    же квартир. Поэтому смотрим и на сами предложения."""
    mine, size = likely_ppm2(item), item.covered_m2
    if not mine or not size:
        return Twins(0, 0)
    # Одинаковые квартиры одного проекта — одно предложение, а свои двойники сами себе не конкуренты.
    # «Вилла» не доказывает, что дом отдельный, поэтому её сверяем и с половинами домов.
    offers = {
        offer_key(i): i
        for i in sorted(around, key=lambda i: -i.id)
        if "villa" in (i.subtype, item.subtype) or not other_walls(i, item)
    }
    offers.pop(offer_key(item), None)
    alike = same = 0
    for other in offers.values():
        ratio = (other.covered_m2 or 0) / size
        # Дом новее — не хуже, а вот заметно старше — уже не такой же.
        older = (item.year_built or 0) - (other.year_built or 9999) if not item.new_build else 0
        if other.bedrooms != item.bedrooms or not 1 - TWIN_SIZE <= ratio <= 1 + TWIN_REACH:
            continue
        if older > TWIN_AGE:
            continue
        alike += 1
        # Близкую площадь сверяем по цене м², заметно большую — по цене целиком.
        same += likely_ppm2(other) * (ratio if ratio > 1 + TWIN_SIZE else 1) <= mine * TWIN_PRICE
    return Twins(same, alike)


def half_elsewhere(item: Item, around: Iterable[Item]) -> bool:
    """Дом назван отдельным, а такой же рядом — половиной: сравнивали, возможно, не с тем."""
    size = item.covered_m2
    if item.attached is not False or not size:
        return False
    return any(
        i.attached
        and i.bedrooms == item.bedrooms
        and abs((i.covered_m2 or 0) / size - 1) <= 0.01
        and abs((i.price_eur or 0) / (item.price_eur or 1) - 1) <= 0.1
        for i in around
    )


def refuse(code: str, text: str, warnings: Sequence[str] = (), n: int = 0) -> dict[str, Any]:
    return {
        "verdict": "insufficient", "confidence": None, "diff_pct": None, "expected_eur": None,
        "range_eur": None, "n": n, "level": None, "peers": [], "factors": [], "reasons": [text],
        "warnings": list(warnings), "refusal": code, "expected_full_eur": None, "range_full_eur": None,
        "twins": None,
    }  # fmt: skip


def warnings_for(item: Item) -> list[str]:
    found = []
    if item.vat is None:
        found.append("vat_unknown")
    elif item.vat == "extra":
        found.append("vat_extra")
    if item.covered_m2 is None:
        found.append("size_missing")
    elif item.area_conflict:
        found.append("size_ambiguous")
    if item.named_areas:
        found.append("area_ambiguous")
    if item.lat is None or item.lng is None:
        found.append("approx_location")
    return found


class Noise(NamedTuple):
    """Как сравнение обычно ошибается на таком жилье, в процентах. См. noise_by()."""

    error: float  # половина ошибок не больше
    shift: float = 0.0  # обычный сдвиг: плюс — ожидаемая цена завышена
    spread: float = 0.0  # половина ошибок вокруг сдвига не больше


def value(item: Item, pool: Pool, noise: Noise | None = None) -> dict[str, Any]:
    """Оценка одного объекта по контракту Valuation. Объекты закрытых источников участвуют, но не показываются.

    Когда неясно, добавится ли НДС, «дешевле похожих» должно быть верно в обоих случаях. Новостройку сразу сравниваем
    с налогом: так почти всегда и есть, а без него она только дешевле. Если не сказано и новое ли это жильё, смотрим
    на оба прочтения и берём осторожное. Саму цену не меняем.
    """
    if not item.vat_open:
        return _judge(item, item, pool, noise)
    taxed = replace(item, vat="extra")  # налог сверху бывает только у нового жилья: new_build следует отсюда
    if item.new_build:
        return _judge(taxed, item, pool, noise)
    plain = _judge(item, item, pool, noise)
    if plain["verdict"] == "insufficient":
        return plain
    if plain["verdict"] != "below":
        return _noted(plain, UNSAID)
    careful = _judge(taxed, item, pool, noise)
    if careful["verdict"] != "below":
        return _noted(careful, f"{UNSAID} Сравнили и так: ниже похожих цена уже не выходит.")
    if careful["diff_pct"] <= plain["diff_pct"]:
        return _noted(plain, f"{UNSAID} Проверили и такой случай: цена всё равно ниже похожих.")
    return _noted(careful, f"{UNSAID} Сравнили осторожно, как новостройку: цена всё равно ниже похожих.")


def _noted(result: dict[str, Any], note: str) -> dict[str, Any]:
    return result | {"reasons": [*result["reasons"][: MAX_REASONS - 1], note]}


def _judge(item: Item, said: Item, pool: Pool, noise: Noise | None) -> dict[str, Any]:
    """Одно прочтение цены. said — объект как в объявлении: от item он отличается только налогом."""
    warnings = warnings_for(said)
    assumed = item.vat != said.vat
    if not item.price_eur:
        return refuse("no_price", "В объявлении нет цены.", warnings)
    if not item.covered_m2 or item.kind not in KINDS:
        what = "площади" if not item.covered_m2 else "типа жилья"
        return refuse("no_size", f"В объявлении нет {what}, поэтому цену м² сравнить нельзя.", warnings)
    if item.area_id is None:
        return refuse(
            "no_area", "Район не указан: цены в округе слишком разные, чтобы сравнивать без него.", warnings
        )
    if not usable(item):
        text = f"Цена м² выходит {money(item.ppm2)}: похоже на ошибку в цене или площади."
        return refuse("outlier", text, [*warnings, "outlier"])
    model = pool.models.get(item.kind)
    if model is None:
        return refuse("few_peers", "Объявлений с известной площадью пока слишком мало.", warnings)
    extra = pool.extra(item)
    if extra and "size_ambiguous" not in warnings:
        warnings.append("size_ambiguous")
    item = pool.trim(item)
    level, peers = pool.similar(item, model)
    if len(peers) < MIN_PEERS:
        text = f"Похожих объявлений в этом и похожих районах {len(peers)}, а нужно хотя бы {MIN_PEERS}."
        return refuse("few_peers", text, warnings, len(peers))
    pairs = [(p.ppm2, p.weight) for p in peers]
    middle = weighted_quantile(pairs, 0.5)
    low, high = (weighted_quantile(pairs, edge) for edge in USUAL)
    width = (high - low) / middle
    if width > MAX_SPREAD:
        text = f"Цены похожих слишком разные: м² от {money(low)} до {money(high)}."
        return refuse("wide_spread", text, warnings, len(peers))
    mine = item.full_ppm2 or 0
    diff = mine / middle - 1
    if abs(diff) > OUTLIER:
        text = f"Цена м² отличается от похожих на {abs(round(diff * 100))} %: вероятнее ошибка в данных, чем такая цена."
        return refuse("outlier", text, [*warnings, "outlier"], len(peers))
    floor, ceiling = gates(noise)

    def side(price: float) -> str:
        away = price / middle - 1
        if away < floor and price < low:
            return "below"
        return "above" if away > ceiling and price > high else "near"

    verdict = side(mine)
    taxless = side(item.ppm2 or 0)  # вывод, если налог уже внутри цены из объявления
    total = sum(p.weight for p in peers)
    factors = [
        {"code": code, "pct": round((math.exp(shift) - 1) * 100, 1)}
        for k, code in enumerate(SHIFTS)
        if abs(shift := sum(p.weight * p.shifts[k] for p in peers) / total) >= 0.01
    ]
    sure = confidence(said, level, peers, width, noise)
    if sure == "high" and abs(diff) > BIG_GAP:
        sure = "medium"
    found = Twins(0, 0)
    doubts: list[str] = []
    around = pool.around(item) if "below" in (verdict, taxless) else []
    if assumed and taxless == "below" and twins(replace(item, vat="none"), around).usual:
        taxless = "near"  # и с налогом внутри рядом столько же просят за такое же
    if verdict == "below":
        found = twins(item, around)
        if found.usual:
            verdict = "near"
            warnings.append("usual_price")
            sure = "medium" if sure == "high" else sure  # два способа сравнить разошлись
        if half_elsewhere(item, around):
            doubts.append(
                "Такой же дом рядом назван половиной дома. Если и здесь половина, сравнение неточное."
            )
        if item.new_build is False and item.year_built is None:
            doubts.append("Год постройки не указан: жильё может быть дешевле просто из-за возраста.")
    if pool.roomy(item):
        warnings.append("size_large")
        doubts.append(
            "Для такого числа спален площадь необычно большая: возможно, она вместе с верандами. Тогда цена м² на "
            "деле выше."
        )
    if other := other_area(item, verdict, pool, noise):
        doubts.append(
            f"В заголовке назван другой район, «{other}»: с ним вывод другой, поэтому сравнение неточное."
        )
    if doubts or (assumed and verdict == "above" != taxless):
        sure = "low"
    size = item.covered_m2 or 0.0
    # Сравнивали полные цены. expected_eur и range_eur по контракту — в тех же условиях, что price_eur. Если налог
    # прибавили только для сравнения, полной цены у объекта нет, и ожидаемую рядом с ней ставить не с чем.
    tax = math.exp(Ready.of(item, model).shifts[SHIFTS.index("vat")])
    shown = [pool.shown[p.item.id] for p in peers if p.item.public][:8]
    result = {
        "verdict": verdict,
        "confidence": sure,
        "diff_pct": round(diff * 100, 1),
        "expected_eur": _round(middle * size / tax),
        "range_eur": [_round(low * size / tax), _round(high * size / tax)],
        "expected_full_eur": None if assumed else _round(middle * size),
        "range_full_eur": None if assumed else [_round(low * size), _round(high * size)],
        "n": len(peers),
        "level": level,
        "peers": [
            {
                "id": i.id, "price_eur": i.price_eur, "ppm2": round(i.ppm2 or 0), "bedrooms": i.bedrooms,
                "covered_m2": i.covered_m2, "year_built": i.year_built, "area_id": i.area_id,
                "vat": i.vat, "full_eur": i.full_eur, "full_ppm2": round(i.full_ppm2 or 0),
                "vat_likely": i.vat_likely,
            }
            for i in shown
        ],
        "factors": sorted(factors, key=lambda f: -abs(float(str(f["pct"])))),
        "reasons": [],
        "warnings": warnings,
        "refusal": None,
        "twins": {"same": found.same, "all": found.all} if found.all else None,
    }  # fmt: skip
    result["reasons"] = explain(
        said, result, peers, noise, extra, model.oddity(item.size_source), found, doubts, taxless
    )
    return result


def other_area(item: Item, verdict: str, pool: Pool, noise: Noise | None) -> str | None:
    """Район из заголовка, по сравнению с которым вывод другой. «Колони, Героскипу» — это Колони, и там дешевле."""
    for ident in item.named_areas:
        area = geo.areas()[ident]
        there = replace(item, area_id=ident, zone=area.zone, named_areas=())
        if _judge(there, there, pool, noise)["verdict"] != verdict:
            return area.name
    return None


def gates(noise: Noise | None) -> tuple[float, float]:
    """Границы отличия, за которыми цена «ниже» и «выше».

    Мы собираем только часть рынка по цене. Если почти все похожие дороже нашего диапазона, любой объект из него
    выглядит дешёвым. Поэтому отличие считаем от обычного сдвига, а не от нуля.
    """
    if noise is None:
        return -MIN_GAP, MIN_GAP
    usual = 1 / (1 + noise.shift / 100) - 1
    return min(-MIN_GAP, usual - noise.spread / 100), max(MIN_GAP, usual + noise.spread / 100)


def confidence(
    item: Item, level: str, peers: Sequence[Peer], width: float, noise: Noise | None = None
) -> str:
    """Сколько похожих, насколько они близки, полны ли данные объекта и как часто ошибаемся на таком жилье."""
    gaps = (item.year_built is None and not item.new_build) + (item.new_build is None) + item.area_conflict
    effort = stretch(peers)
    error = noise.error if noise else 0
    if error > NOISY[1] or effort > STRETCH[1] or unlike(item, peers) or item.vat_doubtful:
        return "low"
    close = level == "area" and len(peers) >= 12 and width <= 0.30 and effort <= STRETCH[0]
    if close and not gaps and error <= NOISY[0]:
        return "high"
    return "medium" if len(peers) >= 10 and width <= 0.42 and gaps <= 1 else "low"


def stretch(peers: Sequence[Peer]) -> float:
    """Сколько поправок в сумме понадобилось, чтобы сравнить: у оценщиков большие поправки — слабый аналог.

    Налог не считаем: это точная арифметика, а не непохожесть.
    """
    total, tax = sum(p.weight for p in peers), SHIFTS.index("vat")
    return sum(p.weight * (sum(map(abs, p.shifts)) - abs(p.shifts[tax])) for p in peers) / total


def unlike(item: Item, peers: Sequence[Peer]) -> bool:
    """Вторичку сравнили в основном с новостройками или наоборот."""
    if item.new_build is None:
        return False
    total = sum(p.weight for p in peers)
    return sum(p.weight for p in peers if p.item.new_build == (not item.new_build)) > total / 2


def explain(
    item: Item,
    result: dict[str, Any],
    peers: Sequence[Peer],
    noise: Noise | None,
    extra: float,
    offset: float,
    found: Twins = Twins(0, 0),  # noqa: B008
    doubts: Sequence[str] = (),
    taxless: str = "near",
) -> list[str]:
    names = geo.areas()
    where = {
        "area": f"в районе «{names[item.area_id].name}»" if item.area_id in names else "в том же районе",
        "zone": "в похожих районах округа",
    }[result["level"]]
    low, high = result["range_full_eur"] or result["range_eur"]
    price = item.full_eur or 0
    tax = " с НДС" if item.vat == "extra" else "" if result["range_full_eur"] else " без НДС"
    lines = [
        f"Сравнили с {result['n']} похожими объявлениями {KINDS[item.kind or 'apartment']} {where}.",
        f"С поправкой на отличия за такое жильё обычно просят от {money(low)} до {money(high)}{tax}, здесь {money(price)}.",
    ]
    diff = result["diff_pct"]
    if found.usual:
        lines.append(
            f"Это на {abs(round(diff))} % ниже середины похожих. Но почти за те же деньги рядом продают такое же или "
            f"просторнее: {found.same} из {found.all}. Значит, цена обычная, а не выгодная."
        )
    elif result["verdict"] == "near":
        inside = low <= price <= high
        lines.append(
            "Цена в обычном диапазоне похожих."
            if inside
            else "Цена немного за пределами диапазона, но отличие не больше обычной ошибки сравнения."
        )
    else:
        side = "ниже" if diff < 0 else "выше"
        lines.append(f"Это на {abs(round(diff))} % {side} середины похожих.")
        if abs(diff) > BIG_GAP * 100:
            lines.append("Отличие большое: проверьте площадь, состояние и условия, причина может быть в них.")
    if found.all and not found.usual:
        cheap = f"столько же или меньше стоят {found.same} из" if found.same else "дешевле нет ни одного из"
        lines.append(f"Без поправок: {cheap} {found.all} таких же или более просторных в районе.")
    lines += doubts
    if about := vat_line(
        item, result["verdict"], taxless, sum(p.item.vat == "extra" for p in peers), len(peers)
    ):
        lines.append(about)
    if item.year_built is None and not item.new_build and not any(d.startswith("Год") for d in doubts):
        lines.append("Год постройки не указан, поправка на возраст неточная.")
    if unlike(item, peers):
        what = ("новостройка", "вторичное жильё") if item.new_build else ("вторичное жильё", "новостройки")
        lines.append(f"Это {what[0]}, а среди похожих в основном {what[1]}: сравнение неточное.")
    if noise is not None and noise.error > NOISY[0]:
        lines.append(f"Для такого жилья сравнение обычно ошибается примерно на {round(noise.error)} %.")
    if noise is not None and noise.shift > MIN_GAP * 100:
        lines.append(
            f"Ожидаемая цена здесь обычно завышена примерно на {round(noise.shift)} %: похожие часто дороже "
            "нашего диапазона. Вывод это учитывает."
        )
    if extra:
        side = "больше" if extra > 0 else "меньше"
        why = ": вероятно, она с верандами" if extra > 0 else ""
        lines.append(
            f"Площадь у этого источника обычно на {round(abs(math.expm1(extra)) * 100)} % {side}, чем у других на такое же "
            f"число спален{why}. Для сравнения мы привели её к общей."
        )
    if abs(offset) > SOURCE_ODD:
        side = "выше" if offset > 0 else "ниже"
        lines.append(
            f"Цены у этого источника обычно на {round(abs(math.expm1(offset)) * 100)} % {side} похожих, причина неизвестна. "
            "Вывод сделан с поправкой на это."
        )
    if item.area_conflict:
        lines.append("Источники называют разную площадь: возможно, где-то указана общая, а не крытая.")
    return lines[:MAX_REASONS]


def vat_line(item: Item, verdict: str, taxless: str, taxed: int, n: int) -> str | None:
    """Что с налогом в этом сравнении. taxless — вывод, если НДС уже в цене; taxed — у скольких из n похожих он сверху."""
    if item.vat == "extra":
        return f"Сравнили полные цены: здесь и у {taxed} из {n} похожих НДС сверху, мы прибавили {STANDARD_PCT} %."
    if item.vat_likely:
        start = "НДС не указан, а жильё новое: налог, скорее всего, добавится. Поэтому и цены похожих взяли до налога."
        return start + {
            ("below", "below"): " Если он уже в цене, объект ещё дешевле.",
            ("near", "below"): " Дешевле похожих цена будет, только если НДС уже внутри: спросите продавца.",
            ("above", "near"): " Если он уже внутри, цена обычная.",
        }.get((verdict, taxless), " Если он уже внутри, вывод тот же.")
    if item.vat_doubtful:
        return (
            "Сказано, что НДС включён, но у новостроек эта пометка часто ошибочна. Сравнили так, как будто налог ещё "
            "добавится. Если он правда внутри, объект дешевле, чем здесь показано."
        )
    if item.vat_open:
        return None  # ни про НДС, ни новое ли жильё: об этом скажет value(), там видны оба прочтения
    return f"У {taxed} из {n} похожих НДС сверху: их цены взяли с налогом." if taxed else None


def _round(amount: float) -> int:
    return int(round(amount / 1000) * 1000)


def money(amount: float | None) -> str:
    """365 000 € — как на сайте и в карточках: узкий пробел между тысячами, знак в конце."""
    return f"{round(amount or 0):,}".replace(",", "\u202f") + "\u00a0€"


class Miss(NamedTuple):
    """Промах на отложенном объекте: прогноз цены относительно объявленной. Отказ от оценки — error None."""

    item: Item
    error: float | None
    confidence: str | None


def value_all(
    items: Sequence[Item], year: int, misses: Iterable[Miss] | None = None
) -> dict[int, dict[str, Any]]:
    """Оценки всех живых объектов. Похожие — только живые: снятые цены могли устареть."""
    pool = Pool(items, year)
    noise = noise_by(holdout(items, year) if misses is None else misses)

    def usual(item: Item) -> Noise | None:
        found = noise.get((item.district, item.kind))
        # Сдвиг измерен внутри целевого диапазона цен и вне его не действует.
        return found if found is None or item.in_range else Noise(found.error, 0.0, found.error)

    return {i.id: value(i, pool, usual(i)) for i in items if i.status != "removed"}


def fold(item: Item, folds: int) -> int:
    """Стабильное деление на части: не зависит от порядка и запуска."""
    return (abs(item.id) * 2654435761 % 2**32) % folds


def holdout(items: Sequence[Item], year: int, folds: int = 5) -> list[Miss]:
    """Проверка на отложенных: каждый объект целевого диапазона оценён без него в модели и в похожих."""
    pool = [i for i in items if i.status != "removed" and i.price_eur]
    result = []
    for part in range(folds):
        seen = Pool((i for i in pool if fold(i, folds) != part), year)
        for item in (i for i in pool if i.in_range and fold(i, folds) == part):
            answer = value(item, seen)
            if answer["expected_eur"] and item.price_eur:
                result.append(Miss(item, answer["expected_eur"] / item.price_eur - 1, answer["confidence"]))
            elif answer["refusal"] == "outlier" and answer["n"]:
                # Отказ «выброс» зависит от самой цены: в честной ошибке он остаётся как промах.
                result.append(Miss(item, OUTLIER, None))
            else:
                result.append(Miss(item, None, None))
    return result


def noise_by(misses: Iterable[Miss]) -> dict[tuple[str, str | None], Noise]:
    """Обычные ошибки отдельно по округу и типу жилья."""
    groups: dict[tuple[str, str | None], list[float]] = defaultdict(list)
    for item, error, _ in misses:
        if error is not None:
            groups[item.district, item.kind].append(error)
    result = {}
    for key, errors in groups.items():
        if len(errors) >= MIN_CHECK:
            shift = median(errors) or 0.0
            around = median([abs((1 + e) / (1 + shift) - 1) for e in errors]) or 0.0
            result[key] = Noise((median([abs(e) for e in errors]) or 0.0) * 100, shift * 100, around * 100)
    return result


def check(misses: Sequence[Miss]) -> list[dict[str, Any]]:
    """Ошибка оценки для страницы методики: ModelCheckRow контракта."""
    result = []
    for district in (None, "paphos", "limassol"):
        for kind in (None, *KINDS):
            part = [m for m in misses if district in (None, m.item.district) and kind in (None, m.item.kind)]
            errors = [abs(m.error) * 100 for m in part if m.error is not None]
            enough = len(errors) >= MIN_CHECK
            result.append({
                "district": district, "kind": kind, "n": len(errors),
                "median_ape": round(quantile(errors, 0.5) or 0, 1) if enough else None,
                "p80_ape": round(quantile(errors, 0.8) or 0, 1) if enough else None,
                "refused_share": round(1 - len(errors) / len(part), 3) if part else None,
            })  # fmt: skip
    return result
