import { describe, expect, it } from "vitest";
import type { PlanGeometry, Plans } from "../src/plans-contract";
import { anchor, inDistrict, isOld, parts, planBox, planDay, planItem, planItems, sourcesOf, STATUSES } from "../src/lib/plans";
import { planFeatures } from "../src/map/plans";
// @ts-expect-error — обычный модуль Node без типов
import { checkPlans, readPlans } from "../tools/plans.mjs";

const plans = readPlans() as Plans;
const copy = () => structuredClone(plans) as Plans;
const check = (p: Plans, today = "2099-01-01") => (checkPlans as (p: Plans, o: { today: string }) => string[])(p, { today });

describe("файл планов", () => {
  it("опубликованный файл проходит проверку", () => expect(check(plans)).toEqual([]));

  it.each<[string, (p: Plans) => void, RegExp]>([
    ["неизвестный источник", (p) => { p.projects[0]!.sources = ["nowhere"]; }, /нет источника «nowhere»/],
    ["повтор имени", (p) => { p.limits[0]!.id = p.projects[0]!.id; }, /повторяется/],
    ["несуществующая дата", (p) => { p.projects[0]!.as_of = "2026-02-30"; }, /нет такой даты/],
    ["сведения новее файла", (p) => { p.projects[0]!.as_of = "2098-01-01"; }, /новее всего файла/],
    ["широта вместо долготы", (p) => { p.projects[0]!.geometry = { type: "Point", coordinates: [34.68, 33.04] }; }, /порядок — долгота, широта/],
    ["незамкнутый контур", (p) => { const g = p.growth[0]!.geometry; if (g.type === "Polygon") g.coordinates[0]!.pop(); }, /контур не замкнут/],
    ["неизвестный район", (p) => { p.projects[0]!.areas = ["atlantis"]; }, /нет района «atlantis»/],
    ["неизвестный проект у района роста", (p) => { p.growth[0]!.projects = ["ghost"]; }, /нет проекта «ghost»/],
    ["факт без источника", (p) => { p.overview.lead[0]!.sources = []; p.overview.lead[0]!.ours = false; }, /нет источника у/],
    ["лишнее поле", (p) => { Object.assign(p.projects[0]!, { phone: "0" }); }, /phone/],
  ])("ловит: %s", (_, spoil, message) => {
    const p = copy();
    spoil(p);
    expect(check(p).join("\n")).toMatch(message);
  });

  it("дата из будущего не проходит", () => expect(check(plans, "2020-01-01").join("\n")).toMatch(/ещё не наступила/));

  it("у каждого проекта есть суть, срок словами, дата и хотя бы один источник", () => {
    for (const p of plans.projects) {
      expect(p.what.length, p.id).toBeGreaterThan(20);
      expect(p.term, p.id).toBeTruthy();
      expect(sourcesOf(plans, p.sources).length, p.id).toBe(p.sources.length);
      expect(p.sources.length, p.id).toBeGreaterThan(0);
    }
  });

  it("проекты района роста лежат в его же округе: фильтр не прячет их из-под ссылки", () => {
    for (const g of plans.growth)
      for (const id of g.projects) {
        const project = plans.projects.find((p) => p.id === id)!;
        const district = g.region === "paphos" ? "paphos" : "limassol";
        expect(inDistrict(project.region, district), `${g.id} → ${id}`).toBe(true);
      }
  });
});

describe("что показать", () => {
  it("сначала рост, затем проекты от стройки к разговорам, затем ограничения", () => {
    const items = planItems(plans);
    const roles = items.map((x) => x.role);
    expect(roles).toEqual([...roles].sort((a, b) => ["growth", "project", "limit"].indexOf(a) - ["growth", "project", "limit"].indexOf(b)));
    const order = items.flatMap((x) => (x.role === "project" ? [STATUSES.indexOf(x.it.status)] : []));
    expect(order).toEqual([...order].sort((a, b) => a - b));
    expect(items).toHaveLength(plans.projects.length + plans.growth.length + plans.limits.length);
  });

  it("группа и округ сужают список; полоса между городами относится к Лимассолу", () => {
    expect(planItems(plans, "growth").every((x) => x.role === "growth")).toBe(true);
    expect(planItems(plans, null, "paphos").every((x) => x.it.region === "paphos")).toBe(true);
    expect(planItems(plans, null, "limassol").some((x) => x.it.region === "between")).toBe(true);
    expect(planItems(plans, null, "paphos").length + planItems(plans, null, "limassol").length).toBe(planItems(plans).length);
  });

  it("неизвестный номер ничего не открывает", () => {
    expect(planItem(plans, "nowhere")).toBeNull();
    expect(planItem(plans, null)).toBeNull();
    expect(planItem(plans, plans.growth[0]!.id)?.role).toBe("growth");
  });
});

describe("даты", () => {
  it("год пишем всегда, месяц без дня тоже понятен", () => {
    expect(planDay("2026-12-20")).toBe("20 декабря 2026");
    expect(planDay("2026-01")).toBe("январь 2026");
  });
  it("сведения старше года помечены", () => {
    const now = Date.parse("2027-01-02T00:00:00Z");
    expect(isOld("2025-12-01", now)).toBe(true);
    expect(isOld("2026-06-01", now)).toBe(false);
  });
});

describe("место подписи", () => {
  const inside = ([x, y]: readonly [number, number], ring: readonly (readonly number[])[]) =>
    ring.slice(1).reduce((on, b, i) => { const a = ring[i]!; return a[1]! > y !== b[1]! > y && x < a[0]! + ((y - a[1]!) * (b[0]! - a[0]!)) / (b[1]! - a[1]!) ? !on : on; }, false);

  it("у изогнутого контура подпись внутри него, а не в пустоте посередине", () => {
    const ring = [[0, 0], [6, 0], [6, 6], [4, 6], [4, 2], [2, 2], [2, 6], [0, 6], [0, 0]];
    expect(inside(anchor({ type: "Polygon", coordinates: [ring] }), ring)).toBe(true);
  });

  it("у каждого контура в файле подпись внутри", () => {
    for (const { it: item } of planItems(plans)) if (item.geometry.type === "Polygon") expect(inside(anchor(item.geometry), item.geometry.coordinates[0]!), item.id).toBe(true);
  });

  it("у линии — середина пути, у нескольких линий — самая длинная", () => {
    expect(anchor({ type: "LineString", coordinates: [[0, 0], [1, 0], [4, 0]] })[0]).toBeCloseTo(2);
    expect(anchor({ type: "MultiLineString", coordinates: [[[0, 0], [1, 0]], [[10, 0], [20, 0]]] })[0]).toBeCloseTo(15);
  });

  it("границы вмещают все фигуры", () => {
    const shapes: PlanGeometry[] = [{ type: "Point", coordinates: [33, 34.7] }, { type: "LineString", coordinates: [[32.4, 34.8], [32.5, 34.9]] }];
    expect(planBox(shapes, 0)).toEqual([34.7, 32.4, 34.9, 33]);
    expect(planBox([])).toBeNull();
    expect(parts(shapes[0]!)).toEqual([[[33, 34.7]]]);
  });
});

describe("фигуры на карте", () => {
  const shapes = planFeatures({ items: planItems(plans), chosen: plans.growth[0]!.id });
  it("точки рисуют метки, остальное — карта", () => expect(shapes.some((f) => f.geometry.type === "Point")).toBe(false));
  it("район роста всегда с примерной границей: за официальную его не принять", () => {
    for (const f of shapes) if (f.properties!.role === "growth") expect(f.properties!.approx).toBe(true);
  });
  it("выбрана одна фигура", () => expect(shapes.filter((f) => f.properties!.chosen)).toHaveLength(1));
});
