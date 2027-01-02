// Планы развития: чтение и проверка web/plans/plans.json. Отдельно от выгрузки — файл ведут руками и меняют раз в несколько месяцев.
import { readFileSync } from "node:fs";
import Ajv from "ajv/dist/2020.js";

const json = (path) => JSON.parse(readFileSync(new URL(path, import.meta.url), "utf8"));
/** Юг, запад, север, восток: за этими границами на карте нет плиток. */
const REGION = [34.54, 32.24, 35.19, 33.42];

const points = ({ type, coordinates }) => (type === "Point" ? [coordinates] : type === "LineString" ? coordinates : coordinates.flat());
const realDay = (day) => { const t = Date.parse(`${day}T00:00:00Z`); return Number.isFinite(t) && new Date(t).toISOString().startsWith(day); };

/** Возвращает список ошибок. Пустой — файл можно публиковать. */
export function checkPlans(plans, { areas = json("../../src/realt/data/areas.json").areas.map((a) => a.id), today = new Date().toISOString().slice(0, 10) } = {}) {
  const ajv = new Ajv({ allErrors: true, allowUnionTypes: true });
  const valid = ajv.compile(json("../../contracts/plans.schema.json"));
  if (!valid(plans)) return valid.errors.slice(0, 20).map((e) => `${e.instancePath || "/"}: ${e.message}${e.params?.additionalProperty ? ` «${e.params.additionalProperty}»` : ""}`);
  const errors = [];
  const known = new Set(areas);
  const sources = new Set(plans.sources.map((s) => s.id));
  const projects = new Set(plans.projects.map((p) => p.id));
  const things = [...plans.projects, ...plans.growth, ...plans.limits];
  const used = new Set();
  const day = (where, value) => {
    if (!realDay(value)) errors.push(`${where}: нет такой даты ${value}`);
    else if (value > today) errors.push(`${where}: дата ${value} ещё не наступила`);
  };
  const cite = (where, ids) => ids.forEach((id) => (sources.has(id) ? used.add(id) : errors.push(`${where}: нет источника «${id}»`)));

  const seen = new Set();
  for (const { id } of [...things, ...plans.sources.map((s) => ({ id: `источник ${s.id}` }))]) {
    if (seen.has(id)) errors.push(`${id}: повторяется`);
    seen.add(id);
  }
  day("updated", plans.updated);
  for (const s of plans.sources) if (s.date?.length === 10) day(s.id, s.date);
  for (const t of things) {
    if (t.as_of) {
      day(t.id, t.as_of);
      if (t.as_of > plans.updated) errors.push(`${t.id}: сведения новее всего файла, обновите updated`);
    }
    cite(t.id, t.sources);
    for (const a of t.areas) if (!known.has(a)) errors.push(`${t.id}: нет района «${a}»`);
    const all = points(t.geometry);
    const { type, coordinates } = t.geometry;
    for (const p of all) if (p.length !== 2 || !(p[0] >= REGION[1] && p[0] <= REGION[3] && p[1] >= REGION[0] && p[1] <= REGION[2])) { errors.push(`${t.id}: точка ${p} вне карты; порядок — долгота, широта`); break; }
    if (type === "LineString" && coordinates.length < 2) errors.push(`${t.id}: в линии меньше двух точек`);
    if (type === "MultiLineString" && coordinates.some((line) => line.length < 2)) errors.push(`${t.id}: в линии меньше двух точек`);
    if (type === "Polygon" && coordinates.some((ring) => ring.length < 4 || String(ring[0]) !== String(ring.at(-1)))) errors.push(`${t.id}: контур не замкнут`);
  }
  for (const g of plans.growth) {
    for (const id of g.projects) if (!projects.has(id)) errors.push(`${g.id}: нет проекта «${id}»`);
    if (g.geometry.type !== "Polygon") errors.push(`${g.id}: району роста нужен контур`);
  }
  const texts = [...plans.overview.lead, ...plans.overview.gaps, ...plans.overview.regions.flatMap((r) => r.paragraphs)];
  for (const t of texts) cite("обзор", t.sources);
  // Факт без источника в обзоре не проходит: либо ссылка, либо пометка «наш вывод».
  for (const t of texts) if (!t.ours && !t.sources.length && !plans.overview.gaps.includes(t)) errors.push(`обзор: нет источника у «${t.text.slice(0, 50)}…»`);
  for (const id of sources) if (!used.has(id)) errors.push(`источник ${id}: на него никто не ссылается`);
  return errors;
}

export function readPlans() {
  const plans = json("../plans/plans.json");
  const errors = checkPlans(plans);
  if (errors.length) throw new Error(`web/plans/plans.json не прошёл проверку:\n${errors.join("\n")}`);
  return plans;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const plans = readPlans();
  console.log(`Планы в порядке: проектов ${plans.projects.length}, районов роста ${plans.growth.length}, ограничений ${plans.limits.length}, источников ${plans.sources.length}`);
}
