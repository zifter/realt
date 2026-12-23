import type { Area, Condition, District, FactField, FactValue, Kind, QualityCode, RealtObject, Source, Valuation, Vat, Verdict } from "../contract";
import { m2, NBSP, plural, wholePercent } from "./format";

export const DISTRICT: Record<District, string> = { paphos: "Пафос", limassol: "Лимассол" };
export const KIND: Record<Kind, string> = { apartment: "Квартира", house: "Дом" };
export const KINDS: Record<Kind, string> = { apartment: "Квартиры", house: "Дома" };
const SUBTYPE: Record<string, string> = {
  penthouse: "Пентхаус", villa: "Вилла", townhouse: "Таунхаус", bungalow: "Бунгало", maisonette: "Мезонет", studio: "Студия",
  detached: "Отдельный дом", semi_detached: "Дом на две семьи", ground_floor: "Квартира на первом этаже", whole_floor: "Квартира на весь этаж",
};
export const ZONE: Record<Area["zone"], string> = { coast: "у моря", city: "город", suburb: "пригород", village: "деревня", hills: "холмы", mountains: "горы" };
export const CONDITION: Record<NonNullable<Condition>, string> = { new: "Новый", under_construction: "Строится", off_plan: "На этапе проекта", resale: "Вторичка" };
export const VAT: Record<NonNullable<Vat>, string> = { extra: "НДС сверху", included: "НДС включён", none: "НДС не нужен" };
export const CONFIDENCE = { high: "высокая", medium: "средняя", low: "низкая" } as const;
export const AGE = { new_build: "Новостройки", y0_5: "до 5 лет", y6_15: "6–15 лет", y16_30: "16–30 лет", y31_plus: "старше 30 лет", unknown: "год неизвестен" } as const;
export const SOURCE_KIND: Record<Source["kind"], string> = { portal: "портал", agency: "агентство", telegram: "Telegram", legacy: "прежний монитор" };
export const HEALTH: Record<NonNullable<Source["health"]>, string> = {
  ok: "Работает", partial: "Собран не весь", blocked: "Доступ закрыт", backoff: "Пауза после отказа", failed: "Сбой", never: "Ещё не собирали",
};
export const PLACE: Record<QualityCode, string> = {
  sea: "Море", school: "Школа", kindergarten: "Детский сад", supermarket: "Супермаркет", pharmacy: "Аптека", clinic: "Поликлиника", hospital: "Больница",
  food: "Кафе", park: "Парк", bus: "Остановка автобуса", motorway_access: "Выезд на трассу", motorway_noise: "Трасса",
};
export const FACT: Record<FactField, string> = {
  price_eur: "Цена", vat: "НДС", kind: "Тип", subtype: "Вид", bedrooms: "Спальни", bathrooms: "Санузлы", covered_m2: "Крытая площадь", plot_m2: "Участок",
  year_built: "Год постройки", condition: "Состояние", title_deed: "Титул", furnished: "Мебель", pool: "Бассейн", floor: "Этаж", energy: "Энергокласс", area_id: "Район",
};
export const ORIGIN = { structured: "поле источника", detail: "карточка источника", list: "каталог источника", text: "разобрано из описания", legacy: "прежний монитор" } as const;
export const FACTOR: Record<Valuation["factors"][number]["code"], string> = {
  size: "Площадь", age: "Возраст", condition: "Состояние", plot: "Участок", bedrooms: "Спальни", area: "Район", vat: "НДС", kind: "Тип",
};
export const WARNING: Record<Valuation["warnings"][number], string> = {
  vat_unknown: "Неизвестно, входит ли НДС в цену. С НДС объект может оказаться дороже.",
  vat_extra: "НДС не входит в цену из объявления.",
  area_ambiguous: "В поле района и в заголовке названы разные места.",
  size_ambiguous: "Источники понимают площадь по-разному, цена м² может быть неточной.",
  size_large: "Площадь необычно большая для такого числа спален. Уточните, входят ли в неё веранды.",
  usual_price: "Рядом продают такое же или просторнее почти за те же деньги.",
  approx_location: "Точного места нет, сравнение идёт по району.",
  size_missing: "Площадь неизвестна.",
  outlier: "Цена сильно выбивается. Возможно, в объявлении ошибка.",
};
export const REFUSAL: Record<NonNullable<Valuation["refusal"]>, string> = {
  no_price: "Цена не указана.", no_size: "Площадь неизвестна, цену за м² не посчитать.", no_area: "Район неизвестен.", few_peers: "Похожих объектов слишком мало.",
  outlier: "Цена или площадь выглядят ошибкой.", wide_spread: "Цены похожих слишком разные.", removed: "Объект снят с продажи, поэтому его не оцениваем.",
};
const FURNISHED: Record<string, string> = { full: "есть", partial: "частично", none: "нет", optional: "по договорённости" };
const POOL: Record<string, string> = { private: "свой", shared: "общий", yes: "есть", none: "нет" };

export const subtype = (value: string | null) => (value ? (SUBTYPE[value] ?? null) : null);
export const beds = (n: number) => (n === 0 ? "студия" : `${n}${NBSP}${plural(n, "спальня", "спальни", "спален")}`);

export function title(o: RealtObject): string {
  const what = subtype(o.subtype) ?? KIND[o.kind];
  const parts = [o.bedrooms == null ? null : beds(o.bedrooms), o.covered_m2 == null ? null : m2(o.covered_m2)].filter(Boolean);
  return parts.length ? `${what}, ${parts.join(", ")}` : what;
}

export function factValue(field: FactField, value: FactValue, areaName: (id: string) => string): string {
  if (typeof value === "boolean") return field === "title_deed" ? (value ? "есть" : "нет") : value ? "да" : "нет";
  switch (field) {
    case "price_eur": return typeof value === "number" ? `${value.toLocaleString("ru-RU")}${NBSP}€` : String(value);
    case "covered_m2": case "plot_m2": return typeof value === "number" ? m2(value) : String(value);
    case "vat": return VAT[value as NonNullable<Vat>] ?? String(value);
    case "kind": return KIND[value as Kind] ?? String(value);
    case "subtype": return subtype(String(value)) ?? String(value);
    case "bedrooms": return value === 0 ? "студия" : String(value);
    case "condition": return CONDITION[value as NonNullable<Condition>] ?? String(value);
    case "furnished": return FURNISHED[value] ?? String(value);
    case "pool": return POOL[value] ?? String(value);
    case "area_id": return areaName(String(value));
    default: return String(value);
  }
}

export function verdictText(verdict: Verdict, diff: number | null): string {
  if (verdict === "insufficient" || diff == null) return "Мало данных для оценки";
  if (verdict === "near") return "Как у похожих";
  return verdict === "below" ? `На ${wholePercent(diff)} дешевле похожих` : `На ${wholePercent(diff)} дороже похожих`;
}

export const isNewBuild = (c: Condition) => c === "new" || c === "under_construction" || c === "off_plan";
