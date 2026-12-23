import { describe, expect, it } from "vitest";
import type { MarketRow, Quality, RealtObject } from "../src/contract";
import { ago, count, date, euro, meters, percent, plural, shortEuro, signed, tidy } from "../src/lib/format";
import { title, verdictText } from "../src/lib/labels";
import { away, explain, levelOf } from "../src/lib/place";
import { dropsAnswer, exposureAnswer, Market, mixByArea, qualityScore, scaleOf } from "../src/lib/market";
import { change, meterOf, priceOf, priceText, taxed, vatNote, withVat } from "../src/lib/price";
import { circle, Clusters, DEEPEST, spread } from "../src/map/clusters";
import { ticks } from "../src/ui/charts";
import { NOW, object } from "./make";

/** Для чтения глазами: неразрывные пробелы в ожиданиях пишем обычными. */
const plain = (text: string) => text.replace(/[\u00a0\u202f]/g, " ");

describe("числа и даты", () => {
  it("деньги", () => {
    expect(plain(euro(285000))).toBe("285 000 €");
    expect(shortEuro(284600)).toBe("285к");
    expect(plain(shortEuro(1250000))).toBe("1,25 млн");
  });

  it("проценты: десятые только до десяти, знак — минус, а не дефис", () => {
    expect(plain(percent(-7.26))).toBe("7,3 %");
    expect(plain(percent(18.4))).toBe("18 %");
    expect(plain(signed(-3))).toBe("−3 %");
    expect(plain(signed(4.5))).toBe("+4,5 %");
  });

  it("склонения", () => {
    const word = (n: number) => plural(n, "объект", "объекта", "объектов");
    expect([1, 2, 5, 11, 12, 21, 22, 111, 0].map(word)).toEqual(["объект", "объекта", "объектов", "объектов", "объектов", "объект", "объекта", "объектов", "объектов"]);
    expect(plain(count(1001, "день", "дня", "дней"))).toBe("1 001 день");
  });

  it("расстояния", () => {
    expect(plain(meters(512))).toBe("510 м");
    expect(plain(meters(1240))).toBe("1,2 км");
  });

  it("давность", () => {
    const at = (hours: number) => plain(ago(new Date(NOW - hours * 3_600_000).toISOString(), NOW));
    expect([0.5, 1, 5, 30, 50].map(at)).toEqual(["меньше часа назад", "1 час назад", "5 часов назад", "вчера", "2 дня назад"]);
  });

  it("дата по кипрскому времени, год только у давних", () => {
    expect(date("2026-12-19T22:30:00Z", NOW)).toBe("20 декабря");
    expect(date("2024-03-05", NOW)).toBe("5 марта 2024");
  });

  it("готовые фразы не рвутся внутри числа", () => {
    expect(tidy("просят 365 000 € за 90 м²")).toBe("просят 365\u00a0000\u00a0€ за 90 м²");
  });
});

describe("подписи", () => {
  it("заголовок не выдумывает неизвестное", () => {
    expect(plain(title(object({ kind: "house", subtype: "villa", bedrooms: 3, covered_m2: 160 })))).toBe("Вилла, 3 спальни, 160 м²");
    expect(title(object({ kind: "house", subtype: "неизвестный_вид", bedrooms: null, covered_m2: null }))).toBe("Дом");
  });
  it("без оценки не называет процент", () => {
    expect(verdictText("insufficient", null)).toBe("Мало данных для оценки");
    expect(plain(verdictText("below", -14.2))).toBe("На 14 % дешевле похожих");
  });
  it("процент в заголовке округлён так же, как в пояснениях выгрузки: целые, половина — к чётному", () => {
    expect([-30.5, -31.5, -8.6, -8.4, 0.5, 30.51].map((n) => plain(verdictText(n < 0 ? "below" : "above", n)).match(/\d+/)![0])).toEqual(["30", "32", "9", "8", "0", "31"]);
  });
});

describe("рынок", () => {
  const q = (p10: number | null, median: number | null, p90: number | null) => ({ n: 10, p10, p25: null, median, p75: null, p90 });
  const row = (patch: Partial<MarketRow>) => ({ district: "paphos", area_id: null, kind: null, bedrooms: null, age: null, n: 10, ppm2: q(1000, 2000, 3000), ...patch }) as MarketRow;

  it("находит ровно запрошенный срез", () => {
    const market = new Market([row({ n: 1 }), row({ kind: "house", n: 2 }), row({ kind: "house", bedrooms: 3, n: 3 }), row({ area_id: "tala", n: 4 })]);
    expect(market.get({ district: "paphos" })?.n).toBe(1);
    expect(market.get({ district: "paphos", kind: "house" })?.n).toBe(2);
    expect(market.get({ district: "paphos", kind: "house", bedrooms: 3 })?.n).toBe(3);
    expect(market.get({ district: "paphos", area_id: "tala" })?.n).toBe(4);
    expect(market.get({ district: "limassol" })).toBeNull();
  });

  it("шкала охватывает все полосы и не ломается на пустых", () => {
    const [low, high] = scaleOf([row({}), row({ ppm2: q(null, null, null) }), null], "ppm2");
    expect(low).toBeLessThan(1000);
    expect(high).toBeGreaterThan(3000);
    expect(scaleOf([], "ppm2")).toEqual([0, 1]);
  });

  it("доли считает по районам и не смешивает «мало данных» с оценёнными", () => {
    const worth = (verdict: "below" | "insufficient") => ({ verdict, diff_pct: verdict === "below" ? -10 : null, confidence: null, n: 0 });
    const mix = mixByArea([object({ valuation: worth("below") }), object({ valuation: worth("insufficient") }), object({ area_id: null })]);
    expect(mix.size).toBe(1);
    expect(mix.get("chloraka")).toMatchObject({ below: 1, insufficient: 1, known: 1 });
  });

  it("балл района: свои веса, ноль исключает, неизвестное не считается нулём", () => {
    const quality = { score: 71.4, components: [{ code: "sea", weight: 0.5, score: 100 }, { code: "school", weight: 0.5, score: 40 }, { code: "bus", weight: 0.5, score: null }] } as unknown as Quality;
    expect(qualityScore(quality)).toBe(71);
    expect(qualityScore(quality, { sea: 30, school: 10, bus: 40 })).toBe(85);
    expect(qualityScore(quality, { sea: 0, school: 10, bus: 0 })).toBe(40);
    expect(qualityScore({ ...quality, components: [] }, { sea: 1 })).toBeNull();
  });

  it("снижения и срок: без ответа не показываем число, похожее на ответ", () => {
    const text = (a: { value: string | null; note: string | null }) => [a.value, a.note].map((t) => t && plain(t));
    expect(text(dropsAnswer({ share: null, n: 0, tracked: 77, median_pct: null }))).toEqual([null, null]);
    expect(text(dropsAnswer({ share: 0.08, n: 16, tracked: 200, median_pct: -5.2 }))).toEqual(["8 %", "за 30 дней: 16 из 200, обычно на 5,2 %"]);
    expect(text(exposureAnswer({ n: 0, median_days: null, basis: null, censored: null }))).toEqual([null, null]);
    expect(text(exposureAnswer({ n: 21, median_days: null, basis: "first_seen", censored: 1 }))).toEqual([null, "следим за 21 новым объявлением"]);
    expect(text(exposureAnswer({ n: 340, median_days: 41.6, basis: "first_seen", censored: 0.4 }))).toEqual(["42 дня", "по 340 новым объявлениям"]);
  });

  it("деления оси круглые", () => {
    expect(ticks(1180, 3890)).toEqual([2000, 3000]);
    expect(ticks(0, 100)).toEqual([0, 50, 100]);
    expect(ticks(5, 5)).toEqual([5]);
  });
});

describe("цена с НДС", () => {
  const extra = object({ price_eur: 425000, full_eur: 505750, ppm2: 5000, full_ppm2: 5950, vat: "extra", price_change: { at: "2026-12-10T00:00:00Z", from_eur: 450000, from_full_eur: 535500 } });

  it("НДС сверху: две цены, разница посчитана в тех же условиях", () => {
    expect(taxed(extra)).toBe(true);
    expect([priceOf(extra, "full"), priceOf(extra, "listing"), meterOf(extra, "full"), meterOf(extra, "listing")]).toEqual([505750, 425000, 5950, 5000]);
    expect([change(extra, "full"), change(extra, "listing")]).toEqual([-29750, -25000]);
    expect(plain(priceText(extra, "full"))).toBe("505 750 € с НДС, в объявлении 425 000 €");
    expect(plain(priceText(extra, "listing"))).toBe("425 000 € в объявлении, 505 750 € с НДС");
  });

  it("остальные пометки: одна цена и слова о налоге", () => {
    const note = (patch: Parameters<typeof object>[0]) => vatNote(object({ full_eur: 300000, ...patch }));
    expect([note({ vat: "included" }), note({ vat: "none" }), note({ vat: null }), note({ vat: null, vat_likely: true })])
      .toEqual(["НДС включён", "НДС не нужен", "НДС не указан", "НДС не указан, вероятен"]);
    expect(taxed(object({ vat: null, full_eur: 300000 }))).toBe(false);
    expect(priceText(object({ price_eur: null, full_eur: null, vat: "extra" }), "full")).toBe("Цена не указана");
  });

  it("старая выгрузка без полной цены: цена из объявления и «+ НДС», ничего не выдумываем", () => {
    const old = object({ price_eur: 300000, vat: "extra", price_change: { at: "2026-12-10T00:00:00Z", from_eur: 310000 } });
    expect([taxed(old), priceOf(old, "full"), vatNote(old), change(old, "full")]).toEqual([false, 300000, "+ НДС", -10000]);
    expect(plain(withVat(undefined))).toBe("с НДС");
  });
});

describe("место словами", () => {
  const geo = { lat: 34.8, lng: 32.4, radius_m: 750, precision: "approx" } as const;

  it("называет уровень, способ и радиус", () => {
    expect(plain(explain({ ...geo, level: "quarter", method: "project" }, "Тала"))).toBe(
      "Место известно до квартала: дом, скорее всего, в круге радиусом 750 м. Точку дало другое агентство: оно продаёт квартиры в том же проекте.",
    );
    expect(explain({ ...geo, level: "quarter", method: "source", blurred: true }, null)).toContain("нарочно сдвинули");
    expect(plain(explain({ ...geo, radius_m: 1600, precision: "area", level: "area", method: "area" }, "Тала"))).toBe(
      "Известен только район Тала. На карте стоит его центр, дом, скорее всего, в круге радиусом 1,6 км.",
    );
    expect(explain(null, null)).toContain("Точки на карте нет");
  });

  it("прежняя выгрузка без уровня читается", () => {
    expect(levelOf(geo)).toBe("quarter");
    expect(levelOf({ ...geo, precision: "area" })).toBe("area");
  });

  it("расстояние не обещает больше, чем известно о точке", () => {
    expect(plain(away(400, 750))).toBe("до 1,2 км");
    expect(plain(away(3000, 750))).toBe("2,3–3,8 км");
    expect(plain(away(510, 300))).toBe("210–810 м");
    expect(plain(away(800, 300))).toBe("500 м – 1,1 км");
  });
});

describe("кластеры", () => {
  const at = (id: number, lat: number, lng: number, patch = {}) => object({ id, geo: { lat, lng, radius_m: 300, precision: "approx" }, ...patch });
  const everywhere = [34, 32, 36, 34] as const;

  it("складывает число, минимальную цену и доли; объекты без места пропускает", () => {
    const pins = new Clusters([at(1, 34.8, 32.4, { price_eur: 400000 }), at(2, 34.801, 32.401, { price_eur: null }), at(3, 34.802, 32.402, { price_eur: 250000 }), object({ id: 4, geo: null })]).pins(everywhere, 9);
    expect(pins).toHaveLength(1);
    expect(pins[0]).toMatchObject({ minPrice: 250000, stacked: false, object: null, mix: { near: 3, below: 0 } });
    expect([...pins[0]!.ids].sort()).toEqual([1, 2, 3]);
  });

  it("минимальная цена кластера — по выбранной цене", () => {
    const items = [at(1, 34.8, 32.4, { price_eur: 250000, full_eur: 297500, vat: "extra" }), at(2, 34.801, 32.401, { price_eur: 280000, full_eur: 280000 })];
    expect(new Clusters(items).pins(everywhere, 9)[0]!.minPrice).toBe(280000);
    expect(new Clusters(items, "listing").pins(everywhere, 9)[0]!.minPrice).toBe(250000);
  });

  it("вблизи распадается на отдельные метки", () => {
    const pins = new Clusters([at(1, 34.8, 32.4), at(2, 34.81, 32.42)]).pins(everywhere, 15);
    expect(pins.map((p) => p.object?.id).sort()).toEqual([1, 2]);
  });

  it("общая точка района не распадается и помечена", () => {
    const [pin] = new Clusters([at(1, 34.8, 32.4), at(2, 34.8, 32.4)]).pins(everywhere, DEEPEST);
    expect(pin).toMatchObject({ stacked: true });
  });

  it("кластер помечен, если у половины объектов известен только район", () => {
    const rough = (id: number) => object({ id });
    const exact = (id: number) => object({ id, geo: { lat: 34.8, lng: 32.4, radius_m: 300, precision: "approx", level: "complex", method: "agree" } });
    const pin = (items: readonly RealtObject[], zoom: number = DEEPEST) => new Clusters(items).pins(everywhere, zoom)[0]!;
    expect(pin([exact(1)])).toMatchObject({ level: "complex", vague: 0 });
    expect(pin([rough(1), exact(2)])).toMatchObject({ level: "area", vague: 1 });
    expect(pin([rough(1), exact(2), exact(3)])).toMatchObject({ level: "quarter", vague: 1 });
    expect(pin([rough(1), rough(2)], 9)).toMatchObject({ level: "quarter", vague: 2 }); // издалека неточность не видна
  });

  it("имя кластера зависит от состава: тот же состав — та же метка", () => {
    const items = [at(5, 34.8, 32.4), at(2, 34.8, 32.4)];
    expect(new Clusters(items).pins(everywhere, 10)[0]!.key).toBe(new Clusters(items.toReversed()).pins(everywhere, 10)[0]!.key);
  });

  it("налезшие метки раздвигаются, далёкие и одиночные стоят на месте", () => {
    const [a, b, far] = spread([{ x: 100, y: 100, many: true }, { x: 130, y: 110, many: true }, { x: 400, y: 100, many: true }]);
    expect(110 + b! - (100 + a!)).toBeGreaterThanOrEqual(35);
    expect(far).toBe(0);
    expect(spread([{ x: 100, y: 100, many: false }, { x: 105, y: 100, many: false }])).toEqual([0, 0]);
    expect(spread([{ x: 100, y: 100, many: false }, { x: 105, y: 100, many: true }])[0]).toBe(0);
    // Метка с двумя ценами выше обычной: кластер над ней отходит дальше.
    const above = (two: boolean) => spread([{ x: 100, y: 100, many: false, two }, { x: 105, y: 60, many: true }])[1]!;
    expect(above(true)).toBeLessThan(above(false));
  });

  it("круг примерного места имеет нужный радиус", () => {
    const points = circle(34.8, 32.4, 1500);
    expect(points[0]).toEqual(points[64]!.map((v, i) => expect.closeTo(v, i ? 9 : 9)));
    const north = Math.max(...points.map((p) => p[1]));
    expect((north - 34.8) * 111_195).toBeCloseTo(1500, 0);
  });
});
