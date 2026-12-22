import type { RealtObject } from "../src/contract";

export const NOW = Date.parse("2026-12-20T12:00:00Z");

/** Придуманный объект для проверок: в тесте видно только то поле, которое важно. */
export function object(patch: Partial<RealtObject> = {}): RealtObject {
  return {
    id: 1, district: "paphos", area_id: "chloraka", geo: { lat: 34.8, lng: 32.4, radius_m: 1500, precision: "area" }, kind: "apartment", subtype: null,
    price_eur: 300000, vat: null, bedrooms: 2, covered_m2: 85, plot_m2: null, ppm2: 3529, year_built: 2015, condition: "resale",
    sources: ["test_portal"], listed_at: null, first_seen: "2026-12-01T00:00:00Z", checked_at: "2026-12-20T00:00:00Z", status: "active", price_change: null,
    valuation: { verdict: "near", diff_pct: 0, confidence: "medium", n: 24 }, ...patch,
  };
}
