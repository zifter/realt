"""Sunshine Luxury Villas: собственный сайт агентства с отбором по округу, цене и типу."""

from __future__ import annotations

import re
from collections.abc import Iterator
from html import unescape
from urllib.parse import unquote, urlencode

from selectolax.lexbor import LexborHTMLParser

from realt.http import Client, FetchError
from realt.model import Gone, Kind, ListPage, Observation, Origin, Segment, SourceMeta
from realt.sources import text
from realt.sources.base import ParseError, Source, describe

BASE = "https://www.sunshineluxuryvillas.com"
CATALOG = f"{BASE}/properties-for-sale-cyprus/"
PAGE_SIZE = 15
TYPES: dict[Kind, tuple[str, ...]] = {
    "apartment": ("Apartment", "Penthouse", "Studio"),
    "house": ("Villa", "Bungalow", "Townhouse"),
}
KIND_OF: dict[str, Kind] = {name.lower(): kind for kind, names in TYPES.items() for name in names}
CARD = "[data-property-reference][data-card-type=main]"
# В номере бывают косая черта и скобки: «AB-1/101-102», «AB-A1(B)». Обрезанный номер ведёт на чужую или пустую страницу.
LINK = re.compile(
    r"https://www\.sunshineluxuryvillas\.com/properties-for-sale-cyprus/[^\"'?#]+?-ref([^\"'?#]+)"
)
# Характеристики агентство пишет строками в описании: «Floor: 1st», «Build year – 2011», «• Plot Size: 335 m²».
LINE = re.compile(r"^[•\s]*([A-Za-z][A-Za-z ]{2,30}?)\s*(?::|\s[-–])\s*(\S.*)$")
INNER = ("internal covered area", "covered internal area", "internal area")
COVERED = (*INNER, "covered area", "covered", "property area")
TOTAL = ("total covered area", "total area")
VERANDA = ("covered veranda", "covered verandas")
FLOORS = (
    "ground",
    "first",
    "second",
    "third",
    "fourth",
    "fifth",
    "sixth",
    "seventh",
    "eighth",
    "ninth",
    "tenth",
)
FURNISHED = {"fully furnished": "full", "furnished": "full", "unfurnished": "none", "optional": "optional"}
POOLS = {"yes": "yes", "communal": "shared", "private": "private", "no": "none"}


class Sunshine(Source):
    meta = SourceMeta(
        id="sunshine",
        name="Sunshine Luxury Villas",
        kind="agency",
        homepage=BASE,
        public=True,
        repeats=True,
        since="2026-12-24",
        policy=(
            "robots.txt ничего не запрещает и сам указывает карту сайта со всеми объектами. "
            "Условий использования с запретом сбора на сайте нет."
        ),
        checked_on="2026-12-23",
    )
    hosts = frozenset({"www.sunshineluxuryvillas.com"})
    interval = 2.0
    # На странице всего 15 карточек, поэтому каталог обходим раз в сутки.
    core_hours = 22

    def scan(self, client: Client, segment: Segment) -> Iterator[ListPage]:
        page, pages = 1, 1
        while page <= pages:
            query = [
                ("region", segment.district or "all"),
                *[("property_types[]", name) for name in TYPES[segment.kind or "apartment"]],
                ("min_price", str(segment.price_min)),
                ("max_price", str(segment.price_max)),
                *([("property_page", str(page))] if page > 1 else []),
            ]
            response = client.get(f"{CATALOG}?{urlencode(query)}")
            if response.status != 200:
                raise FetchError(f"каталог: HTTP {response.status}")
            parsed = parse_list(response.text, segment)
            pages = -(-(parsed.total or 0) // PAGE_SIZE)
            yield parsed.model_copy(update={"pages": pages})
            page += 1

    def detail(self, client: Client, key: str, url: str) -> Observation | Gone:
        response = client.get(url)
        if response.status in (404, 410) and "/" in key:
            # Такой номер сайт не открывает и по ссылке из своего каталога: о снятии этот ответ ничего не говорит.
            raise FetchError("сайт не открывает номера с косой чертой")
        if response.status in (404, 410):
            return Gone(reason="http_404" if response.status == 404 else "http_410")
        if response.status != 200:
            raise FetchError(f"карточка: HTTP {response.status}")
        if key.lower() not in unquote(response.url).lower():
            return Gone(reason="redirect_to_catalog")
        return parse_detail(response.text, key, url)


def parse_list(html: str, segment: Segment) -> ListPage:
    tree = text.soup(html)
    cards = tree.css(".property-listing-card:not(.slv-api-notice)")
    total = text.whole(text.clean(tree.css_first(".property-listing-actual-count")))
    if total is None and "No properties match your search" in html:
        total = 0
    if total is None or (total and not cards):
        raise ParseError("в каталоге нет карточек или их числа")
    observations = [obs for card in cards if (obs := _card(card.html or "", segment)) is not None]
    if cards and not observations and not tree.css_first(CARD):
        raise ParseError("карточки каталога выглядят иначе")
    return ListPage(observations=observations, total=total, cards=len(cards))


def _card(html: str, segment: Segment) -> Observation | None:
    card = text.soup(html)
    node, link = card.css_first(CARD), LINK.search(html)
    if node is None or link is None:
        return None
    data = {name.removeprefix("data-property-"): value or "" for name, value in node.attributes.items()}
    kind = KIND_OF.get(data.get("type", "").lower())
    shown = text.clean(card.css_first(".property-listing-price"))
    if kind is None or data.get("is-poa") == "1" or re.search(r"\b(sold|reserved)\b", shown, re.I):
        return None
    url, key = (unescape(part).rstrip("/") for part in link.group(0, 1))
    # С пустым городом сайт даёт ссылку «Apartment-in--ref…», которая у него же не открывается; с округом — открывается.
    if not data.get("town-city"):
        url = url.replace("-in--ref", f"-in-{data.get('region') or 'Cyprus'}-ref")
    obs = Observation(source=Sunshine.meta.id, key=key, url=f"{url}/")
    obs.add("kind", kind, data["type"])
    obs.add("price_eur", text.euros(shown), shown)
    if hit := text.vat(shown):
        obs.add("vat", hit.value, hit.raw)
    region, town = data.get("region", ""), data.get("town-city", "")
    obs.add("district", text.district(region) or segment.district, region)
    obs.add("area_raw", town, f"{town}, {region}")
    _rooms(obs, data["type"], data.get("bedrooms"), data.get("bathrooms"), "list")
    # Площадь из списка не берём: там то внутренняя, то вместе с верандами и общими зонами, см. _area.
    obs.add("photo_url", data.get("photo"))
    return obs if obs.get("price_eur") else None


def _rooms(obs: Observation, kind: str, bedrooms: str | None, bathrooms: str | None, origin: Origin) -> None:
    if hit := text.subtype(kind, obs.get("kind")):
        obs.add("subtype", hit.value, kind, origin)
    if kind.lower() == "studio":  # сайт пишет студии одну спальню, остальные источники — ноль
        obs.add("bedrooms", 0, f"{kind}, Bed Rooms: {bedrooms}", origin)
    elif text.whole(bedrooms):  # ноль у квартиры или дома здесь означает «не заполнено»
        obs.add("bedrooms", text.whole(bedrooms), f"Bed Rooms: {bedrooms}", origin)
    if text.whole(bathrooms):
        obs.add("bathrooms", text.whole(bathrooms), f"Bath Rooms: {bathrooms}", origin)


def parse_detail(html: str, key: str, url: str) -> Observation | Gone:
    if "Sorry, property not found!" in html:
        return Gone(reason="not_exists")
    pin = re.search(r"location\s*=\s*\{\s*lat:\s*(-?[\d.]+),\s*lng:\s*(-?[\d.]+)", html)
    tree = text.soup(html)
    icons = _icons(tree)
    for node in tree.css(text.NOISE):
        node.decompose()
    heading = text.clean(tree.css_first(".single-property-title h1"))
    shown = text.clean(tree.css_first(".property-sku h4"))
    if not heading or not shown:
        raise ParseError("в карточке нет заголовка или цены")
    if re.search(r"\bsold\b", f"{heading} {shown}", re.I):
        return Gone(reason="sold")
    if re.search(r"\breserved\b", f"{heading} {shown}", re.I):
        return Gone(reason="reserved")
    price = text.euros(shown)
    if price is None:
        raise ParseError("в карточке нет цены")

    obs = Observation(source=Sunshine.meta.id, key=key, url=url)
    kind = heading.split(" in ")[0].strip()
    obs.add("kind", KIND_OF.get(kind.lower()), kind, "detail")
    obs.add("price_eur", price, shown, "detail")
    if hit := text.vat(shown):
        obs.add("vat", hit.value, hit.raw, "detail")
    _rooms(obs, kind, icons.get("bed rooms"), icons.get("bath rooms"), "detail")

    chunks = text.parts(tree.css_first(".property-description"))
    table: dict[str, str] = {}
    for chunk in chunks:
        if line := LINE.match(chunk):
            table.setdefault(line.group(1).lower(), line.group(2).strip())
    _area(obs, table, icons.get("area size"))
    plot = icons.get("plot") or icons.get("plot size") or table.get("plot") or table.get("plot size")
    obs.add("plot_m2", text.square(plot), f"Plot: {plot}", "detail")
    pool = icons.get("pool", "")
    obs.add("pool", POOLS.get(pool.lower()), f"Pool: {pool}", "detail")
    floor = table.get("floor") or table.get("floor level") or ""
    obs.add("floor", _floor(floor), f"Floor: {floor}", "detail")
    energy = table.get("energy rating") or table.get("energy efficiency") or table.get("energy class") or ""
    if grade := re.fullmatch(r"(?:class |grade )?([A-G]\+?)", energy, re.I):
        obs.add("energy", grade.group(1).upper(), energy, "detail")
    year = table.get("build year") or ""
    obs.add("year_built", int(year) if re.fullmatch(r"(?:19|20)\d\d", year) else None, year, "detail")
    furnishing = table.get("furnishing", "").lower()
    partly = "partial" if "part" in furnishing else None
    obs.add("furnished", FURNISHED.get(furnishing, partly), furnishing, "detail")
    status = table.get("status") or table.get("condition") or ""
    if hit := text.condition(status, status_field=True):
        obs.add("condition", hit.value, hit.raw, "detail")
    if pin:
        obs.add("lat", float(pin.group(1)), pin.group(0), "detail")
        obs.add("lng", float(pin.group(2)), pin.group(0), "detail")
    describe(obs, heading, "\n".join(chunks))
    return obs


def _area(obs: Observation, table: dict[str, str], size: str | None) -> None:
    """Внутренняя площадь. Значок «Area Size» годится, только если это не «Total Area» с верандами."""
    label = next((x for x in COVERED if text.square(table.get(x))), None)
    total = next((v for x in TOTAL if (v := text.square(table.get(x)))), None)
    porch = next((x for x in VERANDA if text.square(table.get(x))), "")
    veranda = text.square(table.get(porch))
    icon = text.square(size)
    obs.add("veranda_m2", veranda, f"{porch}: {table.get(porch)}", "detail")
    if label:
        obs.add("covered_m2", text.square(table[label]), f"{label}: {table[label]}", "detail")
    elif icon and (icon < total - 1 if total else veranda is None):
        obs.add("covered_m2", icon, f"Area Size: {size}", "detail")


def _floor(raw: str) -> int | None:
    """«2», «1st floor», «Ground Floor» → число. Несколько этажей в одной строке — неизвестно."""
    name = re.fullmatch(r"(?:(\d{1,2})(?:st|nd|rd|th)?|([a-z]+))(?:\s+floor)?", raw.strip().lower())
    if name is None:
        return None
    if name.group(1):
        return int(name.group(1))
    return FLOORS.index(name.group(2)) if name.group(2) in FLOORS else None


def _icons(tree: LexborHTMLParser) -> dict[str, str]:
    """Значки под фото: «Bed Rooms», «Area Size», «Plot», «Pool». Подпись — в title картинки или SVG."""
    result = {}
    for item in tree.css(".single-property-icons li"):
        name = re.search(r"title=\"([^\"]+)\"|<title>([^<]+)</title>", item.html or "")
        if name:
            result[(name.group(1) or name.group(2)).strip().lower()] = text.clean(item.css_first("span"))
    return result
