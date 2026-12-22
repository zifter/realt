import type { Area, District, Kind, MarketRow, Quality, QualityCode, RealtObject, Verdict } from "../contract";
import { count, num, percent, share } from "./format";

export interface Cut { district: District; area_id?: string | null; kind?: Kind | null; bedrooms?: number | null; age?: MarketRow["age"] }
const keyOf = (c: Cut) => [c.district, c.area_id ?? "", c.kind ?? "", c.bedrooms ?? "", c.age ?? ""].join("|");

export class Market {
  private rows: Map<string, MarketRow>;
  constructor(readonly all: readonly MarketRow[]) {
    this.rows = new Map(all.map((r) => [keyOf(r), r]));
  }
  get(cut: Cut): MarketRow | null {
    return this.rows.get(keyOf(cut)) ?? null;
  }
}

/** Общая шкала для полос. */
export function scaleOf(rows: (MarketRow | null)[], field: "price" | "ppm2"): [number, number] {
  const values = rows.flatMap((r) => (r ? [r[field].p10, r[field].p25, r[field].median, r[field].p75, r[field].p90] : [])).filter((v): v is number => v != null).sort((a, b) => a - b);
  if (!values.length) return [0, 1];
  // На длинном списке пара необычных районов сжала бы все остальные полосы: их концы упрутся в край шкалы.
  const cut = values.length > 60 ? Math.floor(values.length * 0.02) : 0;
  const low = values[cut]!;
  const high = values[values.length - 1 - cut]!;
  const pad = (high - low) * 0.04;
  return [low - pad, high + pad];
}

export interface Answer { value: string | null; note: string | null }
/** Доля объявлений, подешевевших за последние 30 дней. Без доли не называем и счёт: «0 из 77» читается как ответ. */
export function dropsAnswer({ share: part, n, tracked, median_pct }: MarketRow["drops"]): Answer {
  if (part == null) return { value: null, note: null };
  return { value: share(part), note: `за 30 дней: ${num(n)} из ${num(tracked)}${median_pct == null ? "" : `, обычно на ${percent(median_pct)}`}` };
}
/** Через сколько дней снимают половину объявлений, появившихся при нас. */
export function exposureAnswer({ median_days, n }: MarketRow["exposure"]): Answer {
  if (median_days == null) return { value: null, note: n ? `следим за ${count(n, "новым объявлением", "новыми объявлениями", "новыми объявлениями")}` : null };
  return { value: count(Math.round(median_days), "день", "дня", "дней"), note: `по ${count(n, "новому объявлению", "новым объявлениям", "новым объявлениям")}` };
}
export const EXPOSURE_NOTE = "Срок считаем только по объявлениям, которые появились при нас. Снято — не значит продано.";

export type Weights = Partial<Record<QualityCode, number>>;
/** Балл с весами посетителя. Неизвестные составляющие не считаются нулём: они выпадают из среднего. */
export function qualityScore(q: Quality, weights: Weights = {}): number | null {
  let sum = 0;
  let total = 0;
  for (const c of q.components) {
    const w = weights[c.code] ?? c.weight;
    if (c.score == null || w <= 0) continue;
    sum += c.score * w;
    total += w;
  }
  if (!total) return null;
  // Без своих весов показываем ровно то, что посчитала аналитика.
  return Object.keys(weights).length ? Math.round(sum / total) : q.score == null ? null : Math.round(q.score);
}

export type Mix = Record<Verdict, number> & { known: number };
export function mixByArea(objects: readonly RealtObject[]): Map<string, Mix> {
  const result = new Map<string, Mix>();
  for (const o of objects) {
    if (!o.area_id) continue;
    let m = result.get(o.area_id);
    if (!m) result.set(o.area_id, (m = { below: 0, near: 0, above: 0, insufficient: 0, known: 0 }));
    m[o.valuation.verdict]++;
    if (o.valuation.verdict !== "insufficient") m.known++;
  }
  return result;
}

export function neighbours(area: Area, areas: readonly Area[], n = 6): Area[] {
  if (!area.center) return [];
  const [lat, lng] = area.center;
  const k = Math.cos((lat * Math.PI) / 180);
  const gap = (a: Area) => Math.hypot(a.center![0] - lat, (a.center![1] - lng) * k);
  return areas.filter((a) => a.id !== area.id && a.district === area.district && a.center).sort((a, b) => gap(a) - gap(b)).slice(0, n);
}

/** Меньше этого числа объектов доли не показываем: один объект меняет их слишком сильно. */
export const MIN_SHARE = 8;
