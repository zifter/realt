from __future__ import annotations

import math
import random
from dataclasses import replace
from typing import Any

import pytest

from analytics.helpers import item, town
from realt.analytics import value as v
from realt.analytics.items import Item

YEAR = 2026


def judge(subject: Item, market: list[Item], noise: v.Noise | None = None) -> dict[str, object]:
    return v.value(subject, v.Pool(market, YEAR), noise)


@pytest.fixture(scope="module")
def market() -> list[Item]:
    return town()


def typical(ident: int = 9001, **changes: object) -> Item:
    """Новая квартира 80 м² по обычной для придуманного рынка цене: 4000 × 0,8^-0,25 × 80."""
    return item(ident, **({"price_eur": 338_000} | changes))


def test_model_recovers_known_rules(market: list[Item]) -> None:
    model = v.fit(market, "apartment", YEAR)
    assert model is not None
    # Площадь и число спален растут вместе, поэтому проверяем их общий вклад.
    small, large = (v.features(typical(covered_m2=m, bedrooms=b), YEAR) for m, b in ((60, 1), (110, 3)))
    effect = sum(model.beta[k] * (large[k] - small[k]) for k in ("size", "beds"))
    assert effect == pytest.approx(-0.25 * math.log(110 / 60), abs=0.05)
    gap = model.areas["zakaki"] - model.areas["germasogeia"]
    assert gap == pytest.approx(-0.223, abs=0.04)


def test_usual_cheap_and_dear(market: list[Item]) -> None:
    near = judge(typical(), market)
    assert near["verdict"] == "near"
    assert near["expected_eur"] == pytest.approx(338_000, rel=0.05)
    assert near["level"] == "area"
    cheap = judge(replace(typical(), price_eur=260_000), market)
    dear = judge(replace(typical(), price_eur=430_000), market)
    assert (cheap["verdict"], dear["verdict"]) == ("below", "above")
    assert float(str(cheap["diff_pct"])) < -15


def test_area_level_is_not_mistaken_for_a_bargain(market: list[Item]) -> None:
    """Обычная цена дешёвого района — это «как у похожих», а не выгода."""
    ordinary = replace(typical(), area_id="zakaki", price_eur=270_000)
    assert judge(ordinary, market)["verdict"] == "near"


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"price_eur": None}, "no_price"),
        ({"covered_m2": None}, "no_size"),
        ({"kind": None}, "no_size"),
        ({"area_id": None, "zone": None}, "no_area"),
        ({"covered_m2": 1200}, "outlier"),
        ({"price_eur": 900_000}, "outlier"),
        ({"covered_m2": 260, "price_eur": 700_000}, "few_peers"),
        ({"kind": "house"}, "few_peers"),
    ],
)
def test_refusals(market: list[Item], changes: dict[str, object], code: str) -> None:
    answer = judge(replace(typical(), **changes), market)  # type: ignore[arg-type]
    assert answer["refusal"] == code
    assert answer["verdict"] == "insufficient"
    assert answer["diff_pct"] is None and answer["expected_eur"] is None and answer["confidence"] is None
    assert answer["reasons"]


def test_wide_spread_is_refused() -> None:
    dice = random.Random(1)
    market = [
        item(k, price_eur=int(80 * dice.choice([1500, 2500, 4500, 8000]) * dice.uniform(0.9, 1.1)))
        for k in range(1, 160)
    ]
    assert judge(typical(), market)["refusal"] == "wide_spread"


def test_small_market_has_no_model() -> None:
    assert v.fit(town(30), "apartment", YEAR) is None
    assert judge(typical(), town(30))["refusal"] == "few_peers"


def test_twins_and_project_clones_are_not_evidence(market: list[Item]) -> None:
    """Сотня копий того же объекта и сотня одинаковых соседних квартир не меняют оценку."""
    subject = replace(typical(), price_eur=260_000)
    alone = judge(subject, market)
    copies = [replace(subject, id=20_000 + k) for k in range(100)]
    twins = judge(subject, [*market, *copies])
    assert twins["verdict"] == alone["verdict"] == "below"
    clones = [item(30_000 + k, price_eur=250_000, covered_m2=84, year_built=2026) for k in range(100)]
    peers = v.Pool([*market, *clones], YEAR).similar(subject, v.fit(market, "apartment", YEAR))[1]  # type: ignore[arg-type]
    assert sum(p.item.id >= 30_000 for p in peers) <= 1


def test_closed_source_counts_but_is_not_shown(market: list[Item]) -> None:
    closed = [replace(i, public=False) for i in market]
    answer = judge(typical(), closed)
    assert answer["n"] and not answer["peers"]
    assert judge(typical(), market)["expected_eur"] == answer["expected_eur"]


def test_subject_never_compared_with_itself(market: list[Item]) -> None:
    answer = judge(market[0], market)
    assert market[0].id not in {p["id"] for p in answer["peers"]}  # type: ignore[union-attr,index]


def test_result_does_not_depend_on_order(market: list[Item]) -> None:
    mixed = list(market)
    random.Random(3).shuffle(mixed)
    one, two = v.value_all(market, YEAR), v.value_all(mixed, YEAR)
    for ident, answer in one.items():
        assert two[ident]["verdict"] == answer["verdict"]
        assert two[ident]["diff_pct"] == pytest.approx(answer["diff_pct"], abs=0.11)


def test_removed_objects_are_neither_valued_nor_compared(market: list[Item]) -> None:
    gone = [replace(i, id=i.id + 5000, status="removed", price_eur=(i.price_eur or 0) // 2) for i in market]
    both = v.value_all([*market, *gone], YEAR)
    assert both == v.value_all(market, YEAR)


def test_noisy_segment_needs_a_bigger_gap(market: list[Item]) -> None:
    subject = replace(typical(), price_eur=285_000)
    assert judge(subject, market)["verdict"] == "below"
    unsure = judge(subject, market, noise=v.Noise(22.0, 0.0, 22.0))
    assert (unsure["verdict"], unsure["confidence"]) == ("near", "low")
    assert any("ошибается" in str(line) for line in unsure["reasons"])  # type: ignore[union-attr]


def test_missing_facts_lower_confidence(market: list[Item]) -> None:
    full = judge(typical(), market)
    blank = judge(typical(vat=None, condition=None, year_built=None), market)
    order = ["low", "medium", "high"]
    assert order.index(str(blank["confidence"])) < order.index(str(full["confidence"]))
    assert "vat_unknown" in blank["warnings"]  # type: ignore[operator]


def test_source_with_wider_area_definition_is_corrected() -> None:
    """Источник, который пишет площадь с верандами, не должен выглядеть дешёвым."""
    market = town(300)
    wide = [
        replace(i, id=i.id + 1000, covered_m2=round((i.covered_m2 or 0) * 1.3, 1), size_source="option")
        for i in town(120, seed=11)
    ]
    subject = typical(covered_m2=104, size_source="option")
    answer = judge(subject, [*market, *wide])
    assert answer["verdict"] == "near"
    assert "size_ambiguous" in answer["warnings"]  # type: ignore[operator]
    assert any("с верандами" in str(line) for line in answer["reasons"])  # type: ignore[union-attr]


def test_cheap_source_is_not_mistaken_for_wide_areas() -> None:
    """Площадь обычная, а цены всего источника ниже на 20 %: площадь не трогаем и не объявляем всё выгодным."""
    market = town(300)
    cheap = [
        replace(i, id=i.id + 1000, price_eur=round((i.price_eur or 0) * 0.8), size_source="option")
        for i in town(120, seed=11)
    ]
    assert v.inflation([*market, *cheap]) == {}
    usual = judge(typical(price_eur=270_000, size_source="option"), [*market, *cheap])
    assert usual["verdict"] == "near"
    assert "size_ambiguous" not in usual["warnings"]  # type: ignore[operator]
    assert any("Цены у этого источника" in str(line) for line in usual["reasons"])  # type: ignore[union-attr]
    assert judge(typical(price_eur=215_000, size_source="option"), [*market, *cheap])["verdict"] == "below"


def test_size_correction_disappears_with_its_cause() -> None:
    """Источник начал писать площадь без веранд: оценка та же, поправки и пояснения больше нет."""
    market, other = town(300), [replace(i, id=i.id + 1000, size_source="option") for i in town(120, seed=11)]
    wide = [replace(i, covered_m2=round((i.covered_m2 or 0) * 1.3, 1)) for i in other]
    before = judge(typical(covered_m2=104, size_source="option"), [*market, *wide])
    after = judge(typical(covered_m2=80, size_source="option"), [*market, *other])
    assert after["expected_eur"] == pytest.approx(before["expected_eur"], rel=0.05)
    assert "size_ambiguous" in before["warnings"] and "size_ambiguous" not in after["warnings"]  # type: ignore[operator]


def test_holdout_error_is_close_to_the_noise_we_added(market: list[Item]) -> None:
    misses = v.holdout(market, YEAR)
    rows = {(r["district"], r["kind"]): r for r in v.check(misses)}
    assert 2 < rows[None, None]["median_ape"] < 6  # шум 5 %, его половина — около 3,4 %
    assert rows["paphos", None]["median_ape"] is None and rows["paphos", None]["refused_share"] is None
    assert v.noise_by(misses).keys() == {("limassol", "apartment")}


def test_holdout_only_checks_the_target_range(market: list[Item]) -> None:
    assert all(m.item.in_range for m in v.holdout(market, YEAR))


def test_no_comparison_across_the_whole_district(market: list[Item]) -> None:
    """В поясе похожих нет, зато в округе полно: отказ, а не сравнение деревни с городом."""
    answer = judge(typical(area_id="omodos", zone="mountains"), market)
    assert (answer["refusal"], answer["n"]) == ("few_peers", 0)


def test_big_adjustments_lower_confidence(market: list[Item]) -> None:
    def shifts(**known: float) -> tuple[float, ...]:
        return (*(known.get(code, 0.0) for code in v.SHIFTS), 0.0)

    # Налог — точная арифметика, поэтому непохожестью не считается.
    near = v.Peer(market[0], 1.0, 4000, shifts(size=0.02, age=-0.03, vat=0.174))
    far = v.Peer(market[1], 1.0, 4000, shifts(size=0.30, age=-0.20))
    subject = typical()
    assert v.stretch([near]) == pytest.approx(0.05)
    assert v.confidence(subject, "area", [near] * 15, 0.1) == "high"
    assert v.confidence(subject, "area", [near, near, far] * 5, 0.1) == "medium"
    assert v.confidence(subject, "area", [far] * 15, 0.1) == "low"


def test_resale_against_new_builds_is_marked() -> None:
    market = [replace(i, condition="new", year_built=2026, vat="extra") for i in town()]
    answer = judge(typical(condition="resale", year_built=2024, vat="none"), market)
    assert answer["confidence"] == "low"
    assert any("сравнение неточное" in str(line) for line in answer["reasons"])  # type: ignore[union-attr]


def test_huge_gap_is_never_high_confidence(market: list[Item]) -> None:
    close, huge = (judge(replace(typical(), price_eur=p), market) for p in (290_000, 215_000))
    assert (close["verdict"], close["confidence"]) == ("below", "high")
    assert (huge["verdict"], huge["confidence"]) == ("below", "medium")
    assert any("Отличие большое" in str(line) for line in huge["reasons"])  # type: ignore[union-attr]


def test_text_matches_the_range(market: list[Item]) -> None:
    """Цена вышла за диапазон меньше чем на ошибку сравнения: вывод «как у похожих», но диапазон не приписываем."""
    answer = judge(replace(typical(), price_eur=375_000), market, noise=v.Noise(15.0, 0.0, 15.0))
    assert answer["verdict"] == "near" and answer["range_eur"][1] < 375_000  # type: ignore[index]
    assert any("немного за пределами" in str(line) for line in answer["reasons"])  # type: ignore[union-attr]
    assert "Цена в обычном диапазоне похожих." in judge(typical(), market)["reasons"]  # type: ignore[operator]


def test_usual_shift_is_not_a_bargain(market: list[Item]) -> None:
    """Если в группе ожидаемая цена обычно завышена на 25 %, то минус 20 % — это норма, а не выгода."""
    assert v.gates(None) == (-v.MIN_GAP, v.MIN_GAP)
    floor, ceiling = v.gates(v.Noise(26.0, 25.0, 10.0))
    assert floor == pytest.approx(-0.30) and ceiling == v.MIN_GAP
    subject = replace(typical(), price_eur=270_000)
    assert judge(subject, market)["verdict"] == "below"
    answer = judge(subject, market, noise=v.Noise(26.0, 25.0, 10.0))
    assert answer["verdict"] == "near"
    assert any("обычно завышена" in str(line) for line in answer["reasons"])  # type: ignore[union-attr]


def test_noise_separates_shift_from_spread() -> None:
    errors = [0.20 + 0.01 * (k % 5 - 2) for k in range(25)]
    noise = v.noise_by([v.Miss(item(k), e, "low") for k, e in enumerate(errors)])["limassol", "apartment"]
    assert noise.error == pytest.approx(20) and noise.shift == pytest.approx(20)
    assert noise.spread == pytest.approx(100 * 0.01 / 1.2, abs=0.01)
    assert v.noise_by([v.Miss(item(k), 0.1, "low") for k in range(5)]) == {}


def test_money_looks_like_on_the_site(market: list[Item]) -> None:
    assert v.money(365_000) == "365\u202f000\u00a0€"
    texts = " ".join(map(str, judge(typical(), market)["reasons"]))  # type: ignore[call-overload]
    assert f"{402_220:_}".replace("_", "\u202f") + "\u00a0€" in texts and "€3" not in texts


def taxed_town() -> list[Item]:
    """Новостройки «+ НДС», а вторичка стоит столько же вместе с налогом: 300 000 € «+ НДС» против 357 000 €."""
    return [
        replace(i, vat="none", price_eur=round((i.price_eur or 0) * 1.19)) if i.condition == "resale" else i
        for i in town(400)
    ]


def test_price_with_tax_inside_is_not_equal_to_price_plus_tax() -> None:
    """Та же сумма в объявлении: у соседей налог сверху, а здесь его платить не нужно."""
    market = taxed_town()
    plus, free = (judge(typical(price_eur=338_000, vat=mark), market) for mark in ("extra", "none"))
    assert plus["verdict"] == "near"
    assert free["verdict"] == "below"
    assert float(str(free["diff_pct"])) == pytest.approx((1 / 1.19 - 1) * 100, abs=4)
    # Равные полные цены — равный вывод, как бы продавец их ни записал.
    same = judge(typical(price_eur=402_220, vat="none"), market)
    assert same["diff_pct"] == pytest.approx(plus["diff_pct"], abs=1)


def test_expected_price_is_given_both_ways() -> None:
    answer = judge(typical(price_eur=338_000, vat="extra"), taxed_town())
    assert answer["expected_full_eur"] == pytest.approx(float(str(answer["expected_eur"])) * 1.19, abs=1500)
    low, high = answer["range_full_eur"]  # type: ignore[misc]
    assert low < 402_220 < high
    peer = answer["peers"][0]  # type: ignore[index]
    assert peer["full_eur"] == pytest.approx(
        peer["price_eur"] * (1.19 if peer["vat"] == "extra" else 1), abs=1
    )
    assert any("прибавили 19 %" in str(line) for line in answer["reasons"])  # type: ignore[union-attr]


def test_silent_new_homes_are_compared_as_they_are_priced() -> None:
    """Застройщики без пометки просят столько же, сколько соседи «+ НДС»: это обычная цена, а не выгода."""
    market = [replace(i, vat=None) if i.id % 4 == 1 else i for i in taxed_town()]
    model = v.fit(market, "apartment", YEAR)
    assert model and model.beta["vat_silent"] == pytest.approx(-math.log(1.19), abs=0.04)
    silent: Any = judge(typical(price_eur=338_000, vat=None), market)
    assert silent["verdict"] == "near"
    # Ожидаемая цена тоже без налога, как в объявлении, а полной цены не выдумываем.
    assert silent["expected_eur"] == pytest.approx(338_000, rel=0.04)
    assert silent["expected_full_eur"] is None and silent["range_full_eur"] is None
    text = " ".join(silent["reasons"])
    assert "скорее всего, добавится" in text and "€ без НДС, здесь" in text
    assert "только если НДС уже внутри" in text, "без налога 338 000 € были бы выгодой, и это сказано"


@pytest.mark.parametrize("price", range(230_000, 480_000, 10_000))
def test_unnamed_tax_changes_neither_the_verdict_nor_the_gap(price: int) -> None:
    """Станет известно, что НДС сверху, — вывод останется тем же. «Дешевле» на молчании о налоге не держится."""
    market = [replace(i, vat=None) if i.id % 4 == 1 else i for i in taxed_town()]
    silent: Any = judge(typical(price_eur=price, vat=None), market)
    named: Any = judge(typical(price_eur=price, vat="extra"), market)
    assert (silent["verdict"], silent["diff_pct"]) == (named["verdict"], named["diff_pct"])
    assert silent["expected_eur"] == named["expected_eur"]
    assert "vat_unknown" in silent["warnings"] or silent["refusal"]


def test_ordinary_price_is_not_promised_to_be_a_bargain() -> None:
    """Рядом такие же за те же деньги, и налог внутри этого не меняет: подсказки «дешевле, если НДС внутри» нет."""
    subject = typical(price_eur=338_000, vat=None)
    hint = "только если НДС уже внутри"
    assert hint in " ".join(judge(subject, taxed_town())["reasons"])  # type: ignore[arg-type]
    size = subject.covered_m2 or 0
    # Ещё две дюжины новых квартир просторнее этой и не дороже: налог у них уже внутри.
    rivals = [
        replace(
            subject,
            id=5000 + n,
            covered_m2=round(size * (1 + n / 90), 1),
            price_eur=300_000 + 5_000 * (n % 8),
            vat="none",
        )
        for n in range(1, 25)
    ]
    answer: Any = judge(subject, [*taxed_town(), *rivals])
    assert answer["verdict"] == "near" and hint not in " ".join(answer["reasons"])


def test_dear_only_with_the_tax_is_said_carefully() -> None:
    market = taxed_town()
    dear: Any = judge(typical(price_eur=390_000, vat=None), market)
    assert (dear["verdict"], dear["confidence"]) == ("above", "low")
    assert any("Если он уже внутри, цена обычная" in line for line in dear["reasons"])
    assert judge(typical(price_eur=390_000), market)["confidence"] != "low"
    both = judge(typical(price_eur=520_000, vat=None), market)
    assert both["verdict"] == "above" and both["confidence"] != "low", "дорого в обоих случаях"


def test_unknown_home_is_cheap_only_if_it_is_cheap_as_a_new_one_too() -> None:
    """Ни НДС, ни состояния: это может быть и вторичка, и новостройка, к цене которой добавят налог."""
    unsaid = {"vat": None, "condition": None, "year_built": None}
    # Дома без пометок стоят как новые вместе с налогом: цена без налога рядом с ними кажется выгодной.
    market = [
        replace(i, **unsaid, price_eur=round((i.price_eur or 0) * 1.19)) if i.id % 4 == 1 else i
        for i in taxed_town()
    ]
    pool = v.Pool(market, YEAR)
    seen = set()
    for price in range(230_000, 400_000, 5_000):
        subject = typical(price_eur=price, **unsaid)
        answer = v.value(subject, pool)
        plain = v._judge(subject, subject, pool, None)
        taxed = v._judge(replace(subject, vat="extra"), subject, pool, None)
        assert (answer["verdict"] == "below") == (plain["verdict"] == taxed["verdict"] == "below")
        assert answer["verdict"] == "insufficient" or v.UNSAID in answer["reasons"][-1]
        if plain["verdict"] == "below" and taxed["verdict"] != "insufficient":
            seen.add(taxed["verdict"])
            assert answer["diff_pct"] == max(plain["diff_pct"], taxed["diff_pct"]), "отличие берём меньшее"
    assert seen == {"below", "near", "above"}, (
        "с налогом цена бывает какой угодно, а «дешевле» — только в одном случае"
    )


def test_silent_neighbours_do_not_shift_the_comparison() -> None:
    """Среди похожих всё больше молчащих о налоге, а ожидаемая полная цена стоит на месте."""
    market = taxed_town()
    subject = typical(price_eur=338_000)
    named: Any = judge(subject, market)
    for silent in ({1}, {1, 3, 5}):  # четверть и три четверти новостроек
        mixed: Any = judge(subject, [replace(i, vat=None) if i.id % 8 in silent else i for i in market])
        assert mixed["expected_full_eur"] == pytest.approx(named["expected_full_eur"], rel=0.03)
    unnamed = [p for p in mixed["peers"] if p["vat_likely"]]
    assert unnamed and all(p["full_eur"] == p["price_eur"] for p in unnamed), "их цену показываем как есть"


def test_tax_included_in_a_new_home_is_not_sold_as_a_bargain() -> None:
    answer = judge(typical(price_eur=338_000, vat="included"), taxed_town())
    assert answer["confidence"] == "low"
    assert any("пометка часто ошибочна" in str(line) for line in answer["reasons"])  # type: ignore[union-attr]


def test_tax_is_a_separate_factor() -> None:
    """Вторичку сравнили с новостройками: налог назван налогом, а не «состоянием»."""
    new = [i for i in taxed_town() if i.condition != "resale"]
    old = [i for i in taxed_town() if i.condition == "resale"][:40]
    answer = judge(typical(condition="resale", year_built=2024, vat="none", price_eur=390_000), [*new, *old])
    factors = {f["code"]: f["pct"] for f in answer["factors"]}  # type: ignore[union-attr,index]
    assert factors["vat"] < -5  # среди похожих есть и вторичка


def test_never_more_reasons_than_the_contract_allows(market: list[Item]) -> None:
    subject = typical(price_eur=230_000, vat=None, condition=None, year_built=None, area_conflict=True)
    answer = judge(subject, market, noise=v.Noise(15.0, 12.0, 2.0))
    assert len(answer["reasons"]) <= v.MAX_REASONS  # type: ignore[arg-type]


def test_half_a_house_is_not_compared_with_detached_houses() -> None:
    home = {"kind": "house", "covered_m2": 150, "bedrooms": 3, "plot_m2": 300}
    whole = item(1, subtype="detached", **home)
    half = item(2, subtype="semi_detached", **home)
    said = item(3, subtype="villa", shares_wall=True, **home)  # «Semi-detached villa»
    plain = item(4, subtype=None, **home)
    assert v.other_walls(whole, half) and v.other_walls(whole, said)
    assert not v.other_walls(half, said) and not v.other_walls(plain, half), "вид не назван — не судим"
    assert item(5).attached is None, "квартиру домом не меряем"


def test_houses_get_peers_with_the_same_walls() -> None:
    whole = [
        replace(
            i, id=i.id + 10_000, kind="house", subtype="detached", covered_m2=150, plot_m2=300, price_eur=p
        )
        for i, p in ((i, 480_000 + 1_000 * (i.id % 40)) for i in town())
    ]
    halves = [
        replace(i, id=i.id + 10_000, subtype="semi_detached", price_eur=(i.price_eur or 0) - 150_000)
        for i in whole[::2]
    ]
    market = [*whole, *halves]
    answer = judge(replace(halves[0], id=1), market)
    peers = {p["id"] for p in answer["peers"]}  # type: ignore[attr-defined]
    assert peers and peers <= {i.id for i in halves}
    assert answer["verdict"] == "near", "рядом с отдельными домами половина выглядела бы выгодной"


def test_another_area_in_the_title_lowers_confidence(market: list[Item]) -> None:
    """Цена обычна для Закаки, где дешевле, но в поле района стоит Гермасойя."""
    subject = typical(area_id="germasogeia", price_eur=275_000)
    plain = judge(subject, market)
    assert plain["verdict"] == "below" and plain["confidence"] != "low"
    named = judge(replace(subject, named_areas=("zakaki",)), market)
    assert named["confidence"] == "low" and "area_ambiguous" in named["warnings"]  # type: ignore[operator]
    assert any("В заголовке назван другой район" in line for line in named["reasons"])  # type: ignore[attr-defined]
    # Вывод одинаков с любым из районов — сомневаться не в чем.
    cheap = replace(subject, price_eur=338_000, area_id="zakaki", named_areas=("zakaki",))
    assert judge(cheap, market)["confidence"] != "low"


def flat(ident: int, **changes: object) -> Item:
    return item(ident, **({"covered_m2": 80 + 2 * ident} | changes))


@pytest.mark.parametrize(
    ("changes", "same"),
    [
        ({}, 2),
        ({"size": 92}, 2),  # просторнее за те же деньги
        ({"size": 92, "price_eur": 330_000}, 0),
        ({"price_eur": 345_000}, 0),
        ({"bedrooms": 3}, 0),
        ({"size": 62, "price_eur": 230_000}, 0),  # теснее — уже не такое же
    ],
)
def test_same_homes_at_the_same_price(changes: dict[str, object], same: int) -> None:
    size = int(str(changes.pop("size", 80)))
    others = [flat(n, **{"covered_m2": size + 2 * n} | changes) for n in (2, 3)]
    assert v.twins(flat(1, covered_m2=80), others).same == same


def test_usual_price_needs_a_fifth_of_the_same_homes() -> None:
    mine, same = flat(1), [flat(2), flat(3)]
    dear = [flat(n, covered_m2=80 + n / 2, price_eur=400_000 + 5_000 * n) for n in range(4, 24)]
    assert v.twins(mine, [*same, *dear[:8]]).usual
    assert not v.twins(mine, [*same, *dear]).usual, "двое из двадцати двух — цена всё-таки низкая"
    assert not v.twins(mine, dear).usual and not v.twins(mine, []).usual


def test_old_and_new_resale_are_not_twins() -> None:
    def resale(ident: int, year: int | None) -> Item:
        return flat(ident, condition="resale", year_built=year)

    assert v.twins(resale(1, 2012), [resale(2, 1995), resale(3, 1996)]) == (0, 0)
    assert v.twins(resale(1, 2012), [resale(2, 2010), resale(3, None)]).same == 2, (
        "без года — может быть такая же"
    )
    assert v.twins(resale(1, 2012), [resale(2, 2023)]).same == 1, (
        "новее за те же деньги — тем более не выгода"
    )


def test_silent_tax_does_not_look_like_a_discount() -> None:
    mine, others = flat(1, vat=None), [flat(n, price_eur=305_000) for n in (2, 3)]
    assert mine.full_ppm2 and others[0].full_ppm2 and mine.full_ppm2 < 0.9 * others[0].full_ppm2
    assert v.twins(mine, others).usual, "новостройка молчит о налоге, а он, скорее всего, добавится"


def test_low_price_repeated_next_door_is_usual(market: list[Item], monkeypatch: pytest.MonkeyPatch) -> None:
    cheap = typical(price_eur=275_000)
    alone = judge(cheap, market)
    assert alone["verdict"] == "below" and "usual_price" not in alone["warnings"]  # type: ignore[operator]
    crowd = [typical(9100 + n, price_eur=276_000 + 100 * n, covered_m2=80 + n / 2) for n in range(1, 13)]
    # Сами похожие те же, что были: проверяем правило, а не сдвиг середины.
    monkeypatch.setattr(v.Pool, "around", lambda *_: crowd)
    answer: Any = judge(cheap, market)
    assert answer["verdict"] == "near" and answer["confidence"] in ("medium", "low")
    assert "usual_price" in answer["warnings"]
    assert any("цена обычная, а не выгодная" in line for line in answer["reasons"])


def test_house_called_a_half_elsewhere() -> None:
    home = {"kind": "house", "covered_m2": 150, "bedrooms": 3}
    mine = item(1, subtype="detached", **home)
    half = item(2, subtype="semi_detached", **home | {"covered_m2": 150.5}, price_eur=310_000)
    assert v.half_elsewhere(mine, [half]) and not v.half_elsewhere(half, [mine])
    assert not v.half_elsewhere(mine, [replace(half, covered_m2=190)])


def test_too_large_for_its_bedrooms_is_a_question(market: list[Item]) -> None:
    answer = judge(typical(covered_m2=124, bedrooms=2, price_eur=480_000), market)
    assert "size_large" in answer["warnings"] and answer["confidence"] == "low"  # type: ignore[operator]
    assert any("вместе с верандами" in line for line in answer["reasons"])  # type: ignore[attr-defined]
    assert "size_large" not in judge(typical(), market)["warnings"]  # type: ignore[operator]


def test_cheap_resale_without_a_year_is_not_a_sure_bargain(market: list[Item]) -> None:
    old = typical(condition="resale", vat="none", price_eur=255_000, year_built=2016)
    assert judge(old, market)["verdict"] == "below" and judge(old, market)["confidence"] != "low"
    assert judge(replace(old, year_built=None), market)["confidence"] == "low"
