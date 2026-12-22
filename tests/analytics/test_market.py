from __future__ import annotations

from dataclasses import replace

from analytics.helpers import NOW, item, town, track
from realt.analytics import market as m
from realt.analytics.trends import NEED_DAYS, price_on, series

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


def test_exposure_without_known_start_is_empty() -> None:
    assert m.exposure([item(k) for k in range(30)], NOW)["n"] == 0


def test_exposure_counts_sold_until_removal_and_reports_censoring() -> None:
    live = [item(k, listed_at=D10) for k in range(6)]
    sold = [item(k, listed_at=D1, status="removed", ended_at=D10) for k in range(6, 8)]
    answer = m.exposure([*live, *sold], NOW)
    assert answer == {"n": 8, "median_days": 12, "basis": "first_seen", "censored": 0.75}


def test_exposure_does_not_mix_two_kinds_of_dates() -> None:
    boards = [item(k, published_at=D1) for k in range(9)]
    answer = m.exposure([*boards, item(10, listed_at=D22)], NOW)
    assert (answer["basis"], answer["n"], answer["median_days"]) == ("published", 9, 21)


def test_auto_refreshed_dates_make_exposure_unknown() -> None:
    boards = [item(k, published_at=D1) for k in range(20)]
    few = [item(k, refreshed=True) for k in range(30, 35)]
    assert m.exposure([*boards, *few], NOW)["median_days"] == 21
    assert m.exposure([*boards, *few, item(40, refreshed=True)], NOW)["n"] == 0


def test_drops_need_two_days_of_watching() -> None:
    once = item(1, tracks=(track([(D1, 300_000), (D1[:12] + "8" + D1[13:], 290_000)], D1, D1),))
    fell = item(2, tracks=(track([(D1, 300_000), (D10, 270_000)], D1, D22),))
    same = [item(k, tracks=(track([(D1, 300_000)], D1, D22),)) for k in range(3, 22)]
    answer = m.drops([once, fell, *same])
    assert (answer["n"], answer["tracked"], answer["share"]) == (1, 20, 0.05)
    assert answer["median_pct"] is None
    assert m.drops([fell])["share"] is None


def test_construction_share_needs_known_states() -> None:
    known = [item(k) for k in range(6)] + [item(9, condition="resale", vat="none")]
    future = item(10, condition=None, vat=None, year_built=2028)
    answer = m.construction([*known, future], 2026)
    assert (answer["known"], answer["under_construction"], answer["share_new_build"]) == (8, 1, 0.875)
    silent = [item(k, condition=None, year_built=None) for k in range(20, 40)]
    assert m.construction([*known, future, *silent], 2026)["share_new_build"] is None


def test_price_is_unknown_outside_observation() -> None:
    from datetime import date

    t = track([(D1, 300_000), (D10, 280_000)], D1, D10)
    days = [date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 9), date(2026, 12, 10), date(2026, 12, 11)]
    assert [price_on(t, d) for d in days] == [None, 300_000, 300_000, 280_000, None]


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
