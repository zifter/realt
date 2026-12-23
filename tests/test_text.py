from __future__ import annotations

from datetime import date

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


TODAY = date(2026, 5, 10)


@pytest.mark.parametrize(
    ("phrase", "year", "state"),
    [
        ("Status: Off plan Completion date: Q1 2028", 2028, "off_plan"),
        ("Completion date: March 2028", 2028, "under_construction"),
        ("Brand-new home, currently under construction, completion in 2027", 2027, "under_construction"),
        ("Brand new penthouse. Completion is approximately July 2028", 2028, "under_construction"),
        ("Key ready in style, delivery December 2026", 2026, "under_construction"),
        ("Completion date: September 2024. Brand new", 2024, "new"),
        ("Completion date: 02.2026, key ready", 2026, "new"),
        ("Completion in 2026", 2026, None),  # месяц не назван: может быть и готово
        ("Delivery: 18 months from signing", None, "under_construction"),
        ("Status: Starting soon. End of 2028", None, "off_plan"),
        ("Available under pre-sale terms, a brand-new home", None, "off_plan"),
        ("Completed and renovated in 2025, key ready", None, "new"),
        ("Near the new mall, completion in 2028", None, None),
        ("Strong rental and resale potential, brand-new", None, "new"),
        ("Delivered 6 months ago", None, None),
        ("The complex has 2028 sq.m of gardens", None, None),
    ],
)
def test_completion_and_condition(phrase: str, year: int | None, state: str | None) -> None:
    due = text.completion(phrase, TODAY)
    hit = text.condition(phrase, due=due)
    assert (due.year if due else None, hit.value if hit else None) == (year, state)


@pytest.mark.parametrize(
    ("body", "beds"),
    [
        ("This contemporary third-floor studio apartment combines design and comfort", 0),
        ("The project offers studio apartments and penthouses", None),
        ("A studio apartment and a 2 bedroom flat in one title", None),
    ],
)
def test_studio_in_description(body: str, beds: int | None) -> None:
    hit = text.studio(body)
    assert (hit.value if hit else None) == beds


@pytest.mark.parametrize(
    ("body", "floor", "veranda"),
    [
        ("Located on the 3rd floor. Covered veranda 17,40 sq.m. Uncovered veranda 4,32 sq.m.", 3, 17.4),
        ("This first-floor apartment offers 57 m² and a 15.61 m² covered veranda", 1, 15.61),
        ("A three-floor building with flats on the first floor and on the second floor", None, None),
        ("Internal covered area 84,5 sq.m. Covered veranda 21,6 sq.m. 2nd floor 2 bathrooms", 2, 21.6),
        ("Covered verandas from 15 sq.m. to 30 sq.m.", None, None),
        ("Parking on the ground floor, 20 sqm uncovered veranda", None, None),
    ],
)
def test_floor_and_veranda(body: str, floor: int | None, veranda: float | None) -> None:
    storey, size = text.floor(body), text.veranda(body)
    assert (storey.value if storey else None, size[0] if size else None) == (floor, veranda)


@pytest.mark.parametrize(
    ("title", "value"),
    [
        ("1+1 bedroom apartment", 1),
        ("Flat 2 + 1 for sale", 2),
        ("Two bedroom apartment", None),
        ("Plot ratio 1+1.5", None),
        ("Call 99+1", None),
        ("3+2 bedrooms", None),
    ],
)
def test_room_after_the_plus_is_not_a_bedroom(title: str, value: int | None) -> None:
    assert text.bedrooms_before_plus(title) == value


@pytest.mark.parametrize(
    ("title", "kind", "shared"),
    [
        ("3 Bed Semi- Detached House", "semi_detached", True),
        ("Three bedroom semi - detached villa", "semi_detached", True),
        ("Link-detached house", "semi_detached", True),
        ("Modern Townhouse", "townhouse", True),
        ("3 Bed Detached Villa with pool", "villa", False),
        ("Detached house", "detached", False),
    ],
)
def test_house_with_a_shared_wall(title: str, kind: str, shared: bool) -> None:
    found = text.subtype(title, "house")
    assert found is not None and found.value == kind
    assert text.shares_wall(title) is shared


@pytest.mark.parametrize(
    ("title", "area"),
    [
        ("House in Koloni, Geroskipou", "koloni"),
        ("Apartment near Coral Bay", None),  # ориентир, а не место
        ("Two bedroom apartment for sale", None),
        (None, None),
    ],
)
def test_area_named_in_a_title(title: str | None, area: str | None) -> None:
    found = geo.titled(title, "paphos")
    assert (found and found.id) == area
