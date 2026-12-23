import type { Area, District, HeatArea, HeatFile, HeatLayer, Kind } from "../contract";
import type { Box } from "./filters";
import { euro, m2, num } from "./format";
import { beds } from "./labels";

/** Один оттенок, светлота меняется равномерно: порядок виден и при дальтонизме. На тёмной теме дорогое — светлое. */
export const RAMP = {
  light: ["#cd99dd", "#ba79ce", "#a356ba", "#8b3ca2", "#702984", "#521962"],
  dark: ["#733885", "#8c45a1", "#a258b8", "#c17bd7", "#d6a0e7", "#eac8f4"],
} as const;
export interface Tone { fill: string; ink: string }

/** Цвет ступени и цвет цифр на ней. Когда ступеней меньше шести, берём их с дорогого края. */
export function tone(level: number, breaks: readonly number[], theme: "light" | "dark"): Tone {
  const fill = RAMP[theme];
  const step = breaks.filter((b) => level >= b).length;
  const at = Math.min(fill.length - 1, step + Math.max(0, fill.length - 1 - breaks.length));
  const light = theme === "light" ? at < 2 : at > 2;
  return { fill: fill[at]!, ink: light ? "#15211e" : "#ffffff" };
}

export const layerOf = (file: HeatFile, kind: Kind | null): HeatLayer | null => file.layers.find((l) => l.kind === (kind ?? "apartment")) ?? null;
export const middleOf = (layer: HeatLayer, district: District) => layer.districts.find((d) => d.district === district)?.ppm2 ?? null;

/** «≈ 7 450+»: примерно, а на деле дороже. */
export const levelText = (row: HeatArea) => (row.ppm2 == null ? "" : `${row.rough ? "≈" : ""}${num(row.ppm2)}${row.capped ? "+" : ""}`);
export const homeText = ({ kind, home }: HeatLayer) =>
  `${kind === "apartment" ? "новая квартира" : "новый дом"} ${m2(home.covered_m2)}, ${beds(home.bedrooms)}${home.plot_m2 ? `, участок ${m2(home.plot_m2)}` : ""}, цена с НДС`;
export const limitText = ({ price_eur: [low, high] }: HeatFile) =>
  `Учтены объявления от ${num(low / 1000)} до ${num(high / 1000)} тысяч €. Дороже мы не собираем, поэтому районы со знаком «+» на деле дороже.`;
export const halfText = (row: HeatArea) => (row.half ? `${num(row.half[0])} – ${euro(row.half[1])}` : "");

type Point = [lng: number, lat: number];
/** Центр ячейки и её углы. Углы соседей считаются из целых чисел и совпадают точно, поэтому швов на карте нет. */
export function hexagon([q, r]: readonly [number, number], grid: HeatFile["grid"]): Point[] {
  const [x, y] = [2 * q + r, 3 * r]; // в половинах ширины и радиуса
  const lng = (k: number) => grid.lng + (k * grid.radius_m * (Math.sqrt(3) / 2)) / (111_195 * Math.cos((grid.lat * Math.PI) / 180));
  const lat = (k: number) => grid.lat + (k * grid.radius_m) / 2 / 111_195;
  return ([[0, 2], [-1, 1], [-1, -1], [0, -2], [1, -1], [1, 1]] as const).map(([a, b]) => [+lng(x + a).toFixed(6), +lat(y + b).toFixed(6)]);
}

/** Внешний контур группы ячеек: рёбра, которые не достались соседу. */
export function outline(cells: readonly (readonly [number, number])[], grid: HeatFile["grid"]): Point[][] {
  const edges = new Map<string, Point[] | null>();
  for (const cell of cells) {
    const corners = hexagon(cell, grid);
    corners.forEach((a, i) => {
      const b = corners[(i + 1) % 6]!;
      const key = [a.join(), b.join()].sort().join("|");
      edges.set(key, edges.has(key) ? null : [a, b]);
    });
  }
  return [...edges.values()].filter((e) => e != null);
}

/** Где подписывать район: центр из справочника, а если его нет — середина ячеек. */
export function labelPoint(row: HeatArea, area: Area | null, grid: HeatFile["grid"]): Point | null {
  if (area?.center) return [area.center[1], area.center[0]];
  if (!row.cells.length) return null;
  const corners = row.cells.flatMap((c) => hexagon(c, grid));
  const middle = (i: 0 | 1) => corners.reduce((s, p) => s + p[i], 0) / corners.length;
  return [middle(0), middle(1)];
}

/** Куда смотрит карта: оба округа целиком, а выбранный — на районы, где 95 % его объявлений. Иначе одна горная деревня отодвинет город. */
export function boundsOf(rows: readonly HeatArea[], areas: (id: string) => Area | null, district: District | null, grid: HeatFile["grid"]): Box | null {
  const mine = rows.filter((r) => r.ppm2 != null && (!district || areas(r.area_id)?.district === district)).sort((a, b) => b.n - a.n);
  const enough = mine.reduce((s, r) => s + r.n, 0) * (district ? 0.95 : 1);
  let seen = 0;
  const points = mine.flatMap((r) => {
    const p = seen < enough ? labelPoint(r, areas(r.area_id), grid) : null;
    seen += r.n;
    return p ? [p] : [];
  });
  if (!points.length) return null;
  const [lng, lat] = [points.map((p) => p[0]), points.map((p) => p[1])];
  return [Math.min(...lat) - 0.01, Math.min(...lng) - 0.01, Math.max(...lat) + 0.01, Math.max(...lng) + 0.01];
}

export interface Mark { x: number; y: number; width: number; height: number }
/** Какие подписи помещаются без наложения. Кто раньше в списке, тот важнее. */
export function fitting(marks: readonly Mark[], gap = 3): boolean[] {
  const taken: Mark[] = [];
  return marks.map((m) => {
    const free = taken.every((t) => Math.abs(t.x - m.x) * 2 >= t.width + m.width + gap * 2 || Math.abs(t.y - m.y) * 2 >= t.height + m.height + gap * 2);
    if (free) taken.push(m);
    return free;
  });
}
