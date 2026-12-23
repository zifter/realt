"""Типизированные контракты: что адаптер источника отдаёт ядру."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

District = Literal["paphos", "limassol"]
Kind = Literal["apartment", "house"]
Vat = Literal["extra", "none", "included"]
Condition = Literal["new", "resale", "under_construction", "off_plan"]
Status = Literal["active", "missing", "removed"]
# Откуда взято значение. Порядок доверия задан в ORIGIN_RANK.
Origin = Literal["structured", "detail", "list", "text", "legacy"]

ORIGIN_RANK: dict[str, int] = {"structured": 4, "detail": 3, "list": 2, "text": 1, "legacy": 0}

# Поле -> проверка значения. Всё, чего здесь нет, адаптер отдать не может.
FIELD_TYPES: dict[str, type | tuple[type, ...]] = {
    "title": str,
    "kind": str,
    "subtype": str,
    "price_eur": int,
    "vat": str,
    "bedrooms": int,
    "bathrooms": int,
    "covered_m2": (int, float),
    "veranda_m2": (int, float),  # крытая веранда: отличает квартиры одного дома
    "plot_m2": (int, float),
    "year_built": int,
    "condition": str,
    "title_deed": bool,
    "furnished": str,
    "pool": str,
    "floor": int,
    "energy": str,
    "district": str,
    "area_raw": str,
    "lat": float,
    "lng": float,
    "map_radius_m": int,
    "street": str,
    "complex": str,
    "sea_m": int,
    "published_at": str,
    "seller": str,
    "photo_url": str,
    "refs": list,
}
ENUMS: dict[str, frozenset[str]] = {
    "kind": frozenset({"apartment", "house"}),
    "vat": frozenset({"extra", "none", "included"}),
    "condition": frozenset({"new", "resale", "under_construction", "off_plan"}),
    "district": frozenset({"paphos", "limassol", "other"}),
    "furnished": frozenset({"full", "partial", "none", "optional"}),
    "pool": frozenset({"private", "shared", "yes", "none"}),
}
# Границы здравого смысла: значение вне границ отбрасывается, а не «исправляется».
RANGES: dict[str, tuple[float, float]] = {
    "price_eur": (10_000, 100_000_000),
    "bedrooms": (0, 20),
    "bathrooms": (0, 20),
    "covered_m2": (12, 3000),
    "veranda_m2": (1, 300),
    "plot_m2": (10, 2_000_000),
    "year_built": (1850, 2040),
    "floor": (-2, 60),
    "lat": (34.4, 35.8),
    "lng": (32.1, 34.7),
    "map_radius_m": (50, 5000),
    "sea_m": (0, 30_000),
}


class Fact(BaseModel):
    """Одно значение поля вместе с исходной строкой и местом, откуда оно взято."""

    model_config = ConfigDict(frozen=True)

    value: Any
    raw: str = Field(max_length=300)
    origin: Origin


class Observation(BaseModel):
    """Что источник показал про одно объявление в один момент."""

    source: str
    key: str = Field(min_length=1, max_length=120)
    url: str
    facts: dict[str, list[Fact]] = Field(default_factory=dict)

    @field_validator("url")
    @classmethod
    def _http_only(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("url must be https")
        return value

    def add(self, field: str, value: Any, raw: object = None, origin: Origin = "list") -> None:
        """Добавить факт. Пустое, чужого типа или неправдоподобное значение молча не принимается."""
        if value is None or value == "" or value == []:
            return
        expected = FIELD_TYPES[field]
        if not isinstance(value, expected) or (isinstance(value, bool) and expected is not bool):
            return
        if field in ENUMS and value not in ENUMS[field]:
            return
        if field in RANGES:
            low, high = RANGES[field]
            if not low <= float(str(value)) <= high:
                return
        text = str(value if raw is None else raw).strip()[:300]
        facts = self.facts.setdefault(field, [])
        if all(f.origin != origin for f in facts):
            facts.append(Fact(value=value, raw=text, origin=origin))

    def get(self, field: str) -> Any:
        facts = self.facts.get(field)
        return max(facts, key=lambda f: ORIGIN_RANK[f.origin]).value if facts else None


class Gone(BaseModel):
    """Источник прямо сказал, что объявления больше нет."""

    reason: Literal["http_404", "http_410", "redirect_to_catalog", "not_exists", "sold", "reserved"]


class Segment(BaseModel):
    """Кусок каталога, который обходится целиком: только полный обход даёт право считать пропажи."""

    model_config = ConfigDict(frozen=True)

    id: str
    district: District | None
    kind: Kind | None = None
    price_min: int
    price_max: int
    every_hours: int = 12


class ListPage(BaseModel):
    observations: list[Observation]
    total: int | None = None
    pages: int | None = None
    cards: int = 0


class SourceMeta(BaseModel):
    """Паспорт источника. Политика доступа видна на сайте, поэтому живёт рядом с кодом."""

    id: str
    name: str
    kind: Literal["portal", "agency", "telegram", "legacy"]
    homepage: str
    public: bool
    # Во многом повторяет другие источники: объект с вероятным двойником не показываем и не считаем второй раз.
    repeats: bool = False
    since: str | None = None  # с какого дня учитываем, если источник добавлен позже остальных
    status: Literal["connected", "closed", "manual"] = "connected"
    policy: str
    checked_on: str
