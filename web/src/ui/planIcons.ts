import type { PlanKind, PlanLimitKind } from "../plans-contract";

/** Значки видов: один штрих, клетка 24 × 24, как у остальных значков сайта. */
export const PLAN_ICONS: Record<PlanKind | PlanLimitKind | "growth", string> = {
  growth: "M4 17 10 11l4 4 6-7M15 8h5v5",
  road: "M8 4 4 20M16 4l4 16M12 5v2m0 4v2m0 4v2",
  transit: "M6 4h12a1 1 0 0 1 1 1v11H5V5a1 1 0 0 1 1-1Zm-1 8h14M8 16v3m8-3v3M8.5 14h.01M15.5 14h.01",
  airport: "M12 3c1 0 1.5 1 1.5 2.5V9l7 4v2l-7-2v4l2.5 2v1.5L12 19.5 8 20.5V19l2.5-2v-4l-7 2v-2l7-4V5.5C10.5 4 11 3 12 3Z",
  port: "M12 8v12M12 8a2 2 0 1 0 0-4 2 2 0 0 0 0 4ZM8 11h8M5 14c0 4 3 6 7 6s7-2 7-6",
  coast: "M3 9c3 0 3-2 6-2s3 2 6 2 3-2 6-2M3 14c3 0 3-2 6-2s3 2 6 2 3-2 6-2M3 19c3 0 3-2 6-2s3 2 6 2 3-2 6-2",
  plan: "M4 4h16v16H4V4Zm0 7h9M13 4v16M13 14h7",
  housing: "M4 11 12 4l8 7M6 9.5V20h12V9.5M10 20v-5h4v5",
  resort: "M7 21V4l10 4-10 4M4 21h9",
  business: "M5 21V6l8-3v18M13 9l6 2v10M3 21h18M8 9h2m-2 4h2m-2 4h2",
  school: "M12 5 2 10l10 5 10-5-10-5ZM6 12.5V17c3 2.5 9 2.5 12 0v-4.5",
  health: "M12 5v14M5 12h14",
  park: "M12 21v-7M12 14c-4 0-6-2-6-5a6 6 0 0 1 12 0c0 3-2 5-6 5ZM8 21h8",
  water: "M12 3c4 5 6 8 6 11a6 6 0 0 1-12 0c0-3 2-6 6-11Z",
  power: "M13 3 5 14h6l-1 7 8-11h-6l1-7Z",
  military: "M12 3l8 3v5c0 5-3 8-8 10-5-2-8-5-8-10V6l8-3Z",
  nature: "M5 20c0-9 5-14 15-15 0 9-4 14-11 14-2 0-3-1-3-3 0-4 4-7 9-8",
  flood: "M3 15c3 0 3-2 6-2s3 2 6 2 3-2 6-2M3 20c3 0 3-2 6-2s3 2 6 2 3-2 6-2M12 3v6m0 0 3-3m-3 3L9 6",
  landslide: "M3 20h18L10 6 3 20ZM15 5h.01M18 9h.01M19 4h.01",
  rules: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16ZM6.5 6.5l11 11",
};

const SVG = "http://www.w3.org/2000/svg";
/** Тот же значок для метки на карте: там нет Preact. */
export function iconPath(kind: keyof typeof PLAN_ICONS): SVGSVGElement {
  const svg = document.createElementNS(SVG, "svg");
  for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", width: 18, height: 18, fill: "none", stroke: "currentColor", "stroke-width": 1.9, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" })) svg.setAttribute(k, String(v));
  const path = document.createElementNS(SVG, "path");
  path.setAttribute("d", PLAN_ICONS[kind]);
  svg.append(path);
  return svg;
}
