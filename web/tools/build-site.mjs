// Сборка сайта из выгрузки: node tools/build-site.mjs <каталог выгрузки> [--out dist] [--allow-synthetic]
import { existsSync, mkdirSync, readdirSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "vite";
import { readPlans } from "./plans.mjs";
import { unpackTiles } from "./tiles.mjs";
import { validateExport } from "./validate.mjs";

const web = fileURLToPath(new URL("..", import.meta.url));
const args = process.argv.slice(2);
const flag = (name) => args.includes(name);
const option = (name, fallback) => (args.includes(name) ? args[args.indexOf(name) + 1] : fallback);
const source = args[0];
if (!source || source.startsWith("--")) throw new Error("укажите каталог выгрузки");
const allowSynthetic = flag("--allow-synthetic");
const out = resolve(web, option("--out", allowSynthetic ? "dist-test" : "dist"));
if (allowSynthetic && out === join(web, "dist")) throw new Error("тестовый набор нельзя собирать в dist: это каталог для публикации");
// У Cloudflare на бесплатном тарифе не больше 20 000 файлов в версии сайта.
const FILE_LIMIT = 19_500;

const { errors, data } = validateExport(resolve(source), { allowSynthetic });
if (errors.length) {
  console.error(`Выгрузка не прошла проверку, сайт не тронут:\n${errors.slice(0, 50).join("\n")}`);
  process.exit(1);
}

// Ошибка в планах останавливает сборку до того, как тронут готовый сайт.
const plans = readPlans();

const draft = `${out}.next`;
rmSync(draft, { recursive: true, force: true });
await build({ root: web, configFile: join(web, "vite.config.ts"), logLevel: "warn", build: { outDir: draft, emptyOutDir: true } });

const tiles = unpackTiles(join(draft, "tiles"));
const { cards, ...files } = data;
mkdirSync(join(draft, "data/objects"), { recursive: true });
for (const [name, value] of Object.entries(files)) writeFileSync(join(draft, "data", `${name}.json`), JSON.stringify(value));
writeFileSync(join(draft, "data/plans.json"), JSON.stringify(plans));
for (const card of cards) writeFileSync(join(draft, "data/objects", `${card.object.id}.json`), JSON.stringify(card));

writeFileSync(join(draft, "_headers"), `/*
  X-Robots-Tag: noindex
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin
  Permissions-Policy: geolocation=(), camera=(), microphone=()
  Content-Security-Policy: default-src 'none'; script-src 'self'; worker-src 'self' blob:; style-src 'self'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'
/assets/*
  Cache-Control: public, max-age=31536000, immutable
/tiles/*
  Cache-Control: public, max-age=2592000
/data/*
  Cache-Control: public, max-age=0, must-revalidate
`);

const total = readdirSync(draft, { recursive: true, withFileTypes: true }).filter((e) => e.isFile()).length;
if (total > FILE_LIMIT) {
  console.error(`Файлов ${total}, а хостинг принимает не больше 20 000. Сайт не тронут.`);
  process.exit(1);
}

// Прежняя версия остаётся на месте до последнего шага.
const old = `${out}.old`;
rmSync(old, { recursive: true, force: true });
if (existsSync(out)) renameSync(out, old);
renameSync(draft, out);
rmSync(old, { recursive: true, force: true });
console.log(`Готово: ${out}. Объектов ${files.objects.objects.length}, карточек ${cards.length}, плиток ${tiles}, всего файлов ${total}`);
