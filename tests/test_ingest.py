"""История полей и жизненный цикл: главные обещания монитора."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import pytest

from realt.ingest import REREAD, Ingest
from realt.model import Gone, Observation, Origin

T1, T2, T3 = "2026-01-01T07:00:00+00:00", "2026-01-02T07:00:00+00:00", "2026-01-03T07:00:00+00:00"


def seen(origin: Origin = "list", **fields: Any) -> Observation:
    obs = Observation(source="demo", key="1", url="https://example.org/1")
    for name, value in ({"price_eur": 300_000, "bedrooms": 2} | fields).items():
        obs.add(name, value, origin=origin)
    return obs


def events(db: sqlite3.Connection) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in db.execute("SELECT kind, field, old, new FROM event ORDER BY id")]


@pytest.fixture
def ingest(db: sqlite3.Connection) -> Ingest:
    return Ingest(db, None)


def test_repeat_without_changes_adds_nothing(db: sqlite3.Connection, ingest: Ingest) -> None:
    first = ingest.observe(seen(), T1)
    assert ingest.observe(seen(), T2) == first
    assert events(db) == [("new", None, None, None)]
    assert db.execute("SELECT COUNT(*) FROM price_point").fetchone()[0] == 1
    assert db.execute("SELECT first_seen, last_seen FROM listing").fetchone()[:] == (T1, T2)


def test_price_history_keeps_every_step(db: sqlite3.Connection, ingest: Ingest) -> None:
    for at, price in ((T1, 300_000), (T2, 280_000), (T3, 290_000)):
        ingest.observe(seen(price_eur=price), at)
    assert events(db)[1:] == [
        ("price_down", "price_eur", "300000", "280000"),
        ("price_up", "price_eur", "280000", "290000"),
    ]
    assert [r[0] for r in db.execute("SELECT price_eur FROM price_point ORDER BY at")] == [
        300_000,
        280_000,
        290_000,
    ]


def test_fresh_list_price_beats_old_detail_price(db: sqlite3.Connection, ingest: Ingest) -> None:
    ingest.observe(seen("structured"), T1, detail=True)
    ingest.observe(seen("list", price_eur=250_000), T2)
    current = json.loads(db.execute("SELECT current FROM listing").fetchone()[0])
    assert current["price_eur"] == 250_000


def test_better_origin_is_refinement_not_change(db: sqlite3.Connection, ingest: Ingest) -> None:
    ingest.observe(seen("list", bedrooms=2), T1)
    ingest.observe(seen("structured", bedrooms=3), T2)
    assert [e[0] for e in events(db)] == ["new"]
    assert json.loads(db.execute("SELECT current FROM listing").fetchone()[0])["bedrooms"] == 3


def test_better_parser_is_refinement_not_change(db: sqlite3.Connection, ingest: Ingest) -> None:
    ingest.observe(seen("text", condition="new", price_eur=300_000), T1, detail=True)
    db.execute("UPDATE listing SET detail_at=?", (REREAD,))
    ingest.observe(seen("text", condition="off_plan", price_eur=290_000), T2, detail=True)
    assert [e[0] for e in events(db)] == ["new", "price_down"]
    ingest.observe(seen("text", condition="under_construction", price_eur=290_000), T3, detail=True)
    assert [e[0] for e in events(db)] == ["new", "price_down", "changed"]


def test_failed_check_is_missing_not_removed(db: sqlite3.Connection, ingest: Ingest) -> None:
    listing = ingest.observe(seen(), T1)
    ingest.unconfirmed(listing, T2, "HTTP 503")
    ingest.unconfirmed(listing, T3, "HTTP 503")
    row = db.execute("SELECT status, missing_scans, next_check_at FROM listing").fetchone()
    assert (row["status"], row["missing_scans"]) == ("missing", 2)
    assert row["next_check_at"] > T3
    assert [e[0] for e in events(db)] == ["new", "missing"]


def test_removed_once_and_can_return(db: sqlite3.Connection, ingest: Ingest) -> None:
    listing = ingest.observe(seen(), T1)
    ingest.gone(listing, Gone(reason="http_410"), T2)
    ingest.gone(listing, Gone(reason="http_410"), T2)
    ingest.observe(seen(price_eur=290_000), T3)
    assert [e[0] for e in events(db)] == ["new", "removed", "returned", "price_down"]
    assert db.execute("SELECT status FROM listing").fetchone()[0] == "active"


def test_late_confirmation_does_not_move_the_day_of_removal(db: sqlite3.Connection, ingest: Ingest) -> None:
    listing = ingest.observe(seen(), T1)
    ingest.unconfirmed(listing, T2, "HTTP 503")
    ingest.gone(listing, Gone(reason="not_exists"), T3)
    assert db.execute("SELECT status, status_at FROM listing").fetchone()[:] == ("removed", T2)
    assert [r["at"] for r in db.execute("SELECT at FROM event ORDER BY id")] == [T1, T2, T2]


def test_raw_value_and_origin_are_kept(db: sqlite3.Connection, ingest: Ingest) -> None:
    obs = seen()
    obs.add("covered_m2", 85, "85 m² covered", "detail")
    ingest.observe(obs, T1)
    row = db.execute("SELECT origin, raw FROM listing_fact WHERE field='covered_m2'").fetchone()
    assert tuple(row) == ("detail", "85 m² covered")


@pytest.mark.parametrize(
    ("field", "value"),
    [("bedrooms", True), ("price_eur", 5), ("year_built", 3024), ("kind", "castle"), ("lat", 60.1)],
)
def test_implausible_values_stay_unknown(field: str, value: Any) -> None:
    obs = Observation(source="demo", key="1", url="https://example.org/1")
    obs.add(field, value)
    assert obs.get(field) is None


@pytest.mark.parametrize(
    ("claimed", "lat", "lng", "expected"),
    [
        ("limassol", 34.91, 33.59, "other"),  # точка в Ларнаке
        ("limassol", 34.77, 32.42, "paphos"),
        ("limassol", 34.68, 33.04, "limassol"),
        ("paphos", 34.835, 32.43, "paphos"),
    ],
)
def test_map_point_corrects_wrong_district(
    db: sqlite3.Connection, ingest: Ingest, claimed: str, lat: float, lng: float, expected: str
) -> None:
    ingest.observe(seen("detail", district=claimed, lat=lat, lng=lng), T1, detail=True)
    assert json.loads(db.execute("SELECT current FROM listing").fetchone()[0])["district"] == expected


def test_value_removed_from_page_is_forgotten(db: sqlite3.Connection, ingest: Ingest) -> None:
    ingest.observe(seen("detail", vat="extra", year_built=2020), T1, detail=True)
    ident = ingest.observe(seen("detail", year_built=2020), T2, detail=True)
    current = json.loads(db.execute("SELECT current FROM listing WHERE id=?", (ident,)).fetchone()[0])
    assert "vat" not in current and current["year_built"] == 2020


def test_unconfirmed_listing_does_not_return(db: sqlite3.Connection, ingest: Ingest) -> None:
    """Сайт не ответил, потом ответил: семье это не «снова в продаже»."""
    ident = ingest.observe(seen(), T1)
    ingest.unconfirmed(ident, T2, "HTTP 503")
    ingest.observe(seen(), T3)
    assert [e[0] for e in events(db)] == ["new", "missing"]
    assert db.execute("SELECT status, missing_scans FROM listing").fetchone()[:] == ("active", 0)


def test_unconfirmed_is_asked_less_and_less(db: sqlite3.Connection, ingest: Ingest) -> None:
    ident = ingest.observe(seen(), T1)
    waits = []
    for _ in range(6):
        ingest.unconfirmed(ident, T1, "HTTP 503")
        waits.append(db.execute("SELECT next_check_at FROM listing").fetchone()[0])
    assert waits == sorted(waits) and waits[0] < waits[3]
    assert waits[-1] == "2026-01-11T07:00:00+00:00"


def test_catalog_section_does_not_flip_the_kind(db: sqlite3.Connection, ingest: Ingest) -> None:
    for at, kind in ((T1, "house"), (T1, "apartment"), (T2, "house")):
        ingest.observe(seen(kind=kind), at)
    assert [e[0] for e in events(db)] == ["new"]


def test_apartment_has_no_plot(db: sqlite3.Connection, ingest: Ingest) -> None:
    ingest.observe(seen(kind="apartment", plot_m2=101), T1)
    ingest.observe(seen("detail", plot_m2=101), T2, detail=True)  # карточка вид жилья не назвала
    assert "plot_m2" not in json.loads(db.execute("SELECT current FROM listing").fetchone()[0])


def test_older_message_only_fills_the_gaps(db: sqlite3.Connection, ingest: Ingest) -> None:
    ingest.observe(seen(price_eur=310_000), T1)
    ident = ingest.observe(seen(price_eur=295_000), T3)
    before = events(db)
    assert ingest.observe(seen(price_eur=310_000, bedrooms=3, year_built=2027), T1) == ident
    row = db.execute("SELECT current, last_seen, status FROM listing").fetchone()
    current = json.loads(row["current"])
    assert (current["price_eur"], current["bedrooms"], current["year_built"]) == (295_000, 2, 2027)
    assert (row["last_seen"], row["status"]) == (T3, "active")
    assert events(db) == before
