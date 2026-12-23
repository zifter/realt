import type { Feature } from "geojson";
import { type GeoJSONSource, type Map as MapLibre, Marker } from "maplibre-gl";
import type { Area, HeatArea, HeatFile, HeatLayer } from "../contract";
import { count } from "../lib/format";
import { fitting, hexagon, labelPoint, levelText, outline, tone } from "../lib/heat";

export interface PriceView { file: HeatFile; layer: HeatLayer; theme: "light" | "dark"; chosen: string | null; area: (id: string) => Area | null }
const EMPTY = { type: "FeatureCollection" as const, features: [] };
const NONE = { light: "#5c6a66", dark: "#93a09d" };

/**
 * Цены по районам. Закрашены только ячейки, где стоят объявления; число — у центра района.
 * Подписи — кнопки поверх карты, как и метки объектов, но с клавиатуры ходят по списку рядом.
 */
export class PriceLayer {
  private view: PriceView | null = null;
  private markers = new Map<string, Marker>();

  constructor(private map: MapLibre, private choose: (id: string) => void) {
    map.on("click", "prices-fill", (e) => {
      const id = e.features?.[0]?.properties.id as string | undefined;
      if (this.view && id) this.choose(id);
    });
    for (const [event, cursor] of [["mouseenter", "pointer"], ["mouseleave", ""]] as const) map.on(event, "prices-fill", () => (map.getCanvas().style.cursor = cursor));
  }

  show(view: PriceView | null): void {
    this.view = view;
    this.paint();
    for (const m of this.markers.values()) m.remove();
    this.markers.clear();
    this.label();
  }

  /** Фигуры. Зовём ещё раз после смены темы: новый стиль приходит с пустыми данными. */
  paint(): void {
    const source = this.map.getSource("prices") as GeoJSONSource | undefined;
    if (!source) return;
    source.setData(this.view ? { type: "FeatureCollection", features: features(this.view) } : EMPTY);
  }

  /** Подписи, которые помещаются. Сначала выбранный район, затем те, где объявлений больше. */
  label(): void {
    const { view, map } = this;
    if (!view) return;
    const rows = view.layer.areas.flatMap((row) => {
      const at = labelPoint(row, view.area(row.area_id), view.file.grid);
      return at && (row.ppm2 != null || row.cells.length) ? [{ row, at }] : [];
    });
    const rank = ({ row }: { row: HeatArea }) => (row.area_id === view.chosen ? Infinity : row.ppm2 == null ? row.n - 1e6 : row.n);
    rows.sort((a, b) => rank(b) - rank(a) || a.row.area_id.localeCompare(b.row.area_id));
    const fit = fitting(rows.map(({ row, at }) => {
      const { x, y } = map.project(at);
      return row.ppm2 == null ? { x, y, width: 14, height: 14 } : { x, y, width: 18 + levelText(row).length * 7.6, height: 28 };
    }));
    rows.forEach(({ row, at }, i) => {
      const known = this.markers.get(row.area_id);
      if (!fit[i]) {
        known?.remove();
        this.markers.delete(row.area_id);
      } else if (!known) this.markers.set(row.area_id, new Marker({ element: this.button(row, view), anchor: "center" }).setLngLat(at).addTo(map));
    });
  }

  private button(row: HeatArea, view: PriceView): HTMLButtonElement {
    const button = document.createElement("button");
    button.type = "button";
    button.tabIndex = -1;
    const name = view.area(row.area_id)?.name ?? row.area_id;
    const n = count(row.n, "объявление", "объявления", "объявлений");
    if (row.ppm2 == null) {
      button.className = "price-pin price-pin-none";
      button.setAttribute("aria-label", `${name}: мало данных, ${n}`);
    } else {
      const { fill, ink } = tone(row.ppm2, view.layer.breaks, view.theme);
      button.className = "price-pin";
      button.style.background = fill;
      button.style.color = ink;
      button.textContent = levelText(row);
      button.setAttribute("aria-label", `${name}: ${levelText(row)} € за м², ${n}`);
    }
    button.title = name;
    button.toggleAttribute("data-chosen", row.area_id === view.chosen);
    button.addEventListener("click", (e) => { e.stopPropagation(); this.choose(row.area_id); });
    return button;
  }
}

export function features({ file, layer, theme, chosen }: Pick<PriceView, "file" | "layer" | "theme" | "chosen">): Feature[] {
  return layer.areas.filter((r) => r.cells.length).flatMap((row): Feature[] => {
    const none = row.ppm2 == null;
    const color = row.ppm2 == null ? NONE[theme] : tone(row.ppm2, layer.breaks, theme).fill;
    return [
      { type: "Feature", properties: { id: row.area_id, color, opacity: none ? 0 : 0.72 }, geometry: { type: "MultiPolygon", coordinates: row.cells.map((c) => { const ring = hexagon(c, file.grid); return [[...ring, ring[0]!]]; }) } },
      { type: "Feature", properties: { id: row.area_id, color, none, chosen: row.area_id === chosen }, geometry: { type: "MultiLineString", coordinates: outline(row.cells, file.grid) } },
    ];
  });
}
