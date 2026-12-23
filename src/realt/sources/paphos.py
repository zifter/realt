"""Агентства Пафоса на одном движке: Buy Cyprus и Olugio.

Проданное и зарезервированное сайты оставляют в каталоге с пометкой, поэтому пометка читается и в списке,
и в карточке. Условия обоих допускают только личное использование: объекты идут в расчёты, но не на сайт.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from html import unescape
from typing import ClassVar

from selectolax.lexbor import LexborHTMLParser

from realt.http import Client, FetchError
from realt.model import Gone, Kind, ListPage, Observation, Origin, Segment, SourceMeta
from realt.sources import text
from realt.sources.base import ParseError, Source, describe

LINK = re.compile(r"properties/([a-z-]+)-for-sale-in-([\w-]+)-([a-z]+)-ref-([\w-]+)$")
SPECS = ".property-top-details, .property_side_details"
STATE = ".status, .property_highlight"
APARTMENTS = frozenset({"apartment", "flat", "studio", "penthouse", "ground floor apartment"})
# Строка состояния в блоке характеристик. «Under Development» здесь пишут про дома, которые ещё строят.
STATES = {
    "resale": "resale", "off-plan": "off_plan", "under development": "under_construction",
    "under construction": "under_construction", "new": "new", "brand new": "new", "key ready": "new",
}  # fmt: skip


class PaphosAgency(Source):
    base: ClassVar[str]
    slugs: ClassVar[dict[Kind, str]]
    interval = 2.5
    core_hours = 22
    # Отбора по округу нет: почти всё — Пафос, а округ написан в адресе карточки.
    districts = (None,)

    def scan(self, client: Client, segment: Segment) -> Iterator[ListPage]:
        slug = self.slugs[segment.kind or "apartment"]
        search = f"{self.base}/properties/search:for-sale:type-{slug}:price-{segment.price_min}-{segment.price_max}"
        page, pages = 1, 1
        while page <= pages:
            response = client.get(search + (f"?page={page}" if page > 1 else ""))
            if response.status != 200:
                raise FetchError(f"каталог: HTTP {response.status}")
            parsed = self.parse_list(response.text, segment)
            pages = max(pages, parsed.pages or 1)
            if page > 1 and not parsed.cards:
                raise ParseError(f"страница {page} из {pages} пустая")
            yield parsed.model_copy(update={"pages": pages})
            page += 1

    def parse_list(self, html: str, segment: Segment) -> ListPage:
        tree = text.soup(html)
        cards = tree.css("a.property_listing[href]")
        links = [LINK.search(card.attributes.get("href") or "") for card in cards]
        if cards and not any(links):
            raise ParseError("ссылки каталога выглядят иначе")
        if not cards and not re.search(r"\b0 properties\b|\bno properties to display\b", html, re.I):
            raise ParseError("в каталоге нет карточек")
        observations = [
            obs
            for card, link in zip(cards, links, strict=True)
            if link and (obs := self._card(card.html or "", link, segment)) is not None
        ]
        last = [int(n) for n in re.findall(r"[?&]page=(\d+)", _html(tree, ".pagination"))]
        return ListPage(observations=observations, pages=max(last, default=1), cards=len(cards))

    def _card(self, html: str, link: re.Match[str], segment: Segment) -> Observation | None:
        card = text.soup(html)
        if any(_ended(text.clean(node)) for node in card.css("[class*=stamp]")):
            return None  # продано или в резерве: пропажу из каталога подтвердит карточка
        shown = text.clean(card.css_first(".price"))
        price = text.euros(shown)
        if price is None:
            return None  # «€1» — так здесь пишут «цена по запросу»
        obs = Observation(source=self.meta.id, key=link.group(4).upper(), url=f"{self.base}/{link.group(0)}")
        self._place(obs, link, segment.kind)
        obs.add("price_eur", price, shown)
        if hit := text.vat(shown):
            obs.add("vat", hit.value, hit.raw)
        body = "\n".join([*text.parts(card.body), *_titles(card, "[title]")])
        _rooms(obs, body, "list")
        # «123m² Covered» из списка не берём: это вместе с крытой верандой, см. _areas.
        photo = card.css_first("img")
        source = (photo.attributes.get("data-src") or photo.attributes.get("src")) if photo else None
        if source:
            obs.add("photo_url", source if source.startswith("https://") else f"{self.base}/{source}")
        return obs

    @staticmethod
    def _place(obs: Observation, link: re.Match[str], kind: Kind | None) -> None:
        """Тип, место и округ — из адреса карточки: он устроен одинаково у обоих сайтов."""
        name, place, town = (link.group(n).replace("-", " ") for n in (1, 2, 3))
        obs.add("kind", kind or ("apartment" if name in APARTMENTS else "house"), name)
        if hit := text.subtype(name, kind):
            obs.add("subtype", hit.value, name)
        obs.add("district", text.district(town), town)
        obs.add("area_raw", place.title(), f"{place}, {town}")

    def detail(self, client: Client, key: str, url: str) -> Observation | Gone:
        response = client.get(url)
        if response.status in (404, 410):
            return Gone(reason="http_404" if response.status == 404 else "http_410")
        if response.status != 200:
            raise FetchError(f"карточка: HTTP {response.status}")
        if key.lower() not in response.url.lower():
            return Gone(reason="redirect_to_catalog")  # снятое объявление ведёт на главную
        return self.parse_detail(response.text, key, url)

    def parse_detail(self, html: str, key: str, url: str) -> Observation | Gone:
        tree = text.soup(html)
        block = text.soup(_html(tree, SPECS))
        shown = text.clean(block.css_first(".price"))
        if not shown:
            raise ParseError("в карточке нет блока с ценой")
        # Пометки у похожих объектов ниже по странице к этому объявлению не относятся.
        heading = re.match(r"[\w /-]+? (sold|reserved) in\b", text.clean(tree.css_first("title")), re.I)
        state = " ".join([shown, heading.group(1) if heading else "", *map(text.clean, tree.css(STATE))])
        if ended := _ended(state):
            return ended
        price = text.euros(shown)
        if price is None:
            raise ParseError("в карточке нет цены")

        obs = Observation(source=self.meta.id, key=key, url=url)
        obs.add("price_eur", price, shown, "detail")
        for node in tree.css(text.NOISE):
            node.decompose()
        facts = [
            chunk.strip(" ,")
            for chunk in [*text.parts(block.body), *_titles(block, ".fa-info-circle[title]")]
            if chunk.strip(" ,")
        ]
        body = "\n".join(facts)
        if hit := text.vat(body):
            obs.add("vat", hit.value, hit.raw, "detail")
        _rooms(obs, body, "detail")
        self._areas(obs, body)
        for fact in facts:
            obs.add("condition", STATES.get(fact.lower().replace("off plan", "off-plan")), fact, "detail")
        if hit := text.year_built(body):
            obs.add("year_built", hit.value, hit.raw, "detail")
        if hit := text.title_deed(body):
            obs.add("title_deed", hit.value, hit.raw, "detail")
        pin = tree.css_first("[data-map-lat][data-map-lon]")
        if pin is not None:
            for field, name in (("lat", "data-map-lat"), ("lng", "data-map-lon")):
                raw = pin.attributes.get(name) or ""
                obs.add(field, float(raw) if re.fullmatch(r"-?\d+\.\d+", raw) else None, raw, "detail")
        title, story = self._story(tree)
        describe(obs, title, "\n".join([body, *story]))
        return obs

    @staticmethod
    def _story(tree: LexborHTMLParser) -> tuple[str, list[str]]:
        """Заголовок и описание. Блок описания у сайтов назван по-разному, но заголовок в нём один."""
        heading = tree.css_first("h1")
        block = tree.css_first(".property_description")
        if block is None and heading is not None:
            block = heading.parent
        return text.clean(heading), text.parts(block)

    @staticmethod
    def _areas(obs: Observation, body: str) -> None:
        """«Covered» на этом движке — внутренняя площадь плюс крытая веранда. У остальных источников веранда
        не входит, поэтому берём внутреннюю или вычитаем, а площадь без разбивки оставляем неизвестной."""

        def find(label: str) -> tuple[float | None, str]:
            match = re.search(rf"^{label}: *([\d,.]+) *m²", body, re.I | re.M)
            return (text.square(match.group(1)), match.group(0)) if match else (None, "")

        inner, raw = find("Internal Covered")
        total, shown = find("Covered")
        veranda, minus = find(r"Veranda Cov(?:\.|ered)")
        obs.add("veranda_m2", veranda, minus, "detail")
        if inner:
            obs.add("covered_m2", inner, raw, "detail")
        elif total and veranda and veranda < total * 0.6:
            obs.add("covered_m2", round(total - veranda, 1), f"{shown} − {minus}", "detail")
        plot, raw = find("Plot")
        obs.add("plot_m2", plot, raw, "detail")


def _ended(marks: str) -> Gone | None:
    if re.search(r"\bsold\b", marks, re.I):
        return Gone(reason="sold")
    if re.search(r"\breserved\b|\bunder offer\b|\bsale agreed\b", marks, re.I):
        return Gone(reason="reserved")
    return None


def _rooms(obs: Observation, body: str, origin: Origin) -> None:
    for field, name in (("bedrooms", "Bedroom"), ("bathrooms", "Bathroom")):
        hit = re.search(rf"^(?:{name}s?: *(\d+)|(\d+) {name}s?)\b", body, re.I | re.M)
        if hit:
            obs.add(field, int(hit.group(1) or hit.group(2)), hit.group(0), origin)
    if obs.get("subtype") == "studio":
        obs.add("bedrooms", 0, "studio", origin)


def _titles(tree: LexborHTMLParser, css: str) -> list[str]:
    """Подсказки значков: «2 Bedrooms», «Resale<br>Year Built: 2005»."""
    hints = (unescape(node.attributes.get("title") or "") for node in tree.css(css))
    return [part.strip() for hint in hints for part in re.split(r"<br\s*/?>|\n", hint) if part.strip()]


def _html(tree: LexborHTMLParser, css: str) -> str:
    node = tree.css_first(css)
    return (node.html or "") if node is not None else ""


class BuyCyprus(PaphosAgency):
    meta = SourceMeta(
        id="buycyprus",
        name="Buy Cyprus",
        kind="agency",
        homepage="https://www.buycyprus.com",
        public=False,
        policy=(
            "robots.txt разрешает обход, но по условиям объявления — для личного некоммерческого использования. "
            "Собираем для себя, на публичный сайт объекты не выводим."
        ),
        checked_on="2026-12-23",
    )
    hosts = frozenset({"www.buycyprus.com"})
    base = "https://www.buycyprus.com"
    slugs: ClassVar[dict[Kind, str]] = {"apartment": "apartments", "house": "houses"}


class Olugio(PaphosAgency):
    meta = SourceMeta(
        id="olugio",
        name="Olugio",
        kind="agency",
        homepage="https://www.olugio.com",
        public=False,
        policy=(
            "robots.txt закрывает только смену валюты, но по условиям объявления — для личного некоммерческого "
            "использования. Собираем для себя, на публичный сайт объекты не выводим."
        ),
        checked_on="2026-12-23",
    )
    hosts = frozenset({"www.olugio.com"})
    base = "https://www.olugio.com"
    slugs: ClassVar[dict[Kind, str]] = {"apartment": "apartment-flat", "house": "house"}
