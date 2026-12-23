import { readFileSync, readdirSync } from "node:fs";
import { test as base, expect, type Page } from "@playwright/test";
import type { AreasFile, FeedFile, HeatFile, ObjectFile, ObjectsFile } from "../src/contract";

const load = <T,>(name: string): T => JSON.parse(readFileSync(new URL(`../.synthetic/${name}`, import.meta.url), "utf8")) as T;
export const data = {
  get objects() { return load<ObjectsFile>("objects.json"); },
  get areas() { return load<AreasFile>("areas.json"); },
  get heat() { return load<HeatFile>("heat.json"); },
  get feed() { return load<FeedFile>("feed.json"); },
  cards: () => readdirSync(new URL("../.synthetic/objects/", import.meta.url)).map((f) => load<ObjectFile>(`objects/${f}`)),
};

/** Страница без карты: WebGL выключен, и сайт честно показывает, что карта не открылась. Любая ошибка в консоли валит проверку. */
export const test = base.extend<{ webgl: boolean; problems: string[] }>({
  webgl: [false, { option: true }],
  problems: [async ({ page, webgl }, use) => {
    const problems: string[] = [];
    page.on("pageerror", (e) => problems.push(String(e)));
    page.on("console", (m) => { if (m.type() === "error") problems.push(m.text()); });
    if (!webgl)
      await page.addInitScript(() => {
        const real = HTMLCanvasElement.prototype.getContext;
        HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, kind: string, ...rest: unknown[]) {
          return kind.startsWith("webgl") ? null : (real as (...a: unknown[]) => unknown).call(this, kind, ...rest);
        } as typeof real;
      });
    await use(problems);
    expect(problems, "ошибки в консоли").toEqual([]);
  }, { auto: true }],
});
export { expect };

/** Полная цена — главная: по ней сайт фильтрует и сортирует, пока человек не выбрал другую. */
export const full = (o: { price_eur: number | null; full_eur?: number | null }) => o.full_eur ?? o.price_eur;
export const inText = (value: number) => new RegExp(value.toLocaleString("ru-RU").replace(/\s/g, "\\s"));
export const isPhone = (page: Page) => page.viewportSize()!.width < 720;
export const count = async (page: Page) => Number((await page.locator(".list-count strong").innerText()).replace(/\D/g, ""));
/** Открывает фильтры: на широком экране это панель кнопки, на узком — общий лист. */
export async function openFilter(page: Page, name: RegExp): Promise<void> {
  if (page.viewportSize()!.width >= 1180) await page.locator(".filterbar-wide").getByRole("button", { name }).click();
  else await page.getByRole("button", { name: /^Фильтры/ }).click();
}
export async function closeFilter(page: Page): Promise<void> {
  if (page.viewportSize()!.width >= 1180) await page.keyboard.press("Escape");
  else await page.getByRole("button", { name: /^Показать .* объект/ }).click();
}
