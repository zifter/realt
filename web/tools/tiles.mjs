// Раскладывает basemap/region.tiles в каталог tiles/<z>/<x>/<y>.mvt.gz
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";

export function unpackTiles(target) {
  const pack = readFileSync(new URL("../basemap/region.tiles", import.meta.url));
  const size = pack.readUInt32LE(0);
  const head = JSON.parse(pack.subarray(4, 4 + size).toString("utf8"));
  const body = pack.subarray(4 + size);
  for (const [key, [offset, length]] of Object.entries(head.tiles)) {
    const file = join(target, `${key}.mvt.gz`);
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, body.subarray(offset, offset + length));
  }
  return Object.keys(head.tiles).length;
}

if (import.meta.url === `file://${process.argv[1]}`) console.log(unpackTiles(process.argv[2]), "плиток");
