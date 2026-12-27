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


POST: dict[str, Any] = {"lat": None, "lng": None, "bathrooms": None}


def test_offer_repeated_in_the_channel_is_one_object(db: sqlite3.Connection) -> None:
    """Канал повторяет предложение другими словами. Одинаковые квартиры на сайте агентства при этом не трогаем."""
    posts = [put(db, "tg_cyprus_prop", str(n), T1 if n else T2, **POST) for n in range(4)]
    agency = put(db, "vivo", "1", covered_m2=85.3, price_eur=301_000)
    dedupe.run(db)
    homes = objects(db)
    assert len({homes[i] for i in posts}) == 1 and homes[agency] != homes[posts[0]]
    assert (dedupe.run(db)["merged"], objects(db)) == (0, homes)


def test_repeated_offer_joins_the_agency_listing(db: sqlite3.Connection) -> None:
    """Пять повторов — один кандидат, а не пять равных: паре с сайтом агентства они не мешают."""
    exact = {"price_eur": 277_300, "covered_m2": 86.3, "year_built": 2027}
    ids = [put(db, "tg_cyprus_prop", str(n), **POST | exact) for n in range(5)] + [
        put(db, "vivo", "1", **exact)
    ]
    dedupe.run(db)
    assert len({objects(db)[i] for i in ids}) == 1


@pytest.mark.parametrize(
    "other",
    [
        {"price_eur": 299_000}, {"covered_m2": 86}, {"covered_m2": None}, {"area_raw": "Kouklia"}, {"floor": 2},
        {"refs": ["LN 2"]},
    ],
)  # fmt: skip
def test_different_offers_in_the_channel_stay_apart(db: sqlite3.Connection, other: dict[str, Any]) -> None:
    put(db, "tg_cyprus_prop", "1", **POST | {"refs": ["LN 1"], "floor": 1})
    put(db, "tg_cyprus_prop", "2", **POST | {"refs": ["LN 1"], "floor": 1} | other)
    assert dedupe.run(db)["merged"] == 0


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


TYPICAL: dict[str, Any] = {"price_eur": 300_000, "lat": None, "lng": None, "year_built": 2027}


@pytest.mark.parametrize(
    ("both", "merged"),
    [
        ({}, 0),  # цена, метры, район и год совпадают у каждой шестой случайной пары новостроек
        ({"price_eur": 301_500}, 1),
        ({"covered_m2": 85.4}, 1),
        ({"subtype": "penthouse"}, 1),
        ({"floor": 3}, 1),
        ({"floor": 3, "year_built": None}, 0),
        ({"lat": 34.837, "lng": 32.43}, 1),  # на этой точке больше никого нет
        ({"kind": "house"}, 1),
    ],
)
def test_usual_flats_need_one_rare_match(db: sqlite3.Connection, both: dict[str, Any], merged: int) -> None:
    put(db, "vivo", "1", **(TYPICAL | both))
    put(db, "kadis", "2", **(TYPICAL | both))
    result = dedupe.run(db)
    assert (result["merged"], result["maybe"]) == (merged, 1 - merged)


def test_point_shared_by_many_listings_proves_nothing(db: sqlite3.Connection) -> None:
    put(db, "vivo", "1")
    put(db, "kadis", "2")
    for n in range(2):
        put(db, "purple", str(n), bedrooms=3, price_eur=400_000 + n * 50_000)
    assert dedupe.run(db)["merged"] == 0


def test_houses_with_different_plots_stay_apart(db: sqlite3.Connection) -> None:
    house = {"kind": "house", "price_eur": 440_000, "bedrooms": 3, "covered_m2": 140}
    put(db, "vivo", "1", plot_m2=171, **house)
    put(db, "kadis", "2", plot_m2=160, **house)
    assert dedupe.run(db)["merged"] == 0


def test_new_rule_reviews_old_groups_once(db: sqlite3.Connection) -> None:
    first, second = (put(db, s, k, **TYPICAL) for s, k in (("vivo", "1"), ("kadis", "2")))
    third = put(db, "offer", "3", seller="Vivo Realty Cyprus", **TYPICAL)
    dedupe.run(db)
    assert len(set(objects(db).values())) == 2  # объявление Vivo на доске и на его сайте
    db.execute("UPDATE listing SET object_id=(SELECT min(object_id) FROM listing)")
    kept = objects(db)[first]
    assert dedupe.run(db)["split"] == 0  # это правило прежние склейки уже проверило
    db.execute("UPDATE dedupe_rules SET version=1")
    assert dedupe.run(db)["split"] == 1
    found = objects(db)
    assert found[first] == found[third] == kept != found[second]
    assert dedupe.run(db)["split"] == 0


def test_own_number_of_the_board_contradicts_nothing(db: sqlite3.Connection) -> None:
    a = put(db, "vivo", "2185303")
    b = put(db, "offer", "852823", seller="Vivo Realty Cyprus", refs=["852823"])
    assert dedupe.run(db)["merged"] == 1
    assert objects(db)[a] == objects(db)[b]


def test_close_size_needs_a_firm_match(db: sqlite3.Connection) -> None:
    """Соседние квартиры дома: цена, год и этаж те же, площадь 75 и 80 м²."""
    same = {"floor": 3, "year_built": 2028, "price_eur": 449_000}
    purple = put(db, "purple", "1", covered_m2=75, **same)
    vivo = put(db, "vivo", "1", covered_m2=80, **same)
    kadis = put(db, "kadis", "1", covered_m2=75.6, **same)
    assert dedupe.run(db)["merged"] == 1
    home = objects(db)
    assert home[purple] == home[kadis] != home[vivo]


def test_third_listing_does_not_join_different_sizes(db: sqlite3.Connection) -> None:
    same = {"floor": 3, "year_built": 2028, "price_eur": 449_000}
    ids = [
        put(db, source, "1", covered_m2=size, **same)
        for source, size in (("purple", 79), ("vivo", 80), ("kadis", 80.9))
    ]
    dedupe.run(db)
    home = objects(db)
    assert home[ids[0]] != home[ids[2]]
    # Склеенные по прежнему правилу расцепляются один раз.
    db.execute("UPDATE listing SET object_id=?", (home[ids[0]],))
    db.execute("UPDATE dedupe_rules SET version=2")
    assert dedupe.run(db)["split"] == 1
    assert len(set(objects(db).values())) == 2
    assert dedupe.run(db)["split"] == 0


def test_agency_number_takes_the_place_of_a_guess(db: sqlite3.Connection) -> None:
    house = {"kind": "house", "bedrooms": 4, "covered_m2": 165, "plot_m2": 182, "price_eur": 395_000}
    vivo = put(db, "vivo", "2185252", **house)
    guess = put(db, "offer", "852272", seller="Other Agency", **house)
    assert dedupe.run(db)["merged"] == 1
    put(
        db, "offer", "861000", seller="Third Agency", **house
    )  # соседний такой же дом: карточки доски неотличимы
    known = put(db, "offer", "852816", seller="Vivo Realty Cyprus", refs=["85252"], **house)
    assert dedupe.run(db)["split"] == 1
    home = objects(db)
    assert home[vivo] == home[known] != home[guess]
    before = objects(db)
    assert dedupe.run(db)["split"] == 0  # повторный прогон ничего не меняет
    assert objects(db) == before


def test_agency_number_does_not_push_out_another_number(db: sqlite3.Connection) -> None:
    house = {"kind": "house", "bedrooms": 4, "covered_m2": 165, "plot_m2": 182, "price_eur": 395_000}
    vivo = put(db, "vivo", "2185252", **house)
    first = put(db, "offer", "852816", seller="Vivo Realty Cyprus", refs=["85252"], **house)
    dedupe.run(db)
    put(db, "offer", "852817", seller="Vivo Realty Cyprus", refs=["85252"], **house)
    assert dedupe.run(db)["split"] == 0
    assert objects(db)[vivo] == objects(db)[first]


def test_guess_stays_when_the_number_cannot_join_anyway(db: sqlite3.Connection) -> None:
    """В группе две карточки доски, и у одной свой номер: уход второй ничего не даст, а она вернётся обратно."""
    house = {"kind": "house", "bedrooms": 3, "covered_m2": 220, "plot_m2": 5017, "price_eur": 390_000}
    put(db, "vivo", "2179707", **house | {"price_eur": 400_000})
    put(db, "fox", "119381", **house)
    put(db, "offer", "744662", seller="FOX Smart Estate", refs=["119381"], **house)
    put(db, "offer", "720098", seller="Other Agency", **house)
    dedupe.run(db)
    assert len(set(objects(db).values())) == 1
    known = {"seller": "Vivo Realty Cyprus", "refs": ["79707"]}
    put(db, "offer", "691325", **house | {"price_eur": 400_000} | known)
    dedupe.run(db)
    before, count = objects(db), db.execute("SELECT count(*) FROM object").fetchone()[0]
    result = dedupe.run(db)
    assert (result["merged"], result["split"], objects(db)) == (0, 0, before)
    assert db.execute("SELECT count(*) FROM object").fetchone()[0] == count
