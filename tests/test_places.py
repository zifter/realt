"""Место объекта: разбор имён, связь проектов, выбор точки, что из неё видит сайт. Все объявления придуманы."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

from realt import geo, locate, projects
from realt.analytics.items import load, shown
from realt.ingest import Ingest
from realt.locate import Locator, Row
from realt.model import Observation
from realt.sources.estatebud import _circle
from realt.sources.place import add_place, sea, street

T1 = "2026-01-01T07:00:00+00:00"
HOME = geo.areas()["germasogeia"]
assert HOME.center
LAT, LNG = HOME.center
STEP = 100 / 111_195  # сто метров к северу


# -- имена ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("one", "other"),
    [("Germasoyia", "Γερμασόγεια"), ("Germasogeia", "Germasoyia"), ("Ayios Tychonas", "Άγιος Τύχωνας")],
)
def test_one_place_written_differently(one: str, other: str) -> None:
    assert geo.name_key(one).replace(" ", "") == geo.name_key(other).replace(" ", "")


@pytest.mark.parametrize(
    ("title", "district", "expected"),
    [
        ("2 Bedroom Apartment in Zakaki, Limassol for Sale", "limassol", "zakaki"),
        ("2 Bedroom Apartment in City Center, Paphos for Sale", "paphos", "paphos-center"),
        ("Apartment in Green Area, Limassol for Sale", "limassol", "germasogeia"),
        ("House For Sale in Peyia - Coral Bay, Paphos", "paphos", "coral-bay"),
        ("House in Agia Zoni – Limassol City Centre", "limassol", "agia-zoni"),
        ("Villa in a green area with a garden", "limassol", None),
        ("Villa 5 minutes from Coral Bay", "paphos", None),
        ("2 Bedroom Apartment in Limassol", "limassol", None),
        ("2 Bedroom Apartment in City Center", None, None),
    ],
)
def test_area_from_title(title: str, district: str | None, expected: str | None) -> None:
    area = geo.locate({"district": district, "area_raw": "Limassol", "title": title})
    assert (area.id if area else None) == expected


def test_address_is_stronger_than_title() -> None:
    area = geo.locate({"district": "paphos", "area_raw": "Tala", "title": "Villa in Peyia"})
    assert area and area.id == "tala"


def test_border_of_area() -> None:
    assert geo.outside("germasogeia", LAT, LNG) == 0
    assert (geo.outside("germasogeia", LAT, LNG + 0.1) or 0) > 3000
    assert geo.outside("coral-bay", 34.85, 32.36) is None  # границы на карте нет


def test_complex_is_found_by_its_full_name_only() -> None:
    [key, site] = geo.find_complex("Two bedroom flat, Elysia Park, Paphos", "paphos") or ["", None]
    assert site and geo.complex_site(key, "paphos") == site
    assert geo.find_complex("Two bedroom flat near Elysia Park", "paphos") is None
    assert geo.find_complex("Two bedroom flat, Elysia Park", "limassol") is None
    assert geo.find_complex("Flat with park view", "paphos") is None


def test_every_known_complex_can_be_looked_up() -> None:
    for key, district, *_ in geo._load("gazetteer.json")["complexes"]:
        assert geo.complex_site(key, district)


def test_street_needs_an_area_and_must_be_the_only_one() -> None:
    names = [s[0] for s in geo._load("gazetteer.json")["streets"]]
    known = next(n for n in names if geo.find_street(n, "germasogeia"))
    site = geo.find_street(known, "germasogeia")
    assert site and (geo.outside("germasogeia", site.lat, site.lng) or 0) <= 300
    assert geo.find_street(known, None) is None
    assert geo.find_street("Такой улицы нет", "germasogeia") is None


# -- что написано в объявлении --------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Modern flat on Anthousas Street, second floor", "Anthousas"),
        ("Apartment for sale in Nikou Pattichi Avenue 15", "Nikou Pattichi"),
        ("Close to Anthousas Street", None),
        ("Next to Kings Avenue Mall", None),
        ("On a quiet street", None),
    ],
)
def test_street_from_text(text: str, expected: str | None) -> None:
    assert street(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Only 300 m from the sea", 300),
        ("1.5 km to the beach", 1500),
        ("500 метров до моря", 500),
        ("300 m from the sea and 2 km to the beach", None),
        ("300 m from the school", None),
    ],
)
def test_distance_to_sea(text: str, expected: int | None) -> None:
    found = sea(text)
    assert (found[0] if found else None) == expected


def test_only_names_are_kept_not_the_text() -> None:
    obs = Observation(source="vivo", key="1", url="https://example.org/1")
    obs.add("district", "paphos")
    add_place(obs, "Flat 12 at Elysia Park", "Call Maria. 300 m from the sea, Anthousas Street 5.", "text")
    assert (obs.get("street"), obs.get("sea_m")) == ("Anthousas", 300)
    assert "Maria" not in obs.model_dump_json() and "12" not in str(obs.get("complex"))


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ('<div data-lat="34.8" data-radius="750"></div>', 750),
        ("new google.maps.Circle({ map: map, center: c, radius: 1000 })", 1000),
        ('<div data-radius="5"></div>', None),
        ("", None),
    ],
)
def test_circle_drawn_by_the_source(html: str, expected: int | None) -> None:
    obs = Observation(source="vivo", key="1", url="https://example.org/1")
    obs.add("map_radius_m", _circle(html))
    assert obs.get("map_radius_m") == expected


# -- один проект у разных агентств ----------------------------------------------------


def unit(ident: int, seller: str, key: int, price: int, **more: Any) -> projects.Unit:
    base: dict[str, Any] = {
        "source": "offer", "area": "tala", "kind": "apartment", "bedrooms": 2, "size": 85.0, "year": 2027,
    }  # fmt: skip
    return projects.Unit(id=ident, seller=seller, key=str(key), price=price, **(base | more))


def linked(*units: projects.Unit) -> bool:
    return len(set(projects.link(units).values())) == 1


def test_neighbours_of_one_seller_are_one_project() -> None:
    assert linked(unit(1, "a", 100, 300_000), unit(2, "a", 102, 350_000, bedrooms=3))
    assert not linked(unit(1, "a", 100, 300_000), unit(2, "a", 140, 350_000, bedrooms=3))
    assert not linked(unit(1, "a", 100, 300_000), unit(2, "a", 101, 350_000, area="peyia"))
    assert not linked(unit(1, "a", 100, 300_000, year=2010), unit(2, "a", 101, 350_000))


def test_same_flats_link_two_sellers() -> None:
    ours = [unit(1, "a", 100, 300_000), unit(2, "a", 101, 350_000, bedrooms=3, size=110.0)]
    theirs = [unit(3, "b", 900, 300_000), unit(4, "b", 901, 350_000, bedrooms=3, size=110.0)]
    assert linked(*ours, *theirs)
    assert not linked(*ours, *(replace(u, year=2020) for u in theirs))
    assert not linked(*ours, *(replace(u, area="peyia") for u in theirs))


def test_one_common_flat_must_be_rare_and_equal() -> None:
    assert linked(unit(1, "a", 100, 301_700), unit(2, "b", 900, 301_700))
    assert linked(unit(1, "a", 100, 300_000), unit(2, "b", 900, 300_000))
    assert not linked(unit(1, "a", 100, 300_000), unit(2, "b", 900, 300_000, size=88.0))
    crowd = [unit(n, f"s{n}", 100 * n, 300_000) for n in range(1, 6)]
    assert len(set(projects.link(crowd).values())) == 5  # пятеро с одной круглой ценой — просто цена


def test_agency_on_a_board_is_the_same_seller() -> None:
    assert projects.seller("offer", "Vivo Realty Limassol office") == projects.seller("vivo", None)
    assert projects.seller("offer", "Другое агентство") != projects.seller("vivo", None)


def test_agencies_with_a_common_first_word_stay_apart(monkeypatch: pytest.MonkeyPatch) -> None:
    named = [
        ("domus", "Cyprus Domus"),
        ("cyprusproperties", "Cyprus Properties"),
        ("buycyprus", "Buy Cyprus"),
    ]
    agencies = [SimpleNamespace(id=i, name=n, kind="agency") for i, n in named]
    monkeypatch.setattr(projects, "all_meta", lambda: agencies)
    sellers = ["CYPRUS DOMUS LTD", "Cyprus Properties", "Buy Cyprus", "Unique Cyprus Homes", "Cyprus Homes"]
    assert [projects.seller("offer", name) for name in sellers] == [
        "domus", "cyprusproperties", "buycyprus", "unique cyprus homes", "cyprus homes",
    ]  # fmt: skip


# -- выбор точки ----------------------------------------------------------------------


def row(ident: int, project: int, seller: str, north: float | None = 0, **more: Any) -> Row:
    """Объявление с точкой в north сотнях метров к северу от середины проекта."""
    lat = LAT + (project % 5) * 2 * STEP
    base: dict[str, Any] = {
        "object_id": ident, "source": "offer", "district": "limassol", "area": HOME, "shared": False, "complex": None,
        "street": None, "sea_m": None, "pin": None if north is None else (lat + north * STEP, LNG + 0.006),
    }  # fmt: skip
    return Row(id=ident, project=project, seller=seller, **(base | more))


def market() -> list[Row]:
    """Пятнадцать проектов у трёх продавцов: точки двух сходятся, третий ставит булавку в километре."""
    return [
        row(project * 10 + n, project, seller, north)
        for project in range(1, 16)
        for n, (seller, north) in enumerate((("good", 0.5), ("fine", -0.5), ("wild", 12)))
    ]


def test_only_sellers_better_than_the_area_center_are_trusted() -> None:
    locator = Locator(market())
    assert locator.trusted == {"good", "fine"}
    assert locator.scores["wild"].ratio > 1
    few = [r for r in market() if r.project <= 11]
    assert not Locator(few).trusted  # проверить не на чем — не верим никому


def test_trust_does_not_flap() -> None:
    known = {p: {"a": (LAT, LNG), "b": (LAT + 3.6 * STEP, LNG)} for p in range(12)}
    center = dict.fromkeys(range(12), (LAT + 1.8 * STEP, LNG + 0.0051))  # до обеих точек по 500 м
    ratio = locate.calibrate(known, center, {"a", "b"})[1]["b"].ratio
    assert locate.TRUST < ratio < locate.KEEP
    assert locate.calibrate(known, center, {"a", "b"})[0] == {"a", "b"}
    assert not locate.calibrate(known, center)[0]


def place_of(extra: Row, rows: list[Row] | None = None) -> geo.Place:
    found = Locator([*(rows or market()), extra]).place([extra], HOME)
    assert found
    return found


def test_levels_from_exact_to_rough() -> None:
    both = place_of(row(500, 3, "new", None))
    assert (both.level, both.method, both.confidence) == ("complex", "agree", "high")
    alone = [r for r in market() if not (r.project == 3 and r.seller == "fine")]
    other = place_of(row(500, 3, "new", None), alone)
    assert (other.level, other.method, other.radius_m) == ("quarter", "project", locate.PROJECT_M)
    own = place_of(row(500, 77, "good"))
    assert (own.level, own.method, own.source) == ("quarter", "source", "offer")
    for vague in (row(500, 77, "wild"), row(500, 77, "stranger"), row(500, 77, "good", shared=True)):
        assert (place_of(vague).level, place_of(vague).lat) == ("area", LAT)


def test_quarrel_and_contradictions_make_the_place_rougher() -> None:
    quarrel = [replace(r, pin=(LAT + 9 * STEP, LNG)) if r.id == 31 else r for r in market()]
    assert place_of(row(500, 3, "new", None), quarrel).level == "area"
    assert place_of(row(500, 77, "good", 60)).level == "area"  # точка далеко за границей района
    assert place_of(row(500, 77, "good", sea_m=100)).level == "area"  # до моря там больше километра
    assert Locator(market()).place([], None) is None
    larnaca = row(500, 77, "good", area=None, pin=(34.914, 33.587))
    assert (
        Locator([*market(), larnaca]).place([larnaca], None) is None
    )  # назван Лимассол, а точка в другом округе


def test_named_complex_wins_unless_it_is_elsewhere() -> None:
    key, district, lat, lng, _ = next(
        c
        for c in geo._load("gazetteer.json")["complexes"]
        if c[1] == "limassol" and (area := geo.nearest(c[2], c[3], "limassol", 800)) and area.id != HOME.id
    )
    area = geo.nearest(lat, lng, district)
    named = row(500, 77, "stranger", None, complex=key, area=area)
    found = Locator([*market(), named]).place([named], area)
    assert found and (found.level, found.method, found.lat, found.source) == ("complex", "name", lat, "osm")
    far = geo.areas()["pissouri"]
    moved = Locator([*market(), named]).place([named], far)
    assert moved and moved.level == "area"


def test_common_point_of_many_sellers_is_not_a_house() -> None:
    point = (LAT + 0.004, LNG)
    one = dict.fromkeys(range(9), 1)
    crowd = [(unit(n, f"s{n}", n * 100, 300_000), point) for n in range(3)]
    assert locate.shared_points(crowd, one) == {0, 1, 2}
    assert not locate.shared_points(crowd[:2], one)
    ages = [(unit(n, "a", n, 300_000, year=year), point) for n, year in enumerate((1998, 2026))]
    assert locate.shared_points(ages, one) == {0, 1}
    same = [(unit(n, "a", n * 100, 300_000), point) for n in range(4)]
    assert not locate.shared_points(same, one)  # один проект на одной точке — так и должно быть
    assert locate.shared_points(same, {n: n for n in range(4)}) == {0, 1, 2, 3}
    assert locate.shared_points([(same[0][0], (LAT, LNG))], one) == {0}  # самый центр района


# -- что видит сайт -------------------------------------------------------------------


def test_owner_home_is_shown_no_finer_than_a_quarter() -> None:
    exact = geo.Place(LAT, LNG, "complex", 300, "agree", "high", "offer,vivo", {"sellers": 2})
    assert shown(exact, True) is exact
    for state in (False, None):  # неизвестно, новостройка ли, — бережём как жильё собственника
        public = shown(exact, state)
        assert (public.level, public.blurred, public.evidence) == ("quarter", True, {})
        shift = geo.distance(public.lat, public.lng, exact.lat, exact.lng)
        assert 0 < shift <= public.radius_m - exact.radius_m
        assert shown(exact, state) == public  # сдвиг постоянный, усреднить его нельзя
    named = replace(exact, method="name")
    assert shown(named, False) is named  # комплекс назвал сам источник


def put(db: sqlite3.Connection, source: str, key: str, **fields: Any) -> None:
    obs = Observation(source=source, key=key, url=f"https://example.org/{source}/{key}")
    base = {
        "district": "limassol",
        "kind": "apartment",
        "bedrooms": 2,
        "covered_m2": 85,
        "price_eur": 300_000,
    }
    for name, value in (base | fields).items():
        obs.add(name, value)
    Ingest(db, None).observe(obs, T1)


def filled(db: sqlite3.Connection) -> None:
    """Тринадцать домов у двух агентств, у вторички в базе — та же пара точек, закрытый источник в стороне."""
    for n in range(13):
        lat = LAT + n * STEP
        home = {"area_raw": "Germasogeia", "price_eur": 301_700 + 10_000 * n, "covered_m2": 70 + n}
        state = "resale" if n == 12 else "new"
        put(db, "vivo", str(100 * n), lat=lat, lng=LNG + 0.008, condition=state, **home)
        put(db, "purple", str(100 * n), lat=lat + STEP, lng=LNG + 0.008, condition=state, **home)
        put(db, "option", str(100 * n), condition=state, **home)
    db.execute("INSERT INTO object(id, created_at) SELECT id, 'x' FROM listing")
    db.execute("UPDATE listing SET object_id=id")


def test_places_are_stored_once_and_survive_a_failure(
    db: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    filled(db)
    counts = locate.run(db)
    assert counts == {"complex": 39, "street": 0, "quarter": 0, "area": 0, "changed": 39}
    assert locate.run(db)["changed"] == 0
    assert {r["seller"] for r in db.execute("SELECT seller FROM seller_pin WHERE trusted=1")} == {
        "vivo",
        "purple",
    }
    before = [tuple(r) for r in db.execute("SELECT * FROM object_place")]
    monkeypatch.setattr(locate, "everywhere", lambda *_: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        locate.run(db)
    assert [tuple(r) for r in db.execute("SELECT * FROM object_place")] == before


def test_exact_guess_stays_in_the_database(db: sqlite3.Connection) -> None:
    filled(db)
    locate.run(db)
    stored = {r["object_id"]: r for r in db.execute("SELECT * FROM object_place")}
    for item in load(db):
        assert item.place
        exact = stored[item.id]
        assert exact["level"] == "complex" and json.loads(exact["evidence"])["agree"] == 2
        if item.condition == "resale":
            assert (item.place.level, item.place.blurred) == ("quarter", True)
            assert (item.lat, item.lng) != (exact["lat"], exact["lng"])
        else:
            assert (item.lat, item.lng, item.place.level) == (exact["lat"], exact["lng"], "complex")


def test_without_the_step_objects_stand_at_the_area_center(db: sqlite3.Connection) -> None:
    filled(db)
    for item in load(db):
        assert item.place and (item.place.level, item.place.lat, item.lat) == ("area", LAT, None)


def test_closed_source_does_not_move_public_points(db: sqlite3.Connection) -> None:
    filled(db)
    db.execute("UPDATE listing SET source='fox' WHERE source='purple'")
    assert locate.run(db)["complex"] == 0
    assert not [r for r in locate.read(db) if r.source == "fox"]
