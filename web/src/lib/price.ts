import type { RealtObject, VatRules } from "../contract";
import { euro, NBSP } from "./format";

/** Какую цену показываем крупно и по какой фильтруем: полную, с НДС, или как в объявлении. */
export type Basis = "full" | "listing";
export const BASIS: Record<Basis, string> = { full: "С НДС", listing: "Из объявления" };

type Priced = Pick<RealtObject, "price_eur" | "full_eur" | "ppm2" | "full_ppm2" | "vat">;
/** Полную цену считает выгрузка. В старой выгрузке её нет, тогда остаётся цена из объявления. */
export const priceOf = (o: Pick<Priced, "price_eur" | "full_eur">, by: Basis) => (by === "full" ? (o.full_eur ?? o.price_eur) : o.price_eur);
export const meterOf = (o: Pick<Priced, "ppm2" | "full_ppm2">, by: Basis) => (by === "full" ? (o.full_ppm2 ?? o.ppm2) : o.ppm2);

/** Налог прибавлен, то есть у объекта две разные цены. */
export const taxed = (o: Priced) => o.vat === "extra" && o.price_eur != null && o.full_eur != null;

export const withVat = (rules: VatRules | undefined) => (rules ? `с${NBSP}НДС${NBSP}${rules.standard_pct}${NBSP}%` : `с${NBSP}НДС`);

/** На сколько изменилась цена. Прежняя полная цена посчитана с тем же налогом, поэтому разница честная. */
export function change(o: RealtObject, by: Basis): number {
  const now = priceOf(o, by);
  if (!o.price_change || now == null) return 0;
  if (by === "full" && taxed(o)) return o.price_change.from_full_eur == null ? 0 : now - o.price_change.from_full_eur;
  return now - o.price_change.from_eur;
}

/** Что сказать об НДС, когда вторая цена не нужна. */
export function vatNote(o: RealtObject): string {
  if (o.vat === "included") return "НДС включён";
  if (o.vat === "none") return "НДС не нужен";
  if (o.vat === "extra") return "+ НДС";
  return o.vat_likely ? "НДС не указан, вероятен" : "НДС не указан";
}

/** Цена одной строкой: для подписей меток, заголовка вкладки и чтения вслух. */
export function priceText(o: RealtObject, by: Basis): string {
  if (o.price_eur == null) return "Цена не указана";
  if (!taxed(o)) return `${euro(o.price_eur)}, ${vatNote(o)}`;
  const full = `${euro(o.full_eur!)} с${NBSP}НДС`;
  return by === "full" ? `${full}, в объявлении ${euro(o.price_eur)}` : `${euro(o.price_eur)} в объявлении, ${full}`;
}
