// Типы TypeScript из схемы контракта: node tools/types.mjs [--check]
import { readFileSync, writeFileSync } from "node:fs";
import { compile } from "json-schema-to-typescript";

const schema = JSON.parse(readFileSync(new URL("../../contracts/export.schema.json", import.meta.url), "utf8"));
const target = new URL("../src/contract.ts", import.meta.url);
const text = await compile(schema, "Export", {
  additionalProperties: false,
  bannerComment: "// Сгенерировано из contracts/export.schema.json командой npm run types. Не править руками.",
  maxItems: 2,
});
if (process.argv.includes("--check")) {
  if (readFileSync(target, "utf8") !== text) {
    console.error("src/contract.ts отстал от схемы: запустите npm run types");
    process.exit(1);
  }
} else writeFileSync(target, text);
