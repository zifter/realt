import type { Geo } from "../contract";
import { meters, NBSP } from "./format";

export type Level = NonNullable<Geo["level"]>;

/** Что известно о месте. Старая выгрузка уровня не знает: тогда точка источника — это квартал. */
export const levelOf = (geo: Geo): Level => geo.level ?? (geo.precision === "area" ? "area" : "quarter");

/** Коротко, для подписи метки на карте. */
export const LEVEL: Record<Level, string> = {
  complex: "место известно до дома или комплекса",
  street: "место известно до улицы",
  quarter: "место известно до квартала",
  area: "известен только район",
};

const HOW: Record<NonNullable<Geo["method"]>, string> = {
  name: "Комплекс назван в объявлении, его место взято с карты OpenStreetMap.",
  agree: "Точки двух агентств для этого проекта сошлись.",
  street: "Улица названа в объявлении, её место взято с карты OpenStreetMap.",
  source: "Точку дало агентство, которое продаёт объект.",
  project: "Точку дало другое агентство: оно продаёт квартиры в том же проекте.",
  area: "",
};

/** Полная фраза для карточки: насколько точно известно место и откуда. */
export function explain(geo: Geo | null, area: string | null): string {
  if (geo == null) return "Точки на карте нет: в объявлении назван только округ или неточный район.";
  const within = `в круге радиусом ${meters(geo.radius_m)}`;
  const level = levelOf(geo);
  if (level === "area") return `Известен только район${area ? ` ${area}` : ""}. На карте стоит его центр, дом, скорее всего, ${within}.`;
  const what = { complex: "Место известно до дома или комплекса", street: "Место известно до улицы", quarter: "Место известно до квартала" }[level];
  return [
    `${what}: дом, скорее всего, ${within}.`,
    geo.method ? HOW[geo.method] : "",
    geo.blurred ? "Точку мы нарочно сдвинули: точный адрес жилья от собственника не раскрываем." : "",
  ].filter(Boolean).join(" ");
}

/** Расстояние с учётом неточности точки: до моря 400 м при радиусе 750 м — это «до 1,2 км», а не «400 м». */
export function away(distance: number, radius: number): string {
  const near = meters(distance - radius);
  const far = meters(distance + radius);
  if (distance - radius < 100) return `до${NBSP}${far}`;
  const [value, unit] = near.split(NBSP);
  return far.endsWith(`${NBSP}${unit}`) ? `${value}–${far}` : `${near} – ${far}`;
}
