from __future__ import annotations

import sqlite3
from typing import Any

import pytest

from analytics.helpers import item
from realt.analytics.items import Item, load
from realt.ingest import Ingest
from realt.model import Gone, Observation, Origin, Segment

SEGMENT = Segment(
    id="limassol/apartment/200000-450000", district="limassol", price_min=200_000, price_max=450_000
)
D1, D2, D3 = (f"2026-12-0{d}T09:00:00+00:00" for d in (1, 2, 3))
HOME = {"district": "limassol", "area_raw": "Germasogeia", "kind": "apartment", "price_eur": 300_000}


def see(db: sqlite3.Connection, source: str, key: str, at: str, origin: Origin = "list", **facts: Any) -> int:
    obs = Observation(source=source, key=key, url=f"https://example.com/{key}")
    for name, value in (HOME | facts).items():
        obs.add(name, value, origin=origin)
    return Ingest(db, None).observe(obs, at, segment=SEGMENT)


def join(db: sqlite3.Connection, *listings: int) -> None:
    db.execute("INSERT OR IGNORE INTO object VALUES (1, ?)", (D1,))
    for ident in listings:
        db.execute("UPDATE listing SET object_id=1 WHERE id=?", (ident,))


def scanned(db: sqlite3.Connection, at: str) -> None:
    db.execute("INSERT INTO run(id, kind, started_at) VALUES (1, 'collect', ?)", (at,))
    db.execute(
        "INSERT INTO segment_scan(source, segment, run_id, started_at, finished_at, complete) "
        "VALUES ('offer', ?, 1, ?, ?, 1)",
        (SEGMENT.id, at, at),
    )


def only(db: sqlite3.Connection) -> Item:
    (found,) = load(db)
    return found


def test_unmerged_listing_is_its_own_object(db: sqlite3.Connection) -> None:
    ident = see(db, "offer", "a", D1)
    assert only(db).id == -ident


def test_price_comes_from_the_listing_confirmed_last(db: sqlite3.Connection) -> None:
    join(db, see(db, "offer", "a", D1, price_eur=310_000), see(db, "kadis", "b", D3, price_eur=320_000))
    assert only(db).price_eur == 320_000


def test_same_day_confirmation_prefers_lower_price(db: sqlite3.Connection) -> None:
    join(db, see(db, "offer", "a", D3, price_eur=310_000), see(db, "kadis", "b", D3, price_eur=320_000))
    assert only(db).price_eur == 310_000


def test_removed_listing_gives_facts_but_not_price(db: sqlite3.Connection) -> None:
    live = see(db, "offer", "a", D1, price_eur=330_000)
    sold = see(db, "kadis", "b", D2, price_eur=250_000, year_built=2021)
    Ingest(db, None).gone(sold, Gone(reason="sold"), D3)
    join(db, live, sold)
    found = only(db)
    assert (found.price_eur, found.year_built, found.status) == (330_000, 2021, "active")
    assert found.ended_at is None


def test_structured_field_beats_fresher_text(db: sqlite3.Connection) -> None:
    a = see(db, "offer", "a", D1, origin="structured", covered_m2=90)
    b = see(db, "kadis", "b", D3, origin="text", covered_m2=120)
    join(db, a, b)
    found = only(db)
    assert (found.covered_m2, found.size_source, found.area_conflict) == (90, "offer", True)


def test_closed_source_never_mixes_into_public_object(db: sqlite3.Connection) -> None:
    join(db, see(db, "offer", "a", D1), see(db, "fox", "b", D3, price_eur=290_000, year_built=2020))
    found = only(db)
    assert (found.price_eur, found.year_built, found.sources, found.public) == (
        300_000,
        None,
        ("offer",),
        True,
    )


def test_object_only_from_closed_source_is_marked(db: sqlite3.Connection) -> None:
    see(db, "fox", "b", D1)
    assert only(db).public is False


def test_first_crawl_is_not_a_listing_date(db: sqlite3.Connection) -> None:
    see(db, "offer", "old", D1)
    scanned(db, D2)
    see(db, "offer", "fresh", D3)
    old, fresh = sorted(load(db), key=lambda i: i.first_seen)
    assert old.listed_at is None
    assert fresh.listed_at == D3


def test_board_date_is_kept_apart_from_ours(db: sqlite3.Connection) -> None:
    see(db, "offer", "a", D3, published_at="2026-10-05T12:00+03:00")
    found = only(db)
    assert found.listed_at is None
    assert found.published_at == "2026-10-05T09:00:00+00:00"


def test_telegram_message_date_is_the_listing_date(db: sqlite3.Connection) -> None:
    see(db, "tg_paphos", "a", D3, published_at="2026-12-02T09:00:00+00:00")
    assert only(db).listed_at == D2


def test_other_district_is_dropped_and_bare_town_has_no_area(db: sqlite3.Connection) -> None:
    see(db, "offer", "a", D1, district="other", area_raw="Larnaca")
    see(db, "offer", "b", D1, area_raw="Limassol")
    found = only(db)
    assert (found.district, found.area_id) == ("limassol", None)


def test_price_history_and_vat_hint(db: sqlite3.Connection) -> None:
    see(db, "offer", "a", D1, vat="extra")
    see(db, "offer", "a", D3, price_eur=280_000, vat="extra")
    found = only(db)
    assert (found.price_from, found.price_eur, found.price_changed_at) == (300_000, 280_000, D3)
    assert found.new_build is True
    assert found.tracks[0].watched


@pytest.mark.parametrize(
    ("facts", "expected"),
    [
        ({"condition": "resale", "vat": "extra"}, False),
        ({"condition": None, "vat": "extra", "year_built": None}, True),
        ({"condition": None, "vat": None, "year_built": 2010}, False),
        ({"condition": None, "vat": None, "year_built": 2025}, None),
        ({"condition": None, "vat": None, "year_built": 2028}, True),
        ({"condition": None, "vat": None, "year_built": None}, None),
    ],
)
def test_new_build_is_inferred_only_from_clear_signs(facts: dict[str, object], expected: bool | None) -> None:
    assert item(1, **facts).new_build is expected


def test_bulk_refreshed_dates_are_ignored(db: sqlite3.Connection) -> None:
    """Агентство обновило пять объявлений одной минутой: это не дата появления. Telegram — исключение."""
    for k in range(5):
        see(db, "offer", f"bulk{k}", D3, published_at="2026-12-22T04:30+02:00")
        see(db, "tg_paphos", f"tg{k}", D3, published_at="2026-12-02T09:00:00+00:00")
    see(db, "offer", "own", D3, published_at="2026-10-05T12:00+03:00")
    found = load(db)
    board = [(i.published_at, i.refreshed) for i in found if i.sources == ("offer",)]
    assert board.count((None, True)) == 5 and ("2026-10-05T09:00:00+00:00", False) in board
    assert all(i.listed_at == D2 for i in found if i.sources == ("tg_paphos",))
