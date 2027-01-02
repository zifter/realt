// Типы TypeScript из схем контракта: node tools/types.mjs [--check]
import { readFileSync, writeFileSync } from "node:fs";
import { compile } from "json-schema-to-typescript";

const FILES = [
  { schema: "export.schema.json", name: "Export", target: "contract.ts", maxItems: 2 },
  { schema: "plans.schema.json", name: "Plans", target: "plans-contract.ts", maxItems: 2 },
];
const check = process.argv.includes("--check");
for (const { schema, name, target, maxItems } of FILES) {
  const source = JSON.parse(readFileSync(new URL(`../../contracts/${schema}`, import.meta.url), "utf8"));
  const path = new URL(`../src/${target}`, import.meta.url);
  const text = await compile(source, name, {
    additionalProperties: false,
    bannerComment: `// Сгенерировано из contracts/${schema} командой npm run types. Не править руками.`,
    maxItems,
  });
  if (!check) writeFileSync(path, text);
  else if (readFileSync(path, "utf8") !== text) {
    console.error(`src/${target} отстал от схемы: запустите npm run types`);
    process.exitCode = 1;
  }
}
