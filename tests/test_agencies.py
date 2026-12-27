"""Агентства, подключённые вторыми. Страницы придуманы: повторяют устройство сайтов, но не чужое содержимое."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from realt.http import Client, FetchError
from realt.ingest import Ingest
from realt.model import Gone, Kind, ListPage, Observation, Segment
from realt.sources import sunshine
from realt.sources.base import Source
from realt.sources.estatebud import CyprusProperties, Domus
from realt.sources.paphos import BuyCyprus, Olugio
from realt.sources.registry import public_ids
from realt.sources.sunshine import Sunshine


def segment(kind: Kind = "apartment", district: str | None = "paphos") -> Segment:
    return Segment.model_validate(
        {"id": "s", "district": district, "kind": kind, "price_min": 200_000, "price_max": 450_000}
    )


def online(
    db: sqlite3.Connection, source: Source, answer: Callable[[httpx.Request], httpx.Response]
) -> Client:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404) if request.url.path == "/robots.txt" else answer(request)

    transport = httpx.MockTransport(handle)
    return Client(db, source.meta.id, source.hosts, transport=transport, sleep=lambda _: None)


def observed(answer: Observation | Gone) -> Observation:
    assert isinstance(answer, Observation)
    return answer


# --- Sunshine Luxury Villas

SITE = "https://www.sunshineluxuryvillas.com/properties-for-sale-cyprus"


def sunshine_card(ref: str = "AB-12", sort: str = "Apartment", price: str = "€ 210,000", **data: str) -> str:
    values = {
        "type": sort, "is-poa": "0", "reference": ref, "region": "Paphos", "town-city": "Tala", "bedrooms": "1",
        "bathrooms": "1", "area-covered": "71",
    } | {name.replace("_", "-"): value for name, value in data.items()}  # fmt: skip
    attributes = " ".join(f'data-property-{name}="{value}"' for name, value in values.items())
    return f"""<div class="property-listing-card"><a href="{SITE}/{sort}-in-Tala-ref{ref}"></a>
    <div {attributes} data-card-type="main"></div><h4 class="property-listing-price">{price}</h4></div>"""


def sunshine_list(*cards: str, total: int | None = None) -> str:
    count = len(cards) if total is None else total
    return f'<h3 class="property-listing-actual-count">{count} properties available.</h3>{"".join(cards)}'


def sunshine_page(*lines: str, size: str = "71", pool: str = "No", price: str = "€ 210,000") -> str:
    icons = "".join(
        f'<li><img title="{name}"><span>{value}</span></li>'
        for name, value in (("Bed Rooms", "1"), ("Bath Rooms", "1"), ("Area Size", size))
    )
    return f"""<div class="single-property-title"><h1>Apartment in Tala</h1></div>
    <div class="property-sku"><h4>{price}</h4></div>
    <div class="single-property-icons"><ul>{icons}<li><svg><title>Pool</title></svg><span>{pool}</span></li></ul></div>
    <div class="property-description">{"".join(f"<p>{line}</p>" for line in lines)}</div>
    <script>const location = {{ lat: 34.84, lng: 32.43 }};</script>"""


def test_sunshine_list() -> None:
    page = sunshine.parse_list(
        sunshine_list(
            sunshine_card(price='€ 210,000 <span class="vat-label">+VAT</span>'),
            sunshine_card("ST-1", "Studio"),
            sunshine_card("PL-1", "Plot"),
            sunshine_card("PO-1", is_poa="1"),
        ),
        segment(),
    )
    assert (page.total, page.cards, [o.key for o in page.observations]) == (4, 4, ["AB-12", "ST-1"])
    flat, studio = page.observations
    assert flat.url == f"{SITE}/Apartment-in-Tala-refAB-12/"
    assert (flat.get("price_eur"), flat.get("vat"), flat.get("bedrooms"), flat.get("area_raw")) == (
        210_000,
        "extra",
        1,
        "Tala",
    )
    assert flat.get("covered_m2") is None  # в списке площадь бывает вместе с верандами
    assert (studio.get("bedrooms"), studio.get("subtype")) == (0, "studio")


def test_sunshine_number_is_not_cut_and_the_address_opens() -> None:
    page = sunshine.parse_list(
        sunshine_list(
            sunshine_card("AB-1/101-102"),
            sunshine_card("AB-A1(B)"),
            sunshine_card("AB-3&amp;4"),
            sunshine_card("AB-7", town_city="").replace("-in-Tala-", "-in--"),
        ),
        segment(),
    )
    assert [o.key for o in page.observations] == ["AB-1/101-102", "AB-A1(B)", "AB-3&4", "AB-7"]
    assert page.observations[0].url == f"{SITE}/Apartment-in-Tala-refAB-1/101-102/"
    assert page.observations[3].url == f"{SITE}/Apartment-in-Paphos-refAB-7/"


def test_sunshine_never_opens_numbers_with_a_slash(db: sqlite3.Connection) -> None:
    source = Sunshine()
    client = Client(
        db, "sunshine", source.hosts, transport=httpx.MockTransport(lambda _: httpx.Response(404)), sleep=lambda _: None
    )  # fmt: skip
    assert source.detail(client, "AB-1", f"{SITE}/Villa-in-Tala-refAB-1/") == Gone(reason="http_404")
    with pytest.raises(FetchError, match="косой чертой"):
        source.detail(client, "AB-1/2", f"{SITE}/Villa-in-Tala-refAB-1/2/")


def test_sunshine_nothing_found_is_not_a_broken_page() -> None:
    page = sunshine.parse_list("<p>No properties match your search</p>", segment())
    assert (page.total, page.cards) == (0, 0)
    for broken in (
        "<p>Новый дизайн</p>",
        sunshine_list(total=30),
        "<div class='property-listing-card'></div>",
    ):
        with pytest.raises(FetchError):
            sunshine.parse_list(broken, segment())


def test_sunshine_detail() -> None:
    page = sunshine_page(
        "Status: Resale. Move-In Ready", "Build year – 2011", "Title Deeds - Available", "VAT: Not Applicable",
        "Floor: 1st Floor", "Covered Internal Area: 55 m²", "Covered Veranda: 7 m²", "Total Area: 62 m²",
        "Furnishing: Fully Furnished", "Energy rating: Class A", "Parking: Covered", pool="Communal",
    )  # fmt: skip
    obs = observed(sunshine.parse_detail(page, "AB-12", f"{SITE}/Apartment-in-Tala-refAB-12"))
    expected = {
        "kind": "apartment", "price_eur": 210_000, "vat": "none", "bedrooms": 1, "bathrooms": 1, "covered_m2": 55,
        "veranda_m2": 7,
        "year_built": 2011, "condition": "resale", "title_deed": True, "floor": 1, "furnished": "full",
        "energy": "A", "pool": "shared", "lat": 34.84, "lng": 32.43,
    }  # fmt: skip
    assert {name: obs.get(name) for name in expected} == expected


@pytest.mark.parametrize(
    ("lines", "size", "area"),
    [
        (("Property Area – 86 m2",), "86", 86),
        (("Internal Area: 50 m²", "Total Area: 71 m²"), "71", 50),
        (("Covered Area: 47 m²", "Total Covered Area: 62 m²"), "62", 47),
        (("Total Area – 45m²",), "35", 35),
        (("Total Area: 71 m²",), "71", None),  # с верандами и общими зонами, а сколько их — не сказано
        (("Covered Veranda: 12 m²",), "71", None),
        ((), "71", 71),
    ],
)
def test_sunshine_area_is_internal(lines: tuple[str, ...], size: str, area: float | None) -> None:
    obs = observed(sunshine.parse_detail(sunshine_page(*lines, size=size), "AB-12", f"{SITE}/x-refAB-12"))
    assert obs.get("covered_m2") == area


@pytest.mark.parametrize(
    ("raw", "floor"), [("2", 2), ("3rd", 3), ("Ground Floor", 0), ("First floor", 1), ("1 & 2", None)]
)
def test_sunshine_floor(raw: str, floor: int | None) -> None:
    obs = observed(sunshine.parse_detail(sunshine_page(f"Floor: {raw}"), "AB-12", f"{SITE}/x-refAB-12"))
    assert obs.get("floor") == floor


def test_sunshine_reads_every_page(db: sqlite3.Connection) -> None:
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        query = parse_qs(urlsplit(str(request.url)).query)
        asked.append(query)
        number = int(query.get("property_page", ["1"])[0])
        cards = [sunshine_card(f"P{number}-{n}") for n in range(15 if number < 3 else 2)]
        return httpx.Response(200, text=sunshine_list(*cards, total=32))

    source = Sunshine()
    pages = list(source.scan(online(db, source, answer), segment()))
    assert [(p.cards, p.total, p.pages) for p in pages] == [(15, 32, 3), (15, 32, 3), (2, 32, 3)]
    assert len({o.key for p in pages for o in p.observations}) == 32
    assert asked[0] == {
        "region": ["paphos"], "property_types[]": ["Apartment", "Penthouse", "Studio"],
        "min_price": ["200000"], "max_price": ["450000"],
    }  # fmt: skip


# --- Buy Cyprus и Olugio


def paphos_card(ref: str, stamp: str = "", price: str = "€210,000", sort: str = "town-house") -> str:
    return f"""<a href="properties/{sort}-for-sale-in-kato-paphos-paphos-ref-{ref}" class="property_listing">
    <span class="stamp">{stamp}</span><img src="media/{ref}.jpg"><span class="price">{price} <small>Ref. {ref}</small></span>
    <span title="2 Bedrooms"><i></i> 2</span> 95m² Covered</a>"""


def paphos_page(
    *hints: str, price: str = "€210,000", status: str = "For Sale", title: str = "", more: str = ""
) -> str:
    return f"""<title>{title or "Town House For Sale in Tala, Paphos - ZZ1"}</title>
    <div class="property-top-details"><span class="status">{status}</span><div class="price">{price}</div>
    <div>Town House <i class="fa fa-info-circle" title="{"<br>".join(hints)}"></i></div><div>Bedrooms: 2</div>
    <div>Bathrooms: 1</div><div>Covered: 97m²</div><div>Plot: 1,170m²</div></div>
    <div class="property_description"><h1>Town House in Tala</h1><p>Quiet street.</p></div>
    <div data-map-lat="34.84" data-map-lon="32.43"></div>{more}"""


HINTS = (
    "Resale",
    "Year Built: 2005",
    "Internal Covered: 90m²",
    "Veranda Covered: 7m²",
    "Full Title Deeds",
    "No VAT",
)
URL = "https://www.buycyprus.com/properties/town-house-for-sale-in-tala-paphos-ref-zz1"


def test_paphos_list_skips_ended_sales_but_counts_them() -> None:
    cards = [
        paphos_card("zz1"),
        paphos_card("zz2", "SOLD"),
        paphos_card("zz3", "RESERVED"),
        paphos_card("zz4", "SOLE AGENTS", sort="bungalow"),
        paphos_card("zz5", price="€1"),
    ]
    pages = '<ul class="pagination"><a href="?page=2">2</a><a href="?page=4">4</a></ul>'
    page = BuyCyprus().parse_list("".join(cards) + pages, segment("house", None))
    assert (page.cards, page.pages, [o.key for o in page.observations]) == (5, 4, ["ZZ1", "ZZ4"])
    first = page.observations[0]
    assert (
        first.url == "https://www.buycyprus.com/properties/town-house-for-sale-in-kato-paphos-paphos-ref-zz1"
    )
    assert (first.get("price_eur"), first.get("bedrooms"), first.get("subtype")) == (210_000, 2, "townhouse")
    assert (first.get("district"), first.get("area_raw")) == ("paphos", "Kato Paphos")
    assert first.get("covered_m2") is None  # здесь «Covered» — вместе с крытой верандой


def test_paphos_empty_catalog() -> None:
    assert Olugio().parse_list("<span class='title'>0 PROPERTIES</span>", segment()).cards == 0
    for broken in ("<p>Новый дизайн</p>", '<a class="property_listing" href="/listing/1">x</a>'):
        with pytest.raises(FetchError):
            Olugio().parse_list(broken, segment())


def test_paphos_missing_page_is_error(db: sqlite3.Connection) -> None:
    """Вторая страница пришла пустой: обход неполный, и пропажу по нему считать нельзя."""

    def answer(request: httpx.Request) -> httpx.Response:
        pages = '<ul class="pagination"><a href="?page=2">2</a></ul>'
        second = "page=2" in str(request.url)
        return httpx.Response(200, text="0 PROPERTIES" if second else paphos_card("zz1") + pages)

    source = Olugio()
    with pytest.raises(FetchError):
        list(source.scan(online(db, source, answer), segment(district=None)))


def test_paphos_detail() -> None:
    obs = observed(BuyCyprus().parse_detail(paphos_page(*HINTS), "ZZ1", URL))
    expected = {
        "price_eur": 210_000, "vat": "none", "bedrooms": 2, "bathrooms": 1, "covered_m2": 90, "plot_m2": 1170,
        "veranda_m2": 7,
        "year_built": 2005, "condition": "resale", "title_deed": True, "subtype": "townhouse", "lat": 34.84,
        "lng": 32.43,
    }  # fmt: skip
    assert {name: obs.get(name) for name in expected} == expected
    assert obs.facts["covered_m2"][0].raw == "Internal Covered: 90m²"


@pytest.mark.parametrize(
    ("hints", "area"), [((), None), (("Veranda Covered: 7m²",), 90), (("Internal Covered: 84m²",), 84)]
)
def test_paphos_area_without_veranda(hints: tuple[str, ...], area: float | None) -> None:
    assert observed(Olugio().parse_detail(paphos_page(*hints), "ZZ1", URL)).get("covered_m2") == area


def test_paphos_under_development_is_being_built() -> None:
    obs = observed(Olugio().parse_detail(paphos_page("Under Development", "Plus VAT"), "ZZ1", URL))
    assert (obs.get("condition"), obs.get("vat")) == ("under_construction", "extra")


@pytest.mark.parametrize(
    ("page", "reason"),
    [
        (paphos_page(status="RESERVED"), "reserved"),
        (paphos_page(title="Town House Sold in Tala, Paphos - ZZ1"), "sold"),
        (paphos_page(more='<div class="property_highlight">SOLD</div>'), "sold"),
    ],
)
def test_paphos_end_of_sale(page: str, reason: str) -> None:
    assert Olugio().parse_detail(page, "ZZ1", URL) == Gone(reason=reason)


def test_paphos_neighbours_and_discounts_do_not_end_the_sale() -> None:
    more = '<div class="property_highlight">REDUCED</div>' + paphos_card("zz2", "SOLD")
    assert observed(BuyCyprus().parse_detail(paphos_page(more=more), "ZZ1", URL)).get("price_eur") == 210_000
    with pytest.raises(FetchError):
        BuyCyprus().parse_detail("<title>Properties for Sale in Paphos</title>", "ZZ1", URL)


# --- Cyprus Properties и Cyprus Domus


def properties_list(price: str = "350,000€+VAT", total: int = 1) -> str:
    def spec(icon: str, value: str) -> str:
        return f'<li><span><img src="/img/property-{icon}-icon.svg"></span><span class="value">{value}</span></li>'

    specs = spec("bed", "2") + spec("bath", "1") + spec("sqm", "89sqm") + spec("sqm", "Tala, Paphos")
    return f"""<div>{total} Results</div><div class="properties-overview"><div class="item">
    <a href="/property/70001"></a><div class="price">{price}</div><div class="specifications"><ul>{specs}</ul></div>
    <div class="information"><h3>Two-Bedroom Apartment in Tala</h3></div>
    <a data-href="/property/70001/favourite" href="#">Add favourite</a></div></div>"""


def test_cyprus_properties_list() -> None:
    obs = CyprusProperties().parse_list(properties_list(), segment()).observations[0]
    assert (obs.key, obs.url) == ("70001", "https://www.cyprusproperties.com.cy/property/70001")
    expected = {
        "price_eur": 350_000, "vat": "extra", "bedrooms": 2, "bathrooms": 1, "covered_m2": 89, "area_raw": "Tala",
        "district": "paphos",
    }  # fmt: skip
    assert {name: obs.get(name) for name in expected} == expected


def test_cyprus_properties_asks_for_price_by_its_own_names(db: sqlite3.Connection) -> None:
    asked: list[dict[str, list[str]]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(parse_qs(urlsplit(str(request.url)).query))
        return httpx.Response(200, text=json.dumps({"html": properties_list()}))

    source = CyprusProperties()
    pages: list[ListPage] = list(source.scan(online(db, source, answer), segment()))
    assert [p.total for p in pages] == [1]
    assert (asked[0]["pricemin"], asked[0]["pricemax"]) == (["200000"], ["450000"])


def test_cyprus_properties_detail_ignores_featured_neighbours() -> None:
    page = """<h1>Detached Two-Bedroom House in Tala</h1><div class="price">350,000€</div>
    <div class="icon-list"><li><span><img src="/img/property-bed-icon.svg"></span><span>2</span></li></div>
    <div>Type</div><div>Semi-Detached House</div><div>Status</div><div>Resale</div><div>Covered</div><div>89sqm</div>
    <div class="map" data-lat="34.84" data-lng="32.43"></div>
    <div class="featured-properties"><h3>Sold villa, no VAT, off plan</h3><div class="price">900,000€</div></div>"""
    obs = observed(
        CyprusProperties().parse_detail(page, "70001", "https://www.cyprusproperties.com.cy/property/70001")
    )
    expected = {
        "price_eur": 350_000, "vat": None, "bedrooms": 2, "covered_m2": 89, "condition": "resale", "lat": 34.84,
        "subtype": "semi_detached",
    }  # fmt: skip
    assert {name: obs.get(name) for name in expected} == expected


def test_domus_reads_like_other_estatebud_sites() -> None:
    page = """<h1>Flat</h1><div>€ 280,000</div><div>+ VAT</div><div>Bedrooms:</div><div>1</div><div>Bathrooms:</div>
    <div>1</div><div>Floor:</div><div>2</div><div>Status:</div><div>Off plan</div><div>Covered:</div><div>51.8m²</div>"""
    obs = observed(Domus().parse_detail(page, "9001", "https://cyprusdomus.com/property-9001/"))
    assert (obs.get("price_eur"), obs.get("vat"), obs.get("covered_m2"), obs.get("floor")) == (
        280_000,
        "extra",
        51.8,
        2,
    )
    assert (obs.get("condition"), obs.get("subtype")) == ("off_plan", None)
    page = (
        page.replace("<div>2</div>", "<div>Penthouse</div>")
        + "<p>A flat on the first floor of the building.</p>"
    )
    top = observed(Domus().parse_detail(page, "9001", "https://cyprusdomus.com/property-9001/"))
    assert (top.get("floor"), top.get("subtype")) == (None, "penthouse")


# --- Общее

DETAILS = [
    (Sunshine(), "AB-12", f"{SITE}/Apartment-in-Tala-refAB-12"),
    (BuyCyprus(), "ZZ1", URL),
    (CyprusProperties(), "70001", "https://www.cyprusproperties.com.cy/property/70001"),
]


@pytest.mark.parametrize(
    ("source", "key", "url"), DETAILS, ids=lambda x: getattr(x, "meta", None) and x.meta.id
)
def test_only_an_explicit_answer_removes(db: sqlite3.Connection, source: Source, key: str, url: str) -> None:
    def detail(answer: Callable[[httpx.Request], httpx.Response]) -> Observation | Gone:
        return source.detail(online(db, source, answer), key, url)

    def home(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/":
            return httpx.Response(302, headers={"location": "/"})
        return httpx.Response(200, text="<title>Properties</title>")

    assert detail(lambda _: httpx.Response(404)) == Gone(reason="http_404")
    assert detail(home) == Gone(reason="redirect_to_catalog")
    for answer in (httpx.Response(502), httpx.Response(200, text="<p>Новый дизайн</p>")):
        with pytest.raises(FetchError):
            detail(lambda _, a=answer: a)  # type: ignore[misc]


@pytest.mark.parametrize(
    ("answer", "html"),
    [
        (
            lambda h: sunshine.parse_detail(h, "AB-12", f"{SITE}/x-refAB-12"),
            "<h1>Sorry, property not found!</h1>",
        ),
        (lambda h: CyprusProperties().parse_detail(h, "1", DETAILS[2][2]), "<h1>Property Not Found</h1>"),
        (lambda h: Domus().parse_detail(h, "1", DETAILS[2][2]), "<p>Property ID does not exist</p>"),
    ],
)
def test_page_says_there_is_no_such_listing(answer: Callable[[str], Observation | Gone], html: str) -> None:
    assert answer(html) == Gone(reason="not_exists")


def test_personal_use_terms_keep_the_source_off_the_site() -> None:
    assert {"sunshine", "domus", "cyprusproperties"} <= public_ids()
    assert not {"buycyprus", "olugio"} & public_ids()


@pytest.mark.parametrize("end", ["", "/"])
def test_card_address_needs_no_redirect(end: str) -> None:
    html = f"""<div class="estatebud-listing"><div class="estatebud-column">
        <a href="https://cyprusdomus.com/property-9001/flat-in-tala{end}">2 Bedrooms</a>
        <span data-start-value="300000">€300,000</span></div></div>"""
    card = Domus()._card(html, segment())
    assert card and card.url == "https://cyprusdomus.com/property-9001/flat-in-tala/"


def test_reading_the_card_keeps_what_the_catalog_title_says(db: sqlite3.Connection) -> None:
    """В карточке Domus заголовка нет. «Пентхаус» из каталога не должен пропадать до следующего обхода каталога."""
    html = """<div class="estatebud-listing"><div class="estatebud-column">
        <a href="https://cyprusdomus.com/property-9001/top/">2 Bedrooms</a><div class="estatebud-property-title">New Penthouse In Tala</div>
        <span data-start-value="300000">€300,000</span></div></div>"""
    card = Domus()._card(html, segment())
    assert card and card.get("subtype") == "penthouse"
    ingest = Ingest(db, None)
    ident = ingest.observe(card, "2026-01-01T07:00:00+00:00")
    page = "<div>€ 300,000</div><div>Bedrooms:</div><div>2</div><div>Covered:</div><div>80m²</div>"
    ingest.observe(
        observed(Domus().parse_detail(page, "9001", card.url)), "2026-01-01T07:05:00+00:00", detail=True
    )
    current = json.loads(db.execute("SELECT current FROM listing WHERE id=?", (ident,)).fetchone()[0])
    assert (current["subtype"], current["covered_m2"]) == ("penthouse", 80)
