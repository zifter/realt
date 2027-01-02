import type { Feature, Geometry } from "geojson";
import { type GeoJSONSource, type Map as MapLibre, Marker } from "maplibre-gl";
import { fitting } from "../lib/heat";
import { anchor, LIMIT_KIND, PLAN_KIND, type PlanItem, STATUS } from "../lib/plans";
import { iconPath } from "../ui/planIcons";

export interface PlanView { items: PlanItem[]; chosen: string | null; theme: "light" | "dark" }
const EMPTY = { type: "FeatureCollection" as const, features: [] };
/** С этого масштаба районы роста подписаны. */
const NAMES_FROM = 11.5;
/** Слои, по которым можно нажать: сначала линии, потом заливки. */
const TOUCH = ["plans-touch", "plans-area"];

/**
 * Планы развития. Линии и контуры рисует карта, значки — кнопки поверх неё, как у объектов и цен.
 * Статус видно и по рисунку линии, и по знаку на значке: цвет один на всех.
 */
export class PlanLayer {
  private view: PlanView | null = null;
  private markers = new Map<string, Marker>();
  private at = new Map<string, [number, number]>();

  constructor(private map: MapLibre, private choose: (id: string) => void) {
    map.on("click", (e) => {
      if (!this.view) return;
      const hit = map.queryRenderedFeatures(e.point, { layers: TOUCH });
      // Большая зона накрывает соседние: выбираем линию, а из контуров — самый маленький.
      const line = hit.find((f) => f.layer.id === "plans-touch");
      const area = hit.filter((f) => f.layer.id === "plans-area").sort((a, b) => a.properties.size - b.properties.size)[0];
      const id = (line ?? area)?.properties.id as string | undefined;
      if (id) this.choose(id);
    });
    for (const layer of TOUCH)
      for (const [event, cursor] of [["mouseenter", "pointer"], ["mouseleave", ""]] as const) map.on(event, layer, () => (map.getCanvas().style.cursor = cursor));
    map.on("styleimagemissing", ({ id }) => {
      if (id.startsWith("plans-hatch")) map.addImage(id, hatch(id.endsWith("dark") ? [160, 174, 170, 150] : [70, 84, 80, 130]), { pixelRatio: 2 });
    });
  }

  show(view: PlanView | null): void {
    const before = this.view;
    this.view = view;
    this.paint();
    if (before?.items !== view?.items) {
      this.at = new Map(view?.items.map(({ it }) => [it.id, anchor(it.geometry)]));
      this.clear();
    }
    this.label();
  }

  private clear(): void {
    for (const m of this.markers.values()) m.remove();
    this.markers.clear();
  }

  /** Фигуры. Зовём ещё раз после смены темы: новый стиль приходит с пустыми данными. */
  paint(): void {
    const source = this.map.getSource("plans") as GeoJSONSource | undefined;
    source?.setData(this.view ? { type: "FeatureCollection", features: planFeatures(this.view) } : EMPTY);
  }

  /**
   * Кто не поместился, остаётся точкой: её видно, и по ней можно нажать. Названия районов роста длинные,
   * поэтому издалека вместо них стрелка.
   */
  label(): void {
    const { view, map } = this;
    if (!view) return this.clear();
    const order = [...view.items].sort((a, b) => Number(b.it.id === view.chosen) - Number(a.it.id === view.chosen));
    const spots = order.map(({ it }) => map.project(this.at.get(it.id)!));
    const names = map.getZoom() >= NAMES_FROM;
    const marks = order.map(({ role, it }, i) => ({ ...spots[i]!, ...(role === "growth" && names ? { width: Math.min(168, 24 + it.name.length * 6.6), height: it.name.length > 21 ? 40 : 30 } : { width: 32, height: 32 }) }));
    const fit = fitting(marks, 2);
    // Точки уступают место тем, кто поместился целиком.
    const full = marks.filter((_, i) => fit[i]);
    const dots = fitting([...full, ...marks.map((m) => ({ ...m, width: 12, height: 12 }))], 0).slice(full.length);
    order.forEach((item, i) => {
      const { it, role } = item;
      const size = fit[i] ? (role === "growth" && names ? "name" : "full") : role !== "limit" && dots[i] ? "dot" : null;
      const known = this.markers.get(it.id);
      if (known && known.getElement().dataset.size === size) return void known.getElement().toggleAttribute("data-chosen", it.id === view.chosen);
      known?.remove();
      this.markers.delete(it.id);
      if (!size) return;
      const element = this.button(item, size);
      element.toggleAttribute("data-chosen", it.id === view.chosen);
      this.markers.set(it.id, new Marker({ element, anchor: "center" }).setLngLat(this.at.get(it.id)!).addTo(map));
    });
  }

  private button(item: PlanItem, size: "full" | "name" | "dot"): HTMLButtonElement {
    const { role, it } = item;
    const button = document.createElement("button");
    button.type = "button";
    button.tabIndex = -1; // с клавиатуры ходят по списку рядом
    button.dataset.size = size;
    button.className = `plan-pin plan-pin-${role}${role === "project" ? ` plan-${it.status}` : ""}`;
    const what = role === "project" ? `${PLAN_KIND[it.kind]}, ${STATUS[it.status].toLowerCase()}` : role === "growth" ? "район роста, наш вывод" : LIMIT_KIND[it.kind].toLowerCase();
    button.setAttribute("aria-label", `${it.name}: ${what}`);
    button.title = it.name;
    if (size === "name") button.textContent = it.name;
    if (size === "full") button.append(iconPath(role === "growth" ? "growth" : it.kind));
    if (size === "full" && role === "project") {
      const sign = document.createElement("i");
      sign.className = "plan-sign";
      button.append(sign);
    }
    button.addEventListener("click", (e) => { e.stopPropagation(); this.choose(it.id); });
    return button;
  }
}

/** Косая штриховка для ограничений: так зона не спорит с цветом проектов и видна при дальтонизме. */
function hatch([r, g, b, a]: readonly [number, number, number, number]): { width: number; height: number; data: Uint8ClampedArray } {
  const side = 16;
  const data = new Uint8ClampedArray(side * side * 4);
  for (let y = 0; y < side; y++)
    for (let x = 0; x < side; x++) if ((x + y) % side < 2) data.set([r, g, b, a], (y * side + x) * 4);
  return { width: side, height: side, data };
}

const area = (ring: readonly (readonly number[])[]) => Math.abs(ring.reduce((s, p, i) => { const q = ring[(i + 1) % ring.length]!; return s + p[0]! * q[1]! - q[0]! * p[1]!; }, 0) / 2);

export function planFeatures({ items, chosen }: Pick<PlanView, "items" | "chosen">): Feature[] {
  return items.filter(({ it }) => it.geometry.type !== "Point").map(({ role, it }) => ({
    type: "Feature",
    properties: {
      id: it.id, role, status: role === "project" ? it.status : null, chosen: it.id === chosen,
      // Примерный контур всегда пунктиром: его нельзя принять за официальную границу.
      approx: role === "growth" || it.precision === "approx",
      size: it.geometry.type === "Polygon" ? area(it.geometry.coordinates[0]!) : 0,
    },
    geometry: it.geometry as Geometry,
  }));
}
