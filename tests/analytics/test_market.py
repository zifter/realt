from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

from analytics.helpers import NOW, item, town, track
from realt import export
from realt.analytics import Analysis
from realt.analytics import market as m
from realt.analytics.items import UNCONFIRMED_DAYS, Item
from realt.analytics.trends import NEED_DAYS, price_on, series
from realt.sources.registry import CHANGE

D1, D10, D22 = "2026-12-01T09:00:00+00:00", "2026-12-10T09:00:00+00:00", "2026-12-22T08:00:00+00:00"


def test_slices_have_sample_size_and_reason() -> None:
    rows = {(r["area_id"], r["kind"], r["bedrooms"], r["age"]): r for r in m.rows(town(60), NOW)}
    whole = rows[None, None, None, None]
    assert whole["status"] == "ok" and whole["price"]["median"] and whole["reason"] is None
    small = next(r for r in rows.values() if r["n"] < 8)
    assert small["status"] == "insufficient" and small["price"]["median"] is None and small["reason"]


def test_only_target_range_and_live_objects_are_counted() -> None:
    stock = [item(1), item(2, price_eur=190_000), item(3, price_eur=460_000), item(4, status="removed")]
    assert m.rows(stock, NOW)[0]["n"] == 1


def test_broken_size_does_not_reach_the_median() -> None:
    row = m.rows([item(1), item(2, covered_m2=12), item(3, covered_m2=None)], NOW)[0]
    assert (row["n"], row["ppm2"]["n"], row["covered_m2"]["n"]) == (3, 1, 2)


def test_age_groups() -> None:
    def group(**changes: object) -> str:
        return m.age_group(item(1, **changes), 2026)

    assert group(condition=None, vat="extra", year_built=None) == "new_build"
    assert group(condition=None, vat=None, year_built=2028) == "new_build"
    assert group(condition="resale", year_built=None) == "unknown"
    assert [group(condition="resale", year_built=y) for y in (2021, 2020, 2010, 1996, 1990)] == [
        "y0_5", "y6_15", "y16_30", "y16_30", "y31_plus",
    ]  # fmt: skip


SITE = frozenset({"offer"})


def lived(days: int, count: int, start: int, gone: bool = True) -> list[Item]:
    """count объявлений, которые прожили столько дней: сняты или ещё висят."""
    begin = datetime(2026, 9, 1, 9, tzinfo=UTC)
    end = (begin + timedelta(days=days)).isoformat()
    end_of_life = {"status": "removed", "ended_at": end} if gone else {"last_seen": end}
    return [item(start + k, listed_at=begin.isoformat(), **end_of_life) for k in range(count)]


def test_exposure_without_known_start_is_empty() -> None:
    assert m.exposure([item(k) for k in range(30)], SITE)["n"] == 0


def test_exposure_is_the_day_when_half_is_gone() -> None:
    stock = [*lived(10, 10, 0), *lived(40, 10, 100), *lived(60, 10, 200)]
    assert m.exposure(stock, SITE) == {"n": 30, "median_days": 40, "basis": "first_seen", "censored": 0.0}


def test_living_listings_are_unfinished_not_sold() -> None:
    """Сняты десять быстрых из сорока. По ним одним вышло бы 5 дней, но половина рынка ещё висит."""
    fast, alive = lived(5, 10, 0), lived(30, 30, 100, gone=False)
    answer = m.exposure([*fast, *alive], SITE)
    assert (answer["n"], answer["median_days"], answer["censored"]) == (40, None, 0.75)


def test_unfinished_listings_leave_the_risk_set() -> None:
    """Каплан — Мейер: 20 из 40 увидели недавно, поэтому о 30-м дне говорят только остальные."""
    recent, old = lived(3, 20, 0, gone=False), [*lived(30, 12, 100), *lived(90, 8, 200, gone=False)]
    assert m.exposure([*recent, *old], SITE)["median_days"] == 30


def test_median_is_not_taken_from_a_handful() -> None:
    assert m.exposure(lived(10, 19, 0), SITE)["median_days"] is None
    thin = [*lived(2, 30, 0, gone=False), *lived(20, 7, 100)]
    assert m.exposure(thin, SITE)["median_days"] is None


def test_districts_are_compared_on_the_same_sites() -> None:
    def fresh(start: int, count: int, district: str, *sources: str) -> list[Item]:
        return [item(start + k, listed_at=D1, district=district, sources=sources) for k in range(count)]

    stock = [
        *fresh(0, 50, "paphos", "offer"), *fresh(100, 1, "paphos", "kadis"), *fresh(200, 30, "paphos", "tg_paphos"),
        *fresh(300, 50, "limassol", "offer"), *fresh(400, 50, "limassol", "kadis"),
    ]  # fmt: skip
    assert m.shared_sources(stock) == {"offer"}
    assert m.exposure(stock, m.shared_sources(stock))["n"] == 100
    assert m.shared_sources(fresh(0, 50, "paphos", "offer")) == frozenset()


def test_drops_use_the_same_month_for_everyone() -> None:
    old = "2026-11-01T09:00:00+00:00"
    fell = item(1, tracks=(track([(old, 300_000), (D10, 270_000)], old, D22),))
    earlier = item(2, tracks=(track([(old, 300_000), ("2026-11-10T09:00:00+00:00", 280_000)], old, D22),))
    same = [item(k, tracks=(track([(old, 300_000)], old, D22, k),)) for k in range(3, 21)]
    fresh = [item(k, tracks=(track([(D1, 300_000), (D10, 200_000)], D1, D22, k),)) for k in range(30, 40)]
    answer = m.drops([fell, earlier, *same, *fresh], NOW)
    assert (answer["n"], answer["tracked"], answer["share"]) == (1, 20, 0.05)
    assert answer["median_pct"] is None
    assert m.drops([fell], NOW)["share"] is None


def test_drops_of_a_small_part_are_not_the_market() -> None:
    """Месяц видели только двадцать объявлений одного источника, а в срезе сто новых: доля была бы не о рынке."""
    old = "2026-11-01T09:00:00+00:00"
    watched = [item(k, tracks=(track([(old, 300_000)], old, D22, k),)) for k in range(20)]
    fresh = [item(k, tracks=(track([(D22, 300_000)], D22, D22, k),)) for k in range(100, 200)]
    assert m.drops(watched, NOW)["share"] == 0
    answer = m.drops([*watched, *fresh], NOW)
    assert (answer["tracked"], answer["share"]) == (20, None)


def test_construction_share_needs_known_states() -> None:
    known = [item(k) for k in range(6)] + [item(9, condition="resale", vat="none")]
    future = item(10, condition=None, vat=None, year_built=2028)
    answer = m.construction([*known, future], 2026)
    assert (answer["known"], answer["under_construction"], answer["share_new_build"]) == (8, 1, 0.875)
    silent = [item(k, condition=None, year_built=None) for k in range(20, 40)]
    assert m.construction([*known, future, *silent], 2026)["share_new_build"] is None


def test_price_is_unknown_outside_observation() -> None:
    t = replace(track([(D1, 300_000), (D10, 280_000)], D1, D10), status="removed")
    days = [date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 9), date(2026, 12, 10), date(2026, 12, 11)]
    assert [price_on(t, d) for d in days] == [None, 300_000, 300_000, 280_000, None]
    # Живое объявление обходят не каждый день: неделю его цена ещё известна.
    alive = replace(t, status="active")
    assert [price_on(alive, date(2026, 12, d)) for d in (11, 17, 18)] == [280_000, 280_000, None]


def test_new_expensive_listings_are_composition_not_growth() -> None:
    """Цены не менялись, но пришли дорогие объявления: медиана выросла, индекс — нет."""
    start, late = "2026-08-01T09:00:00+00:00", "2026-11-01T09:00:00+00:00"
    cheap = [
        item(k, price_eur=240_000, tracks=(track([(start, 240_000)], start, D22, k),)) for k in range(1, 41)
    ]
    dear = [
        item(k, price_eur=400_000, tracks=(track([(late, 400_000)], late, D22, k),)) for k in range(41, 101)
    ]
    whole = next(s for s in series([*cheap, *dear], NOW) if s["district"] == "limassol" and s["kind"] is None)
    first, last = whole["points"][0], whole["points"][-1]
    assert whole["status"] == "ok" and whole["have_days"] >= NEED_DAYS
    assert last["median_ppm2"] > first["median_ppm2"] * 1.5
    assert last["matched_index"] == 100
    assert last["mix_effect_pct"] > 50


def test_real_price_change_moves_the_index() -> None:
    start = "2026-08-01T09:00:00+00:00"
    stock = [
        item(k, price_eur=270_000, tracks=(track([(start, 300_000), (D10, 270_000)], start, D22, k),))
        for k in range(1, 41)
    ]
    last = next(s for s in series(stock, NOW) if s["kind"] == "apartment" and s["points"])["points"][-1]
    assert last["matched_index"] == 90
    assert last["mix_effect_pct"] == 0


def test_short_history_is_not_a_trend() -> None:
    stock = [replace(i, tracks=(track([(D1, i.price_eur or 0)], D1, D22, i.id),)) for i in town(100)]
    assert {s["status"] for s in series(stock, NOW)} == {"insufficient"}


def test_trend_restarts_when_the_sample_becomes_another_one() -> None:
    """Сначала 25 старых объявлений одного источника, потом сразу 200 новых: считаем с подключения."""
    old, joined = "2026-08-01T09:00:00+00:00", "2026-11-20T09:00:00+00:00"
    few = [item(k, tracks=(track([(old, 300_000)], old, D22, k),)) for k in range(25)]
    many = [item(k, tracks=(track([(joined, 300_000)], joined, D22, k),)) for k in range(100, 300)]
    whole = next(s for s in series([*few, *many], NOW) if s["district"] == "limassol" and s["kind"] is None)
    assert whole["points"][0]["day"] == "2026-11-24" and whole["points"][0]["n"] == 225
    assert (whole["status"], whole["have_days"]) == ("insufficient", 28)


def test_trend_and_note_start_with_the_new_sources() -> None:
    start, today = "2026-08-01T09:00:00+00:00", datetime(2027, 1, 2, 9, tzinfo=UTC)
    seen = today.isoformat()
    stock = [item(k, last_seen=seen, tracks=(track([(start, 300_000)], start, seen, k),)) for k in range(40)]
    analysis = Analysis({i.id: i for i in stock}, today)
    whole = next(s for s in analysis.trends["series"] if s["district"] == "limassol" and s["kind"] is None)
    assert [p["day"] for p in whole["points"]] == ["2026-12-26", "2027-01-02"]
    assert analysis.market["change"] == {"day": CHANGE.day.isoformat(), "text": CHANGE.text}
    assert Analysis(analysis.items, NOW).market["change"] is None


def test_trend_survives_an_old_gap() -> None:
    """Старая история оборвалась до новой. Раньше индекс после разрыва пропадал навсегда."""
    old, joined = "2026-06-01T09:00:00+00:00", "2026-08-10T09:00:00+00:00"
    gone = [
        replace(
            item(k),
            status="removed",
            tracks=(replace(track([(old, 300_000)], old, old, k), status="removed"),),
        )
        for k in range(40)
    ]
    stock = [item(k, tracks=(track([(joined, 300_000)], joined, D22, k),)) for k in range(100, 140)]
    whole = next(s for s in series([*gone, *stock], NOW) if s["district"] == "limassol" and s["kind"] is None)
    assert whole["status"] == "ok" and whole["points"][-1]["matched_index"] == 100


def test_index_is_not_pulled_down_by_the_price_filter() -> None:
    """Половина подешевела с 460 до 440 тыс., половина подорожала с 440 до 460. По нынешней цене остались бы первые."""
    start = "2026-08-01T09:00:00+00:00"
    down = [
        item(k, price_eur=440_000, tracks=(track([(start, 460_000), (D10, 440_000)], start, D22, k),))
        for k in range(30)
    ]
    up = [
        item(k, price_eur=460_000, tracks=(track([(start, 440_000), (D10, 460_000)], start, D22, k),))
        for k in range(50, 80)
    ]
    whole = next(s for s in series([*down, *up], NOW) if s["district"] == "limassol" and s["kind"] is None)
    assert whole["points"][-1]["matched_index"] > 100


def test_long_unconfirmed_objects_leave_the_market_like_on_the_site() -> None:
    def gone(days: int, status: str = "missing", hours: int = 0) -> Item:
        return item(500, status=status, last_seen=(NOW - timedelta(days=days, hours=hours)).isoformat())

    assert UNCONFIRMED_DAYS == export.UNCONFIRMED_DAYS
    assert gone(20).on_sale(NOW) and gone(21).on_sale(NOW)
    assert not gone(21, hours=1).on_sale(NOW)
    assert gone(40, status="active").on_sale(NOW) and not gone(0, status="removed").on_sale(NOW)

    # Двадцать потерянных с ценой вдвое ниже: ни в медиане, ни в похожих, ни в модели их нет.
    stock, far = town(), (NOW - timedelta(days=30)).isoformat()
    lost = [
        replace(i, id=i.id + 5000, status="missing", last_seen=far, price_eur=(i.price_eur or 0) // 2)
        for i in stock[:20]
    ]
    clean, mixed = (Analysis({i.id: i for i in part}, NOW) for part in (stock, [*stock, *lost]))
    assert mixed.market == clean.market
    assert mixed.valuations == clean.valuations
    assert mixed.areas == clean.areas and mixed.method == clean.method


def test_unconfirmed_object_is_an_unfinished_observation() -> None:
    """Пропало и не проверилось: до последней встречи объявление висело, но снятым его не считаем."""
    lost = [replace(i, status="missing") for i in lived(5, 30, 0, gone=False)]
    other = [replace(i, district="paphos", area_id="peyia") for i in lived(30, 20, 200)]
    row = m.rows([*lost, *lived(30, 20, 100), *other, item(900)], NOW)[0]
    assert (row["district"], row["n"]) == ("limassol", 1)
    assert row["exposure"] == {"n": 50, "median_days": 30, "basis": "first_seen", "censored": 0.6}
