// Проверка выгрузки: схема, связи между файлами, личные данные.
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import Ajv from "ajv/dist/2020.js";

const FILES = ["manifest", "objects", "areas", "market", "heat", "feed", "trends", "official", "method", "sources"];
const SINCE = { heat: 2, feed: 3 }; // файл появился в этом дополнении контракта, в прежней выгрузке его может не быть
const EMAIL = /[\w.+-]+@[\w-]+\.[a-z]{2,}/i;
// Кипрские и международные номера. Адреса страниц проверяем отдельно: в них встречаются длинные номера объявлений.
const PHONE = /(?:\+|\b00)\d[\d\s().-]{7,}\d|\b(?:357[\s-]?)?(?:9[4-9]|2[2-6])[\s-]?\d{3}[\s-]?\d{3}\b/;
const URL_PII = /[\w.+-]+@[\w-]+\.[a-z]{2,}|[?&](?:tel|phone|mobile|whatsapp|email)=|\bwa\.me\/|\/tel:/i;

let compiled;
function validators() {
  if (compiled) return compiled;
  const schema = JSON.parse(readFileSync(new URL("../../contracts/export.schema.json", import.meta.url), "utf8"));
  const ajv = new Ajv({ allErrors: false, allowUnionTypes: true });
  ajv.addSchema(schema, "export");
  compiled = Object.fromEntries(
    [...FILES, "object"].map((name) => [name, ajv.getSchema(`export#/properties/${name}`)]),
  );
  return compiled;
}

function* strings(value, path = "") {
  if (typeof value === "string") yield [path, value];
  else if (value && typeof value === "object") for (const [k, v] of Object.entries(value)) yield* strings(v, `${path}/${k}`);
}

function personal(name, data) {
  const found = [];
  for (const [path, text] of strings(data)) {
    const hit = text.startsWith("https://") ? URL_PII.test(text) : EMAIL.test(text) || PHONE.test(text);
    // Сам фрагмент не печатаем: отчёт может попасть в журнал.
    if (hit) found.push(`${name}${path}: похоже на телефон или почту`);
  }
  return found;
}

/** Возвращает { errors, data }. Пустой errors означает, что выгрузку можно публиковать. */
export function validateExport(dir, { allowSynthetic = false } = {}) {
  const errors = [];
  const data = {};
  const read = (name, path) => {
    if (!existsSync(path)) return void errors.push(`${name}: файла нет`);
    try {
      return JSON.parse(readFileSync(path, "utf8"));
    } catch {
      return void errors.push(`${name}: это не JSON`);
    }
  };
  const check = (kind, name, value) => {
    const validate = validators()[kind];
    if (!validate(value)) {
      const e = validate.errors[0];
      const extra = e.params?.additionalProperty ? ` «${e.params.additionalProperty}»` : "";
      errors.push(`${name}${e.instancePath}: ${e.message}${extra}`);
      return false;
    }
    errors.push(...personal(name, value));
    return true;
  };

  for (const name of FILES) {
    if (SINCE[name] > (data.manifest?.revision ?? 0) && !existsSync(join(dir, `${name}.json`))) continue;
    const value = read(`${name}.json`, join(dir, `${name}.json`));
    if (value !== undefined && check(name, `${name}.json`, value)) data[name] = value;
  }
  if (data.manifest?.synthetic && !allowSynthetic)
    errors.push("manifest.json: это тестовый набор (synthetic = true), публиковать его нельзя");
  if (errors.length) return { errors, data };

  const areas = new Set(data.areas.areas.map((a) => a.id));
  const sources = new Set(data.sources.sources.map((s) => s.id));
  const ids = new Set();
  const cards = [];
  const known = (name, object) => {
    if (object.area_id && !areas.has(object.area_id)) errors.push(`${name}: района ${object.area_id} нет в areas.json`);
    for (const s of object.sources) if (!sources.has(s)) errors.push(`${name}: источника ${s} нет в sources.json`);
  };
  for (const object of data.objects.objects) {
    if (ids.has(object.id)) errors.push(`objects.json: номер ${object.id} повторяется`);
    ids.add(object.id);
    if (object.status === "removed") errors.push(`objects.json: объект ${object.id} снят, ему здесь не место`);
    known(`объект ${object.id}`, object);
  }
  const folder = join(dir, "objects");
  const present = new Set(existsSync(folder) ? readdirSync(folder).filter((f) => /^\d+\.json$/.test(f)).map((f) => parseInt(f)) : []);
  for (const id of ids) if (!present.has(id)) errors.push(`objects/${id}.json: файла нет`);
  for (const id of present) {
    const name = `objects/${id}.json`;
    const card = read(name, join(folder, `${id}.json`));
    if (card === undefined || !check("object", name, card)) continue;
    if (card.object.id !== id) errors.push(`${name}: внутри номер ${card.object.id}`);
    if (!ids.has(id) && card.object.status !== "removed") errors.push(`${name}: объект живой, но его нет в objects.json`);
    known(name, card.object);
    for (const l of card.listings) if (!sources.has(l.source)) errors.push(`${name}: источника ${l.source} нет в sources.json`);
    cards.push(card);
    if (errors.length > 50) break;
  }
  for (const [old, id] of Object.entries(data.objects.aliases)) if (!present.has(id)) errors.push(`objects.json: замена ${old} → ${id} ведёт в никуда`);
  for (const row of data.market.rows) if (row.area_id && !areas.has(row.area_id)) errors.push(`market.json: района ${row.area_id} нет в areas.json`);
  for (const { kind, areas: rows } of data.heat?.layers ?? []) for (const row of rows) if (!areas.has(row.area_id)) errors.push(`heat.json, ${kind}: района ${row.area_id} нет в areas.json`);
  const picks = new Map((data.feed?.cards ?? []).map((card) => [card.object.id, card]));
  for (const { object, source } of picks.values()) {
    if (!ids.has(object.id)) errors.push(`feed.json: объекта ${object.id} нет в objects.json`);
    if (object.status !== "active") errors.push(`feed.json: объект ${object.id} не продаётся`);
    if (!sources.has(source)) errors.push(`feed.json: источника ${source} нет в sources.json`);
  }
  for (const { district, slices } of data.feed?.cities ?? [])
    for (const { kind, beds, groups } of slices) {
      const name = `feed.json, ${district}, ${kind ?? "всё"}, спален ${beds ?? "любое число"}`;
      const items = groups.flatMap((g) => g.items);
      if (new Set(items.map((i) => i.id)).size !== items.length) errors.push(`${name}: объект повторяется`);
      for (const { id } of items) {
        const o = picks.get(id)?.object;
        if (!o) errors.push(`${name}: объекта ${id} нет в cards`);
        else if (o.district !== district || (kind && o.kind !== kind) || (beds && Math.min(Math.max(o.bedrooms ?? 0, 1), 4) !== beds)) errors.push(`${name}: объекту ${id} здесь не место`);
      }
    }
  data.cards = cards;
  return { errors, data };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const dir = process.argv[2];
  if (!dir) throw new Error("node tools/validate.mjs <каталог выгрузки> [--allow-synthetic]");
  const { errors, data } = validateExport(dir, { allowSynthetic: process.argv.includes("--allow-synthetic") });
  if (errors.length) {
    console.error(errors.slice(0, 50).join("\n"));
    process.exit(1);
  }
  console.log(`Выгрузка годится: объектов ${data.objects.objects.length}, карточек ${data.cards.length}, районов ${data.areas.areas.length}`);
}
