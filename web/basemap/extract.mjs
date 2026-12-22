// Вырезает подложку Пафос — Лимассол из ежедневной сборки Protomaps и оставляет в ней только то, что рисует карта.
// Нужна раз в несколько месяцев: node basemap/extract.mjs 20261220
import { writeFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { PbfReader, PbfWriter } from "pbf";
import { PMTiles } from "pmtiles";

const BOUNDS = [32.24, 34.54, 33.42, 35.19]; // запад, юг, восток, север
const MIN_ZOOM = 6;
const MAX_ZOOM = 14;
const ALL = () => true;
const LANDUSE = new Set(
  "residential industrial commercial park golf_course beach sand wood forest military school hospital university cemetery aerodrome zoo recreation_ground".split(" "),
);
// Слой → какие объекты оставить и какие свойства сохранить.
const KEEP = {
  earth: [(p) => p.kind !== "cliff", ["kind"]],
  water: [(p) => !["stream", "canal", "swimming_pool"].includes(p.kind), ["kind"]],
  landuse: [(p) => LANDUSE.has(p.kind), ["kind"]],
  roads: [
    (p) => ["highway", "major_road"].includes(p.kind) || (p.kind === "minor_road" && p.kind_detail !== "service") || p.kind_detail === "pedestrian",
    ["kind", "name", "name:ru", "name:en"],
  ],
  buildings: [ALL, []],
  places: [(p) => p.kind !== "macrohood", ["kind", "kind_detail", "name", "name:ru", "name:en", "population_rank"]],
};

function readValue(pbf) {
  let value = null;
  pbf.readFields((tag) => {
    if (tag === 1) value = pbf.readString();
    else if (tag === 2) value = pbf.readFloat();
    else if (tag === 3) value = pbf.readDouble();
    else if (tag === 4 || tag === 5) value = pbf.readVarint(true);
    else if (tag === 6) value = pbf.readSVarint();
    else if (tag === 7) value = pbf.readBoolean();
  }, null, pbf.readVarint() + pbf.pos);
  return value;
}

function readLayer(pbf, end) {
  const layer = { name: "", extent: 4096, keys: [], values: [], features: [] };
  pbf.readFields((tag) => {
    if (tag === 1) layer.name = pbf.readString();
    else if (tag === 2) {
      const f = { type: 0, tags: [], geometry: null };
      pbf.readFields((t) => {
        if (t === 2) pbf.readPackedVarint(f.tags);
        else if (t === 3) f.type = pbf.readVarint();
        else if (t === 4) f.geometry = pbf.readBytes();
      }, null, pbf.readVarint() + pbf.pos);
      layer.features.push(f);
    } else if (tag === 3) layer.keys.push(pbf.readString());
    else if (tag === 4) layer.values.push(readValue(pbf));
    else if (tag === 5) layer.extent = pbf.readVarint();
  }, null, end);
  return layer;
}

/** Плитка без лишних слоёв, объектов и переводов. Геометрия переносится байт в байт. */
export function slim(buffer) {
  const pbf = new PbfReader(buffer);
  const out = new PbfWriter();
  pbf.readFields((tag) => {
    if (tag !== 3) return;
    const layer = readLayer(pbf, pbf.readVarint() + pbf.pos);
    const [accept, fields] = KEEP[layer.name] ?? [];
    if (!accept) return;
    const keys = new Map();
    const values = new Map();
    const index = (map, item) => (map.has(item) ? map.get(item) : (map.set(item, map.size), map.size - 1));
    const features = [];
    for (const f of layer.features) {
      const props = {};
      for (let i = 0; i < f.tags.length; i += 2) props[layer.keys[f.tags[i]]] = layer.values[f.tags[i + 1]];
      if (!accept(props)) continue;
      const tags = fields.filter((k) => props[k] != null).flatMap((k) => [index(keys, k), index(values, props[k])]);
      features.push({ ...f, tags });
    }
    if (!features.length) return;
    out.writeMessage(3, (_, w) => {
      w.writeVarintField(15, 2);
      w.writeStringField(1, layer.name);
      for (const f of features)
        w.writeMessage(2, (_f, fw) => {
          if (f.tags.length) fw.writePackedVarint(2, f.tags);
          fw.writeVarintField(3, f.type);
          fw.writeBytesField(4, f.geometry);
        }, null);
      for (const key of keys.keys()) w.writeStringField(3, key);
      for (const value of values.keys())
        w.writeMessage(4, (_v, vw) => (typeof value === "string" ? vw.writeStringField(1, value) : vw.writeSVarintField(6, value)), null);
      w.writeVarintField(5, layer.extent);
    }, null);
  });
  return Buffer.from(out.finish());
}

const column = (lng, z) => Math.floor(((lng + 180) / 360) * 2 ** z);
const row = (lat, z) => {
  const s = Math.sin((lat * Math.PI) / 180);
  return Math.floor((0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * 2 ** z);
};

async function main(build) {
  if (!/^\d{8}$/.test(build ?? "")) throw new Error("укажите дату сборки Protomaps, например 20261220");
  const [west, south, east, north] = BOUNDS;
  const source = new PMTiles(`https://build.protomaps.com/${build}.pmtiles`);
  const jobs = [];
  for (let z = MIN_ZOOM; z <= MAX_ZOOM; z++)
    for (let x = column(west, z); x <= column(east, z); x++)
      for (let y = row(north, z); y <= row(south, z); y++) jobs.push([z, x, y]);

  const tiles = {};
  let done = 0;
  const worker = async () => {
    for (let job; (job = jobs.shift()); ) {
      const tile = await source.getZxy(...job);
      const body = tile && slim(new Uint8Array(tile.data));
      if (body?.length) tiles[job.join("/")] = gzipSync(body, { level: 9 });
      if (++done % 500 === 0) console.log(done, "плиток");
    }
  };
  await Promise.all([worker(), worker(), worker(), worker()]);

  // Одинаковые плитки (море) хранятся один раз. Формат: длина оглавления, оглавление, тела.
  const index = {};
  const offsets = new Map();
  const bodies = [];
  let offset = 0;
  for (const key of Object.keys(tiles).sort()) {
    const id = tiles[key].toString("base64");
    if (!offsets.has(id)) {
      offsets.set(id, offset);
      bodies.push(tiles[key]);
      offset += tiles[key].length;
    }
    index[key] = [offsets.get(id), tiles[key].length];
  }
  const head = Buffer.from(JSON.stringify({ build, bounds: BOUNDS, minZoom: MIN_ZOOM, maxZoom: MAX_ZOOM, tiles: index }));
  const size = Buffer.alloc(4);
  size.writeUInt32LE(head.length);
  writeFileSync(new URL("region.tiles", import.meta.url), Buffer.concat([size, head, ...bodies]));
  console.log(Object.keys(index).length, "плиток,", bodies.length, "разных,", Math.round(offset / 1024), "КБ");
}

if (import.meta.url === `file://${process.argv[1]}`) await main(process.argv[2]);
