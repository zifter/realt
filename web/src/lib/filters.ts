import type { District, Kind, RealtObject, Verdict } from "../contract";
import { DAY_MS } from "./format";
import { isNewBuild } from "./labels";
import { type Basis, meterOf, priceOf } from "./price";

export type Range = readonly [number | null, number | null];
export type Box = readonly [south: number, west: number, north: number, east: number];
export const SORTS = {
  deal: "Сначала выгодные", fresh: "Сначала новые", cheap: "Сначала дешёвые", dear: "Сначала дорогие", ppm2: "По цене за м²", size: "Сначала большие", drop: "Недавно подешевели",
} as const;
export type Sort = keyof typeof SORTS;

export interface Filters {
  district: District | null;
  areas: readonly string[];
  kind: Kind | null;
  price: Range;
  beds: readonly number[]; // 4 означает «4 и больше»
  size: Range;
  ppm2: Range;
  year: Range;
  build: "new" | "resale" | null;
  deal: readonly Verdict[];
  dropped: boolean;
  fresh: number | null; // дней
  sort: Sort;
  /** По какой цене работают граница, порядок и медианы. По умолчанию — по полной, с НДС. */
  by: Basis;
  box: Box | null;
  /** Одна точка на всех (центр района) или «none» — объекты без места. */
  at: readonly [number, number] | "none" | null;
}

const ANY: Range = [null, null];
export const EMPTY: Filters = {
  district: null, areas: [], kind: null, price: ANY, beds: [], size: ANY, ppm2: ANY, year: ANY, build: null, deal: [], dropped: false, fresh: null, sort: "deal", by: "full", box: null, at: null,
};
export const MAX_BEDS = 4;
export const DROP_DAYS = 60;

function range(text: string | null): Range {
  const match = /^(\d*)-(\d*)$/.exec(text ?? "");
  if (!match) return ANY;
  const low = match[1] ? Number(match[1]) : null;
  const high = match[2] ? Number(match[2]) : null;
  return low != null && high != null && low > high ? [high, low] : [low, high];
}
const oneOf = <T extends string>(text: string | null, values: readonly T[]): T | null => (values.includes(text as T) ? (text as T) : null);
const numbers = (text: string | null, length: number): number[] | null => {
  const parts = (text ?? "").split(",").map(Number);
  return text && parts.length === length && parts.every(Number.isFinite) ? parts : null;
};

/** Адрес → фильтры. Непонятные значения молча пропускаются: чужая ссылка не должна ломать страницу. */
export function parse(search: string): Filters {
  const q = new URLSearchParams(search);
  const list = (key: string) => (q.get(key) ?? "").split(",").filter(Boolean);
  const box = numbers(q.get("box"), 4);
  const at = numbers(q.get("at"), 2);
  const fresh = Number(q.get("fresh"));
  return {
    district: oneOf(q.get("d"), ["paphos", "limassol"]),
    areas: list("area").filter((id) => /^[a-z0-9_-]+$/.test(id)),
    kind: oneOf(q.get("kind"), ["apartment", "house"]),
    price: range(q.get("price")),
    beds: [...new Set(list("beds").map(Number))].filter((n) => Number.isInteger(n) && n >= 0 && n <= MAX_BEDS).sort(),
    size: range(q.get("m2")),
    ppm2: range(q.get("ppm2")),
    year: range(q.get("year")),
    build: oneOf(q.get("build"), ["new", "resale"]),
    deal: list("deal").filter((v): v is Verdict => ["below", "near", "above", "insufficient"].includes(v)),
    dropped: q.get("drop") === "1",
    fresh: Number.isInteger(fresh) && fresh > 0 && fresh <= 90 ? fresh : null,
    sort: oneOf(q.get("sort"), Object.keys(SORTS) as Sort[]) ?? "deal",
    by: q.get("by") === "listing" ? "listing" : "full",
    box: box && box[0]! < box[2]! && box[1]! < box[3]! ? (box as unknown as Box) : null,
    at: q.get("at") === "none" ? "none" : (at as [number, number] | null),
  };
}

const span = ([low, high]: Range) => (low == null && high == null ? null : `${low ?? ""}-${high ?? ""}`);

/** Фильтры → адрес. Значения по умолчанию не пишем, чтобы ссылка оставалась короткой. */
export function format(f: Filters, extra: Record<string, string | null> = {}): string {
  const pairs: [string, string | null][] = [
    ["d", f.district], ["area", f.areas.join(",") || null], ["kind", f.kind], ["price", span(f.price)], ["beds", f.beds.join(",") || null], ["m2", span(f.size)],
    ["ppm2", span(f.ppm2)], ["year", span(f.year)], ["build", f.build], ["deal", f.deal.join(",") || null], ["drop", f.dropped ? "1" : null], ["fresh", f.fresh ? String(f.fresh) : null],
    ["sort", f.sort === "deal" ? null : f.sort], ["by", f.by === "full" ? null : f.by], ["box", f.box ? f.box.map((v) => v.toFixed(4)).join(",") : null], ["at", f.at === "none" ? "none" : f.at ? f.at.join(",") : null], ...Object.entries(extra),
  ];
  const text = pairs.filter((p): p is [string, string] => p[1] != null && p[1] !== "").map(([k, v]) => `${k}=${encodeURIComponent(v).replaceAll("%2C", ",")}`).join("&");
  return text && `?${text}`;
}

const inside = (value: number | null, [low, high]: Range) => (low == null && high == null) || (value != null && (low == null || value >= low) && (high == null || value <= high));
export const droppedAt = (o: RealtObject) => (o.price_change && o.price_eur != null && o.price_change.from_eur > o.price_eur ? Date.parse(o.price_change.at) : null);

/** Все условия, кроме видимой области карты: их применяет inBox. */
export function matches(o: RealtObject, f: Filters, now: number): boolean {
  if (f.district && o.district !== f.district) return false;
  if (f.areas.length && !(o.area_id && f.areas.includes(o.area_id))) return false;
  if (f.kind && o.kind !== f.kind) return false;
  if (!inside(priceOf(o, f.by), f.price) || !inside(o.covered_m2, f.size) || !inside(meterOf(o, f.by), f.ppm2) || !inside(o.year_built, f.year)) return false;
  if (f.beds.length && !(o.bedrooms != null && f.beds.includes(Math.min(o.bedrooms, MAX_BEDS)))) return false;
  if (f.build && (o.condition == null || isNewBuild(o.condition) !== (f.build === "new"))) return false;
  if (f.deal.length && !f.deal.includes(o.valuation.verdict)) return false;
  if (f.dropped && now - (droppedAt(o) ?? 0) > DROP_DAYS * DAY_MS) return false;
  if (f.fresh && !(o.listed_at && now - Date.parse(o.listed_at) <= f.fresh * DAY_MS)) return false;
  return true;
}

export function inBox(o: RealtObject, box: Box | null, at: Filters["at"]): boolean {
  if (at === "none") return o.geo == null;
  if (at) return o.geo != null && o.geo.lat === at[0] && o.geo.lng === at[1];
  if (!box) return true;
  return o.geo != null && o.geo.lat >= box[0] && o.geo.lng >= box[1] && o.geo.lat <= box[2] && o.geo.lng <= box[3];
}

const CONFIDENCE_WEIGHT = { high: 1, medium: 0.75, low: 0.4 } as const;
/** Дешевле похожих больше чем на столько — чаще ошибка в объявлении или особые условия, а не находка. */
export const TOO_GOOD = 30;
/** Отличие, которое ещё не выгода: MIN_GAP в расчёте оценки. */
const USUAL_GAP = 7;
export const tooGood = (o: RealtObject) => o.valuation.verdict === "below" && (o.valuation.diff_pct ?? 0) < -TOO_GOOD;
/**
 * Выгода с двумя поправками. На уверенность: −20 % с низкой не обгоняют −12 % с высокой.
 * На правдоподобие: за порогом TOO_GOOD выгода убывает, и −50 % стоят в списке там же, где −10 %.
 * «Как у похожих» — не выгода, даже если до середины похожих далеко: рядом такие же стоят столько же.
 */
const deal = ({ valuation: { verdict, diff_pct, confidence } }: RealtObject) => {
  if (diff_pct == null || !confidence) return null;
  const diff = verdict === "near" ? Math.max(diff_pct, -USUAL_GAP) : diff_pct;
  return Math.min(0, Math.max(diff, -2 * TOO_GOOD - diff)) * CONFIDENCE_WEIGHT[confidence] + Math.max(0, diff);
};

/** Неизвестные значения всегда в конце, при равенстве порядок стабилен по id. */
export function sorted(items: readonly RealtObject[], sort: Sort, by: Basis = "full"): RealtObject[] {
  const key: (o: RealtObject) => number | null = {
    fresh: (o: RealtObject) => (o.listed_at ? -Date.parse(o.listed_at) : null),
    deal,
    cheap: (o: RealtObject) => priceOf(o, by),
    dear: (o: RealtObject) => { const price = priceOf(o, by); return price == null ? null : -price; },
    ppm2: (o: RealtObject) => meterOf(o, by),
    size: (o: RealtObject) => (o.covered_m2 == null ? null : -o.covered_m2),
    drop: (o: RealtObject) => { const at = droppedAt(o); return at == null ? null : -at; },
  }[sort];
  return items
    .map((o) => [key(o) ?? Infinity, o] as const)
    .sort(([a, x], [b, y]) => (a === b ? y.id - x.id : a - b))
    .map(([, o]) => o);
}

/** Сброс убирает условия, но не то, как человек смотрит на список. */
export const cleared = (f: Filters): Filters => ({ ...EMPTY, sort: f.sort, by: f.by });

/** Сколько фильтров включено: для кнопки на телефоне. Карта, порядок и выбор цены не считаются. */
export function activeCount(f: Filters): number {
  const ranges = [f.price, f.size, f.ppm2, f.year].filter((r) => r !== ANY && (r[0] != null || r[1] != null)).length;
  return ranges + [f.district, f.areas.length, f.kind, f.beds.length, f.build, f.deal.length, f.dropped, f.fresh].filter(Boolean).length;
}

export function median(values: (number | null)[]): number | null {
  const v = values.filter((x): x is number => x != null).sort((a, b) => a - b);
  if (!v.length) return null;
  const mid = v.length >> 1;
  return v.length % 2 ? v[mid]! : (v[mid - 1]! + v[mid]!) / 2;
}
