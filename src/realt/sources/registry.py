"""Все источники: подключённые и закрытые. Причина отказа — такой же результат, как и данные."""

from __future__ import annotations

from datetime import date
from typing import NamedTuple

from realt.model import SourceMeta
from realt.sources.base import Source
from realt.sources.estatebud import CyprusProperties, Domus, Fox, Kadis, Option, Purple, Vivo
from realt.sources.offer import Offer
from realt.sources.paphos import BuyCyprus, Olugio
from realt.sources.sunshine import Sunshine
from realt.sources.telegram import GROUPS

WEB: dict[str, type[Source]] = {
    cls.meta.id: cls
    for cls in (
        Kadis, Vivo, Option, Purple, Fox, Offer, Sunshine, Domus, CyprusProperties, BuyCyprus, Olugio,
    )
}  # fmt: skip
# Адаптер готов, но обходить пока нельзя: ни по расписанию, ни вручную. Причина — в паспорте источника.
WAITING = frozenset(name for name, cls in WEB.items() if cls.meta.status != "connected")


class Change(NamedTuple):
    day: date
    text: str


# Последнее расширение источников. Медиана от него сдвигается, а цены нет, поэтому сравнения начинаются с этого дня:
# ряд в trends.json — заново, а события по дням новых источников не считаем, пока они не займут всё окно.
CHANGE = Change(
    date(2026, 12, 24),
    "24 декабря добавились два агентства, Sunshine Luxury Villas и Cyprus Domus. У них больше дорогих новостроек, "
    "поэтому медиана цены за м² стала выше. Цены при этом не росли.",
)


def _closed(
    ident: str,
    name: str,
    homepage: str,
    policy: str,
    status: str = "closed",
    *,
    kind: str = "portal",
    checked_on: str = "2026-12-22",
) -> SourceMeta:
    return SourceMeta.model_validate(
        {
            "id": ident,
            "name": name,
            "kind": kind,
            "homepage": homepage,
            "public": False,
            "status": status,
            "policy": policy,
            "checked_on": checked_on,
        }
    )


CLOSED: tuple[SourceMeta, ...] = (
    _closed(
        "bazaraki",
        "Bazaraki",
        "https://www.bazaraki.com",
        "Программам доступ закрыт (HTTP 403), robots.txt запрещает API и фильтры. Блокировку не обходим.",
        "manual",
    ),
    _closed(
        "buysell",
        "BuySell Cyprus",
        "https://www.buysellcyprus.com",
        "Проверка на бота (HTTP 403). Не обходим.",
    ),
    _closed(
        "home_cy",
        "home.cy",
        "https://home.cy",
        "Капча, условия использования запрещают автоматический сбор.",
    ),
    _closed(
        "index_cy", "INDEX.cy", "https://index.cy", "Условия использования запрещают автоматический сбор данных."
    ),
    _closed(
        "zyprus", "Zyprus", "https://www.zyprus.com", "Сайт отвечает программе отказом (HTTP 403). Не обходим."
    ),
    _closed(
        "delfi", "Delfi Properties", "https://delfiproperties.com.cy", "Условия запрещают копировать объявления."
    ),
    _closed(
        "gordian", "Gordian", "https://www.gogordian.com", "Условия запрещают хранить данные и ставить ссылки."
    ),
    _closed(
        "altamira", "Altamira / doValue", "https://www.altamirarealestate.com.cy", "Условия: только личный просмотр."
    ),
    _closed(
        "realting", "Realting", "https://realting.com", "Условия: только личное использование, без публикации."
    ),
    _closed("dom", "DOM.com.cy", "https://dom.com.cy", "Использование материалов только с письменного согласия."),
    _closed(
        "leptos", "Leptos Estates", "https://www.leptosestates.com", "Страница условий отвечает отказом (HTTP 403)."
    ),
    *(
        _closed(ident, name, homepage, policy, kind=kind, checked_on="2026-12-23")
        for ident, name, homepage, kind, policy in (
            (
                "remu", "REMU, Bank of Cyprus", "https://www.remuproperties.com", "portal",
                "Изъятое банком жильё. Сайт отвечает программе проверкой соединения (HTTP 403). Не обходим.",
            ),
            (
                "spitogatos", "Spitogatos", "https://www.spitogatos.com.cy", "portal",
                "Вместо сайта программа получает страницу проверки. Не обходим.",
            ),
            (
                "homecyprus", "HomeCyprus", "https://www.homecyprus.com", "portal",
                "Условия запрещают автоматические программы.",
            ),
            (
                "cyprus101", "Cyprus101", "https://cyprus101.com", "agency",
                "Условия запрещают автоматический сбор без письменного согласия.",
            ),
            (
                "lazarou", "G&P Lazarou", "https://www.gplazarou.com", "agency",
                "Условия запрещают автоматический сбор без письменного согласия.",
            ),
            (
                "sothebys", "Cyprus Sotheby's", "https://www.cyprus-sothebysrealty.com", "agency",
                "Условия запрещают копировать и извлекать объявления.",
            ),
            (
                "constantinou", "Antonios Constantinou", "https://www.antoniosconstantinou.com", "agency",
                "Условия запрещают сбор данных с сайта и ссылки без письменного согласия.",
            ),
            (
                "danos", "Danos", "https://www.danosgroup.com", "agency",
                "Проверка на бота (HTTP 403). Не обходим.",
            ),
            (
                "century21", "Century 21 Cyprus", "https://century21.com.cy", "agency",
                "Сайт отвечает программе отказом (HTTP 403). Не обходим.",
            ),
        )
    ),
)  # fmt: skip


def all_meta() -> list[SourceMeta]:
    return [cls.meta for cls in WEB.values()] + [g.meta for g in GROUPS.values()] + list(CLOSED)


def public_ids() -> set[str]:
    return {m.id for m in all_meta() if m.public and m.status == "connected"}


def newcomers(since: str) -> set[str]:
    """Источники, которых в этот день ещё не было: в сравнении дней они выглядели бы как рост рынка."""
    return {m.id for m in all_meta() if m.since and m.since > since}
