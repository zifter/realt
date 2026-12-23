import Supercluster, { type ClusterProperties } from "supercluster";
import type { RealtObject, Verdict } from "../contract";
import type { Box } from "../lib/filters";
import { type Basis, priceOf } from "../lib/price";
import { type Level, levelOf } from "../lib/place";

export interface Pin {
  key: string;
  lat: number;
  lng: number;
  ids: readonly number[];
  /** Есть только у одиночного объекта. */
  object: RealtObject | null;
  minPrice: number | null;
  mix: Readonly<Record<Verdict, number>>;
  /** У всех одна точка: приближение их не разделит. */
  stacked: boolean;
  /** Точность места. У кластера area — если хотя бы у половины объектов известен только район. */
  level: Level;
  /** У скольких объектов метки известен только район. */
  vague: number;
  clusterId: number | null;
}
interface Leaf { object: RealtObject }
interface Sum { min: number; below: number; near: number; above: number; insufficient: number }

/** Глубже этого масштаба карта не приближается, поэтому и кластеры дальше не делим. */
export const DEEPEST = 17;
const RADIUS = 66;
/** Дальше от земли километр неточности не виден, и помечать кластеры незачем. */
const CLOSE = 12;

export class Clusters {
  private index: Supercluster<Leaf, Sum>;

  constructor(objects: readonly RealtObject[], private readonly by: Basis = "full") {
    this.index = new Supercluster<Leaf, Sum>({
      radius: RADIUS,
      maxZoom: DEEPEST,
      extent: 512,
      map: ({ object: o }) => ({
        min: priceOf(o, by) ?? Infinity,
        below: 0, near: 0, above: 0, insufficient: 0,
        [o.valuation.verdict]: 1,
      }),
      reduce: (sum, item) => {
        sum.min = Math.min(sum.min, item.min);
        for (const v of ["below", "near", "above", "insufficient"] as const) sum[v] += item[v];
      },
    });
    this.index.load(
      objects.flatMap((object) =>
        object.geo ? [{ type: "Feature" as const, geometry: { type: "Point" as const, coordinates: [object.geo.lng, object.geo.lat] }, properties: { object } }] : [],
      ),
    );
  }

  pins(box: Box, zoom: number): Pin[] {
    const [south, west, north, east] = box;
    return this.index.getClusters([west, south, east, north], Math.min(Math.floor(zoom), DEEPEST)).map((f) => {
      const [lng, lat] = f.geometry.coordinates as [number, number];
      const p = f.properties;
      if (!("cluster" in p)) {
        const { object } = p as Leaf;
        const mix = { below: 0, near: 0, above: 0, insufficient: 0, [object.valuation.verdict]: 1 };
        return { key: `o${object.id}`, lat, lng, ids: [object.id], object, minPrice: priceOf(object, this.by), mix, stacked: false, level: levelOf(object.geo!), vague: Number(levelOf(object.geo!) === "area"), clusterId: null };
      }
      const cluster = p as ClusterProperties & Sum;
      const leaves = this.index.getLeaves(cluster.cluster_id, Infinity).map((l) => l.properties.object);
      const first = leaves[0]!.geo!;
      const { below, near, above, insufficient } = cluster;
      const vague = leaves.filter((o) => levelOf(o.geo!) === "area").length;
      const level = zoom >= CLOSE && vague * 2 >= leaves.length ? "area" : "quarter";
      return {
        key: `c${leaves.length}:${Math.min(...leaves.map((o) => o.id))}:${level}`,
        lat, lng,
        ids: leaves.map((o) => o.id),
        object: null,
        minPrice: Number.isFinite(cluster.min) ? cluster.min : null,
        mix: { below, near, above, insufficient },
        stacked: leaves.every((o) => o.geo!.lat === first.lat && o.geo!.lng === first.lng),
        level, vague,
        clusterId: cluster.cluster_id,
      };
    });
  }

  expansionZoom(clusterId: number): number {
    return Math.min(this.index.getClusterExpansionZoom(clusterId), DEEPEST);
  }
}

/** Половина ширины и высоты метки и сдвиг её середины от точки: одиночная стоит над точкой, кластер — на ней. */
const SIZE = { many: { w: 50, h: 16, up: 0 }, one: { w: 24, h: 13, up: 18 }, two: { w: 36, h: 20, up: 25 } } as const;
export interface Mark { x: number; y: number; many: boolean; /** Две строки: обе цены. */ two?: boolean }

/**
 * Раздвигает по вертикали метки, которые налезли друг на друга: иначе у нижней не видно числа.
 * Двигаются только кластеры, их место и так среднее. Возвращает сдвиг каждой метки в пикселях.
 */
export function spread(marks: readonly Mark[], limit = 24): number[] {
  const shift = marks.map(() => 0);
  const size = marks.map((m) => SIZE[m.many ? "many" : m.two ? "two" : "one"]);
  for (let round = 0; round < 3; round++)
    for (let i = 0; i < marks.length; i++)
      for (let j = i + 1; j < marks.length; j++) {
        const [a, b, p, q] = [marks[i]!, marks[j]!, size[i]!, size[j]!];
        const movable = Number(a.many) + Number(b.many);
        if (!movable || Math.abs(a.x - b.x) >= p.w + q.w) continue;
        const gap = b.y - q.up + shift[j]! - (a.y - p.up + shift[i]!);
        const need = p.h + q.h + 4 - Math.abs(gap);
        if (need <= 0) continue;
        const down = gap >= 0 ? 1 : -1;
        if (a.many) shift[i] = Math.max(-limit, Math.min(limit, shift[i]! - (down * need) / movable));
        if (b.many) shift[j] = Math.max(-limit, Math.min(limit, shift[j]! + (down * need) / movable));
      }
  return shift.map(Math.round);
}

/** Многоугольник вокруг точки: показывает, что место примерное. */
export function circle(lat: number, lng: number, meters: number): [number, number][] {
  const dy = meters / 111_195;
  const dx = dy / Math.cos((lat * Math.PI) / 180);
  return Array.from({ length: 65 }, (_, i) => {
    const a = (i / 64) * 2 * Math.PI;
    return [lng + dx * Math.cos(a), lat + dy * Math.sin(a)];
  });
}
