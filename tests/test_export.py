"""Выгрузка целиком: база → аналитика → файлы контракта. Нужны ветки аналитики и сайта."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from conftest import crawled

from realt import dedupe, digest, locate
from realt.ingest import Ingest
from realt.jobs import StepFailed
from realt.model import Gone, Observation
from realt.sources.registry import CHANGE, all_meta, newcomers

analytics = pytest.importorskip("realt.analytics")
from realt.export import Exporter  # noqa: E402

SCHEMA = Path(__file__).resolve().parents[1] / "contracts/export.schema.json"
T1, T2 = "2026-01-01T07:00:00+00:00", "2026-01-02T07:00:00+00:00"
NOW = datetime(2026, 1, 3, 7, tzinfo=UTC)
FLAT: dict[str, Any] = {
    "title": "Секретный заголовок про квартиру у моря", "seller": "Агентство Имя", "photo_url": "https://example.org/photo.jpg",
    "district": "paphos", "kind": "apartment", "bedrooms": 2, "price_eur": 300_000, "covered_m2": 85, "area_raw": "Tala",
}  # fmt: skip


def put(db: sqlite3.Connection, source: str, key: str, at: str = T1, **fields: Any) -> int:
    obs = Observation(source=source, key=key, url=f"https://example.org/{source}/{key}")
    for name, value in (FLAT | fields).items():
        obs.add(name, value)
    return Ingest(db, None).observe(obs, at)


def export(db: sqlite3.Connection, folder: Path) -> dict[str, Any]:
    if not db.execute("SELECT 1 FROM run WHERE kind='collect'").fetchone():
        crawled(db, T1, T2)
        # Прогон без обхода каталогов свежести не добавляет.
        db.execute(
            "INSERT INTO run(kind, started_at, finished_at, status) VALUES ('collect', ?, '2099', 'ok')",
            (T2,),
        )
    dedupe.run(db)
    locate.run(db)
    Exporter(db, analytics.analyse(db, NOW), NOW).write(folder)
    data: dict[str, Any] = {p.stem: json.loads(p.read_text()) for p in folder.glob("*.json")}
    data["files"] = {int(p.stem): json.loads(p.read_text()) for p in (folder / "objects").glob("*.json")}
    return data


def test_history_and_sources_reach_the_card(db: sqlite3.Connection, tmp_path: Path) -> None:
    put(db, "vivo", "1")
    put(db, "offer", "9")
    dedupe.run(db)  # склеены до изменения цены и остаются вместе после него
    put(db, "vivo", "1", T2, price_eur=290_000)
    data = export(db, tmp_path / "out")
    [brief] = data["objects"]["objects"]
    assert (brief["price_eur"], brief["sources"], brief["listed_at"]) == (290_000, ["offer", "vivo"], None)
    card = data["files"][brief["id"]]
    assert [p["price_eur"] for p in card["prices"]] == [300_000, 300_000, 290_000]
    assert [e["kind"] for e in card["events"]] == ["new", "new", "price_down"]
    assert data["manifest"]["data_at"] == T2
    assert brief["geo"]["precision"] == "area"
    price = next(f for f in card["facts"] if f["field"] == "price_eur")
    assert (price["value"], price["others"]) == (290_000, [{"source": "offer", "value": 300_000}])


def test_corrected_bedrooms_keep_the_source_value(db: sqlite3.Connection, tmp_path: Path) -> None:
    put(db, "vivo", "1", title="Apartment 1+1", bedrooms=2)
    data = export(db, tmp_path / "out")
    [brief] = data["objects"]["objects"]
    beds = next(f for f in data["files"][brief["id"]]["facts"] if f["field"] == "bedrooms")
    assert (brief["bedrooms"], beds["value"], beds["origin"]) == (1, 1, "text")
    assert beds["others"] == [{"source": "vivo", "value": 2}]


def test_closed_source_and_private_fields_never_leak(db: sqlite3.Connection, tmp_path: Path) -> None:
    put(db, "vivo", "1")
    put(db, "fox", "hidden-1", price_eur=300_000)
    put(db, "fox", "hidden-2", price_eur=222_000, covered_m2=60)
    data = export(db, tmp_path / "out")
    dump = "".join(p.read_text() for p in (tmp_path / "out").rglob("*.json"))
    for word in ("example.org/fox", "hidden-", "Секретный", "Агентство Имя", "photo.jpg", "222000"):
        assert word not in dump
    assert len(data["files"]) == 1


def test_removed_object_keeps_its_page(db: sqlite3.Connection, tmp_path: Path) -> None:
    put(db, "vivo", "1")
    gone = put(db, "kadis", "2", bedrooms=3)
    Ingest(db, None).gone(gone, Gone(reason="sold"), T2)
    data = export(db, tmp_path / "out")
    assert len(data["objects"]["objects"]) == 1
    [page] = [f for f in data["files"].values() if f["object"]["status"] == "removed"]
    assert page["valuation"]["refusal"] == "removed"
    assert page["events"][-1]["kind"] == "removed"


def test_live_object_outside_the_list_has_no_page(db: sqlite3.Connection, tmp_path: Path) -> None:
    """Контракт: страница без места в списке бывает только у снятых."""
    put(db, "vivo", "1")
    put(db, "vivo", "2", bedrooms=3)
    put(db, "vivo", "2", T2, bedrooms=3, price_eur=470_000)
    lost = put(db, "vivo", "3", "2025-11-01T07:00:00+00:00", bedrooms=1)
    Ingest(db, None).unconfirmed(lost, T1, "HTTP 503")
    data = export(db, tmp_path / "out")
    assert [o["id"] for o in data["objects"]["objects"]] == list(data["files"])
    assert len(data["files"]) == 1


def test_merged_number_becomes_alias(db: sqlite3.Connection, tmp_path: Path) -> None:
    put(db, "vivo", "1")
    put(db, "offer", "9")
    data = export(db, tmp_path / "out")
    [[old, new]] = data["objects"]["aliases"].items()
    assert int(old) not in data["files"] and new in data["files"]


def test_place_says_how_it_was_found(db: sqlite3.Connection, tmp_path: Path) -> None:
    put(db, "offer", "1", lat=34.837, lng=32.43)  # точку одного неизвестного продавца проверить не на чем
    put(db, "offer", "2", area_raw=None, bedrooms=3)
    data = export(db, tmp_path / "out")
    known, lost = sorted(data["objects"]["objects"], key=lambda o: o["bedrooms"])
    assert (known["geo"]["level"], known["geo"]["method"], known["geo"]["blurred"]) == ("area", "area", False)
    assert known["geo"]["radius_m"] >= 300 and data["files"][known["id"]]["places"]
    assert lost["geo"] is None and data["files"][lost["id"]]["places"] == []


def test_empty_result_does_not_replace_previous(db: sqlite3.Connection, tmp_path: Path) -> None:
    put(db, "vivo", "1")
    export(db, tmp_path / "out")
    db.execute("UPDATE listing SET status='removed'")
    with pytest.raises(StepFailed):
        export(db, tmp_path / "out")
    assert json.loads((tmp_path / "out/objects.json").read_text())["objects"]


def test_feed_links_to_the_offer_with_the_shown_price(db: sqlite3.Connection, tmp_path: Path) -> None:
    for n in range(60):
        year = 2012 + n % 5
        put(db, "vivo", str(n), T2, price_eur=300_000 + 1_500 * n, covered_m2=85 + n % 7, year_built=year)
    good = {"covered_m2": 95, "year_built": 2016, "price_eur": 262_000, "lat": 34.841, "lng": 32.441}
    put(db, "vivo", "good", T2, **good)
    put(db, "offer", "good", T1, **good | {"price_eur": 270_000})
    data = export(db, tmp_path / "out")
    paphos, limassol = data["feed"]["cities"]
    assert all(s["groups"] == [] for s in limassol["slices"])
    common = paphos["slices"][0]
    assert (common["kind"], common["beds"]) == (None, None)
    assert common["checked"] == len(data["objects"]["objects"])
    choice = next(c for c in data["feed"]["cards"] if c["object"]["price_eur"] == 262_000)
    shown = {i["id"] for s in paphos["slices"] for group in s["groups"] for i in group["items"]}
    assert shown == {c["object"]["id"] for c in data["feed"]["cards"]}
    assert (choice["source"], choice["url"]) == ("vivo", "https://example.org/vivo/good")
    assert choice["object"] in data["objects"]["objects"]
    assert "Агентство" not in json.dumps(data["feed"], ensure_ascii=False)


@pytest.mark.skipif(not SCHEMA.exists(), reason="контракт лежит в ветке сайта")
def test_files_match_contract(db: sqlite3.Connection, tmp_path: Path) -> None:
    from jsonschema import Draft202012Validator

    for n in range(30):
        put(db, "vivo", str(n), price_eur=250_000 + 3_000 * n, covered_m2=70 + n, area_raw="Tala")
    put(db, "offer", "1", kind="house", plot_m2=300, lat=34.837, lng=32.43)
    Ingest(db, None).gone(put(db, "kadis", "2", bedrooms=3), Gone(reason="sold"), T2)
    data = export(db, tmp_path / "out")
    schema = json.loads(SCHEMA.read_text())
    files = {k: v for k, v in data.items() if k != "files"}
    for name, content in [*files.items(), *(("object", f) for f in data["files"].values())]:
        rule = {"$defs": schema["$defs"], **schema["properties"][name]}
        errors = [
            f"{name}: {list(e.path)}: {e.message}"[:300]
            for e in Draft202012Validator(rule).iter_errors(content)
        ]
        assert not errors, errors[:3]


@pytest.mark.parametrize(
    ("fields", "full", "likely", "reduced"),
    [
        ({"vat": "extra", "condition": "new"}, 357_000, False, {"eur": 315_000, "why_not": None}),
        ({"vat": "included", "condition": "resale"}, 300_000, False, None),
        ({"vat": "none"}, 300_000, False, None),
        ({"condition": "off_plan"}, 300_000, True, None),
        ({"condition": "resale"}, 300_000, False, None),
    ],
)
def test_full_price_reaches_the_site(
    db: sqlite3.Connection, tmp_path: Path, fields: dict[str, Any], full: int, likely: bool, reduced: Any
) -> None:
    put(db, "offer", "1", **fields)
    data = export(db, tmp_path / "out")
    [brief] = data["objects"]["objects"]
    assert (brief["price_eur"], brief["full_eur"], brief["vat_likely"]) == (300_000, full, likely)
    assert (brief["ppm2"], brief["full_ppm2"]) == (3529, round(full / 85))
    [card] = data["files"].values()
    assert card["object"] == brief and card["reduced"] == reduced


def test_site_gets_the_rules_and_the_revision(db: sqlite3.Connection, tmp_path: Path) -> None:
    put(db, "offer", "1", vat="extra")
    put(db, "offer", "1", T2, vat="extra", price_eur=290_000)
    data = export(db, tmp_path / "out")
    assert (data["manifest"]["contract"], data["manifest"]["revision"]) == (1, 7)
    assert data["manifest"]["vat"]["standard_pct"] == 19
    [brief] = data["objects"]["objects"]
    assert brief["price_change"]["from_full_eur"] == 357_000 and brief["full_eur"] == 345_100


def test_probable_twin_is_neither_shown_nor_counted(db: sqlite3.Connection, tmp_path: Path) -> None:
    """Двойник не должен ни попасть в похожие к самому себе, ни сдвинуть медиану, а его ссылка — вести в пустоту."""
    shown = put(db, "offer", "1", floor=2)
    before = export(db, tmp_path / "before")
    known = digest.known(db, NOW).items
    twin, sibling = (put(db, "domus", key, title="Квартира", floor=2) for key in ("7", "8"))
    after = export(db, tmp_path / "after")
    home = {r["id"]: r["object_id"] for r in db.execute("SELECT id, object_id FROM listing")}
    assert len({home[shown], home[twin], home[sibling]}) == 3  # доказать нечем, поэтому не склеены
    [link] = db.execute("SELECT * FROM object_twin")
    assert (link["object_id"], link["twin_id"]) == (home[twin], home[shown])
    assert "цена совпадает" in json.loads(link["reasons"])
    # Одинаковых квартир у агентства две, а известна одна: вторая — новая.
    assert {o["id"] for o in after["objects"]["objects"]} == {home[shown], home[sibling]}
    assert after["objects"]["aliases"][str(home[twin])] == home[shown]
    # Спрятанное не пропадает: на него ведёт ссылка из карточки оставшегося объекта, и только из неё.
    maybe = {ident: [x["url"] for x in file["maybe_same"]] for ident, file in after["files"].items()}
    assert maybe == {home[shown]: ["https://example.org/domus/7"], home[sibling]: []}

    db.execute("DELETE FROM listing WHERE id=?", (sibling,))
    alone = export(db, tmp_path / "alone")
    assert alone["objects"]["objects"] == before["objects"]["objects"]
    assert alone["files"][home[shown]].pop("maybe_same") and not before["files"][home[shown]].pop(
        "maybe_same"
    )
    for name in ("files", "market", "heat", "trends", "feed"):
        assert alone[name] == before[name], name
    assert digest.known(db, NOW).items == known


def test_twin_link_survives_a_small_price_change_only(db: sqlite3.Connection, tmp_path: Path) -> None:
    put(db, "offer", "1", floor=2)
    twin = put(db, "domus", "7", title="Квартира", floor=2)
    dedupe.run(db)
    since = db.execute("SELECT at FROM object_twin").fetchone()["at"]
    put(db, "domus", "7", T2, title="Квартира", floor=2, price_eur=295_000)
    assert dedupe.run(db)["twins"] == 1
    assert db.execute("SELECT at FROM object_twin").fetchone()["at"] == since
    put(db, "domus", "7", T2, title="Квартира", floor=2, price_eur=270_000)
    assert dedupe.run(db)["twins"] == 0  # заметно дешевле — это уже новость, её показываем
    [cheap] = [o for o in export(db, tmp_path / "out")["objects"]["objects"] if o["price_eur"] == 270_000]
    assert cheap["id"] == db.execute("SELECT object_id FROM listing WHERE id=?", (twin,)).fetchone()[0]


def test_repeated_run_keeps_the_twin_and_its_reason(db: sqlite3.Connection) -> None:
    put(db, "vivo", "1", lat=34.837, lng=32.43)
    put(db, "offer", "1", floor=2)
    assert dedupe.run(db)["merged"] == 1
    put(db, "vivo", "1", T2, lat=34.837, lng=32.43, price_eur=299_000)
    put(
        db, "domus", "7", T2, title="Квартира", floor=2, lat=34.838, lng=32.43
    )  # с обоими объявлениями балл одинаковый
    assert dedupe.run(db)["twins"] == 1
    [first] = [tuple(r) for r in db.execute("SELECT * FROM object_twin")]
    assert "цена совпадает" in first[3]
    dedupe.run(db)
    assert [tuple(r) for r in db.execute("SELECT * FROM object_twin")] == [first]


def test_same_price_and_size_alone_do_not_hide(db: sqlite3.Connection) -> None:
    """Точки далеко, этаж неизвестен: почти половина таких пар — разные квартиры."""
    put(db, "offer", "1", lat=34.837, lng=32.43)
    put(db, "domus", "7", title="Квартира", lat=34.845, lng=32.43)
    assert dedupe.run(db)["twins"] == 0
    put(db, "domus", "7", T2, title="Квартира", lat=34.84, lng=32.43)
    assert dedupe.run(db)["twins"] == 1


def test_one_contradicting_listing_of_the_twin_is_enough(db: sqlite3.Connection) -> None:
    put(db, "offer", "1", floor=2)  # о веранде молчит
    put(db, "vivo", "1", veranda_m2=20)
    assert dedupe.run(db)["merged"] == 1
    put(db, "domus", "7", title="Квартира", floor=2, veranda_m2=25)
    assert dedupe.run(db)["twins"] == 0


def test_twin_already_listed_by_the_same_agency_is_a_neighbour(db: sqlite3.Connection) -> None:
    """Агентство показывает 302 и 303 по одной цене. Одна склеена с чужим объявлением, вторую за ней не прячем."""
    mine = put(db, "sunshine", "B302", title="Квартира", floor=3, veranda_m2=20)
    known = put(db, "purple", "1", floor=3, veranda_m2=20)
    assert dedupe.run(db)["merged"] == 1
    put(db, "sunshine", "B303", title="Квартира", floor=3, veranda_m2=21)
    assert dedupe.run(db)["twins"] == 0
    home = {r["id"]: r["object_id"] for r in db.execute("SELECT id, object_id FROM listing")}
    assert home[mine] == home[known]
    # Прежнее объявление снято, осталась одна: сравниваем как обычно.
    db.execute("UPDATE listing SET status='removed' WHERE id=?", (mine,))
    assert dedupe.run(db)["twins"] == 1


def test_other_plot_is_another_house(db: sqlite3.Connection) -> None:
    house = {"kind": "house", "lat": 34.837, "lng": 32.43}
    put(db, "offer", "1", plot_m2=477, **house)
    put(db, "domus", "7", title="Дом", plot_m2=496, **house)
    result = dedupe.run(db)
    assert (result["merged"], result["twins"]) == (0, 0)


@pytest.mark.parametrize(("name", "here", "there"), [("veranda_m2", 19, 14), ("floor", 1, 2)])
def test_other_veranda_or_floor_is_not_a_twin(
    db: sqlite3.Connection, name: str, here: int, there: int
) -> None:
    fields: dict[str, Any] = {
        "title": "Квартира",
        "lat": 34.837,
        "lng": 32.43,
        "year_built": 2027,
        "bathrooms": 2,
    }
    for n in range(4):  # точка, где много объявлений, ничего не доказывает
        put(db, "purple", str(n), bedrooms=1, lat=34.837, lng=32.43)
    put(db, "kadis", "1", **fields)
    put(db, "sunshine", "7", **fields | {name: there})
    assert dedupe.run(db)["twins"] == 1
    put(db, "kadis", "1", T2, **fields | {name: here})  # карточку прочитали: связь снимается, объект виден
    assert (result := dedupe.run(db))["twins"] == 0 and result["merged"] == 0


@pytest.mark.parametrize(("floor", "hidden"), [(0, 0), (1, 0), (2, 1), (None, 1)])
def test_penthouse_is_not_a_twin_of_a_low_flat(
    db: sqlite3.Connection, floor: int | None, hidden: int
) -> None:
    """Пентхаус внизу не бывает. Второй этаж и выше может быть верхним, поэтому ничего не доказывает."""
    put(db, "offer", "1", floor=floor, lat=34.837, lng=32.43)
    put(db, "domus", "7", title="Квартира", subtype="penthouse", lat=34.84, lng=32.43)
    assert dedupe.run(db)["twins"] == hidden


def test_new_source_does_not_look_like_market_growth(db: sqlite3.Connection, tmp_path: Path) -> None:
    """Агентства добавились 24 декабря: дни до и после сравниваем только по прежним источникам."""
    put(db, "offer", "1")
    put(db, "domus", "7", title="Дом", kind="house", price_eur=400_000)
    put(db, "domus", "7", T2, title="Дом", kind="house", price_eur=395_000)
    put(db, "offer", "1", T2, price_eur=290_000)
    data = export(db, tmp_path / "out")
    assert len(data["objects"]["objects"]) == 2
    assert sum(d["price_down"] for d in data["sources"]["activity"]) == 1
    assert data["market"]["change"] is None  # этот день ещё не наступил


def test_days_count_only_the_prices_crawled_every_run(db: sqlite3.Connection, tmp_path: Path) -> None:
    """Соседние цены обходим раз в неделю: накопленные за неделю снятия пришлись бы на один день."""
    ingest = Ingest(db, None)
    put(db, "vivo", "1", T1)
    for key, price in (("2", 300_000), ("3", 500_000), ("4", 150_000)):
        ingest.gone(put(db, "vivo", key, T1, price_eur=price), Gone(reason="http_404"), T2)
    assert sum(d["removed"] for d in export(db, tmp_path / "out")["sources"]["activity"]) == 1


def test_change_is_the_latest_newcomer() -> None:
    assert max(m.since for m in all_meta() if m.since) == CHANGE.day.isoformat()
    assert newcomers("2026-01-01") == {"sunshine", "domus", "cyprusproperties", "olugio"}
    assert newcomers("2026-12-24") == set()
