import type { ExpressionSpecification, StyleSpecification } from "maplibre-gl";

type Layer = StyleSpecification["layers"][number];

const LIGHT = {
  land: "#f1f3ef", urban: "#e6e9e4", green: "#dde7d6", sand: "#efe6d0", water: "#c3dbe4", building: "#d9ddd7", road: "#ffffff", casing: "#d5dad3",
  main: "#ffffff", motorway: "#f6e7c4", motorwayCasing: "#d9c48f", text: "#46524e", halo: "#f7f9f6", waterText: "#4f7f92",
};
const DARK: typeof LIGHT = {
  land: "#1a2022", urban: "#20282a", green: "#1d2a24", sand: "#2b2a22", water: "#0d2029", building: "#2a3336", road: "#2f393c", casing: "#1a2022",
  main: "#3a4649", motorway: "#544c35", motorwayCasing: "#1a2022", text: "#b4c0bc", halo: "#14191b", waterText: "#5f8fa3",
};

/**
 * Планы развития. Проекты — пурпурные, районы роста — охра, ограничения — серая штриховка, выбранное — синее, как везде.
 * Статус показывает рисунок линии: сплошная толстая, сплошная, штрих, точки.
 */
const PLANS = {
  light: { line: "#9c2f7b", frozen: "#5c6a66", halo: "#ffffff", growth: "#927000", limit: "#4a5955", chosen: "#1c64c8" },
  dark: { line: "#e58cc6", frozen: "#93a09d", halo: "#14191b", growth: "#d0ae4e", limit: "#a0aeaa", chosen: "#7fb0ff" },
} as const;
const DASH = { building: [5, null], funded: [3, null], approved: [3, [3, 1.6]], proposed: [3.5, [0, 1.8]], frozen: [3, [1, 2.5]] } as const;

const label: ExpressionSpecification = ["coalesce", ["get", "name:ru"], ["get", "name:en"], ["get", "name"]];
const width = (...stops: number[]): ExpressionSpecification => ["interpolate", ["exponential", 1.5], ["zoom"], ...stops] as unknown as ExpressionSpecification;

export function mapStyle(theme: "light" | "dark"): StyleSpecification {
  const c = theme === "dark" ? DARK : LIGHT;
  const p = PLANS[theme];
  const both = (...rules: unknown[]) => ["all", ...rules] as unknown as ExpressionSpecification;
  const is = (key: string, value: unknown) => ["==", ["get", key], value];
  const line = ["!=", ["geometry-type"], "Polygon"];
  const shape = ["==", ["geometry-type"], "Polygon"];
  const round = { "line-cap": "round", "line-join": "round" } as const;
  const landuse = (id: string, kinds: string[], color: string): Layer =>
    ({ id, type: "fill", source: "base", "source-layer": "landuse", filter: ["in", ["get", "kind"], ["literal", kinds]], paint: { "fill-color": color } });
  const road = (id: string, kind: string, color: string, stops: number[], minzoom: number): Layer =>
    ({
      id, type: "line", source: "base", "source-layer": "roads", minzoom, filter: ["==", ["get", "kind"], kind],
      layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": color, "line-width": width(...stops) },
    });
  const place = (id: string, details: string[], size: number, minzoom: number, maxzoom = 24): Layer =>
    ({
      id, type: "symbol", source: "base", "source-layer": "places", minzoom, maxzoom, filter: ["in", ["get", "kind_detail"], ["literal", details]],
      layout: { "text-field": label, "text-font": ["Geologica Variable"], "text-size": size, "text-max-width": 8, "symbol-sort-key": ["-", 0, ["coalesce", ["get", "population_rank"], 0]] },
      paint: { "text-color": c.text, "text-halo-color": c.halo, "text-halo-width": 1.4 },
    });
  return {
    version: 8,
    sources: {
      base: {
        type: "vector", tiles: ["gz://tiles/{z}/{x}/{y}"], minzoom: 6, maxzoom: 14, bounds: [32.24, 34.54, 33.42, 35.19],
        attribution: '<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© OpenStreetMap</a>, <a href="https://protomaps.com" target="_blank" rel="noopener">Protomaps</a>',
      },
      prices: { type: "geojson", data: { type: "FeatureCollection", features: [] } },
      plans: { type: "geojson", data: { type: "FeatureCollection", features: [] } },
      spot: { type: "geojson", data: { type: "FeatureCollection", features: [] } },
    },
    layers: [
      { id: "sea", type: "background", paint: { "background-color": c.water } },
      { id: "land", type: "fill", source: "base", "source-layer": "earth", paint: { "fill-color": c.land } },
      landuse("green", ["park", "forest", "wood", "golf_course", "recreation_ground", "cemetery", "zoo"], c.green),
      landuse("urban", ["residential", "industrial", "commercial", "hospital", "school", "university", "aerodrome"], c.urban),
      landuse("sand", ["beach", "sand"], c.sand),
      // Цвет района лежит под водой и дорогами: ячейка у берега не закрашивает море.
      { id: "prices-fill", type: "fill", source: "prices", filter: ["==", ["geometry-type"], "Polygon"], paint: { "fill-color": ["get", "color"], "fill-opacity": ["get", "opacity"], "fill-antialias": false } },
      { id: "prices-edge", type: "line", source: "prices", filter: ["all", ["==", ["geometry-type"], "LineString"], ["!", ["get", "none"]]], layout: { "line-cap": "round" }, paint: { "line-color": ["get", "color"], "line-width": 1 } },
      { id: "prices-none", type: "line", source: "prices", filter: ["all", ["==", ["geometry-type"], "LineString"], ["get", "none"]], paint: { "line-color": ["get", "color"], "line-width": 1, "line-dasharray": [2, 2] } },
      { id: "plans-area", type: "fill", source: "plans", filter: shape as unknown as ExpressionSpecification, paint: { "fill-color": ["match", ["get", "role"], "growth", p.growth, "limit", p.limit, p.line], "fill-opacity": ["match", ["get", "role"], "growth", 0.2, "limit", 0.06, 0.16] } },
      { id: "plans-hatch", type: "fill", source: "plans", filter: both(shape, is("role", "limit")), paint: { "fill-pattern": `plans-hatch-${theme}` } },
      { id: "water", type: "fill", source: "base", "source-layer": "water", filter: ["==", ["geometry-type"], "Polygon"], paint: { "fill-color": c.water } },
      { id: "buildings", type: "fill", source: "base", "source-layer": "buildings", minzoom: 14, paint: { "fill-color": c.building } },
      road("minor-casing", "minor_road", c.casing, [13, 1, 16, 9], 13),
      road("minor", "minor_road", c.road, [12, 0.4, 16, 7], 12),
      road("major-casing", "major_road", c.casing, [9, 1, 16, 14], 9),
      road("motorway-casing", "highway", c.motorwayCasing, [7, 1.4, 16, 18], 7),
      road("major", "major_road", c.main, [8, 0.6, 16, 11], 8),
      road("motorway", "highway", c.motorway, [7, 0.8, 16, 14], 7),
      // Контур выбранного района — поверх дорог, иначе они рвут его на куски.
      { id: "prices-chosen", type: "line", source: "prices", filter: ["all", ["==", ["geometry-type"], "LineString"], ["get", "chosen"]], layout: { "line-cap": "round" }, paint: { "line-color": theme === "dark" ? "#7fb0ff" : "#1c64c8", "line-width": 3 } },
      // Границы: точная — сплошная, примерная — пунктир.
      { id: "plans-edge", type: "line", source: "plans", filter: both(shape, ["!", ["get", "approx"]], ["!", ["get", "chosen"]]), layout: round, paint: { "line-color": ["match", ["get", "role"], "limit", p.limit, p.line], "line-width": 1.5 } },
      { id: "plans-edge-approx", type: "line", source: "plans", filter: both(shape, ["get", "approx"], ["!", ["get", "chosen"]]), layout: round, paint: { "line-color": ["match", ["get", "role"], "growth", p.growth, "limit", p.limit, p.line], "line-width": 2, "line-dasharray": [0.5, 2.2] } },
      { id: "plans-river", type: "line", source: "plans", filter: both(line, is("role", "limit"), ["!", ["get", "chosen"]]), layout: round, paint: { "line-color": p.limit, "line-width": 2.5, "line-opacity": 0.6, "line-dasharray": [1.5, 1.8] } },
      { id: "plans-halo", type: "line", source: "plans", filter: both(line, is("role", "project")), layout: round, paint: { "line-color": p.halo, "line-width": 7, "line-opacity": 0.85 } },
      ...(Object.entries(DASH) as [keyof typeof DASH, (typeof DASH)[keyof typeof DASH]][]).map(([status, [size, dash]]): Layer => ({
        id: `plans-${status}`, type: "line", source: "plans", filter: both(line, is("status", status), ["!", ["get", "chosen"]]), layout: round,
        paint: { "line-color": status === "frozen" ? p.frozen : p.line, "line-width": size, ...(dash ? { "line-dasharray": [...dash] } : {}) },
      })),
      { id: "plans-chosen", type: "line", source: "plans", filter: ["get", "chosen"], layout: round, paint: { "line-color": p.chosen, "line-width": ["match", ["geometry-type"], "Polygon", 2.5, 5] } },
      // Невидимая широкая линия: в тонкую пальцем не попасть.
      { id: "plans-touch", type: "line", source: "plans", filter: line as unknown as ExpressionSpecification, layout: round, paint: { "line-color": p.line, "line-width": 22, "line-opacity": 0 } },
      { id: "spot-fill", type: "fill", source: "spot", paint: { "fill-color": theme === "dark" ? "#6fa8ff" : "#1c64c8", "fill-opacity": 0.12 } },
      { id: "spot-line", type: "line", source: "spot", paint: { "line-color": theme === "dark" ? "#6fa8ff" : "#1c64c8", "line-width": 1.5, "line-dasharray": [2, 2] } },
      {
        id: "street", type: "symbol", source: "base", "source-layer": "roads", minzoom: 15, filter: ["has", "name"],
        layout: { "symbol-placement": "line", "text-field": label, "text-font": ["Geologica Variable"], "text-size": 11 },
        paint: { "text-color": c.text, "text-halo-color": c.halo, "text-halo-width": 1.2 },
      },
      place("hamlets", ["hamlet", "neighbourhood", "isolated_dwelling", "locality"], 11, 14),
      place("villages", ["village", "suburb", "quarter"], 12, 11),
      place("towns", ["town", "city"], 15, 7),
    ],
  };
}
