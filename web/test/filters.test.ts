import { describe, expect, it } from "vitest";
import { activeCount, EMPTY, format, inBox, matches, median, parse, sorted } from "../src/lib/filters";
import { NOW, object } from "./make";

const DAY = 86_400_000;
const ago = (days: number) => new Date(NOW - days * DAY).toISOString();

describe("адрес и фильтры", () => {
  it("пустой адрес — пустые фильтры, и наоборот", () => {
    expect(parse("")).toEqual(EMPTY);
    expect(format(EMPTY)).toBe("");
  });

  it("всё, что записали в адрес, читается обратно", () => {
    const full = {
      ...EMPTY, district: "paphos", areas: ["chloraka", "kato-paphos"], kind: "house", price: [200000, 350000], beds: [2, 4], size: [80, null], ppm2: [null, 4000], year: [2005, 2020],
      build: "resale", deal: ["below", "near"], dropped: true, fresh: 7, sort: "cheap", box: [34.7, 32.3, 34.9, 32.6], at: null,
    } as const;
    expect(parse(format(full))).toEqual(full);
    expect(parse(format({ ...EMPTY, at: [34.7744, 32.4232] })).at).toEqual([34.7744, 32.4232]);
    expect(parse(format({ ...EMPTY, at: "none" })).at).toBe("none");
  });

  it("чужие и испорченные значения пропускаются", () => {
    const f = parse("?d=nicosia&kind=castle&price=abc&beds=9,-1,x,2&year=2020-2000&deal=good,below&fresh=9999&sort=zzz&box=1,2,3&at=5&area=<b>,ok");
    expect(f).toEqual({ ...EMPTY, beds: [2], year: [2000, 2020], deal: ["below"], areas: ["ok"] });
    expect(parse("?box=35,33,34,32").box).toBeNull();
  });

  it("дополнительные параметры сохраняются рядом с фильтрами", () => {
    expect(format({ ...EMPTY, kind: "house" }, { view: "map" })).toBe("?kind=house&view=map");
    expect(format(EMPTY, { view: null })).toBe("");
  });

  it("счётчик не считает сортировку и карту", () => {
    expect(activeCount({ ...EMPTY, sort: "cheap", box: [1, 2, 3, 4] })).toBe(0);
    expect(activeCount({ ...EMPTY, price: [null, 5], beds: [1, 2], dropped: true })).toBe(3);
  });
});

describe("отбор", () => {
  const fits = (o: Parameters<typeof object>[0], f: Partial<typeof EMPTY>) => matches(object(o), { ...EMPTY, ...f }, NOW);

  it("неизвестное значение не проходит границу, но проходит без неё", () => {
    expect(fits({ covered_m2: null }, {})).toBe(true);
    expect(fits({ covered_m2: null }, { size: [50, null] })).toBe(false);
    expect(fits({ price_eur: null }, { price: [null, 300000] })).toBe(false);
  });

  it("границы включаются", () => {
    expect(fits({ price_eur: 300000 }, { price: [300000, 300000] })).toBe(true);
    expect(fits({ price_eur: 300001 }, { price: [null, 300000] })).toBe(false);
  });

  it("4 спальни означают «четыре и больше», студия — ноль", () => {
    expect(fits({ bedrooms: 6 }, { beds: [4] })).toBe(true);
    expect(fits({ bedrooms: 3 }, { beds: [4] })).toBe(false);
    expect(fits({ bedrooms: 0 }, { beds: [0] })).toBe(true);
    expect(fits({ bedrooms: null }, { beds: [0] })).toBe(false);
  });

  it("новостройка — это и стройка, и проект; неизвестное состояние не попадает никуда", () => {
    expect(fits({ condition: "off_plan" }, { build: "new" })).toBe(true);
    expect(fits({ condition: "resale" }, { build: "new" })).toBe(false);
    expect(fits({ condition: null }, { build: "new" })).toBe(false);
    expect(fits({ condition: null }, { build: "resale" })).toBe(false);
  });

  it("«подешевели» не путает снижение с повышением и забывает старое", () => {
    expect(fits({ price_eur: 300000, price_change: { at: ago(3), from_eur: 320000 } }, { dropped: true })).toBe(true);
    expect(fits({ price_eur: 300000, price_change: { at: ago(3), from_eur: 280000 } }, { dropped: true })).toBe(false);
    expect(fits({ price_eur: 300000, price_change: { at: ago(90), from_eur: 320000 } }, { dropped: true })).toBe(false);
  });

  it("новым считается только объект с известной датой появления", () => {
    expect(fits({ listed_at: ago(2) }, { fresh: 7 })).toBe(true);
    expect(fits({ listed_at: ago(9) }, { fresh: 7 })).toBe(false);
    expect(fits({ listed_at: null, first_seen: ago(1) }, { fresh: 7 })).toBe(false);
  });

  it("видимая область: объект без места в неё не попадает, но находится отдельно", () => {
    const o = object({ geo: { lat: 34.8, lng: 32.4, radius_m: 1500, precision: "area" } });
    const lost = object({ geo: null });
    expect(inBox(o, [34.7, 32.3, 34.9, 32.5], null)).toBe(true);
    expect(inBox(o, [34.7, 32.5, 34.9, 32.6], null)).toBe(false);
    expect(inBox(lost, [34, 32, 36, 34], null)).toBe(false);
    expect(inBox(lost, null, null)).toBe(true);
    expect(inBox(lost, null, "none")).toBe(true);
    expect(inBox(o, null, "none")).toBe(false);
    expect(inBox(o, [0, 0, 1, 1], [34.8, 32.4])).toBe(true);
  });
});

describe("порядок", () => {
  const ids = (list: ReturnType<typeof object>[], sort: Parameters<typeof sorted>[1]) => sorted(list, sort).map((o) => o.id);

  it("неизвестное всегда в конце, в обе стороны", () => {
    const list = [object({ id: 1, price_eur: null }), object({ id: 2, price_eur: 300000 }), object({ id: 3, price_eur: 200000 })];
    expect(ids(list, "cheap")).toEqual([3, 2, 1]);
    expect(ids(list, "dear")).toEqual([2, 3, 1]);
  });

  it("выгода учитывает уверенность: грубая оценка не обгоняет надёжную", () => {
    const worth = (id: number, diff_pct: number, confidence: "high" | "low") => object({ id, valuation: { verdict: "below", diff_pct, confidence, n: 20 } });
    expect(ids([worth(1, -20, "low"), worth(2, -12, "high")], "deal")).toEqual([2, 1]);
  });

  it("неправдоподобная выгода не стоит первой, дороже похожих — в конце, без оценки — ещё дальше", () => {
    const worth = (id: number, diff_pct: number | null) => object({ id, valuation: { verdict: diff_pct == null ? "insufficient" : diff_pct < 0 ? "below" : "above", diff_pct, confidence: diff_pct == null ? null : "medium", n: 20 } });
    expect(ids([worth(1, -52), worth(2, null), worth(3, 25), worth(4, -28), worth(5, -12), worth(6, -80), worth(7, 9)], "deal")).toEqual([4, 5, 1, 6, 7, 3, 2]);
  });

  it("исходный список не меняется", () => {
    const list = [object({ id: 1, price_eur: 5 }), object({ id: 2, price_eur: 1 })];
    sorted(list, "cheap");
    expect(list.map((o) => o.id)).toEqual([1, 2]);
  });

  it("медиана", () => {
    expect(median([3, null, 1, 2])).toBe(2);
    expect(median([1, 2, 3, 4])).toBe(2.5);
    expect(median([null])).toBeNull();
  });
});
