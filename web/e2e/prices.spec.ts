import type { Page } from "@playwright/test";
import type { District, Kind } from "../src/contract";
import { count, data, expect, isPhone, test } from "./base";

const { heat, areas: { areas } } = data;
const nameOf = new Map(areas.map((a) => [a.id, a.name]));
const districtOf = new Map(areas.map((a) => [a.id, a.district]));
const rowsOf = (kind: Kind, district: District) => heat.layers.find((l) => l.kind === kind)!.areas.filter((r) => districtOf.get(r.area_id) === district);
const plain = (text: string) => text.replace(/\s/g, " ");
const levels = async (page: Page, title: string) =>
  (await page.getByRole("region", { name: title, exact: true }).locator(".price-value b").allInnerTexts()).map((t) => Number(t.replace(/\D/g, "")));

test("список идёт от дорогих к дешёвым, у каждого числа есть выборка, малые районы — без числа", async ({ page }) => {
  await page.goto("/areas?view=prices");
  for (const [district, title] of [["paphos", "Пафос"], ["limassol", "Лимассол"]] as const) {
    const rows = rowsOf("apartment", district);
    await expect(page.getByRole("region", { name: title, exact: true })).toBeVisible();
    const shown = await levels(page, title);
    expect(shown).toEqual(rows.flatMap((r) => r.ppm2 ?? []).sort((a, b) => b - a));
    const few = rows.filter((r) => r.ppm2 == null);
    if (few.length) await expect(page.getByRole("region", { name: title, exact: true }).locator("summary")).toContainText("Мало данных");
  }
  for (const text of await page.locator(".price-name .muted").allInnerTexts()) expect(plain(text)).toMatch(/^по \d[\d ]* объявлени/);
  await expect(page.getByText(/Дороже мы не собираем/)).toBeVisible();
});

test("тип жилья и округ меняют список и остаются в адресе", async ({ page }) => {
  await page.goto("/areas");
  await page.getByRole("button", { name: "От дорогих к дешёвым" }).click();
  await page.getByRole("button", { name: "Дома" }).click();
  await page.getByRole("button", { name: "Лимассол" }).click();
  await expect(page).toHaveURL(/\/areas\?view=prices&kind=house&d=limassol$/);
  await expect(page.getByRole("region", { name: "Пафос", exact: true })).toHaveCount(0);
  await page.reload();
  await expect.poll(() => levels(page, "Лимассол")).toEqual(rowsOf("house", "limassol").flatMap((r) => r.ppm2 ?? []));
  await page.locator(".price-row").first().click();
  await expect(page).toHaveURL(/\/areas\/[a-z0-9-]+$/);
  await expect(page.getByRole("heading", { name: "Цена одинакового жилья" })).toBeVisible();
});

test("с клавиатуры: район из списка, карточка, объекты района", async ({ page }) => {
  const target = rowsOf("apartment", "paphos").find((r) => r.ppm2 != null && data.objects.objects.some((o) => o.area_id === r.area_id && o.kind === "apartment"))!;
  await page.goto("/?layer=prices&d=paphos");
  const row = page.locator(`.price-row[data-area="${target.area_id}"]`);
  await row.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(new RegExp(`focus=${target.area_id}`));
  const card = page.getByRole("region", { name: `Цены: ${nameOf.get(target.area_id)}` });
  await expect(card).toContainText("€/м²");
  expect(plain(await card.innerText())).toContain(`по ${plain(target.n.toLocaleString("ru-RU"))} объявлени`);
  // На телефоне список спрятался за картой, и фокус перешёл в карточку; на широком экране он остался на строке.
  await expect(isPhone(page) ? card.getByRole("button", { name: "Закрыть" }) : row).toBeFocused();
  await card.getByRole("link", { name: /^Показать/ }).click();
  await expect(page).toHaveURL(new RegExp(`area=${target.area_id}&kind=apartment$`));
  await expect.poll(() => count(page)).toBe(data.objects.objects.filter((o) => o.area_id === target.area_id && o.kind === "apartment").length);
});

test("закрытая карточка возвращает фокус, слой «Объекты» — прежний список", async ({ page }) => {
  const target = rowsOf("apartment", "limassol").find((r) => r.ppm2 != null)!;
  await page.goto(`/?layer=prices&focus=${target.area_id}${isPhone(page) ? "&view=map" : ""}`);
  await page.getByRole("button", { name: "Закрыть" }).press("Escape");
  await expect(page).not.toHaveURL(/focus=/);
  await expect(isPhone(page) ? page.locator(".switch") : page.locator(`[data-area="${target.area_id}"]`)).toBeFocused();
  await page.locator(".layer-switch.on-map").getByRole("button", { name: "Объекты" }).click();
  await expect(page).not.toHaveURL(/layer=/);
  if (isPhone(page)) await page.getByRole("button", { name: /^Список/ }).click();
  await expect(page.locator(".row").first()).toBeVisible();
});

test("неизвестный район в адресе ничего не ломает", async ({ page }) => {
  await page.goto("/?layer=prices&focus=nowhere");
  await expect(page.locator(".price-row").first()).toBeVisible();
  await expect(page.locator(".price-card")).toHaveCount(0);
});
