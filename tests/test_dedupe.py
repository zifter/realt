from __future__ import annotations

import sqlite3
from typing import Any

import pytest

from realt import dedupe
from realt.ingest import Ingest
from realt.model import Gone, Observation

T1, T2 = "2026-01-01T07:00:00+00:00", "2026-01-02T07:00:00+00:00"
FLAT: dict[str, Any] = {
    "district": "paphos", "kind": "apartment", "bedrooms": 2, "bathrooms": 2, "price_eur": 300_000,
    "covered_m2": 85, "area_raw": "Tala", "lat": 34.837, "lng": 32.43,
}  # fmt: skip


def put(db: sqlite3.Connection, source: str, key: str, at: str = T1, **fields: Any) -> int:
    obs = Observation(source=source, key=key, url=f"https://example.org/{source}/{key}")
    for name, value in (FLAT | fields).items():
        obs.add(name, value)
    return Ingest(db, None).observe(obs, at)


def objects(db: sqlite3.Connection) -> dict[int, int]:
    return {r["id"]: r["object_id"] for r in db.execute("SELECT id, object_id FROM listing")}


def test_same_flat_on_board_and_agency(db: sqlite3.Connection) -> None:
    a, b = put(db, "vivo", "1"), put(db, "offer", "9")
    result = dedupe.run(db)
    assert result["merged"] == 1
    assert objects(db)[a] == objects(db)[b]
    alias = db.execute("SELECT old_id, new_id FROM object_alias").fetchone()
    assert alias["new_id"] == objects(db)[a]


def test_rerun_changes_nothing(db: sqlite3.Connection) -> None:
    put(db, "vivo", "1")
    put(db, "offer", "9")
    dedupe.run(db)
    before = objects(db)
    result = dedupe.run(db)
    assert (result["merged"], result["split"]) == (0, 0)
    assert objects(db) == before


@pytest.mark.parametrize(
    "other",
    [
        {"bedrooms": 3},
        {"covered_m2": 120},
        {"price_eur": 340_000},
        {"kind": "house"},
        {"lat": 34.70, "area_raw": "Kouklia"},
    ],
)
def test_different_flats_stay_apart(db: sqlite3.Connection, other: dict[str, Any]) -> None:
    put(db, "vivo", "1")
    put(db, "offer", "9", **other)
    assert dedupe.run(db)["merged"] == 0


def test_identical_units_in_new_building_are_not_guessed(db: sqlite3.Connection) -> None:
    put(db, "vivo", "1")
    put(db, "offer", "8", seller="Застройщик")
    put(db, "offer", "9", seller="Застройщик")
    result = dedupe.run(db)
    assert (result["merged"], result["maybe"]) == (0, 2)


def test_same_flat_from_two_agencies_on_board(db: sqlite3.Connection) -> None:
    put(db, "offer", "8", seller="Первое агентство")
    put(db, "offer", "9", seller="Второе агентство")
    assert dedupe.run(db)["merged"] == 1


def test_two_live_listings_of_one_agency_never_merge(db: sqlite3.Connection) -> None:
    put(db, "vivo", "1")
    put(db, "vivo", "2")
    assert dedupe.run(db)["merged"] == 0


def test_relisted_by_same_agency_is_one_object(db: sqlite3.Connection) -> None:
    old = put(db, "vivo", "1")
    Ingest(db, None).gone(old, Gone(reason="not_exists"), T2)
    new = put(db, "vivo", "2", T2)
    dedupe.run(db)
    assert objects(db)[old] == objects(db)[new]


def test_contradiction_splits_group_back(db: sqlite3.Connection) -> None:
    a, b = put(db, "vivo", "1"), put(db, "offer", "9")
    dedupe.run(db)
    put(db, "offer", "9", T2, bedrooms=3)
    assert dedupe.run(db)["split"] == 1
    assert objects(db)[a] != objects(db)[b]


def test_agency_number_on_board_beats_everything(db: sqlite3.Connection) -> None:
    board = put(db, "offer", "9", seller="Vivo Realty Cyprus", refs=["86537"], price_eur=320_000, bedrooms=3)
    mine = put(db, "vivo", "77186537")
    twin = put(db, "vivo", "77186538", price_eur=320_000, bedrooms=3)
    assert dedupe.run(db)["merged"] == 1
    found = objects(db)
    assert found[board] == found[mine] != found[twin]


def test_agency_number_is_read_the_way_each_agency_writes_it(db: sqlite3.Connection) -> None:
    board = put(db, "offer", "9", seller="CYPRUS DOMUS", refs=["8716"], price_eur=320_000, bedrooms=3)
    mine, longer = put(db, "domus", "8716"), put(db, "domus", "18716", price_eur=320_000, bedrooms=3)
    dedupe.run(db)
    found = objects(db)
    assert found[board] == found[mine] != found[longer]


def test_agency_number_splits_a_wrong_pair(db: sqlite3.Connection) -> None:
    board, twin = put(db, "offer", "9", seller="FOX Smart Estate"), put(db, "fox", "35557")
    assert dedupe.run(db)["merged"] == 1
    put(db, "offer", "9", T2, seller="FOX Smart Estate", refs=["35556"])
    mine = put(db, "fox", "35556", T2)
    result = dedupe.run(db)
    found = objects(db)
    assert (result["split"], result["merged"]) == (1, 1)
    assert found[board] == found[mine] != found[twin]
