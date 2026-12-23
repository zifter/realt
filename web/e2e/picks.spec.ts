import { data, expect, test } from "./base";

const { cities, rules } = data.feed;
const of = (district: string) => cities.find((c) => c.district === district)!.groups;
const NAMES = { below: "Дешевле похожих", new: "Новые за неделю", dropped: "Подешевели" };

test("меню ведёт в рекомендации, у каждого города своя лента и свой адрес", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Рекомендации" }).click();
  await expect(page).toHaveURL(/\/picks\/paphos$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Рекомендации: Пафос");
  await expect(page.locator(".pick h3 a").first()).toHaveAttribute("href", `/o/${of("paphos")[0]!.items[0]!.object.id}`);
  const city = page.getByRole("navigation", { name: "Город" });
  await expect(city.getByRole("link", { name: "Пафос" })).toHaveAttribute("aria-current", "page");
  await city.getByRole("link", { name: "Лимассол" }).focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/picks\/limassol$/);
  await expect(page).toHaveTitle("Рекомендации: Лимассол — Realt");
  await page.reload();
  await expect(page.locator(".pick h3 a").first()).toHaveAttribute("href", `/o/${of("limassol")[0]!.items[0]!.object.id}`);
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Рекомендации: Пафос");
  await page.goto("/picks/nicosia");
  await expect(page.getByRole("heading", { name: "Такой страницы нет" })).toBeVisible();
});

test("показаны все варианты выгрузки по порядку и только непустые группы", async ({ page }) => {
  for (const { district, groups } of cities) {
    await page.goto(`/picks/${district}`);
    await expect(page.getByRole("heading", { level: 2 })).toHaveText(groups.map((g) => NAMES[g.code]));
    const shown = await page.locator(".pick h3 a").evaluateAll((links) => links.map((a) => Number(a.getAttribute("href")!.split("/").pop())));
    expect(shown).toEqual(groups.flatMap((g) => g.items.map((i) => i.object.id)));
  }
});

test("у варианта есть причина, вопросы, источник и дата проверки, правила открываются с клавиатуры", async ({ page }) => {
  const { object, why, ask, url } = of("limassol")[0]!.items[0]!;
  await page.goto("/picks/limassol");
  const card = page.locator(".pick").first();
  await expect(card).toContainText(why);
  await expect(card).toContainText(/Уверенность (высокая|средняя)/);
  await expect(card).toContainText(object.year_built ? String(object.year_built) : "год не указан");
  if (ask.length) await expect(card).toContainText(`Уточнить: ${ask.join(", ")}`);
  await expect(card).toContainText("проверено");
  const source = card.getByRole("link", { name: /откроется в новой вкладке/ });
  await expect(source).toHaveAttribute("href", url);
  await expect(source).toHaveAttribute("rel", /noopener/);
  await expect(page.getByText(rules[0]!)).toBeHidden();
  await page.locator(".picks-rules summary").focus();
  await page.keyboard.press("Enter");
  for (const rule of rules) await expect(page.getByText(rule)).toBeVisible();
});

test("из карточки объекта возвращаемся в ленту", async ({ page }) => {
  await page.goto("/picks/limassol");
  await page.locator(".pick h3 a").first().click();
  await expect(page).toHaveURL(/\/o\/\d+/);
  await page.goBack();
  await expect(page).toHaveURL(/\/picks\/limassol$/);
  await expect(page.locator(".pick").first()).toBeVisible();
});

test("пустая лента и сбой загрузки объясняются словами", async ({ page, problems }) => {
  await page.route("**/feed.json*", (route) => route.fulfill({ json: { rules, cities: cities.map((c) => ({ ...c, groups: [] })) } }));
  await page.goto("/picks/paphos");
  await expect(page.getByRole("heading", { name: "Сейчас рекомендовать нечего" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Открыть все объекты" })).toHaveAttribute("href", "/?d=paphos");
  await page.unroute("**/feed.json*");
  await page.route("**/feed.json*", (route) => route.abort());
  await page.reload();
  await expect(page.getByRole("button", { name: "Повторить" })).toBeVisible();
  problems.length = 0;
});
