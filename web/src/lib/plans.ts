import type { District } from "../contract";
import type { PlanGeometry, PlanGrowth, PlanKind, PlanLimit, PlanLimitKind, PlanProject, PlanRegion, Plans, PlanSource, PlanStatus } from "../plans-contract";
import type { Box } from "./filters";
import type { PlanGroup } from "./route";

/** От того, что уже строят, к тому, о чём только говорят. В таком порядке идут список, легенда и подписи на карте. */
export const STATUSES = ["building", "funded", "approved", "proposed", "frozen"] as const satisfies readonly PlanStatus[];
export const STATUS: Record<PlanStatus, string> = {
  building: "Строится", funded: "Есть деньги", approved: "Утверждено", proposed: "Обсуждается", frozen: "Заморожено",
};
export const STATUS_MEANS: Record<PlanStatus, string> = {
  building: "работы идут", funded: "решение принято и деньги выделены, работ ещё нет", approved: "план или разрешение есть, денег на стройку нет или они не подтверждены",
  proposed: "обсуждают, изучают или ищут исполнителя", frozen: "остановлено без срока",
};
export const PLAN_KIND: Record<PlanKind, string> = {
  road: "Дорога", transit: "Транспорт", airport: "Аэропорт", port: "Марина", coast: "Берег", plan: "Планировка", housing: "Жильё", resort: "Курорт",
  business: "Работа и магазины", school: "Учёба", health: "Медицина", park: "Парк", water: "Вода и стоки", power: "Электросети",
};
export const LIMIT_KIND: Record<PlanLimitKind, string> = { military: "Военная база", nature: "Охраняемая природа", flood: "Паводок", landslide: "Оползень", rules: "Запрет стройки" };
export const PLAN_SOURCE: Record<PlanSource["kind"], string> = {
  official: "Официальные", eu: "Документы ЕС", professional: "Палаты и юристы", press: "Пресса", developer: "Застройщики о себе",
};
export const REGIONS: [PlanRegion, string][] = [["limassol", "Лимассол"], ["between", "Между городами"], ["paphos", "Пафос"]];
/** Полоса между городами почти вся лежит в округе Лимассол. */
export const inDistrict = (region: PlanRegion, district: District | null) => !district || (region === "paphos" ? "paphos" : "limassol") === district;

export type PlanItem = { role: "project"; it: PlanProject } | { role: "growth"; it: PlanGrowth } | { role: "limit"; it: PlanLimit };

/** Что показать: сначала районы роста, затем проекты по готовности, затем ограничения. */
export function planItems(plans: Plans, group: PlanGroup | null = null, district: District | null = null): PlanItem[] {
  const near = <T extends { region: PlanRegion }>(list: readonly T[]) => list.filter((x) => inDistrict(x.region, district));
  const sure = { high: 0, medium: 1, low: 2 };
  return [
    ...(group && group !== "growth" ? [] : near(plans.growth).sort((a, b) => sure[a.confidence] - sure[b.confidence]).map((it) => ({ role: "growth" as const, it }))),
    ...(group && group !== "projects" ? [] : near(plans.projects).sort((a, b) => STATUSES.indexOf(a.status) - STATUSES.indexOf(b.status)).map((it) => ({ role: "project" as const, it }))),
    ...(group && group !== "limits" ? [] : near(plans.limits).map((it) => ({ role: "limit" as const, it }))),
  ];
}
export const planItem = (plans: Plans, id: string | null): PlanItem | null => (id == null ? null : (planItems(plans).find((x) => x.it.id === id) ?? null));
export const sourcesOf = (plans: Plans, ids: readonly string[]): PlanSource[] => ids.flatMap((id) => plans.sources.find((s) => s.id === id) ?? []);

const YEAR_MS = 365 * 86_400_000;
/** Сведениям больше года: за это время статус стройки мог смениться. */
export const isOld = (asOf: string, now: number) => now - Date.parse(asOf) > YEAR_MS;
const fullDay = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
const monthYear = new Intl.DateTimeFormat("ru-RU", { month: "long", year: "numeric", timeZone: "UTC" });
/** Год пишем всегда: планы живут десятилетиями. */
export const planDay = (value: string) => (value.length === 7 ? monthYear : fullDay).format(Date.parse(value.length === 7 ? `${value}-01` : value)).replace(" г.", "");

type Point = [lng: number, lat: number];
const pair = (p: readonly number[]): Point => [p[0]!, p[1]!];
/** Линии и контуры одним списком: так проще считать границы и середину. */
export function parts(g: PlanGeometry): Point[][] {
  if (g.type === "Point") return [[pair(g.coordinates)]];
  return g.type === "LineString" ? [g.coordinates.map(pair)] : g.coordinates.map((part) => part.map(pair));
}
const gap = (a: Point, b: Point) => Math.hypot((a[0] - b[0]) * Math.cos((a[1] * Math.PI) / 180), a[1] - b[1]);
const span = (line: readonly Point[]) => line.reduce((sum, p, i) => (i ? sum + gap(line[i - 1]!, p) : 0), 0);

function middle(line: readonly Point[]): Point {
  let left = span(line) / 2;
  for (let i = 1; i < line.length; i++) {
    const [a, b] = [line[i - 1]!, line[i]!];
    const step = gap(a, b);
    if (step >= left && step > 0) return [a[0] + ((b[0] - a[0]) * left) / step, a[1] + ((b[1] - a[1]) * left) / step];
    left -= step;
  }
  return line[0]!;
}

/** Точка внутри контура: середина самого широкого отрезка на высоте центра. Простой центр у изогнутой зоны лежит снаружи. */
function within(ring: readonly Point[]): Point {
  const lat = ring.reduce((s, p) => s + p[1], 0) / ring.length;
  const cuts = ring.slice(1).flatMap((b, i) => {
    const a = ring[i]!;
    return a[1] > lat === b[1] > lat ? [] : [a[0] + ((lat - a[1]) * (b[0] - a[0])) / (b[1] - a[1])];
  }).sort((a, b) => a - b);
  let best: [number, number] = [0, 0];
  for (let i = 0; i + 1 < cuts.length; i += 2) if (cuts[i + 1]! - cuts[i]! > best[1] - best[0]) best = [cuts[i]!, cuts[i + 1]!];
  return best[1] > best[0] ? [(best[0] + best[1]) / 2, lat] : ring[0]!;
}

/** Куда ставить подпись. */
export function anchor(g: PlanGeometry): Point {
  if (g.type === "Point") return pair(g.coordinates);
  const longest = parts(g).reduce((a, b) => (span(b) > span(a) ? b : a));
  return g.type === "Polygon" ? within(longest) : middle(longest);
}

export function planBox(shapes: readonly PlanGeometry[], pad = 0.006): Box | null {
  const all = shapes.flatMap((g) => parts(g).flat());
  if (!all.length) return null;
  const [lng, lat] = [all.map((p) => p[0]), all.map((p) => p[1])];
  return [Math.min(...lat) - pad, Math.min(...lng) - pad, Math.max(...lat) + pad, Math.max(...lng) + pad];
}
