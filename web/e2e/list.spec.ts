import type { Page } from "@playwright/test";
import { closeFilter, count, data, expect, full, inText, isPhone, openFilter, test } from "./base";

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
  await expect.poll(() => count(page)).toBe(objects.filter((o) => full(o) != null && full(o)! <= 300000).length);
});

test("сортировка по цене, без цены — в конце", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Порядок").selectOption({ label: "Сначала дешёвые" });
  await expect(page).toHaveURL(/sort=cheap/);
  const cheapest = Math.min(...objects.flatMap((o) => full(o) ?? []));
  await expect(page.locator(".row-price strong").first()).toHaveText(inText(cheapest));
});

test("переключатель цены: граница, порядок и адрес; выбор переживает перезагрузку, сброс и карточку", async ({ page }) => {
  const limit = 450000;
  const fits = (by: (o: (typeof objects)[number]) => number | null) => objects.filter((o) => by(o) != null && by(o)! <= limit);
  const [byFull, byListing] = [fits(full), fits((o) => o.price_eur)];
  expect(byListing.length).toBeGreaterThan(byFull.length);
  // Старая ссылка: про выбор цены в ней ничего нет.
  await page.goto(`/?price=-${limit}&sort=dear`);
  await expect.poll(() => count(page)).toBe(byFull.length);
  await expect(page.locator(".row-price strong").first()).toHaveText(inText(Math.max(...byFull.map((o) => full(o)!))));
  await page.locator(".basis").getByRole("button", { name: "Из объявления" }).click();
  await expect(page).toHaveURL(/price=-450000&sort=dear&by=listing$/);
  await expect.poll(() => count(page)).toBe(byListing.length);
  await expect(page.locator(".row-price strong").first()).toHaveText(inText(Math.max(...byListing.map((o) => o.price_eur!))));
  await page.reload();
  await expect.poll(() => count(page)).toBe(byListing.length);
  await page.getByRole("button", { name: "Сбросить" }).click();
  await expect(page).toHaveURL(/\?sort=dear&by=listing$/);
  const extra = objects.find((o) => o.vat === "extra" && o.price_eur != null)!;
  await page.goto(`/o/${extra.id}?by=listing`);
  await expect(page.locator(".object-price strong")).toHaveText(inText(extra.price_eur!));
  await expect(page.locator(".object-price .price-other")).toHaveText(inText(extra.full_eur!));
});

test("НДС сверху: обе цены в строке и в карточке, льгота отдельно и с условиями", async ({ page }) => {
  const card = data.cards().find((c) => c.object.status === "active" && c.object.vat === "extra" && c.reduced?.eur != null)!;
  const o = card.object;
  await page.goto(`/?sort=cheap&price=${full(o)}-${full(o)}`);
  const row = page.locator(`#o${o.id}`);
  await expect(row.locator(".row-price strong")).toHaveText(inText(o.full_eur!));
  await expect(row.locator(".price-other")).toHaveText(inText(o.price_eur!));
  await row.click();
  await expect(page.locator(".object-price strong")).toHaveText(inText(o.full_eur!));
  const tax = page.getByRole("region", { name: "Полная цена" });
  await expect(tax).toContainText(inText(o.full_eur! - o.price_eur!));
  await expect(tax.getByText(/^Если вам положена льгота/)).toHaveText(inText(card.reduced!.eur!));
  await expect(tax).toContainText("мы его не проверяем");
  await expect(page).toHaveTitle(/с\sНДС/);
});

test("НДС не указан: сравниваем цены до налога и помечаем их", async ({ page }) => {
  const card = data.cards().find((c) => c.object.vat_likely && c.valuation.expected_eur && c.valuation.peers.some((p) => p.vat_likely) && c.valuation.peers.some((p) => p.vat === "extra"))!;
  expect([card.valuation.expected_full_eur, card.valuation.range_full_eur]).toEqual([null, null]);
  await page.goto(`/o/${card.object.id}`);
  const peers = page.getByRole("group", { name: "Похожие объекты" });
  await expect(peers.locator("caption")).toHaveText("Самые похожие, цены из объявлений");
  await expect(peers.locator(".peer-self th")).toHaveText(/НДС\?$/);
  await expect(peers.locator("tbody th", { hasText: "+ НДС" })).toHaveCount(card.valuation.peers.filter((p) => p.vat === "extra").length);
  await expect(peers.locator("tbody th", { hasText: "НДС?" })).toHaveCount(1 + card.valuation.peers.filter((p) => p.vat_likely).length);
  await expect(peers.locator(".hint")).toContainText("в сравнении мы считаем, что налог добавится");
  await expect(page.locator("main")).toContainText("цены похожих взяли до налога");
});

test("НДС не указан: ничего не прибавляем, у новостройки это видно сразу", async ({ page }) => {
  const likely = objects.find((o) => o.vat_likely && o.price_eur != null)!;
  await page.goto(`/o/${likely.id}`);
  await expect(page.locator(".object-price strong")).toHaveText(inText(likely.price_eur!));
  await expect(page.locator(".object-price .vat-likely")).toHaveText("НДС не указан, вероятен");
  await expect(page.getByRole("region", { name: "НДС не указан" })).toContainText("Мы ничего не прибавили");
  const quiet = objects.find((o) => o.vat == null && !o.vat_likely && o.price_eur != null)!;
  await page.goto(`/o/${quiet.id}`);
  await expect(page.locator(".object-price .vat")).toHaveText("НДС не указан");
  await expect(page.locator(".object-price .vat-likely")).toHaveCount(0);
});

test("узкий телефон: обе цены помещаются без прокрутки вбок", async ({ page }) => {
  test.skip(!isPhone(page), "только для телефона");
  await page.setViewportSize({ width: 320, height: 640 });
  const extra = objects.filter((o) => o.vat === "extra" && o.price_eur != null).sort((a, b) => b.full_eur! - a.full_eur!)[0]!;
  const likely = objects.find((o) => o.vat_likely && o.price_change && o.price_eur != null)!;
  for (const path of ["/?sort=dear", "/?sort=dear&by=listing", "/?build=new", `/o/${extra.id}`, `/o/${extra.id}?by=listing`, `/o/${likely.id}`]) {
    await page.goto(path);
    await expect(page.locator(".row-price:visible").first()).toBeVisible();
    await expect(page.locator(".skeleton")).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), path).toBeLessThanOrEqual(0);
  }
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
