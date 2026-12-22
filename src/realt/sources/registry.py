"""Все источники: подключённые и закрытые. Причина отказа — такой же результат, как и данные."""

from __future__ import annotations

from realt.model import SourceMeta
from realt.sources.base import Source
from realt.sources.estatebud import Fox, Kadis, Option, Purple, Vivo
from realt.sources.offer import Offer
from realt.sources.telegram import GROUPS

WEB: dict[str, type[Source]] = {cls.meta.id: cls for cls in (Kadis, Vivo, Option, Purple, Fox, Offer)}


def _closed(ident: str, name: str, homepage: str, policy: str, status: str = "closed") -> SourceMeta:
    return SourceMeta.model_validate(
        {
            "id": ident,
            "name": name,
            "kind": "portal",
            "homepage": homepage,
            "public": False,
            "status": status,
            "policy": policy,
            "checked_on": "2026-12-22",
        }
    )


CLOSED: tuple[SourceMeta, ...] = (
    _closed(
        "bazaraki",
        "Bazaraki",
        "https://www.bazaraki.com",
        "Cloudflare блокирует программу (HTTP 403), robots.txt закрывает API и фильтры. Блокировку не обходим. "
        "Законная замена — письма по сохранённому поиску: их нужно включить в личном кабинете.",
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
)  # fmt: skip


def all_meta() -> list[SourceMeta]:
    return [cls.meta for cls in WEB.values()] + [g.meta for g in GROUPS.values()] + list(CLOSED)


def public_ids() -> set[str]:
    return {m.id for m in all_meta() if m.public and m.status == "connected"}
