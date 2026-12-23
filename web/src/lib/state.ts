import { computed, signal } from "@preact/signals";
import type { Area, RealtObject } from "../contract";
import { areasFile, manifest, objectsFile, sourcesFile } from "./data";
import { inBox, matches, sorted } from "./filters";
import { filters } from "./route";

/** «Сейчас» одно на всю страницу, чтобы список, карта и подписи не расходились. */
export const now = signal(Date.now());

/** Какую цену человек выбрал главной. Сигнал отдельный, чтобы метки и строки не перерисовывались от каждого фильтра. */
export const basis = computed(() => filters.value.by);
/** Ставки и пределы НДС, по которым посчитана выгрузка. */
export const vatRules = computed(() => (manifest.signal.value.state === "ready" ? manifest.signal.value.value.vat : undefined));

const NONE: readonly RealtObject[] = [];
export const all = computed(() => (objectsFile.signal.value.state === "ready" ? objectsFile.signal.value.value.objects : NONE));
export const byId = computed(() => new Map(all.value.map((o) => [o.id, o])));

/** Подходят под фильтры, без учёта карты: это видит карта. */
export const matched = computed(() => all.value.filter((o) => matches(o, filters.value, now.value)));
/** Подходят и попадают в видимую область: это видит список. */
export const listed = computed(() => {
  const { box, at, sort, by } = filters.value;
  return sorted(matched.value.filter((o) => inBox(o, box, at)), sort, by);
});
export const withoutPlace = computed(() => sorted(matched.value.filter((o) => o.geo == null), filters.value.sort, filters.value.by));

const areaMap = computed(() => new Map<string, Area>(areasFile.signal.value.state === "ready" ? areasFile.signal.value.value.areas.map((a) => [a.id, a]) : []));
export const area = (id: string | null) => (id == null ? null : (areaMap.value.get(id) ?? null));
export const areaName = (id: string | null) => area(id)?.name ?? null;

const sourceMap = computed(() => new Map(sourcesFile.signal.value.state === "ready" ? sourcesFile.signal.value.value.sources.map((s) => [s.id, s.name]) : []));
export const sourceName = (id: string) => sourceMap.value.get(id) ?? id;

/** Объекты под указателем или фокусом: в списке это одна карточка, на карте — целый кластер. */
export const hot = signal<ReadonlySet<number>>(new Set());
export const setHot = (ids: Iterable<number>) => (hot.value = new Set(ids));

export const freshness = computed(() => {
  const m = manifest.signal.value;
  if (m.state !== "ready") return null;
  const hours = (now.value - Date.parse(m.value.data_at)) / 3_600_000;
  return { at: m.value.data_at, stale: hours > m.value.stale_after_hours, synthetic: m.value.synthetic };
});
