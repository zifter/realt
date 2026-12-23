from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

import pytest

from analytics.helpers import item
from realt.analytics import market
from realt.analytics.items import Item, load
from realt.ingest import Ingest
from realt.model import Gone, Observation, Origin, Segment
from realt.sources.registry import all_meta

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


def test_board_date_is_not_a_listing_date(db: sqlite3.Connection) -> None:
    see(db, "offer", "a", D3, published_at="2026-10-05T12:00+03:00")
    assert only(db).listed_at is None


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


def test_auto_refreshed_board_does_not_make_one_district_faster(db: sqlite3.Connection) -> None:
    """Было на сайте: Пафос 2 дня, Лимассол 130. В Пафосе агентства чаще обновляли даты, рынок ни при чём."""
    segment = {"paphos": "Peyia", "limassol": "Germasogeia"}
    for district, refreshed in (("paphos", 13), ("limassol", 8)):
        for k in range(20):
            at = (
                "2026-12-03T04:30+02:00"
                if k < refreshed
                else f"2025-1{k % 3}-0{k % 9 + 1}T10:0{k % 10}+02:00"
            )
            facts = {"district": district, "area_raw": segment[district], "published_at": at}
            see(db, "offer", f"{district}{k}", D3, **facts)
    rows = market.rows(load(db), datetime.fromisoformat(D3))
    whole = {r["district"]: r["exposure"] for r in rows if r["area_id"] is None and r["kind"] is None}
    unknown = {"n": 0, "median_days": None, "basis": None, "censored": None}
    assert whole == {"paphos": unknown, "limassol": unknown}


def test_vat_belongs_to_the_shown_price(db: sqlite3.Connection) -> None:
    """Одно жильё: 300 000 € «+ НДС» и 357 000 € с налогом внутри. Налог нельзя прибавить дважды."""
    net = see(db, "offer", "a", D1, vat="extra", condition="new", covered_m2=80)
    join(db, net, see(db, "kadis", "b", D3, price_eur=357_000, condition="new", covered_m2=80))
    found = only(db)
    assert (found.price_eur, found.vat, found.full_eur, found.vat_likely) == (357_000, None, 357_000, True)
    see(db, "offer", "a", D3, vat="extra", condition="new", covered_m2=80)  # теперь свежи оба, берём меньшую
    found = only(db)
    assert (found.price_eur, found.vat, found.full_eur, found.vat_likely) == (
        300_000,
        "extra",
        357_000,
        False,
    )
    assert found.full_ppm2 == pytest.approx(357_000 / 80)


@pytest.mark.parametrize("marked", ["offer", "kadis"])
@pytest.mark.parametrize("later", ["offer", "kadis"])
def test_plain_plus_vat_beats_silence(db: sqlite3.Connection, marked: str, later: str) -> None:
    """Одно объявление пишет «+ НДС», другое молчит: порядок и свежесть объявлений ничего не меняют."""
    ids = [
        see(db, source, "a", D3 if source == later else D1, vat="extra" if source == marked else None)
        for source in ("offer", "kadis")
    ]
    join(db, *ids)
    found = only(db)
    assert (found.vat, found.full_eur) == ("extra", 357_000)


def test_mark_of_a_hidden_source_stays_off_the_site(db: sqlite3.Connection) -> None:
    """Условия FOX не разрешают публикацию: сайт его отметку не показывает, закрытая группа видит."""
    join(db, see(db, "offer", "a", D3), see(db, "fox", "b", D3, vat="extra"))
    everything = [m.id for m in all_meta()]
    assert [i.vat for i in load(db)] == [None]
    assert [i.vat for i in load(db, everything)] == ["extra"]


@pytest.mark.parametrize(
    ("fields", "likely", "doubtful"),
    [
        ({"vat": None, "condition": "off_plan"}, True, False),
        ({"vat": None, "condition": "resale"}, False, False),
        ({"vat": None, "condition": None, "year_built": None}, False, False),
        ({"vat": "extra"}, False, False),
        ({"vat": "included"}, False, True),
        ({"vat": "included", "condition": "resale"}, False, False),
        ({"vat": "none"}, False, False),
    ],
)
def test_tax_doubts_concern_only_new_homes(fields: dict[str, Any], likely: bool, doubtful: bool) -> None:
    found = item(1, **fields)
    assert (found.vat_likely, found.vat_doubtful) == (likely, doubtful)


@pytest.mark.parametrize(
    ("fields", "unsettled"),
    [
        ({"vat": None, "condition": "off_plan"}, True),
        ({"vat": None, "condition": None, "year_built": None}, True),  # может оказаться и новостройкой
        ({"vat": "included"}, True),
        ({"vat": None, "condition": "resale"}, False),
        ({"vat": "included", "condition": "resale"}, False),
        ({"vat": "extra"}, False),
        ({"vat": "none"}, False),
    ],
)
def test_tax_is_unsettled_until_the_listing_settles_it(fields: dict[str, Any], unsettled: bool) -> None:
    assert item(1, **fields).vat_open is unsettled


def test_previous_price_carries_the_same_tax() -> None:
    assert item(1, price_eur=300_000, price_from=310_000, vat="extra").full_from == 368_900
    assert item(1, price_eur=300_000, price_from=310_000, vat=None).full_from == 310_000


@pytest.mark.parametrize(
    ("title", "said", "beds"),
    [("1+1 Apartment", 2, 1), ("1+1 Apartment", 1, 1), ("1+1 Apartment", 3, 3), ("Apartment", 2, 2)],
)
def test_one_plus_one_is_one_bedroom(db: sqlite3.Connection, title: str, said: int, beds: int) -> None:
    see(db, "offer", "a", D1, title=title, bedrooms=said)
    assert only(db).bedrooms == beds
