"""offer.com.cy — доска объявлений. Каталог и карточки отдаются обычным HTML с JSON-LD."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from selectolax.lexbor import LexborHTMLParser

from realt.http import Client, FetchError
from realt.model import Gone, ListPage, Observation, Segment, SourceMeta
from realt.sources import text
from realt.sources.base import ParseError, Source, describe, json_ld

BASE = "https://www.offer.com.cy"
PATHS = {"apartment": "apartments", "house": "houses-villas"}
LD_KIND = {"apartment": "Apartment", "house": "House"}
CARD = re.compile(r"^/en/[^/]+/21-(\d+)/$")
CYPRUS = ZoneInfo("Asia/Nicosia")
GONE = "This classified is no longer available"
_YES_NO = {"yes": "full", "no": "none", "partially": "partial", "semi": "partial"}
_POOL = {"yes (shared)": "shared", "yes (private)": "private", "yes": "yes", "no": "none"}


class Offer(Source):
    meta = SourceMeta(
        id="offer",
        name="Offer.com.cy",
        kind="portal",
        homepage=BASE,
        public=True,
        policy=(
            "robots.txt разрешает обход всего сайта и публикует карту сайта. В условиях использования "
            "запрета на автоматический сбор нет. Показываем факты и ссылку, без фото и текста."
        ),
        checked_on="2026-12-22",
    )
    hosts = frozenset({"www.offer.com.cy"})
    interval = 2.0
    detail_budget = 400

    def scan(self, client: Client, segment: Segment) -> Iterator[ListPage]:
        assert segment.kind
        root = f"{BASE}/en/{PATHS[segment.kind]}/for-sale/{segment.district}/"
        query = f"?g_sp1_f={segment.price_min}&g_sp1_t={segment.price_max}"
        page, pages = 1, 1
        while page <= pages:
            response = client.get(f"{root}{query}" + (f"&page={page}" if page > 1 else ""))
            if response.status != 200:
                raise FetchError(f"каталог: HTTP {response.status}")
            parsed = parse_list(response.text, segment)
            pages = max(pages, parsed.pages or 1)
            yield parsed
            page += 1

    def detail(self, client: Client, key: str, url: str) -> Observation | Gone:
        response = client.get(url)
        if response.status == 410:
            return Gone(reason="http_410")
        if response.status == 404:
            return Gone(reason="http_404")
        if response.status != 200:
            raise FetchError(f"карточка: HTTP {response.status}")
        if f"/21-{key}/" not in response.url:
            return Gone(reason="redirect_to_catalog")
        return parse_detail(response.text, key, response.url)


def parse_list(html: str, segment: Segment) -> ListPage:
    tree = text.soup(html)
    observations = []
    cards = tree.css("article.list-item")
    for card in cards:
        link = next((a for a in card.css("a[href]") if CARD.match(a.attributes.get("href") or "")), None)
        if link is None:
            continue
        href = link.attributes["href"] or ""
        match = CARD.match(href)
        assert match
        obs = Observation(source="offer", key=match.group(1), url=BASE + href)
        title = text.clean(card.css_first(".cls-title"))
        obs.add("title", title)
        obs.add("kind", segment.kind)
        price = text.clean(card.css_first(".price"))
        obs.add("price_eur", text.euros(price), price)
        if hit := text.vat(price):
            obs.add("vat", hit.value, hit.raw)
        for field, css in (("bedrooms", ".beds"), ("year_built", ".year")):
            raw = text.clean(card.css_first(css))
            obs.add(field, text.whole(raw), raw)
        covered = text.clean(card.css_first(".covered"))
        obs.add("covered_m2", text.square(covered), covered)
        place = re.sub(r"^Location:\s*", "", text.clean(card.css_first(".cat-name")))
        area = re.sub(r",?\s*(?:limassol|paphos)\s*district$", "", place, flags=re.I).strip(" ,")
        obs.add("district", text.district(place) or segment.district, place)
        obs.add("area_raw", area, place)
        stamp = card.css_first("time[datetime]")
        if stamp is not None:
            obs.add(
                "published_at", _published(stamp.attributes.get("datetime")), stamp.attributes["datetime"]
            )
        seller = card.css_first(".bus-logo a[title]")
        if seller is not None:
            obs.add("seller", seller.attributes.get("title"))
        photo = card.css_first("img.js-gallery-img")
        if photo is not None and photo.attributes.get("src"):
            obs.add("photo_url", BASE + (photo.attributes["src"] or "").replace("/s_", "/"))
        describe(obs, title, text.clean(card.css_first(".tags")), "list")
        if obs.get("price_eur"):
            observations.append(obs)
    pages = [int(n) for n in re.findall(r"[?&]page=(\d+)", html)]
    if not cards:  # пустых сегментов у этой доски не бывает: ноль карточек — это новая вёрстка или сбой
        raise ParseError("в каталоге нет карточек")
    return ListPage(observations=observations, pages=max(pages, default=1), cards=len(cards))


def parse_detail(html: str, key: str, url: str) -> Observation | Gone:
    tree = text.soup(html)
    listing = next((x for x in json_ld(html) if x.get("@type") == "RealEstateListing"), None)
    if listing is None:
        # Снятое объявление остаётся обычной страницей с кодом 200: без JSON-LD и с красной надписью у заголовка.
        if any(GONE in text.clean(node) for node in tree.css("p")):
            return Gone(reason="not_exists")
        listing = _plain(tree)
    obs = Observation(source="offer", key=key, url=url)
    about = listing.get("about") or {}
    offer = listing.get("offers") or {}
    address = about.get("address") or {}
    title = str(listing.get("name") or "")
    obs.add("title", title, origin="structured")
    obs.add(
        "kind",
        {name: kind for kind, name in LD_KIND.items()}.get(str(about.get("@type"))),
        about.get("@type"),
        "structured",
    )
    price = offer.get("price")
    if offer.get("priceCurrency") == "EUR" and isinstance(price, int | float | str):
        obs.add("price_eur", int(float(price)), price, "structured")
    beds = about.get("numberOfBedrooms")
    obs.add("bedrooms", beds if isinstance(beds, int) else None, beds, "structured")
    size = about.get("floorSize") or {}
    if size.get("unitCode") == "MTK":
        obs.add("covered_m2", text.square(str(size.get("value"))), size.get("value"), "structured")
    year = about.get("yearBuilt")
    obs.add("year_built", text.whole(str(year)) if year else None, year, "structured")
    region = str(address.get("addressRegion") or "")
    obs.add("district", text.district(region), region, "structured")
    obs.add("area_raw", str(address.get("addressLocality") or ""), origin="structured")
    seller = (offer.get("seller") or {}).get("name")
    if (offer.get("seller") or {}).get("@type") == "RealEstateAgent":
        obs.add("seller", seller, origin="structured")  # частное лицо не сохраняем
    image = listing.get("image")
    if isinstance(image, list) and image:
        obs.add("photo_url", str(image[0]), origin="structured")

    table = text.label_values(
        text.parts(tree.css_first("table.tmp_list")),
        (
            "Pool",
            "Furnished",
            "Plot area (sqm)",
            "Energy Efficiency",
            "Bathroom(s)",
            "Bathrooms",
            "Floor",
            "Condition",
            "Listing ID",
            "Ref. ID",
        ),
    )
    obs.add("pool", _POOL.get(table.get("pool", "").lower()), table.get("pool"), "detail")
    obs.add("furnished", _YES_NO.get(table.get("furnished", "").lower()), table.get("furnished"), "detail")
    obs.add("plot_m2", text.square(table.get("plot area (sqm)")), table.get("plot area (sqm)"), "detail")
    # Номер, под которым продавец ведёт объект у себя. До вечера 23 декабря 2026 он стоял в «Listing ID», теперь там
    # собственный номер Offer: принятый за чужой, он расцепляет верные пары.
    number = table.get("ref. id") or table.get("listing id")
    if number and number != obs.key:
        obs.add("refs", [number[:20]], number, "detail")
    if re.fullmatch(r"[A-G]\+?", energy := table.get("energy efficiency", "")):
        obs.add("energy", energy, origin="detail")
    if hit := text.vat(text.clean(tree.css_first(".ad_price"))):  # пометка прямо у цены
        obs.add("vat", hit.value, hit.raw, "detail")
    for name in ("bathroom(s)", "bathrooms"):
        obs.add("bathrooms", text.whole(table.get(name)), table.get(name), "detail")
    if table.get("condition") and (hit := text.condition(table["condition"], status_field=True)):
        obs.add("condition", hit.value, hit.raw, "detail")
    pin = tree.css_first("#geo_map_radius[data-lat]")
    if pin is not None:
        obs.add("lat", _coord(pin.attributes.get("data-lat")), origin="detail")
        obs.add("lng", _coord(pin.attributes.get("data-lon")), origin="detail")
    body = " ".join(
        text.clean(node) for node in tree.css("div.e_b") if "Information from owner" in node.text()
    )
    describe(obs, title, body)
    return obs


def _plain(tree: LexborHTMLParser) -> dict[str, Any]:
    """Живая карточка, у которой продавец убрал район: Offer не пишет ей JSON-LD. То же самое есть на странице."""
    title, price = (
        text.clean(tree.css_first("#detClsHeader")),
        text.euros(text.clean(tree.css_first(".ad_price"))),
    )
    if not title or not price:
        raise ParseError("в карточке нет RealEstateListing")
    names = ("Property Area (m²)", "Bedroom(s)", "Construction Year")
    table = text.label_values(text.parts(tree.css_first("table.tmp_list")), names)
    size, beds, year = (table.get(name.lower()) for name in names)
    back = tree.css_first("a.back-btn[href]")
    section = (back.attributes["href"] or "") if back else ""
    return {
        "name": title,
        "about": {
            "@type": next((LD_KIND[k] for k, path in PATHS.items() if f"/{path}/" in section), None),
            "numberOfBedrooms": text.whole(beds),
            "floorSize": {"value": size, "unitCode": "MTK"} if size else {},
            "yearBuilt": text.whole(year),
        },
        "offers": {"price": price, "priceCurrency": "EUR"},
    }


def _coord(value: str | None) -> float | None:
    try:
        return float(value) if value else None
    except ValueError:
        return None


def _published(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).replace(tzinfo=CYPRUS).isoformat(timespec="minutes")
    except ValueError:
        return None
