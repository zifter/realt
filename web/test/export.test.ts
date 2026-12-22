import { execFileSync, spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { gunzipSync } from "node:zlib";
import { afterAll, beforeEach, describe, expect, it } from "vitest";
// @ts-expect-error: инструменты сборки написаны на простом JavaScript
import { synthetic, writeExport } from "../tools/synthetic.mjs";
// @ts-expect-error: то же
import { unpackTiles } from "../tools/tiles.mjs";
// @ts-expect-error: то же
import { validateExport } from "../tools/validate.mjs";

const web = new URL("..", import.meta.url).pathname;
const dir = mkdtempSync(join(tmpdir(), "realt-export-"));
const good = synthetic({ count: 30 });
const read = (name: string) => JSON.parse(readFileSync(join(dir, name), "utf8"));
const change = (name: string, edit: (value: any) => void) => {
  const value = read(name);
  edit(value);
  writeFileSync(join(dir, name), JSON.stringify(value));
};
const errors = (options = { allowSynthetic: true }): string[] => validateExport(dir, options).errors;

beforeEach(() => writeExport(dir, good));
afterAll(() => rmSync(dir, { recursive: true, force: true }));

describe("проверка выгрузки", () => {
  it("целый набор проходит", () => expect(errors()).toEqual([]));

  it("тестовый набор без явного разрешения не публикуется", () => {
    expect(errors({ allowSynthetic: false })).toEqual([expect.stringContaining("тестовый набор")]);
  });

  it("сборка отказывается от тестового набора и не трогает прежний сайт", () => {
    const run = spawnSync("node", [join(web, "tools/build-site.mjs"), dir, "--out", join(dir, "site")], { encoding: "utf8" });
    expect(run.status).toBe(1);
    expect(run.stderr).toContain("сайт не тронут");
    expect(existsSync(join(dir, "site"))).toBe(false);
  });

  it("разрешённый тестовый набор нельзя собрать в каталог публикации", () => {
    const run = spawnSync("node", [join(web, "tools/build-site.mjs"), dir, "--allow-synthetic", "--out", "dist"], { encoding: "utf8" });
    expect(run.status).not.toBe(0);
    expect(run.stderr).toContain("нельзя собирать в dist");
  });

  it("лишнее поле не проходит: контракт закрыт", () => {
    change("objects.json", (v) => { v.objects[0].seller = "кто-то"; });
    expect(errors()[0]).toContain("seller");
  });

  it.each([
    ["почта", "пишите на someone@example.com"],
    ["кипрский мобильный", "звоните 99 123456"],
    ["международный номер", "тел. +357 99 123 456"],
  ])("личные данные в тексте: %s", (_, text) => {
    const id = read("objects.json").objects[0].id;
    change(`objects/${id}.json`, (v) => { v.valuation.reasons = [text]; });
    const found = errors();
    expect(found).toHaveLength(1);
    expect(found[0]).toContain("похоже на телефон или почту");
    // Сам номер в отчёт не попадает: его читают в журнале сборки.
    expect(found[0]).not.toMatch(/\d{5}|someone/);
  });

  it.each(["https://example.com/ad?phone=1", "https://wa.me/1", "https://example.com/u/someone@example.com"])("личные данные в ссылке: %s", (url) => {
    const id = read("objects.json").objects[0].id;
    change(`objects/${id}.json`, (v) => { v.listings[0].url = url; });
    expect(errors()).toHaveLength(1);
  });

  it.each(["https://example.com/99123456", "https://example.com/seaside-hotel/2"])("обычная ссылка с номером объявления проходит: %s", (url) => {
    const id = read("objects.json").objects[0].id;
    change(`objects/${id}.json`, (v) => { v.listings[0].url = url; });
    expect(errors()).toEqual([]);
  });

  it("ловит разорванные связи", () => {
    const { objects } = read("objects.json");
    rmSync(join(dir, `objects/${objects[1].id}.json`));
    change("objects.json", (v) => { v.objects[0].area_id = "atlantis"; v.aliases = { 7: 123456789 }; });
    const text = errors().join("\n");
    expect(text).toContain(`objects/${objects[1].id}.json: файла нет`);
    expect(text).toContain("района atlantis нет");
    expect(text).toContain("ведёт в никуда");
  });

  it("битый и пропавший файл называет по имени", () => {
    writeFileSync(join(dir, "market.json"), "{");
    rmSync(join(dir, "areas.json"));
    expect(errors()).toEqual(expect.arrayContaining([expect.stringContaining("market.json: это не JSON"), expect.stringContaining("areas.json: файла нет")]));
  });
});

describe("подложка", () => {
  it("распаковывается в плитки, на мелком масштабе есть суша и вода", () => {
    const target = join(dir, "tiles");
    expect(unpackTiles(target)).toBeGreaterThan(2000);
    const [x] = readdirSync(join(target, "8"));
    const [file] = readdirSync(join(target, "8", x!));
    const layers = gunzipSync(readFileSync(join(target, "8", x!, file!))).toString("latin1");
    for (const name of ["earth", "water", "places"]) expect(layers).toContain(name);
  });
});

describe("типы", () => {
  it("совпадают со схемой контракта", () => {
    expect(() => execFileSync("node", [join(web, "tools/types.mjs"), "--check"])).not.toThrow();
  });
});
