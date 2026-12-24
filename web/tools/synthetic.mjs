// Тестовый набор: всё придумано, кроме названий и центров районов (OpenStreetMap).
// node tools/synthetic.mjs [каталог] [--count 420] [--stale]
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const AREAS = `
paphos-center|paphos|Пафос, центр|city|34.7744|32.4232|1.0
kato-paphos|paphos|Като-Пафос|coast|34.7588|32.4101|1.25
universal|paphos|Юниверсал|coast|||1.2
chloraka|paphos|Хлорака|coast|34.7996|32.4079|1.05
empa|paphos|Эмпа|suburb|34.8088|32.4236|0.9
tala|paphos|Тала|suburb|34.8361|32.4310|0.95
kissonerga|paphos|Киссонерга|coast|34.8229|32.4019|1.05
peyia|paphos|Пейя|suburb|34.8835|32.3803|0.95
coral-bay|paphos|Корал-Бэй|coast|34.8553|32.3680|1.2
geroskipou|paphos|Героскипу|suburb|34.7620|32.4510|1.0
konia|paphos|Конья|suburb|34.7830|32.4560|0.92
mesogi|paphos|Месоги|suburb|34.8110|32.4570|0.85
tsada|paphos|Цада|hills|34.8370|32.4740|0.85
kouklia|paphos|Куклия|suburb|34.7070|32.5740|0.9
polis|paphos|Полис|coast|35.0345|32.4265|1.0
latchi|paphos|Лачи|coast|35.0408|32.3939|1.15
anarita|paphos|Анарита|suburb|34.7390|32.5340|0.85
drousha|paphos|Друша|village|34.9623|32.3987|0.75
limassol-center|limassol|Лимассол, центр|city|34.6790|33.0430|1.45
neapoli|limassol|Неаполис|city|34.6880|33.0590|1.5
germasogeia|limassol|Гермасойя|suburb|34.7180|33.0860|1.45
potamos-germasogeias|limassol|Потамос-Гермасойя|coast|34.7010|33.1000|1.75
agios-athanasios|limassol|Агиос-Афанасиос|suburb|34.7110|33.0520|1.35
mesa-geitonia|limassol|Меса-Гитония|city|34.7030|33.0430|1.25
kato-polemidia|limassol|Като-Полемидия|suburb|34.6930|32.9990|1.15
zakaki|limassol|Закаки|city|34.6610|33.0030|1.35
ypsonas|limassol|Ипсонас|suburb|34.6880|32.9560|1.05
kolossi|limassol|Колосси|suburb|34.6640|32.9330|1.05
erimi|limassol|Эрими|suburb|34.6780|32.9180|1.05
pissouri|limassol|Писсури|hills|34.6690|32.7010|1.0
parekklisia|limassol|Пареклисья|suburb|34.7440|33.1570|1.2
pyrgos|limassol|Пиргос|suburb|34.7420|33.1830|1.2
palodeia|limassol|Палодия|hills|34.7580|33.0040|1.05
platres|limassol|Платрес|mountains|34.8890|32.8630|0.9
ekali|limassol|Экали|suburb|||1.25`
  .trim()
  .split("\n")
  .map((line) => {
    const [id, district, name, zone, lat, lng, level] = line.split("|");
    return { id, district, name, zone, center: lat ? [+lat, +lng] : null, level: +level };
  });

const SOURCES = [
  ["test_alpha", "Тестовое агентство «Альфа»", "agency", 0.45],
  ["test_beta", "Тестовое агентство «Бета»", "agency", 0.3],
  ["test_gamma", "Тестовый портал «Гамма»", "portal", 0.2],
  ["test_tg", "Тестовый канал Telegram", "telegram", 0.05],
];
const QUALITY = [
  ["sea", "Море", "m", 0.16], ["school", "Школа", "m", 0.1], ["kindergarten", "Детский сад", "m", 0.06],
  ["supermarket", "Супермаркет", "m", 0.14], ["pharmacy", "Аптека", "m", 0.08], ["clinic", "Поликлиника", "m", 0.06],
  ["hospital", "Больница", "m", 0.08], ["food", "Кафе и рестораны", "count", 0.08], ["park", "Парк", "m", 0.06],
  ["bus", "Остановка", "m", 0.06], ["motorway_access", "Выезд на трассу", "m", 0.06], ["motorway_noise", "Шум трассы", "m", 0.06],
];
const DAY = 86_400_000;

function random(seed) {
  return () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4_294_967_296;
  };
}
const quantile = (sorted, q) => {
  const at = (sorted.length - 1) * q;
  const low = Math.floor(at);
  return sorted[low] + (sorted[Math.min(low + 1, sorted.length - 1)] - sorted[low]) * (at - low);
};
const VAT = { standard_pct: 19, reduced_pct: 5, reduced_m2: 130, reduced_eur: 350_000, limit_m2: 190, limit_eur: 475_000, checked_on: "2026-12-23", source_url: "https://example.com/vat" };
const withTax = (eur, vat) => (eur == null ? null : vat === "extra" ? Math.floor((eur * (100 + VAT.standard_pct)) / 100 + 0.5) : eur);
function eased({ price_eur: eur, vat, covered_m2: area }) {
  if (vat !== "extra" || eur == null) return null;
  if (eur > VAT.limit_eur) return { eur: null, why_not: "over_price" };
  if (area == null) return { eur: null, why_not: "no_area" };
  if (area > VAT.limit_m2) return { eur: null, why_not: "over_area" };
  const part = Math.min(eur, VAT.reduced_eur) * Math.min(1, VAT.reduced_m2 / area);
  return { eur: Math.round(eur + (part * VAT.reduced_pct + (eur - part) * VAT.standard_pct) / 100), why_not: null };
}
const MIN_SAMPLE = 5;
const PLACES = [
  { radius_m: 300, level: "complex", method: "agree", confidence: "high", blurred: false },
  { radius_m: 150, level: "street", method: "street", confidence: "medium", blurred: false },
  { radius_m: 750, level: "quarter", method: "source", confidence: "medium", blurred: false },
  { radius_m: 1000, level: "quarter", method: "project", confidence: "medium", blurred: false },
  { radius_m: 1000, level: "quarter", method: "source", confidence: "medium", blurred: true },
];
function quantiles(values) {
  const v = values.filter((x) => x != null).sort((a, b) => a - b);
  const pick = (q) => (v.length < MIN_SAMPLE ? null : Math.round(quantile(v, q)));
  return { n: v.length, p10: pick(0.1), p25: pick(0.25), median: pick(0.5), p75: pick(0.75), p90: pick(0.9) };
}

export function synthetic({ count = 420, now = new Date(), stale = false } = {}) {
  const rnd = random(20261222);
  const pick = (items) => items[Math.floor(rnd() * items.length)];
  const between = (a, b) => a + (b - a) * rnd();
  const normal = () => (rnd() + rnd() + rnd() + rnd() - 2) / 0.58;
  const dataAt = new Date(now.getTime() - (stale ? 5 * DAY : 3 * 3_600_000));
  const iso = (ms) => new Date(ms).toISOString().replace(/\.\d+Z$/, "Z");
  const day = (ms) => iso(ms).slice(0, 10);
  const start = dataAt.getTime() - 37 * DAY;

  const chooseSource = () => {
    let r = rnd();
    return SOURCES.find(([, , , share]) => (r -= share) <= 0) ?? SOURCES[0];
  };

  const cards = [];
  for (let id = 1; cards.length < count; id++) {
    const area = pick(AREAS);
    const kind = rnd() < (area.zone === "city" ? 0.92 : 0.6) ? "apartment" : "house";
    const bedrooms = kind === "apartment" ? pick([0, 1, 1, 2, 2, 2, 3, 3]) : pick([2, 3, 3, 3, 4, 4, 5]);
    const covered = Math.round((kind === "apartment" ? 32 + bedrooms * 27 : 55 + bedrooms * 33) * between(0.82, 1.25));
    const condition = pick(["new", "under_construction", "off_plan", "resale", "resale", "resale", null]);
    const year = condition === "off_plan" ? 2028 : condition === "under_construction" ? 2027 : condition === "new" ? pick([2025, 2026]) : Math.round(between(1985, 2022));
    const base = 2650 * area.level * (kind === "house" ? 0.88 : 1) * (condition && condition !== "resale" ? 1.18 : 1 - Math.max(0, 2026 - year) * 0.006);
    const expected = base * covered * (covered > 120 ? 0.93 : 1);
    const price = Math.round((expected * Math.exp(normal() * 0.13)) / 1000) * 1000;
    if (price < 90_000 || price > 900_000) continue;

    const initial = rnd() < 0.45;
    const first = initial ? start : start + Math.floor(rnd() * 37) * DAY + Math.floor(rnd() * DAY * 0.5);
    const removed = rnd() < 0.05;
    const missing = !removed && rnd() < 0.03;
    const checked = removed ? Math.min(first + 6 * DAY, dataAt.getTime()) : missing ? dataAt.getTime() - 3 * DAY : dataAt.getTime();
    const main = chooseSource()[0];
    const extra = rnd() < 0.22 ? SOURCES.map((s) => s[0]).filter((s) => s !== main).slice(0, rnd() < 0.25 ? 2 : 1) : [];
    const sources = [main, ...extra];

    const prices = [];
    let change = null;
    const changedAt = first + (checked - first) * between(0.3, 0.95);
    const drop = rnd() < 0.2 && checked - first > 3 * DAY;
    if (drop) {
      const from = Math.round((price * (rnd() < 0.85 ? between(1.02, 1.12) : between(0.93, 0.98))) / 1000) * 1000;
      if (rnd() < 0.3) prices.push({ at: iso(first), price_eur: from + 12_000, source: main }, { at: iso((first + changedAt) / 2), price_eur: from, source: main });
      else prices.push({ at: iso(first), price_eur: from, source: main });
      prices.push({ at: iso(changedAt), price_eur: price, source: main });
      change = { at: iso(changedAt), from_eur: from };
    } else prices.push({ at: iso(first), price_eur: price, source: main });
    for (const s of extra) prices.push({ at: iso(Math.min(first + 2 * DAY, checked)), price_eur: price + (rnd() < 0.3 ? 5000 : 0), source: s });
    prices.sort((a, b) => a.at.localeCompare(b.at));

    const hasSize = rnd() < 0.82;
    const hasYear = rnd() < 0.55;
    const point = area.center && rnd() < 0.55;
    const geo = !area.center ? null : point
      ? { lat: +(area.center[0] + normal() * 0.006).toFixed(5), lng: +(area.center[1] + Math.abs(normal()) * 0.008).toFixed(5), precision: "approx", ...pick(PLACES) }
      : { lat: area.center[0], lng: area.center[1], precision: "area", radius_m: 1500, level: "area", method: "area", confidence: "low", blurred: false };
    const priced = rnd() > 0.015;
    const object = {
      id, status: removed ? "removed" : missing ? "missing" : "active", kind,
      subtype: kind === "apartment" ? pick([null, null, null, "penthouse", "ground_floor"]) : pick([null, "villa", "townhouse", "bungalow"]),
      district: area.district, area_id: rnd() < 0.96 ? area.id : null, geo,
      price_eur: priced ? price : null, vat: pick(["extra", "extra", "none", "included", null, null]), price_change: priced ? change : null,
      bedrooms: rnd() < 0.98 ? bedrooms : null, covered_m2: hasSize ? covered : null,
      plot_m2: kind === "house" && rnd() < 0.7 ? Math.round(covered * between(1.4, 4)) : null,
      ppm2: hasSize && priced ? Math.round(price / covered) : null, year_built: hasYear ? year : null, condition,
      listed_at: initial ? null : iso(first), first_seen: iso(first), checked_at: iso(checked), sources, valuation: null,
    };
    // Полная цена: то же, что делает настоящая выгрузка.
    object.full_eur = withTax(object.price_eur, object.vat);
    object.vat_likely = object.vat == null && condition != null && condition !== "resale";
    object.full_ppm2 = object.ppm2 == null ? null : Math.round(object.full_eur / covered);
    if (object.price_change) object.price_change = { ...object.price_change, from_full_eur: withTax(object.price_change.from_eur, object.vat) };
    const events = [{ at: iso(first), kind: "new", source: main, field: null, old: null, new: null }];
    for (let i = 1, own = prices.filter((p) => p.source === main); i < own.length; i++)
      events.push({ at: own[i].at, kind: own[i].price_eur < own[i - 1].price_eur ? "price_down" : "price_up", source: main, field: "price_eur", old: own[i - 1].price_eur, new: own[i].price_eur });
    if (missing) events.push({ at: iso(checked + DAY), kind: "missing", source: main, field: null, old: null, new: null });
    if (removed) events.push({ at: iso(checked), kind: "removed", source: main, field: null, old: null, new: null });
    const facts = [];
    const fact = (field, value, origin = "list", others = []) => value != null && facts.push({ field, value, source: main, origin, others });
    fact("price_eur", object.price_eur);
    fact("vat", object.vat, "text");
    fact("kind", kind);
    fact("subtype", object.subtype, "text");
    fact("bedrooms", object.bedrooms);
    fact("bathrooms", rnd() < 0.6 ? Math.max(1, bedrooms - 1) : null, "detail");
    fact("covered_m2", object.covered_m2, "detail", extra.length && rnd() < 0.5 ? [{ source: extra[0], value: covered + 12 }] : []);
    fact("plot_m2", object.plot_m2, "detail");
    fact("year_built", object.year_built, "text");
    fact("condition", condition, "text");
    fact("title_deed", rnd() < 0.2 ? rnd() < 0.8 : null, "text");
    fact("pool", rnd() < 0.35 ? pick(["private", "shared", "none"]) : null, "detail");
    fact("furnished", rnd() < 0.25 ? pick(["full", "partial", "none", "optional"]) : null, "detail");
    fact("energy", rnd() < 0.2 ? pick(["A", "B", "C"]) : null, "detail");
    fact("area_id", object.area_id);
    cards.push({
      object, facts, events, prices,
      listings: sources.map((source, i) => ({
        source, url: `https://example.com/${source}/${id}`, status: removed ? "removed" : missing ? "missing" : "active",
        price_eur: priced ? (prices.filter((p) => p.source === source).at(-1)?.price_eur ?? price) : null, vat: object.vat,
        first_seen: iso(i ? Math.min(first + 2 * DAY, checked) : first), checked_at: iso(checked),
      })),
      valuation: null, places: [], expected, area,
      maybe_same: id % 4 || removed || !priced ? [] : [{ source: "test_twin", url: `https://example.com/test_twin/${id}`, status: "active", price_eur: price, vat: null, first_seen: iso(first), checked_at: iso(checked) }],
    });
  }

  // Оценка по медиане ближайших: проще настоящей, но с той же структурой.
  for (const card of cards) {
    const { object: o, area } = card;
    const refuse = (refusal, n = 0) => ({
      verdict: "insufficient", confidence: null, diff_pct: null, expected_eur: null, range_eur: null, expected_full_eur: null, range_full_eur: null, n, level: null, peers: [], factors: [],
      reasons: [refusal === "few_peers" ? `Похожих объектов всего ${n}, для сравнения нужно не меньше ${MIN_SAMPLE}.` : "Не хватает данных для сравнения."], warnings: refusal === "no_size" ? ["size_missing"] : [], refusal,
    });
    const same = (level) => cards.filter((c) => c !== card && c.object.kind === o.kind && c.object.ppm2 && c.object.status !== "removed" && Math.abs((c.object.bedrooms ?? 9) - (o.bedrooms ?? 0)) <= 1 &&
      (level === "area" ? c.area.id === area.id : level === "zone" ? c.area.district === area.district && c.area.zone === area.zone : c.area.district === area.district));
    let v;
    if (o.price_eur == null) v = refuse("no_price");
    else if (o.covered_m2 == null) v = refuse("no_size");
    else if (o.area_id == null) v = refuse("no_area");
    else {
      const level = ["area", "zone", "district"].find((l) => same(l).length >= MIN_SAMPLE);
      if (!level) v = refuse("few_peers", same("district").length);
      else {
        const near = same(level).sort((a, b) => Math.abs(a.object.covered_m2 - o.covered_m2) - Math.abs(b.object.covered_m2 - o.covered_m2)).slice(0, 24);
        const expected = Math.round(card.expected / 1000) * 1000;
        const diff = +(((o.price_eur - expected) / expected) * 100).toFixed(1);
        const confidence = level === "area" && near.length >= 12 ? "high" : level === "district" ? "low" : "medium";
        const where = { area: `в районе ${area.name}`, zone: "в похожих районах округа", district: "по всему округу" }[level];
        v = {
          verdict: diff <= -7 ? "below" : diff >= 7 ? "above" : "near", confidence, diff_pct: diff, expected_eur: expected,
          range_eur: [Math.round(expected * 0.88), Math.round(expected * 1.12)],
          expected_full_eur: withTax(expected, o.vat), range_full_eur: [withTax(Math.round(expected * 0.88), o.vat), withTax(Math.round(expected * 1.12), o.vat)], n: near.length, level,
          peers: near.slice(0, 8).map(({ object: p }) => ({ id: p.id, price_eur: p.price_eur, ppm2: p.ppm2, bedrooms: p.bedrooms, covered_m2: p.covered_m2, year_built: p.year_built, area_id: p.area_id, vat: p.vat, full_eur: p.full_eur, full_ppm2: p.full_ppm2, vat_likely: p.vat_likely })),
          factors: [{ code: "size", pct: o.covered_m2 > 120 ? -7 : 2.4 }, { code: "age", pct: +((o.year_built ?? 2010) > 2020 ? 6.5 : -8.1) }],
          reasons: [
            `Сравнили с ${near.length} похожими ${where}: тот же тип, спален столько же или на одну больше или меньше.`,
            `Обычная цена такого объекта — около ${expected.toLocaleString("ru-RU")} €${o.vat_likely ? " без НДС" : ""}.`,
            ...(o.vat_likely ? ["НДС не указан, а жильё новое: налог, скорее всего, добавится. Поэтому и цены похожих взяли до налога."] : []),
          ],
          warnings: [...(o.vat === "extra" ? ["vat_extra"] : o.vat == null ? ["vat_unknown"] : []), ...(o.geo?.precision === "area" ? ["approx_location"] : [])],
          twins: null, refusal: null,
        };
        // Налог прибавлен только для сравнения: полной цены у объекта нет, и ожидаемой тоже.
        if (o.vat_likely) Object.assign(v, { expected_full_eur: null, range_full_eur: null });
        // Каждая четвёртая дешёвая цена в придуманном районе обычна: рядом такое же за те же деньги.
        if (v.verdict === "below") {
          v.twins = { same: o.id % 4 ? 0 : 6, all: 20 };
          if (!v.twins.same) v.reasons.push("Без поправок: дешевле нет ни одного из 20 таких же или более просторных в районе.");
          else Object.assign(v, { verdict: "near", confidence: confidence === "high" ? "medium" : confidence, warnings: [...v.warnings, "usual_price"], reasons: [...v.reasons, "Почти за те же деньги рядом продают такое же или просторнее: 6 из 20. Значит, цена обычная, а не выгодная."] });
        }
      }
    }
    card.valuation = v;
    o.valuation = { verdict: v.verdict, confidence: v.confidence, diff_pct: v.diff_pct, n: v.n };
    if (o.geo) card.places = ["sea", "school", "supermarket", "pharmacy", "hospital", "bus"].map((code) => ({ code, meters: Math.round(between(120, code === "hospital" ? 9000 : 3200)) }));
  }

  const live = cards.filter((c) => c.object.status !== "removed");
  const age = (o) => (o.condition && o.condition !== "resale" ? "new_build" : !o.year_built ? "unknown" : 2026 - o.year_built <= 5 ? "y0_5" : 2026 - o.year_built <= 15 ? "y6_15" : 2026 - o.year_built <= 30 ? "y16_30" : "y31_plus");
  const rows = [];
  const row = (district, area_id, kind, bedrooms, ageBand) => {
    const items = live.map((c) => c.object).filter((o) => o.district === district && (!area_id || o.area_id === area_id) && (!kind || o.kind === kind) && (bedrooms == null || o.bedrooms === bedrooms) && (!ageBand || age(o) === ageBand));
    if (!items.length) return;
    const ok = items.length >= MIN_SAMPLE;
    const fresh = items.filter((o) => o.listed_at);
    const drops = items.filter((o) => o.price_change && o.price_change.from_eur > o.price_eur);
    rows.push({
      district, area_id, kind, bedrooms, age: ageBand, n: items.length, status: ok ? "ok" : "insufficient", reason: ok ? null : `Объектов ${items.length}, нужно не меньше ${MIN_SAMPLE}.`,
      price: quantiles(items.map((o) => o.price_eur)), ppm2: quantiles(items.map((o) => o.ppm2)), covered_m2: quantiles(items.map((o) => o.covered_m2)),
      exposure: { n: fresh.length, median_days: fresh.length >= 60 ? 48 : null, basis: fresh.length ? "first_seen" : null, censored: fresh.length ? 0.6 : null },
      drops: { n: drops.length, tracked: items.length, share: ok && items.length >= 40 ? +(drops.length / items.length).toFixed(3) : null, median_pct: drops.length >= MIN_SAMPLE ? -5.2 : null },
    });
  };
  for (const d of ["paphos", "limassol"]) {
    row(d, null, null, null, null);
    for (const k of ["apartment", "house"]) {
      row(d, null, k, null, null);
      for (let b = 0; b <= 6; b++) row(d, null, k, b, null);
      for (const a of ["new_build", "y0_5", "y6_15", "y16_30", "y31_plus", "unknown"]) row(d, null, k, null, a);
    }
  }
  for (const a of AREAS) {
    row(a.district, a.id, null, null, null);
    for (const k of ["apartment", "house"]) {
      row(a.district, a.id, k, null, null);
      for (let b = 0; b <= 6; b++) row(a.district, a.id, k, b, null);
    }
  }

  // Карта цен: проще настоящей (уровень района известен генератору), но с теми же случаями — мало данных, примерно, у предела.
  const grid = { lat: 34.75, lng: 32.75, radius_m: 400 };
  const cell = ({ lat, lng }) => {
    const x = ((lng - grid.lng) * Math.cos((grid.lat * Math.PI) / 180) * 111_195) / grid.radius_m;
    const y = ((lat - grid.lat) * 111_195) / grid.radius_m;
    const [q, r] = [(x * Math.sqrt(3)) / 3 - y / 3, (y * 2) / 3];
    let [a, b, c] = [Math.round(q), Math.round(r), Math.round(-q - r)];
    const [da, db, dc] = [Math.abs(a - q), Math.abs(b - r), Math.abs(c + q + r)];
    if (da > db && da > dc) a = -b - c;
    else if (db > dc) b = -a - c;
    return [a + 0, b + 0];
  };
  const layers = ["apartment", "house"].map((kind) => {
    const base = 2650 * 1.18 * 1.19 * (kind === "house" ? 0.88 : 1);
    const middle = { paphos: Math.round(base / 10) * 10, limassol: Math.round((base * 1.25) / 10) * 10 };
    const rows = AREAS.map((a) => {
      const items = live.map((c) => c.object).filter((o) => o.area_id === a.id && o.kind === kind && o.ppm2);
      const level = Math.round((base * a.level) / 10) * 10;
      const ok = items.length >= MIN_SAMPLE;
      const own = items.filter((o) => o.geo?.precision === "approx").map((o) => cell(o.geo));
      return {
        area_id: a.id, n: items.length, status: ok ? "ok" : "insufficient", reason: ok ? null : "few", ppm2: ok ? level : null, half: ok ? [Math.round(level * 0.09) * 10, Math.round(level * 0.112) * 10] : null,
        diff_pct: ok ? +((level / middle[a.district] - 1) * 100).toFixed(1) : null, rough: ok && items.length < 10, one_spot: false, capped: ok && a.level >= 1.45, cells: [...new Map(own.map((c) => [c.join(), c])).values()],
      };
    }).filter((r) => r.n).sort((x, y) => (y.ppm2 ?? 0) - (x.ppm2 ?? 0) || y.n - x.n);
    const total = (d) => rows.filter((r) => AREAS.find((a) => a.id === r.area_id).district === d).reduce((s, r) => s + r.n, 0);
    return {
      kind, home: { covered_m2: kind === "house" ? 150 : 85, bedrooms: kind === "house" ? 3 : 2, plot_m2: kind === "house" ? 300 : null, vat_pct: 19 }, size_m2: kind === "house" ? [96, 235] : [54, 133], vat_assumed: 0.3,
      breaks: kind === "house" ? [2800, 3200, 3600, 4000, 4400] : [3250, 3750, 4250, 4750, 5250], districts: ["paphos", "limassol"].map((district) => ({ district, n: total(district), ppm2: middle[district] })), areas: rows,
    };
  });

  // Лента: отбор проще настоящего, но с теми же срезами, группами и пределами — в срезе объект стоит один раз, не больше двух из района.
  const names = { below: "дешевле похожих", new: "новое", dropped: "подешевело" };
  const below = (o) => o.valuation.verdict === "below" && o.valuation.confidence !== "low";
  const tests = {
    below, new: (o) => o.listed_at && now - Date.parse(o.listed_at) < 7 * DAY,
    dropped: (o) => o.price_change && o.price_change.from_eur > o.price_eur && now - Date.parse(o.price_change.at) < 30 * DAY,
  };
  const ready = live.filter(({ object: o }) => o.status === "active" && now - Date.parse(o.checked_at) < 3 * DAY && ["below", "near"].includes(o.valuation.verdict) && o.valuation.diff_pct >= -30)
    .sort((a, b) => a.object.valuation.diff_pct - b.object.valuation.diff_pct);
  const chosen = new Map();
  const slice = (district, kind, beds) => {
    const fits = ({ object: o }) => o.district === district && (!kind || o.kind === kind) && (!beds || (o.bedrooms != null && Math.min(Math.max(o.bedrooms, 1), 4) === beds));
    const seen = new Set();
    const spots = {};
    const groups = Object.entries(tests).map(([code, test]) => ({
      code, items: ready.filter((c) => fits(c) && test(c.object))
        .filter(({ object: o }) => !seen.has(o.id) && (spots[o.area_id] ?? 0) < 2 && (seen.add(o.id), (spots[o.area_id] = (spots[o.area_id] ?? 0) + 1))).slice(0, code === "below" ? 12 : 8)
        .map((card) => {
          const o = card.object;
          chosen.set(o.id, card);
          const price = below(o) ? `на ${Math.abs(Math.round(o.valuation.diff_pct))} % дешевле ${o.valuation.n} похожих${o.vat_likely ? ", даже если НДС добавится" : ""}` : o.valuation.confidence === "low" ? "сравнение цены неточное" : card.valuation.warnings.includes("usual_price") ? "цена обычная для района" : `цена как у ${o.valuation.n} похожих`;
          return { id: o.id, why: [code === "below" ? null : names[code], price].filter(Boolean).join(", ").replace(/^./, (x) => x.toUpperCase()) };
        }),
    })).filter((g) => g.items.length);
    return { kind, beds, checked: live.filter(fits).length, held: { stale: beds ? 0 : 1, cheap: 4, unsure: 7, usual: 2 }, groups };
  };
  const cities = ["paphos", "limassol"].map((district) => ({ district, slices: [null, "apartment", "house"].flatMap((kind) => [null, 1, 2, 3, 4].map((beds) => slice(district, kind, beds))) }));
  const feed = {
    rules: ["Берём варианты, которые источник подтвердил за последние 3 дня.", "Дешевле похожих больше чем на 30 % — чаще ошибка в объявлении, такие в ленту не берём.", "Каждый вариант стоит в ленте один раз."],
    cards: [...chosen.values()].map(({ object, listings }) => ({
      object, source: listings[0].source, url: listings[0].url,
      ask: [object.vat === "extra" ? "сколько НДС добавится к цене" : null, "есть ли титул", object.year_built ? null : "год постройки", object.valuation.diff_pct <= -20 ? "почему так дёшево" : null].filter(Boolean),
    })),
    cities,
  };

  const areas = AREAS.map((a) => {
    const items = live.map((c) => c.object).filter((o) => o.area_id === a.id);
    const by = (c) => items.filter((o) => o.condition === c).length;
    const known = items.filter((o) => o.condition).length;
    const components = QUALITY.map(([code, label, unit, weight]) => {
      const score = a.center ? Math.round(between(20, 98)) : null;
      return { code, label, value: score == null ? null : unit === "count" ? Math.round(score * 0.6) : Math.round((101 - score) * 38), unit, score, weight, note: code === "motorway_noise" ? "Чем дальше от трассы, тем лучше." : null };
    });
    return {
      id: a.id, district: a.district, name: a.name, zone: a.zone, center: a.center,
      construction: { n: items.length, known, new: by("new"), under_construction: by("under_construction"), off_plan: by("off_plan"), resale: by("resale"), share_new_build: known >= MIN_SAMPLE ? +((known - by("resale")) / known).toFixed(3) : null, status: known >= MIN_SAMPLE ? "ok" : "insufficient" },
      quality: { score: a.center ? Math.round(components.reduce((s, c) => s + c.score * c.weight, 0) / components.reduce((s, c) => s + c.weight, 0)) : null, coverage: a.center ? 1 : 0, components },
    };
  });

  const series = ["paphos", "limassol"].flatMap((district) => ["apartment", "house"].map((kind) => ({
    district, kind, status: "insufficient", need_days: 90, have_days: 38,
    points: Array.from({ length: 6 }, (_, i) => ({ day: day(start + i * 7.4 * DAY), n: 40 + i * 3, median_ppm2: Math.round((district === "paphos" ? 2650 : 3650) * (1 + i * 0.004 + normal() * 0.006)), matched_index: +(100 + i * 0.2).toFixed(1), mix_effect_pct: +(normal() * 0.8).toFixed(1) })),
  })));
  const official = {
    series: [{
      id: "test-index", title: "Тестовый ряд, не официальные данные", publisher: "Генератор тестового набора", url: "https://example.com/official", period: "2023–2026", published: null, retrieved: day(now.getTime()),
      licence: "Придуманные числа", limits: "Ряд нужен только для проверки графика.", unit: "2023 = 100",
      points: Array.from({ length: 14 }, (_, i) => ["paphos", "limassol"].map((district, j) => ({ period: `${2023 + Math.floor(i / 4)}-Q${(i % 4) + 1}`, district, value: +(100 + i * (j ? 1.6 : 1.1) + normal()).toFixed(1) }))).flat(),
    }],
  };
  const method = {
    version: "test-1",
    notes: [
      { title: "Тестовая методика", text: "Этот текст относится к тестовому набору. На настоящем сайте здесь правила оценки." },
      { title: "Малая выборка", text: `Если объектов меньше ${MIN_SAMPLE}, вместо числа стоит «мало данных».` },
    ],
    model_check: [[null, null, 180, 8.4, 17.9, 0.21], ["paphos", null, 98, 7.9, 16.2, 0.18], ["limassol", null, 82, 9.1, 19.4, 0.25]].map(([district, kind, n, median_ape, p80_ape, refused_share]) => ({ district, kind, n, median_ape, p80_ape, refused_share })),
  };
  const coverage = (items) => Object.fromEntries(["price_eur", "area_id", "geo", "bedrooms", "covered_m2", "year_built", "condition", "vat"].map((f) => [f, items.length ? +(items.filter((o) => o[f] != null).length / items.length).toFixed(2) : 0]));
  const sources = {
    sources: [
      ...SOURCES.map(([id, name, kind], i) => {
        const items = live.map((c) => c.object).filter((o) => o.sources.includes(id));
        return { id, name, kind, homepage: `https://example.com/${id}`, status: "connected", policy: "Придуманный источник для проверки сайта.", checked_on: day(now.getTime()), health: ["ok", "ok", "partial", "failed"][i], last_ok_at: iso(dataAt.getTime() - (i === 3 ? 2 * DAY : 0)), problem: [null, null, "Часть страниц не открылась, повторим при следующем обходе.", "Источник не отвечает второй день."][i], active: items.length, coverage: coverage(items) };
      }),
      { id: "test_closed", name: "Тестовый закрытый портал", kind: "portal", homepage: "https://example.com/closed", status: "closed", policy: "Условия запрещают автоматический сбор.", checked_on: day(now.getTime()), health: null, last_ok_at: null, problem: null, active: 0, coverage: {} },
      { id: "test_manual", name: "Тестовый портал с рассылкой", kind: "portal", homepage: "https://example.com/manual", status: "manual", policy: "Нужно включить письма по сохранённому поиску.", checked_on: day(now.getTime()), health: null, last_ok_at: null, problem: null, active: 0, coverage: {} },
    ],
    activity: Array.from({ length: 30 }, (_, i) => {
      const d = day(dataAt.getTime() - (29 - i) * DAY);
      const of = (kind) => cards.flatMap((c) => c.events.filter((e) => e.kind === kind && e.at.startsWith(d) && !(kind === "new" && c.object.listed_at == null))).length;
      return { day: d, new: of("new"), price_down: of("price_down"), price_up: of("price_up"), removed: of("removed"), returned: 0 };
    }),
  };
  return {
    manifest: { contract: 1, revision: 7, vat: VAT, synthetic: true, generated_at: iso(now.getTime()), data_at: iso(dataAt.getTime()), stale_after_hours: 36, geo_source: "OpenStreetMap contributors, ODbL 1.0" },
    objects: { objects: live.map((c) => c.object), aliases: { 900001: live[0].object.id } },
    areas: { areas, quality_weights: Object.fromEntries(QUALITY.map(([code, , , w]) => [code, w])) },
    market: { rows, change: { day: day(dataAt.getTime() - 3 * DAY), text: "Три дня назад добавилось тестовое агентство, поэтому медиана стала выше. Цены при этом не росли." } }, heat: { grid, price_eur: [120_000, 700_000], layers }, feed, trends: { series }, official, method, sources,
    cards: cards.map(({ object, listings, maybe_same, prices, events, facts, valuation, places }) => ({ object, reduced: eased(object), listings, maybe_same, prices, events, facts, valuation, places })),
  };
}

export function writeExport(dir, { cards, ...files }) {
  rmSync(join(dir, "objects"), { recursive: true, force: true });
  mkdirSync(join(dir, "objects"), { recursive: true });
  for (const [name, value] of Object.entries(files)) writeFileSync(join(dir, `${name}.json`), JSON.stringify(value));
  for (const card of cards) writeFileSync(join(dir, "objects", `${card.object.id}.json`), JSON.stringify(card));
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const args = process.argv.slice(2);
  const at = args.indexOf("--count");
  const count = at >= 0 ? +args[at + 1] : 420;
  const dir = args[0] && !args[0].startsWith("--") ? args[0] : new URL("../.synthetic", import.meta.url).pathname;
  const data = synthetic({ count, stale: args.includes("--stale") });
  writeExport(dir, data);
  console.log(`Тестовый набор: ${data.objects.objects.length} объектов в ${dir}`);
}
