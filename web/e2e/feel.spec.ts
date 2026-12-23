import type { Page } from "@playwright/test";
import { data, expect, isPhone, test } from "./base";

const { objects } = data.objects;
const area = data.areas.areas.find((a) => objects.filter((o) => o.area_id === a.id).length > 8)!;

/** Файлы приходят по одному, список объектов — последним: так бывает на телефоне с плохой связью. */
async function slowly(page: Page) {
  const order = ["sources", "areas", "heat", "market", "manifest", "objects"];
  await page.route("**/data/*.json", async (route) => {
    const at = order.findIndex((name) => route.request().url().endsWith(`/${name}.json`));
    await new Promise((done) => setTimeout(done, 150 * (at + 1)));
    if (order[at] !== "manifest") return route.continue();
    // Полосы «Тестовые данные» и «Данные устарели» на обычном сайте нет, и место под неё он не держит.
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), synthetic: false, data_at: new Date().toISOString() } });
  });
}

test("пока данные приходят по одному, страница не прыгает", async ({ page, browserName }) => {
  test.skip(browserName !== "chromium", "сдвиги меряет только Chromium");
  await page.addInitScript(() => {
    const seen = ((window as unknown as { shifts: string[] }).shifts = []) as string[];
    new PerformanceObserver((list) => {
      for (const e of list.getEntries() as (PerformanceEntry & { value: number; sources: { node: Element | null }[] })[])
        if (e.value > 0.01) seen.push(`${e.value.toFixed(3)} ${e.sources.map((s) => s.node?.className || s.node?.nodeName).join(", ")}`);
    }).observe({ type: "layout-shift", buffered: true });
  });
  await slowly(page);
  // «Рынка» здесь нет: заготовка рассчитана на восемь районов в рейтинге, а в тестовом наборе их меньше.
  for (const path of ["/", `/o/${objects[0]!.id}`, `/areas/${area.id}`, "/areas", "/?layer=prices", "/about"]) {
    await page.goto(path, { waitUntil: "networkidle" });
    await expect(page.locator(".skeleton")).toHaveCount(0);
    expect(await page.evaluate(() => (window as unknown as { shifts: string[] }).shifts), path).toEqual([]);
  }
});

test("пока объекты грузятся, сайт не говорит, что данных мало", async ({ page }) => {
  let release = () => {};
  const held = new Promise<void>((done) => { release = done; });
  await page.route("**/data/objects.json", async (route) => { await held; await route.continue(); });
  await page.goto(`/areas/${area.id}`);
  const mix = page.getByRole("region", { name: "Цены относительно похожих" });
  await expect(mix).toBeVisible();
  await expect(mix).not.toContainText("рано");
  await expect(page.getByRole("link", { name: "Показать объекты" })).toBeVisible();
  release();
  await expect(mix).toContainText("Оценка есть у");
});

test("первый фильтр не меняет высоту панели", async ({ page }) => {
  await page.goto("/");
  const height = () => page.locator(".filterbar").evaluate((e) => e.getBoundingClientRect().height);
  const before = await height();
  await page.locator(".filterbar").getByRole("button", { name: "Подешевели" }).click();
  await expect(page.getByRole("button", { name: "Сбросить" })).toBeVisible();
  expect(await height()).toBe(before);
});

test("под открытыми фильтрами страница стоит на месте", async ({ page, browserName }) => {
  test.skip(!isPhone(page) || browserName !== "chromium", "лист и прокрутка колесом есть только в телефонном Chromium");
  await page.goto("/");
  await expect(page.locator(".row").nth(5)).toBeAttached();
  await page.getByRole("button", { name: /^Фильтры/ }).click();
  const head = (await page.locator(".sheet-head").boundingBox())!;
  await page.mouse.move(head.x + 60, head.y + head.height / 2);
  await page.mouse.wheel(0, 400);
  await page.waitForTimeout(300);
  expect(await page.evaluate(() => scrollY)).toBe(0);
});

test("касание графика показывает значения, и они не исчезают вместе с пальцем", async ({ page }) => {
  test.skip(!isPhone(page), "касания есть только на телефоне");
  await page.goto("/market");
  const chart = page.locator(".chart svg[tabindex]").first();
  await chart.tap();
  await expect(page.locator(".tooltip")).toBeVisible();
  // В Safari график раньше нельзя было выбрать с клавиатуры.
  expect(await chart.evaluate((e) => (e as SVGElement).tabIndex)).toBe(0);
});

test("узкий диапазон похожих: суммы не налезают друг на друга", async ({ page }) => {
  const card = data.cards().find((c) => c.object.status === "active" && c.valuation.range_eur && c.valuation.expected_eur)!;
  const { expected_eur: mid } = card.valuation;
  const near = [Math.round(mid! * 0.99), Math.round(mid! * 1.01)] as [number, number];
  const file = `**/data/objects/${card.object.id}.json`;
  const answer = (range: [number, number]) => page.route(file, (route) => route.fulfill({ json: { ...card, valuation: { ...card.valuation, range_eur: range, range_full_eur: range, expected_full_eur: mid } } }));
  await answer(near);
  await page.goto(`/o/${card.object.id}`);
  const labels = page.locator(".worth-labels span");
  await expect(labels).toHaveCount(2);
  const [low, high] = await labels.evaluateAll((all) => all.map((e) => e.getBoundingClientRect().toJSON() as DOMRect));
  expect(low!.right).toBeLessThan(high!.left);
  await page.unroute(file);
  await answer([mid!, mid!]);
  await page.reload();
  await expect(labels).toHaveCount(1);
});
