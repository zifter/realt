from __future__ import annotations

import pytest

from realt import geo
from realt.sources import text


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("€415,000", 415_000),
        ("€429.000", 429_000),
        ("330 000 евро", 330_000),
        ("€1.5m", None),
        ("цена по запросу", None),
    ],
)
def test_euros(raw: str, value: int | None) -> None:
    assert text.euros(raw) == value


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("€300,000 + VAT", "extra"),
        ("No VAT", "none"),
        ("VAT included", "included"),
        ("VAT: Not Applicable", "none"),
        ("VAT not included", "extra"),
        ("not including VAT", "extra"),
        ("No VAT for residents, otherwise plus VAT", None),
        ("near VATA beach", None),
    ],
)
def test_vat(raw: str, value: str | None) -> None:
    hit = text.vat(raw)
    assert (hit.value if hit else None) == value


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("Title deeds available", True),
        ("title deeds: not yet issued", False),
        ("without title deed", False),
        ("Full Title Deeds\nNo VAT", True),
        ("title deeds: no", False),
        ("deed", None),
    ],
)
def test_title_deed(raw: str, value: bool | None) -> None:
    hit = text.title_deed(raw)
    assert (hit.value if hit else None) == value


@pytest.mark.parametrize(
    ("place", "district", "area"),
    [
        ("Agios Athanasios", "limassol", "agios-athanasios"),
        ("Tala", "paphos", "tala"),
        ("Paphos", "paphos", None),
        ("Нет такого места", "paphos", None),
    ],
)
def test_area_by_address(place: str, district: str, area: str | None) -> None:
    hit = geo.resolve(place, district)
    assert (hit.id if hit else None) == area


def test_distance_to_sea_is_plausible() -> None:
    kato, tala = geo.areas()["kato-paphos"].center, geo.areas()["tala"].center
    assert kato and tala
    near, far = geo.closest("coast", *kato), geo.closest("coast", *tala)
    assert near is not None and far is not None
    assert near < 1500 < far < 10_000


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("2+1 Bed Apartment", 2),
        ("3 bedroom house", 3),
        ("Two-bedroom flat", 2),
        ("Studio", 0),
        ("12 beds", None),
    ],
)
def test_bedrooms(raw: str, value: int | None) -> None:
    hit = text.bedrooms(raw)
    assert (hit.value if hit else None) == value
