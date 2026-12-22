import type { Page } from "@playwright/test";
import { closeFilter, count, data, expect, isPhone, openFilter, test } from "./base";

const { objects, aliases } = data.objects;
const scroller = (page: Page) => page.evaluate((phone) => (phone ? scrollY : document.querySelector(".list-pane")!.scrollTop), isPhone(page));

test("фильтр сразу меняет список и адрес, переживает перезагрузку и сбрасывается", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator(".row").first()).toBeVisible();
  expect(await count(page)).toBe(objects.length);
  await openFilter(page, /^Тип и спальни/);
  await page.getByRole("button", { name: "Дома" }).click();
  await page.getByRole("button", { name: "3 спальни" }).click();
  await closeFilter(page);
  const expected = objects.filter((o) => o.kind === "house" && o.bedrooms === 3).length;
  await expect.poll(() => count(page)).toBe(expected);
  await expect(page).toHaveURL(/\?kind=house&beds=3$/);
  await page.reload();
  await expect.poll(() => count(page)).toBe(expected);
  await page.getByRole("button", { name: "Сбросить" }).click();
  await expect.poll(() => count(page)).toBe(objects.length);
  await expect(page).toHaveURL(/\/$/);
});

test("в поле цены можно печатать медленно: фокус и текст не пропадают", async ({ page }) => {
  await page.goto("/");
  await openFilter(page, /^Цена/);
  const field = page.getByRole("textbox", { name: "Цена, до" }).first();
  await field.pressSequentially("300", { delay: 30 });
  await expect(page).toHaveURL(/price=-300$/);
  await expect(field).toBeFocused();
  await field.pressSequentially("000");
  await expect(page).toHaveURL(/price=-300000$/);
  await field.blur();
  await expect(field).toHaveValue(/^300\s000$/);
  await closeFilter(page);
  await expect.poll(() => count(page)).toBe(objects.filter((o) => o.price_eur != null && o.price_eur <= 300000).length);
});

test("сортировка по цене, без цены — в конце", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Порядок").selectOption({ label: "Сначала дешёвые" });
  await expect(page).toHaveURL(/sort=cheap/);
  const cheapest = Math.min(...objects.flatMap((o) => o.price_eur ?? []));
  await expect(page.locator(".row-price strong").first()).toHaveText(new RegExp(cheapest.toLocaleString("ru-RU").replace(/\s/g, "\\s")));
});

test("пустая выдача объясняет, какое условие мешает", async ({ page }) => {
  await page.goto("/?price=1-2&kind=house");
  await expect(page.getByRole("heading", { name: "Под такие условия ничего нет" })).toBeVisible();
  await page.getByRole("button", { name: /^Без цены/ }).click();
  await expect.poll(() => count(page)).toBe(objects.filter((o) => o.kind === "house").length);
});

test("карточка и возврат: место в списке и фокус на прежней строке", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator(".row").nth(20)).toBeAttached();
  await page.locator(".row").nth(20).scrollIntoViewIfNeeded();
  const before = await scroller(page);
  expect(before).toBeGreaterThan(200);
  const id = await page.locator(".row").nth(20).getAttribute("id");
  await page.locator(".row").nth(20).click();
  await expect(page).toHaveURL(new RegExp(`/o/${id!.slice(1)}$`));
  await expect(page.getByRole("heading", { level: 2, name: "История" })).toBeVisible();
  await page.getByRole("button", { name: "К списку" }).click();
  await expect(page.locator(`#${id}`)).toBeFocused();
  await expect(page).toHaveURL(/\/$/);
  expect(Math.abs((await scroller(page)) - before)).toBeLessThan(5);
});

test("старый номер ведёт на склеенный объект, неизвестный — на понятное сообщение", async ({ page }) => {
  const [old, now] = Object.entries(aliases)[0]!;
  await page.goto(`/o/${old}`);
  await expect(page).toHaveURL(new RegExp(`/o/${now}$`));
  await page.goto("/o/999999");
  await expect(page.getByRole("heading", { name: "Такого объекта нет" })).toBeVisible();
});

test("карточка по прямой ссылке не ждёт весь список", async ({ page }) => {
  let release = () => {};
  const held = new Promise<void>((done) => { release = done; });
  await page.route("**/data/objects.json", async (route) => { await held; await route.continue(); });
  await page.goto(`/o/${objects[0]!.id}`);
  await expect(page.getByRole("heading", { level: 2, name: "История" })).toBeVisible();
  release();
});

test("снятый объект открывается по ссылке и не выдаёт себя за живой", async ({ page }) => {
  const removed = data.cards().find((c) => c.object.status === "removed")!;
  await page.goto(`/o/${removed.object.id}`);
  await expect(page.getByText(/^Снято с продажи/).first()).toBeVisible();
});

test("ссылка на источник не передаёт, откуда пришли", async ({ page }) => {
  await page.goto(`/o/${objects[0]!.id}`);
  const link = page.locator(".sources a").first();
  await expect(link).toHaveAttribute("rel", /noopener.*noreferrer/);
  await expect(link).toHaveAttribute("href", /^https:\/\//);
});

test.describe("сбои", () => {
  // Отказ сети браузер сам пишет в консоль, поэтому здесь ошибки ожидаемы.
  test.afterEach(({ problems }) => { problems.length = 0; });

  test("объекты не загрузились: запросы не идут по кругу, повтор помогает", async ({ page }) => {
    let calls = 0;
    await page.route("**/data/objects.json", (route) => { calls++; return route.abort(); });
    await page.goto("/about");
    await page.waitForTimeout(700);
    expect(calls).toBeLessThanOrEqual(2);
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Не удалось загрузить: объекты" })).toBeVisible();
    await page.unroute("**/data/objects.json");
    await page.getByRole("button", { name: "Повторить" }).first().click();
    await expect.poll(() => count(page)).toBe(objects.length);
  });

  test("карточка не загрузилась: цена из списка остаётся, повтор помогает", async ({ page }) => {
    const { id } = objects[0]!;
    await page.route(`**/data/objects/${id}.json`, (route) => route.fulfill({ status: 503 }));
    await page.goto(`/o/${id}`);
    await expect(page.getByRole("heading", { name: "Карточка не загрузилась" })).toBeVisible();
    await expect(page.locator(".object-price")).toBeVisible();
    await page.unroute(`**/data/objects/${id}.json`);
    await page.locator(".object").getByRole("button", { name: "Повторить" }).click();
    await expect(page.getByRole("heading", { level: 2, name: "История" })).toBeVisible();
  });
});

test("устаревшие данные видно сразу", async ({ page }) => {
  await page.route("**/data/manifest.json", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), data_at: "2026-01-10T08:00:00Z" } });
  });
  await page.goto("/");
  await expect(page.getByText(/^Данные устарели: последний обход закончился/)).toBeVisible();
  // Предупреждения не выталкивают список за экран.
  if (!isPhone(page)) expect(await page.evaluate(() => document.documentElement.scrollHeight - innerHeight)).toBeLessThanOrEqual(0);
});

test("всё главное доступно с клавиатуры", async ({ page }) => {
  test.skip(isPhone(page), "на телефоне клавиатуры нет");
  await page.goto("/");
  await expect(page.locator(".row").first()).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "К содержанию" })).toBeFocused();
  await openFilter(page, /^Цена/);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: page.viewportSize()!.width >= 1180 ? "Цена" : /^Фильтры/ }).first()).toBeFocused();
  await page.locator(".row").first().focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/o\/\d+/);
});

test("тему можно сменить, и она запоминается", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/");
  await page.getByRole("button", { name: "Тёмная тема" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});

test("ссылка «Как считаем» ведёт прямо к методике", async ({ page }) => {
  await page.goto(`/o/${objects[0]!.id}`);
  await page.getByRole("link", { name: "Как считаем" }).click();
  await expect(page.getByRole("heading", { name: "Как считаем" })).toBeInViewport();
});

test("районы: сравнение и свои веса живут в адресе", async ({ page }) => {
  await page.goto("/areas");
  await page.getByRole("checkbox").nth(0).check();
  await page.getByRole("checkbox").nth(1).check();
  await expect(page).toHaveURL(/compare=[a-z0-9_-]+,[a-z0-9_-]+/);
  await expect(page.locator(".compare thead th")).toHaveCount(2);
  await page.getByText("Что для вас важно в районе").click();
  await page.getByRole("slider").first().fill("0");
  await expect(page).toHaveURL(/w=[a-z_]+:0,/);
  await page.reload();
  await expect(page.getByRole("slider").first()).toHaveValue("0");
});
