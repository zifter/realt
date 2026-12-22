"""Обновление официальной статистики CYSTAT: `python -m realt.analytics.refresh`. Нужно раз в месяц.

Берём таблицы открытого API PxWeb последовательно и с паузами: при частых запросах сервер отвечает 429.
Ряды земельного департамента и Центробанка публикуются в PDF, их точки в official.json вносятся вручную.
"""

from __future__ import annotations

import itertools
import json
import time
import urllib.parse
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

API = "https://cystatdb.cystat.gov.cy/api/v1/en/8.CYSTAT-DB/"
FILE = Path(__file__).with_name("official.json")
DISTRICTS = {"Lemesos": "limassol", "Pafos": "paphos", "Total": None, "District Total": None}
PAUSE = 4.0
PERMITS = "Construction/Building Permits/"
PRICES = "Price Indices/House Price Index/"
UNITS = {"NUMBER/AREA/VALUE/DWELLING UNITS": "Dwelling units", "MEASUREMENT": "Number"}

# id ряда -> (таблица, переменная периода, переменная округа, фиксированные значения остальных)
TABLES: dict[str, tuple[str, str, str | None, dict[str, str]]] = {
    "cystat-ppm2-apartments": (PRICES + "0430041E.px", "YEAR", "DISTRICT",
        {"MEASURE": "Median price per square metre (€)", "RESIDENTIAL UNIT": "Apartments"}),
    "cystat-ppm2-houses": (PRICES + "0430041E.px", "YEAR", "DISTRICT",
        {"MEASURE": "Median price per square metre (€)", "RESIDENTIAL UNIT": "Houses"}),
    "cystat-sales-apartments": (PRICES + "0430045E.px", "YEAR", "DISTRICT",
        {"MEASURE": "Number of sales", "RESIDENTIAL DWELLINGS": "Apartments"}),
    "cystat-sales-houses": (PRICES + "0430045E.px", "YEAR", "DISTRICT",
        {"MEASURE": "Number of sales", "RESIDENTIAL DWELLINGS": "Houses"}),
    "cystat-permits-year": (PERMITS + "1440011E.px", "YEAR", "DISTRICT", UNITS | {"URBAN/RURAL": "Total"}),
    "cystat-permits-urban": (PERMITS + "1440011E.px", "YEAR", "DISTRICT", UNITS | {"URBAN/RURAL": "Urban"}),
    "cystat-permits-rural": (PERMITS + "1440011E.px", "YEAR", "DISTRICT", UNITS | {"URBAN/RURAL": "Rural"}),
    "cystat-permits-month": (PERMITS + "1440010E.px", "MONTH", "DISTRICT",
        UNITS | {"URBAN/RURAL": "Total", "REFERENCE PERIOD": "Monthly data"}),
}  # fmt: skip
SINCE = {"YEAR": "2015", "MONTH": "2024"}


def fetch(client: httpx.Client, table: str, fixed: dict[str, str]) -> dict[str, Any]:
    """Описание таблицы, затем только нужные строки: так ответ маленький и запросов два."""
    url = API + urllib.parse.quote(table)
    meta = client.get(url).raise_for_status().json()
    query = []
    for variable in meta["variables"]:
        if variable["code"] in fixed:
            code = variable["values"][variable["valueTexts"].index(fixed[variable["code"]])]
            query.append({"code": variable["code"], "selection": {"filter": "item", "values": [code]}})
    time.sleep(PAUSE)
    body = {"query": query, "response": {"format": "json-stat2"}}
    data: dict[str, Any] = client.post(url, json=body).raise_for_status().json()
    return data


def points(data: dict[str, Any], period: str, district: str | None) -> list[dict[str, Any]]:
    """Точки ряда из ответа JSON-stat 2. Пропуски («:», null) не заменяем нулём."""
    names = data["id"]
    labels = []
    for name in names:
        category = data["dimension"][name]["category"]
        index = category["index"]
        order = sorted(index, key=index.__getitem__) if isinstance(index, dict) else index
        labels.append([category["label"][k] for k in order])
    values = data["value"]
    found = []
    for place, key in enumerate(itertools.product(*labels)):
        row = dict(zip(names, key, strict=True))
        value = values[place] if isinstance(values, list) else values.get(str(place))
        where = row[district] if district else "Total"
        when = row[period].replace("M", "-").replace("Q", "-Q")
        if value is None or where not in DISTRICTS or when < SINCE[period]:
            continue
        found.append({"period": when, "district": DISTRICTS[where], "value": value})
    return sorted(found, key=lambda p: (p["period"], p["district"] or ""))


def main() -> None:
    content = json.loads(FILE.read_text("utf-8"))
    today = datetime.now(UTC).date().isoformat()
    with httpx.Client(timeout=30, follow_redirects=True) as client:
        for series in content["series"]:
            if series["id"] not in TABLES:
                continue
            table, period, district, fixed = TABLES[series["id"]]
            data = fetch(client, table, fixed)
            series["points"] = points(data, period, district)
            series["published"] = data["updated"][:10]
            series["retrieved"] = today
            series["period"] = f"{series['points'][0]['period']} — {series['points'][-1]['period']}"
            print(series["id"], len(series["points"]), series["period"])
            time.sleep(PAUSE)
    FILE.write_text(json.dumps(content, ensure_ascii=False, indent=1) + "\n", "utf-8")


if __name__ == "__main__":
    main()
