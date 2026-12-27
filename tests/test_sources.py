"""Разбор страниц. Примеры придуманы: повторяют устройство страниц, но не чужое содержимое."""

from __future__ import annotations

import json

import pytest

from realt.http import FetchError
from realt.model import Gone, Observation, Segment
from realt.sources import offer
from realt.sources.estatebud import Kadis, Option, Purple, place_area
from realt.sources.registry import all_meta, public_ids

SEGMENT = Segment(id="s", district="paphos", kind="apartment", price_min=200_000, price_max=450_000)

OFFER_CARD = """<article class="list-item"><a href="/en/some-flat/21-1234567/">x</a>
<div class="cls-title">2 bedroom apartment</div><div class="price">€310,000</div><div class="beds">2</div>
<div class="covered">85 m²</div><div class="year">2019</div><div class="cat-name">Location: Tala, Paphos District</div>
</article><a href="?page=3">3</a>"""

OFFER_DETAIL = """<script type="application/ld+json">%s</script>
<table class="tmp_list"><tr><td>Pool:</td><td>Yes (shared)</td></tr></table>
<div id="geo_map_radius" data-lat="34.83" data-lon="32.43"></div>
<div class="e_b">Information from owner. Title deeds available. No VAT.</div>"""

LD = {
    "@type": "RealEstateListing", "name": "2 bedroom apartment",
    "about": {
        "@type": "Apartment", "numberOfBedrooms": 2, "yearBuilt": 2019, "floorSize": {"value": 85, "unitCode": "MTK"},
        "address": {"addressLocality": "Tala", "addressRegion": "Paphos"},
    },
    "offers": {"price": 310000, "priceCurrency": "EUR", "seller": {"@type": "Person", "name": "Частное Лицо"}},
}  # fmt: skip


def test_offer_list() -> None:
    page = offer.parse_list(OFFER_CARD, SEGMENT)
    assert (page.cards, page.pages) == (1, 3)
    obs = page.observations[0]
    assert obs.key == "1234567"
    assert (obs.get("price_eur"), obs.get("bedrooms"), obs.get("covered_m2")) == (310_000, 2, 85)
    assert (obs.get("area_raw"), obs.get("district"), obs.get("year_built")) == ("Tala", "paphos", 2019)


def test_offer_detail_keeps_facts_but_not_private_seller() -> None:
    obs = offer.parse_detail(
        OFFER_DETAIL % json.dumps(LD), "1234567", "https://www.offer.com.cy/en/x/21-1234567/"
    )
    assert (obs.get("lat"), obs.get("pool"), obs.get("vat"), obs.get("title_deed")) == (
        34.83,
        "shared",
        "none",
        True,
    )
    assert "Частное" not in obs.model_dump_json()


@pytest.mark.parametrize(
    ("rows", "refs"),
    [
        ({"Listing ID": "852823", "Ref. ID": "85303"}, ["85303"]),
        ({"Listing ID": "33286"}, ["33286"]),  # так страница выглядела до 23 декабря 2026
        ({"Listing ID": "852823"}, None),  # собственный номер Offer — не номер агентства
    ],
)
def test_offer_own_number_is_not_the_agency_number(rows: dict[str, str], refs: list[str] | None) -> None:
    table = "".join(f"<tr><td>{k}:</td><td><strong>{v}</strong></td></tr>" for k, v in rows.items())
    page = (OFFER_DETAIL % json.dumps(LD)).replace("</table>", f"{table}</table>")
    assert offer.parse_detail(page, "852823", "https://www.offer.com.cy/en/x/21-852823/").get("refs") == refs


def test_offer_price_note_and_plot() -> None:
    page = """<script type="application/ld+json">%s</script>
    <p class="ad_price">Price: €430.000 <small>(VAT excluded)</small></p><table class="tmp_list">
    <tr><td>Plot area (sqm)</td><td>241 m²</td></tr><tr><td>Energy Efficiency</td><td>A+</td></tr></table>"""
    obs = offer.parse_detail(page % json.dumps(LD), "1", "https://www.offer.com.cy/en/x/21-1/")
    assert (obs.get("vat"), obs.get("plot_m2"), obs.get("energy")) == ("extra", 241, "A+")


PLAIN = """<a class="back-btn" href="/en/apartments/for-sale/bedroom-2/">More</a>
<h1 id="detClsHeader">2 bedroom apartment</h1>%s<p class="ad_price">Price: &euro;310.000</p>
<table class="tmp_list"><tr><td>Property Area (m²)</td><td>85 m²</td></tr><tr><td>Bedroom(s)</td><td>2</td></tr>
<tr><td>Construction Year</td><td>2019</td></tr><tr><td>Ref. ID:</td><td>4001</td></tr></table>"""


def test_offer_says_removed_on_an_ordinary_page() -> None:
    page = PLAIN % "<p><strong>This classified is no longer available.</strong></p>"
    assert offer.parse_detail(page, "1", "https://www.offer.com.cy/en/x/21-1/") == Gone(reason="not_exists")


def test_offer_card_without_region_is_alive() -> None:
    """Продавец убрал район, и Offer убрал JSON-LD. Объявление при этом открывается."""
    obs = offer.parse_detail(PLAIN % "", "1", "https://www.offer.com.cy/en/x/21-1/")
    assert isinstance(obs, Observation)
    names = ("kind", "price_eur", "bedrooms", "covered_m2", "year_built", "refs", "district")
    assert [obs.get(n) for n in names] == ["apartment", 310_000, 2, 85, 2019, ["4001"], None]


def test_changed_page_is_error_not_removal() -> None:
    with pytest.raises(FetchError):
        offer.parse_detail(
            "<html><body>Новый дизайн</body></html>", "1", "https://www.offer.com.cy/en/x/21-1/"
        )


def test_empty_catalog_is_error() -> None:
    with pytest.raises(FetchError):
        offer.parse_list("<html><div class='list-cls-box'></div></html>", SEGMENT)


def agency(status: str = "Resale", extra: str = "") -> str:
    rows = {
        "Type": "Apartment",
        "Bedrooms": "2",
        "Bathrooms": "1",
        "Covered": "94m²",
        "Covered veranda": "19m²",
    }
    cells = "".join(f"<div>{k}:</div><div>{v}</div>" for k, v in ({"Status": status} | rows).items())
    return f"<body><h1>Flat</h1><div>€ 310,000</div><div>+ VAT</div>{cells}{extra}</body>"


def test_agency_detail() -> None:
    obs = Kadis().parse_detail(agency(), "7", "https://kadis.com.cy/property-7/")
    assert isinstance(obs, Observation)
    assert (obs.get("price_eur"), obs.get("vat"), obs.get("bedrooms"), obs.get("covered_m2")) == (
        310_000,
        "extra",
        2,
        94,
    )
    assert obs.facts["covered_m2"][0].raw == "covered: 94m²"


def test_option_area_excludes_veranda() -> None:
    obs = Option().parse_detail(agency(), "7", "https://optionestates.com/property-7/")
    assert isinstance(obs, Observation)
    assert obs.get("covered_m2") == 75
    assert "19m²" in obs.facts["covered_m2"][0].raw


@pytest.mark.parametrize(
    ("html", "reason"),
    [
        ("<p>Property ID does not exist</p>", "not_exists"),
        (agency("Sold"), "sold"),
        (agency("Reserved"), "reserved"),
    ],
)
def test_explicit_end_of_sale(html: str, reason: str) -> None:
    assert Purple().parse_detail(html, "7", "https://purpleinternational.eu/property/7") == Gone(
        reason=reason
    )


def test_sold_neighbour_does_not_end_the_sale() -> None:
    similar = '<div class="similar-properties"><span class="badge">Sold</span></div>'
    listing = (
        '<div class="estatebud-listing"><div class="estatebud-column"><i class="label">Sold</i></div></div>'
    )
    for extra in (similar, listing):
        page = Option().parse_detail(agency(extra=extra), "7", "https://optionestates.com/property-7/")
        assert isinstance(page, Observation)


@pytest.mark.parametrize("place", ["Limassol, Ypsonas", "Ypsonas, Limassol", "Ypsonas"])
def test_place_order_does_not_matter(place: str) -> None:
    assert place_area(place) == "Ypsonas"


def test_every_source_explains_its_access() -> None:
    assert all(len(m.policy) > 30 and m.checked_on for m in all_meta())
    assert "fox" not in public_ids() and "bazaraki" not in public_ids()
