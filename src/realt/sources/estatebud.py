"""Агентства на платформе Estatebud: плагин WordPress (Kadis, Vivo, Option, Cyprus Domus) и сайты Labify
(Purple, FOX, Cyprus Properties)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from typing import ClassVar
from urllib.parse import urlencode, urljoin

from selectolax.lexbor import LexborHTMLParser

from realt.http import Client, FetchError
from realt.model import Gone, ListPage, Observation, Origin, Segment, SourceMeta
from realt.sources import text
from realt.sources.base import ParseError, Source, describe

LABELS = (
    "Type", "Property type", "Bedrooms", "Bathrooms", "Floor", "Covered", "Covered area", "Total covered area",
    "Plot", "Plot area", "Status", "Year of Construction", "Construction year", "Furnished", "Swimming pool",
    "Energy Efficiency Rating", "Energy efficiency", "Title deed", "Title deeds", "Living rooms", "Kitchens",
    "Toilets", "Floors", "Parking spaces", "Uncovered veranda", "Covered veranda", "For", "Area", "Price",
    "Move in ready", "Covered veranda area",
)  # fmt: skip
STOP = re.compile(
    r"^(similar properties|contact us|contact agent|any question\?|interested in this property\?|agent)$",
    re.I,
)
FIELDS: tuple[tuple[str, tuple[str, ...], Callable[[str | None], float | None]], ...] = (
    ("bedrooms", ("bedrooms",), text.whole),
    ("bathrooms", ("bathrooms",), text.whole),
    ("floor", ("floor",), text.whole),
    ("year_built", ("year of construction", "construction year"), text.whole),
    ("covered_m2", ("covered", "covered area", "total covered area"), text.square),
    ("veranda_m2", ("covered veranda", "covered veranda area"), text.square),
    ("plot_m2", ("plot", "plot area"), text.square),
)
XHR = {"X-Requested-With": "XMLHttpRequest"}
_FURNISHED = {"unfurnished": "none", "furnished": "full", "fully furnished": "full", "optional": "optional"}


class Estatebud(Source):
    # Сайты разных агентств, но серверы одни и те же — платформы. 30 декабря 2026 все шесть замолчали для нас вместе.
    server = "labify"
    base: str
    district_ids: dict[str, str]
    interval = 2.5
    page_size = 48

    def parse_list(self, html: str, segment: Segment) -> ListPage:
        tree = text.soup(html)
        total = self.total_re.search(text.clean(tree.css_first(self.total_css)) + " ")
        observations = []
        cards = tree.css(self.card_css)
        for card in cards:
            obs = self._card(card.html or "", segment)
            if obs is not None:
                observations.append(obs)
        count = int(total.group(1).replace(",", "")) if total else None
        if not cards and count != 0:
            raise ParseError("в каталоге нет карточек")
        return ListPage(observations=observations, total=count, cards=len(cards))

    def _area(self, segment: Segment) -> list[tuple[str, str]]:
        if segment.district is None:
            return []
        return [("area_1[]", "CY"), ("area_2[]", f"CY^{self.district_ids[segment.district]}")]

    card_css: str
    link_re: re.Pattern[str]
    link_end = ""
    total_css = "h1"
    total_re = re.compile(r"([\d,]+)\s")
    card_title = ".estatebud-property-title, .headline h3"
    card_place = ".estatebud-property-location, .location"
    # Значки вместо подписей: где искать спальни и санузлы в списке и, если они есть, в карточке.
    card_icons: ClassVar[dict[str, str]] = {
        "bedrooms": ".estatebud-property-attr i.fa-bed",
        "bathrooms": ".estatebud-property-attr i.fa-bath",
    }
    detail_icons: ClassVar[dict[str, str]] = {}

    def _card(self, html: str, segment: Segment) -> Observation | None:
        card = text.soup(html)
        for link in card.css("a[href]"):
            match = self.link_re.search(link.attributes.get("href") or "")
            if match:
                break
        else:
            return None
        body = text.clean(card.body)
        if re.search(r"\b(sold|reserved|sale agreed)\b", _badges(card), re.I):
            return None  # продано или в резерве: исчезнет из каталога и будет проверено по карточке
        url = urljoin(self.base, match.group(0))
        if not url.endswith(self.link_end):
            url += self.link_end
        obs = Observation(source=self.meta.id, key=match.group(1), url=url)
        title = text.clean(card.css_first(self.card_title))
        obs.add("title", title)
        obs.add("kind", segment.kind)
        place = text.clean(card.css_first(self.card_place))
        area = place_area(place)
        obs.add("district", text.district(place) or segment.district, place)
        obs.add("area_raw", area, place)
        amount = card.css_first("[data-start-value]")
        shown = text.clean(card.css_first(".estatebud-property-price-info, .price"))
        price = (
            text.whole(amount.attributes.get("data-start-value")) if amount is not None else text.euros(shown)
        )
        obs.add("price_eur", price, shown)
        if hit := text.vat(shown):
            obs.add("vat", hit.value, hit.raw)
        for field, pattern in (
            ("bedrooms", r"(?<![\d+])(\d+)(?:\s*\+\s*\d)?\s*Bed(?:room)?s?\b"),
            ("bathrooms", r"(\d+)\s*Bath(?:room)?s?\b"),
        ):
            hit_ = re.search(pattern, body, re.I)
            obs.add(field, int(hit_.group(1)) if hit_ else None, hit_.group(0) if hit_ else None)
        _read_icons(obs, card, self.card_icons, "list")
        if hit := text.condition(_badges(card)):
            obs.add("condition", hit.value, hit.raw)
        covered = re.search(r"([\d,.]+)\s*(?:m²|sqm\b)(?:\s*(plot))?", body)
        if covered and not covered.group(2):
            obs.add("covered_m2", text.square(covered.group(0)), covered.group(0))
        photo = card.css_first("img[src]")
        if photo is not None:
            obs.add("photo_url", photo.attributes.get("src"))
        if hit := text.subtype(title, segment.kind):
            obs.add("subtype", hit.value, hit.raw)
        return obs if obs.get("price_eur") else None

    def detail(self, client: Client, key: str, url: str) -> Observation | Gone:
        response = client.get(url)
        if response.status in (404, 410):
            return Gone(reason="http_404" if response.status == 404 else "http_410")
        if response.status != 200:
            raise FetchError(f"карточка: HTTP {response.status}")
        if key not in response.url:
            return Gone(reason="redirect_to_catalog")
        return self.parse_detail(response.text, key, url)

    def parse_detail(self, html: str, key: str, url: str) -> Observation | Gone:
        tree = text.soup(html)
        if self.missing_re.search(html):
            return Gone(reason="not_exists")
        for node in tree.css(f"{self.card_css}, [class*=similar], [class*=related], [class*=featured-prop]"):
            node.decompose()  # «продано» у похожих объектов к этому объявлению не относится
        badges = _badges(tree)
        pin = _pin(tree, html)
        for node in tree.css(text.NOISE):
            node.decompose()
        chunks = text.parts(tree.body)
        for index, chunk in enumerate(chunks):
            before = chunks[:index]
            # У Vivo блок агента стоит до характеристик: режем только если описание уже позади.
            if (
                index > 20
                and STOP.match(chunk)
                and any("€" in c for c in before)
                and any(c.rstrip(":").lower() in ("bathrooms", "covered") for c in before)
            ):
                chunks = before
                break
        table = text.label_values(chunks, LABELS)
        status = table.get("status", "")
        flags = f"{badges} {status}"
        if re.search(r"\bsold\b", flags, re.I):
            return Gone(reason="sold")
        if re.search(r"\breserved\b|\bsale agreed\b", flags, re.I):
            return Gone(reason="reserved")

        obs = Observation(source=self.meta.id, key=key, url=url)
        # У сайтов на WordPress заголовок объекта в карточке не размечен: он уже есть из каталога.
        title = text.clean(tree.css_first(self.title_css)) if self.title_css else ""
        obs.add("title", title, origin="detail")
        sort = table.get("type") or table.get("property type") or ""
        obs.add("kind", sort.lower() if sort.lower() in ("apartment", "house") else None, origin="detail")
        if hit := text.subtype(sort):  # «Semi-Detached House» в поле точнее, чем «Detached» в заголовке
            obs.add("subtype", hit.value, sort, "detail")
        top = "penthouse" in (storey := table.get("floor", "")).lower()
        if top and not obs.get("subtype"):
            obs.add("subtype", "penthouse", f"floor: {storey}", "detail")
        amount = tree.css_first("[data-start-value]")
        shown = next((c for c in chunks if self.price_re.match(c)), "")
        value = (
            text.whole(amount.attributes.get("data-start-value")) if amount is not None else text.euros(shown)
        )
        obs.add("price_eur", value, shown or value, "detail")
        position = chunks.index(shown) if shown else 0
        if hit := text.vat(" ".join(chunks[position : position + 2])):
            obs.add("vat", hit.value, hit.raw, "detail")
        for field, labels, read in FIELDS:
            label = next((x for x in labels if x in table), "")
            raw = table.get(label)
            obs.add(
                field, read(raw), f"{label}: {raw}", "detail"
            )  # подпись важна: площади считают по-разному
        _read_icons(obs, tree, self.detail_icons, "detail")
        if self.covered_with_veranda:
            self._inner_area(obs, table)
        if status and (hit := text.condition(status, status_field=True)):
            obs.add("condition", hit.value, hit.raw, "detail")
        if not obs.get("year_built") and (due := re.search(r"\b20[0-4]\d$", table.get("move in ready", ""))):
            obs.add("year_built", int(due[0]), f"move in ready: {table['move in ready']}", "detail")
        furnished = table.get("furnished", "").lower()
        obs.add(
            "furnished",
            _FURNISHED.get(furnished, "partial" if "part" in furnished else None),
            furnished,
            "detail",
        )
        deed = next((table[x] for x in ("title deed", "title deeds") if x in table), None)
        if deed and re.fullmatch(r"yes|no|available", deed, re.I):
            obs.add("title_deed", deed.lower() != "no", deed, "detail")
        energy = table.get("energy efficiency rating") or table.get("energy efficiency") or ""
        if re.fullmatch(r"[A-G]\+?", energy):
            obs.add("energy", energy, origin="detail")
        if pin:
            obs.add("lat", pin[0], origin="detail")
            obs.add("lng", pin[1], origin="detail")
            obs.add("map_radius_m", _circle(html), origin="detail")
        # Заголовок страницы — у части сайтов общий, поэтому к описанию добавляем весь очищенный текст.
        describe(obs, title, " ".join(chunks))
        if top:  # поле точнее описания: рядом с «Floor: Penthouse» встречается «on the first floor»
            obs.facts.pop("floor", None)
        if not obs.get("price_eur"):
            raise ParseError("в карточке нет цены")
        return obs

    title_css: str = "h1"
    price_re = re.compile(r"€\s*\d")
    missing_re = re.compile(r"Property ID does not exist")
    covered_with_veranda = False

    @staticmethod
    def _inner_area(obs: Observation, table: dict[str, str]) -> None:
        """Площадь вместе с крытой верандой приводим к той же мере, что у остальных источников."""
        obs.facts.pop("covered_m2", None)
        total, veranda = text.square(table.get("covered")), text.square(table.get("covered veranda"))
        if total and veranda and veranda < total * 0.6:
            raw = f"covered: {table['covered']} − covered veranda: {table['covered veranda']}"
            obs.add("covered_m2", round(total - veranda, 1), raw, "detail")


class EstatebudWordPress(Estatebud):
    card_css = ".estatebud-listing .estatebud-column"
    link_re = re.compile(r"https://[^/]+/property-(\d+)/[^\"'?#]*")
    link_end = "/"  # без неё сайт отвечает переадресацией, и на карточку уходит два запроса
    title_css = ""
    catalog: str

    def scan(self, client: Client, segment: Segment) -> Iterator[ListPage]:
        page = client.get(self.catalog)
        nonce = re.search(r"name='security' value='([0-9a-f]+)'", page.text)
        shortcode = re.search(r'"shortcode_key":"([^"]+)"', page.text)
        if page.status != 200 or not nonce or not shortcode:
            raise ParseError("на странице каталога нет параметров списка")
        offset, total = 0, 1
        while offset < total:
            query = [
                ("action", "estatebud_get_listing"), ("security", nonce.group(1)), ("lang", "en_US"),
                ("sort", "published"), ("sort_type", "DESC"), ("offset", str(offset)), ("limit", str(self.page_size)),
                ("budget_min", str(segment.price_min)), ("budget_max", str(segment.price_max)),
                ("category", "res_sale"), ("type", segment.kind or ""),
                *self._area(segment),
            ]  # fmt: skip
            response = client.get(
                f"{self.base}/wp-admin/admin-ajax.php?{urlencode(query)}",
                headers=XHR | {"Estatebud-Shortcode": shortcode.group(1)},
            )
            if response.status != 200:
                raise FetchError(f"каталог: HTTP {response.status}")
            parsed = self.parse_list(response.text, segment)
            total = parsed.total or 0
            offset += self.page_size
            yield parsed.model_copy(update={"pages": -(-total // self.page_size)})


class EstatebudSite(Estatebud):
    card_css = ".properties-overview > .item"
    category: str
    page_size = 96
    price_params = ("price_min", "price_max")

    def scan(self, client: Client, segment: Segment) -> Iterator[ListPage]:
        page, seen, total = 1, 0, 1
        while seen < total:
            query = [
                ("p", str(page)), ("category", self.category), ("type", segment.kind or ""),
                (self.price_params[0], str(segment.price_min)), (self.price_params[1], str(segment.price_max)),
                *self._area(segment),
                ("results_per_page", str(self.page_size)),
            ]  # fmt: skip
            response = client.get(f"{self.base}/properties?{urlencode(query)}", headers=XHR)
            if response.status != 200:
                raise FetchError(f"каталог: HTTP {response.status}")
            try:
                html = json.loads(response.text)["html"]
            except (ValueError, KeyError, TypeError) as error:
                raise ParseError("ответ каталога не похож на список") from error
            parsed = self.parse_list(html, segment)
            total = parsed.total or 0
            seen += parsed.cards
            yield parsed.model_copy(
                update={"pages": -(-total // max(parsed.cards, 1)) if page == 1 else None}
            )
            page += 1


def place_area(place: str) -> str:
    """«Limassol, Ypsonas» и «Ypsonas, Limassol» -> «Ypsonas»."""
    chunks = [c.strip() for c in place.split(",") if c.strip()]
    rest = [c for c in chunks if not re.fullmatch(r"limassol|paphos|pafos|cyprus", c, re.I)]
    return rest[0] if rest else (chunks[0] if chunks else "")


def _badges(tree: LexborHTMLParser) -> str:
    css = ".estatebud-property-tag, .estatebud-property-sold, .overlay-items, .labels, .tag, .label, .badge"
    return " ".join(text.clean(node) for node in tree.css(css))[:400]


def _read_icons(obs: Observation, tree: LexborHTMLParser, icons: dict[str, str], origin: Origin) -> None:
    """Число рядом со значком: поднимаемся от значка до ближайшего узла с текстом."""
    for field, css in icons.items():
        node = tree.css_first(css)
        while node is not None and not text.clean(node):
            node = node.parent
        raw = text.clean(node)
        obs.add(field, text.whole(raw), raw, origin)


def _pin(tree: LexborHTMLParser, html: str) -> tuple[float, float] | None:
    node = tree.css_first(".map[data-lat][data-lng]")
    if node is not None:
        raw = (node.attributes.get("data-lat"), node.attributes.get("data-lng"))
    else:
        match = re.search(r"var lat = (-?[\d.]+), lng = (-?[\d.]+);", html)
        raw = (match.group(1), match.group(2)) if match else (None, None)
    try:
        return (float(raw[0]), float(raw[1])) if raw[0] and raw[1] else None
    except ValueError:
        return None


def _circle(html: str) -> int | None:
    """Радиус круга, которым сайт сам обозначает «примерно здесь». Круга нет — точка показана как точная."""
    match = re.search(r'data-radius="(\d+)"|google\.maps\.Circle\([^;]*?\bradius:\s*(\d+)', html, re.S)
    return int(match.group(1) or match.group(2)) if match else None


class Kadis(EstatebudWordPress):
    meta = SourceMeta(
        id="kadis",
        name="Kadis Estates",
        kind="agency",
        homepage="https://kadis.com.cy",
        public=True,
        policy=(
            "robots.txt: Allow: /, Content-Signal search=yes — прямо разрешает строить поисковый индекс со ссылками "
            "и короткими выдержками. Условий использования с запретом сбора на сайте нет."
        ),
        checked_on="2026-12-22",
    )
    hosts = frozenset({"kadis.com.cy"})
    server = ""  # сайт отвечает через Cloudflare, а не с серверов платформы
    base = "https://kadis.com.cy"
    catalog = "https://kadis.com.cy/properties/buy/"
    district_ids = {"limassol": "23", "paphos": "53"}  # noqa: RUF012


class Vivo(EstatebudWordPress):
    meta = SourceMeta(
        id="vivo",
        name="Vivo Realty",
        kind="agency",
        homepage="https://vivorealty.com.cy",
        public=True,
        policy="robots.txt закрывает только /wp-admin/ и явно разрешает admin-ajax.php, через который сайт отдаёт каталог. Условий с запретом сбора нет.",
        checked_on="2026-12-22",
    )
    hosts = frozenset({"vivorealty.com.cy"})
    base = "https://vivorealty.com.cy"
    catalog = "https://vivorealty.com.cy/properties-search/"
    district_ids = {"limassol": "5", "paphos": "3"}  # noqa: RUF012


class Option(EstatebudWordPress):
    meta = SourceMeta(
        id="option",
        name="Option Estates",
        kind="agency",
        homepage="https://optionestates.com",
        public=True,
        policy=(
            "robots.txt разрешает всё. На сайте: данные — для личного некоммерческого подбора объектов; "
            "сайт некоммерческий и ведёт на оригинал."
        ),
        checked_on="2026-12-22",
    )
    hosts = frozenset({"optionestates.com"})
    base = "https://optionestates.com"
    catalog = "https://optionestates.com/properties/"
    district_ids = {}  # noqa: RUF012
    # Каталог маленький: берём целиком, округ узнаём по адресу карточки.
    districts = (None,)
    covered_with_veranda = True

    def _card(self, html: str, segment: Segment) -> Observation | None:
        obs = super()._card(html, segment)
        if obs is not None:
            obs.facts.pop("covered_m2", None)  # в списке площадь с верандами; верная — только в карточке
        return obs


class Domus(EstatebudWordPress):
    meta = SourceMeta(
        id="domus",
        name="Cyprus Domus",
        kind="agency",
        homepage="https://cyprusdomus.com",
        public=True,
        repeats=True,
        since="2026-12-24",
        policy=(
            "robots.txt ничего не запрещает. Страница условий на сайте — пустая заготовка без текста, "
            "запрета сбора нет."
        ),
        checked_on="2026-12-23",
    )
    hosts = frozenset({"cyprusdomus.com"})
    base = "https://cyprusdomus.com"
    catalog = "https://cyprusdomus.com/properties/"
    district_ids = {"limassol": "5", "paphos": "3"}  # noqa: RUF012


class Purple(EstatebudSite):
    meta = SourceMeta(
        id="purple",
        name="Purple International",
        kind="agency",
        homepage="https://purpleinternational.eu",
        public=True,
        policy="robots.txt отсутствует (ограничений нет), условий использования на сайте нет, только политика приватности.",
        checked_on="2026-12-22",
    )
    hosts = frozenset({"purpleinternational.eu"})
    base = "https://purpleinternational.eu"
    category = "buy"
    link_re = re.compile(r"/property/(\d+)(?:/(?!favorites|share)[^\"'?#]*)?")
    district_ids = {"limassol": "4", "paphos": "3"}  # noqa: RUF012


class Fox(EstatebudSite):
    meta = SourceMeta(
        id="fox",
        name="FOX Realty",
        kind="agency",
        homepage="https://foxrealty.eu",
        public=False,
        policy=(
            "robots.txt разрешает обход, но условия допускают только личное использование без распространения. "
            "Собираем для себя, на публичный сайт объекты не выводим."
        ),
        checked_on="2026-12-22",
    )
    hosts = frozenset({"foxrealty.eu"})
    base = "https://foxrealty.eu"
    category = "sale"
    # В выдаче всего 9 карточек на страницу: чтобы не грузить сайт, обходим раз в сутки и без соседних цен.
    core_hours = 22
    with_context = False
    detail_budget = 60
    link_re = re.compile(r"/cyprus-[a-z-]+-for-sale/[^/\"']+/([\w-]+)(?=[\"'/?#]|$)")
    district_ids = {"limassol": "5", "paphos": "3"}  # noqa: RUF012


class CyprusProperties(EstatebudSite):
    meta = SourceMeta(
        id="cyprusproperties",
        name="Cyprus Properties",
        kind="agency",
        homepage="https://www.cyprusproperties.com.cy",
        public=True,
        repeats=True,
        since="2026-12-23",
        policy=(
            "robots.txt отсутствует (ограничений нет). В условиях — только общая оговорка об авторских правах, "
            "запрета сбора и ссылок нет."
        ),
        checked_on="2026-12-23",
    )
    hosts = frozenset({"www.cyprusproperties.com.cy"})
    base = "https://www.cyprusproperties.com.cy"
    category = "buy"
    # Сайт отдаёт по 12 карточек, сколько ни проси: обходим раз в сутки.
    page_size = 12
    core_hours = 22
    price_params = ("pricemin", "pricemax")
    link_re = re.compile(r"/property/(\d+)(?=[\"'/?#]|$)")
    district_ids = {"limassol": "5", "paphos": "3"}  # noqa: RUF012
    total_css = "body"
    total_re = re.compile(r"([\d,]+) Results?\b")
    card_title = ".information h3"
    card_place = ".specifications li:last-child .value"
    card_icons: ClassVar[dict[str, str]] = {
        "bedrooms": '.specifications img[src*="bed-icon"]',
        "bathrooms": '.specifications img[src*="bath-icon"]',
    }
    detail_icons: ClassVar[dict[str, str]] = {
        "bedrooms": '.icon-list img[src*="bed-icon"]',
        "bathrooms": '.icon-list img[src*="bath-icon"]',
    }
    price_re = re.compile(r"\d[\d,]*\s*€")
    missing_re = re.compile(r"<h1>\s*Property Not Found\s*</h1>")
