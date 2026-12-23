import { describe, expect, it } from "vitest";
import type { Area, HeatArea, HeatFile } from "../src/contract";
import { boundsOf, fitting, hexagon, labelPoint, levelText, outline, RAMP, tone } from "../src/lib/heat";
import { features } from "../src/map/prices";

const grid: HeatFile["grid"] = { lat: 34.75, lng: 32.75, radius_m: 400 };
const breaks = [3750, 4500, 5250, 6000, 6750];
const row = (patch: Partial<HeatArea> = {}): HeatArea => ({
  area_id: "a", n: 30, status: "ok", reason: null, ppm2: 5000, half: [4500, 5500], diff_pct: 0, rough: false, one_spot: false, capped: false, cells: [[0, 0]], ...patch,
});
const none = row({ area_id: "none", n: 3, status: "insufficient", reason: "few", ppm2: null, half: null, diff_pct: null });
const area = (id: string, center: [number, number] | null, district = "paphos") => ({ id, district, center }) as Area;

/** Яркость и контраст по WCAG. */
function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!;
}
const contrast = (a: string, b: string) => { const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p); return (x! + 0.05) / (y! + 0.05); };

describe("шкала цен", () => {
  it("ступени идут по яркости в одну сторону: порядок виден и без цвета", () => {
    const light = RAMP.light.map(luminance);
    const dark = RAMP.dark.map(luminance);
    expect(light).toEqual([...light].sort((a, b) => b - a));
    expect(dark).toEqual([...dark].sort((a, b) => a - b));
  });

  it("граница входит в верхнюю ступень, крайние ступени открыты", () => {
    const fill = (level: number) => tone(level, breaks, "light").fill;
    expect([1000, 3749, 3750, 6749, 6750, 20000].map((v) => RAMP.light.indexOf(fill(v) as never))).toEqual([0, 0, 1, 4, 5, 5]);
  });

  it("цифры на любой ступени читаются", () => {
    for (const theme of ["light", "dark"] as const)
      for (const level of [3000, 4000, 5000, 5500, 6500, 7000]) {
        const { fill, ink } = tone(level, breaks, theme);
        expect(contrast(fill, ink), `${theme} ${level}`).toBeGreaterThanOrEqual(4.5);
      }
  });

  it("без границ цвет один и ошибки нет", () => expect(tone(5000, [], "light").fill).toBe(RAMP.light[5]));

  it("знаки у числа: примерно и на деле дороже", () => {
    const text = (patch: Partial<HeatArea>) => levelText(row(patch)).replace(/\s/g, " ");
    expect([text({}), text({ rough: true }), text({ capped: true }), text({ rough: true, capped: true }), levelText(none)]).toEqual(["5 000", "≈5 000", "5 000+", "≈5 000+", ""]);
  });
});

describe("ячейки", () => {
  it("у соседних ячеек общая сторона совпадает до знака: швов на карте нет", () => {
    const corners = (q: number, r: number) => new Set(hexagon([q, r], grid).map(String));
    for (const [q, r] of [[1, 0], [0, 1], [-1, 1], [-1, 0], [0, -1], [1, -1]] as const)
      expect([...corners(7 + q, -4 + r)].filter((p) => corners(7, -4).has(p))).toHaveLength(2);
  });

  it("радиус ячейки — тот, что в выгрузке", () => {
    const [top, , , bottom] = hexagon([0, 0], grid);
    expect(((top![1] - bottom![1]) * 111_195) / 2).toBeCloseTo(400, 0);
  });

  it("контур: у одной ячейки шесть сторон, у двух соседних — десять, внутренней нет", () => {
    expect(outline([[0, 0]], grid)).toHaveLength(6);
    expect(outline([[0, 0], [1, 0]], grid)).toHaveLength(10);
    expect(outline([[0, 0], [5, 5]], grid)).toHaveLength(12);
  });
});

describe("что попадает на карту", () => {
  const file = { grid } as HeatFile;
  const layer = { breaks, areas: [row({ cells: [[0, 0], [1, 0]] }), none, row({ area_id: "nowhere", cells: [] })] } as never;

  it("без уровня цвета нет, без своих точек нет и фигуры", () => {
    const drawn = features({ file, layer, theme: "light", chosen: "none" });
    const fills = drawn.filter((f) => f.geometry.type === "MultiPolygon").map((f) => [f.properties!.id, f.properties!.opacity > 0]);
    expect(fills).toEqual([["a", true], ["none", false]]);
    expect(drawn.filter((f) => f.properties!.chosen).map((f) => f.properties!.id)).toEqual(["none"]);
  });

  it("подпись стоит у центра района, а без него — посередине ячеек", () => {
    expect(labelPoint(row(), area("a", [34.8, 32.4]), grid)).toEqual([32.4, 34.8]);
    const [lng, lat] = labelPoint(row(), area("a", null), grid)!;
    expect([lng, lat]).toEqual([expect.closeTo(32.75, 4), expect.closeTo(34.75, 4)]);
    expect(labelPoint(row({ cells: [] }), area("a", null), grid)).toBeNull();
  });

  it("подписи не ложатся друг на друга, важные — первыми", () => {
    const at = (x: number) => ({ x, y: 100, width: 60, height: 28 });
    expect(fitting([at(100), at(130), at(170), at(400)])).toEqual([true, false, true, true]);
  });

  it("округ показываем по районам, где почти все его объявления", () => {
    const places: Record<string, Area> = { city: area("city", [34.77, 32.42]), village: area("village", [35.03, 32.43]), other: area("other", [34.68, 33.04], "limassol") };
    const rows = [row({ area_id: "city", n: 300 }), row({ area_id: "village", n: 9 }), row({ area_id: "other", n: 500 }), none];
    const box = (d: "paphos" | "limassol" | null) => boundsOf(rows, (id) => places[id] ?? null, d, grid)!;
    expect(box("paphos")[2]).toBeCloseTo(34.78);
    expect(box(null)[2]).toBeCloseTo(35.04);
    expect(box(null)[3]).toBeCloseTo(33.05);
    expect(boundsOf([none], () => null, null, grid)).toBeNull();
  });
});
