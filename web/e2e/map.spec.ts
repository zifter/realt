import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { count, data, expect, full, isPhone, test } from "./base";

// Короткие проверки с настоящим WebGL. Движение выключено, чтобы карта не перерисовывалась зря.
test.use({ webgl: true, launchOptions: { args: process.platform === "darwin" ? ["--use-angle=metal"] : ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] } });
test.describe.configure({ mode: "serial" });
test.beforeEach(async ({ page }) => { await page.emulateMedia({ reducedMotion: "reduce" }); });

const total = data.objects.objects.length;
async function open(page: Page, path = "/") {
  await page.goto(isPhone(page) ? path.replace(/$/, path.includes("?") ? "&view=map" : "?view=map") : path);
  await expect(page.locator(".pin").first()).toBeVisible({ timeout: 20_000 });
  await expect(page.locator(".map-wait")).toHaveCount(0, { timeout: 20_000 });
}
const pinsTotal = (page: Page) => page.evaluate(() => [...document.querySelectorAll(".pin")].reduce((s, p) => s + (p.classList.contains("pin-many") ? Number(p.querySelector("b")!.textContent!.replace(/\D/g, "")) : 1), 0));

test("на карте все объекты с местом, авторство видно, подписи меток читаются", async ({ page }) => {
  await open(page);
  const { violations } = await new AxeBuilder({ page }).include(".map-pane").withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.slice(0, 3).map((n) => `${n.target.join(" ")} ${n.any[0]?.message ?? ""}`).join(" | ")}`)).toEqual([]);
  expect(await pinsTotal(page)).toBe(data.objects.objects.filter((o) => o.geo).length);
  await expect(page.locator(".maplibregl-ctrl-attrib")).toContainText("OpenStreetMap");
  if (!isPhone(page)) return;
  // На телефоне легенда — одна строка, чтобы не закрывать метки; целиком она открывается касанием.
  await expect(page.locator(".legend li").first()).toBeHidden();
  await page.getByRole("button", { name: /все обозначения/ }).click();
  await expect(page.locator(".legend")).toContainText("только район");
  await page.getByRole("button", { name: "Свернуть" }).click();
  await expect(page.locator(".legend li").first()).toBeHidden();
});

test("нажатие на кластер приближает, список и адрес следуют за картой", async ({ page }) => {
  await open(page);
  const labels = () => page.locator(".pin").evaluateAll((all) => all.map((pin) => pin.getAttribute("aria-label")).join());
  const before = await labels();
  await page.locator(".pin-many").first().click();
  await expect(page).toHaveURL(/box=/);
  await expect.poll(labels).not.toBe(before);
  if (isPhone(page)) await page.getByRole("button", { name: /^Список/ }).click();
  await expect.poll(() => count(page)).toBeLessThan(total);
  await expect(page.getByText("Показано то, что видно на карте.")).toBeVisible();
});

test("наведение связывает список и карту в обе стороны", async ({ page }) => {
  test.skip(isPhone(page), "на телефоне наведения нет");
  await open(page);
  const withPlace = page.locator(".row").filter({ hasNotText: "район неизвестен" }).first();
  await withPlace.hover();
  await expect(page.locator(".pin[data-hot]")).toHaveCount(1);
  await page.mouse.move(5, 5);
  await expect(page.locator(".pin[data-hot]")).toHaveCount(0);
  const biggest = await page.locator(".pin-many b").evaluateAll((all) => all.map((b) => Number(b.textContent!.replace(/\D/g, ""))).reduce((best, n, i, list) => (n > list[best]! ? i : best), 0));
  await page.locator(".pin-many").nth(biggest).hover();
  await expect(page.locator(".row[data-hot]").first()).toBeAttached();
});

test("выбор объекта на карте", async ({ page }) => {
  const near = data.objects.objects.find((o) => o.geo?.precision === "approx")!;
  const { lat, lng } = near.geo!;
  await open(page, `/?box=${lat - 0.002},${lng - 0.003},${lat + 0.002},${lng + 0.003}`);
  const pin = page.locator(".pin:not(.pin-many)").first();
  await pin.click();
  await expect(page).toHaveURL(/\/o\/\d+/);
  await expect(page.locator(".pin[data-chosen]")).toHaveCount(1);
  if (isPhone(page)) {
    // Карта остаётся на экране, объект показан карточкой снизу.
    await page.locator(".peek-link").click();
    await expect(page).not.toHaveURL(/view=map/);
  }
  await expect(page.getByRole("heading", { level: 2, name: "История" })).toBeVisible();
});

test("метка показывает обе цены, переключатель меняет главную", async ({ page }) => {
  const o = data.objects.objects.find((x) => x.geo?.precision === "approx" && x.vat === "extra" && x.price_eur != null && x.price_eur < 900_000)!;
  const { lat, lng } = o.geo!;
  const short = (eur: number) => `${Math.round(eur / 1000)}к`;
  const box = `box=${lat - 0.0008},${lng - 0.001},${lat + 0.0008},${lng + 0.001}`;
  await open(page, `/?${box}&price=${full(o)}-${full(o)}`);
  const pin = page.locator(".pin:not(.pin-many)").first();
  await expect(pin.locator("span")).toHaveText(short(o.full_eur!));
  await expect(pin.locator("small")).toHaveText(`${short(o.price_eur!)} + НДС`);
  await expect(pin).toHaveAttribute("aria-label", /с\sНДС, в объявлении/);
  await expect(page.locator(".legend")).toContainText(/Цены с\sНДС\s19\s%/);
  await open(page, `/?${box}&price=${o.price_eur}-${o.price_eur}&by=listing`);
  await expect(pin.locator("span")).toHaveText(short(o.price_eur!));
  await expect(pin.locator("small")).toHaveText(`${short(o.full_eur!)} с НДС`);
});

test("общая точка района помечена и открывается списком", async ({ page }) => {
  const rough = data.objects.objects.filter((o) => o.geo?.precision === "area");
  const { lat, lng } = rough.find((o) => rough.filter((x) => x.geo!.lat === o.geo!.lat && x.geo!.lng === o.geo!.lng).length > 2)!.geo!;
  const same = rough.filter((o) => o.geo!.lat === lat && o.geo!.lng === lng).length;
  await open(page, `/?box=${lat - 0.0008},${lng - 0.0012},${lat + 0.0008},${lng + 0.0012}`);
  await page.locator(".pin-many.pin-area").first().click();
  await expect(page.locator(".place-note")).toContainText("в центре района");
  expect(await count(page)).toBe(same);
});

test("округ двигает карту, фильтры оставляют только подходящие метки", async ({ page }) => {
  await open(page, "/?d=paphos&kind=house");
  expect(await pinsTotal(page)).toBe(data.objects.objects.filter((o) => o.geo && o.district === "paphos" && o.kind === "house").length);
});

test("слой цен: подписи по районам, объектов нет, выбор открывает карточку и попадает в адрес", async ({ page }) => {
  const known = data.heat.layers[0]!.areas.filter((r) => r.ppm2 != null && data.areas.areas.find((a) => a.id === r.area_id)?.district === "paphos");
  await page.goto(`/?layer=prices&d=paphos${isPhone(page) ? "&view=map" : ""}`);
  const pins = page.locator(".price-pin:not(.price-pin-none)");
  await expect(pins.first()).toBeVisible({ timeout: 20_000 });
  await expect(page.locator(".map-wait")).toHaveCount(0, { timeout: 20_000 });
  await expect(page.locator(".pin")).toHaveCount(0);
  // Чужого округа на карте нет.
  const names = known.map((r) => data.areas.areas.find((a) => a.id === r.area_id)!.name);
  for (const title of await pins.evaluateAll((all) => all.map((e) => (e as HTMLElement).title))) expect(names).toContain(title);
  const { violations } = await new AxeBuilder({ page }).include(".map-slot").withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.slice(0, 3).map((n) => `${n.target.join(" ")} ${n.any[0]?.message ?? ""}`).join(" | ")}`)).toEqual([]);
  // Подписи не накрывают друг друга.
  const boxes = await page.locator(".price-pin").evaluateAll((all) => all.map((e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom] as const; }));
  const overlap = boxes.some((a, i) => boxes.slice(i + 1).some((b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]));
  expect(overlap).toBe(false);
  await pins.first().click();
  await expect(page).toHaveURL(/focus=[a-z0-9-]+/);
  await expect(page.locator(".price-card")).toContainText("€/м²");
  await expect(page.locator(".price-pin[data-chosen]")).toHaveCount(1);
  await expect(page).toHaveURL(/box=/);
  // Карточка не закрывает ни выбранный район, ни кнопку, которая возвращает карту целиком.
  const box = async (selector: string) => (await page.locator(selector).boundingBox())!;
  const [card, all, chosen] = [await box(".price-card"), await box(".tool-wide"), await box(".price-pin[data-chosen]")];
  const apart = (a: typeof card, b: typeof card) => a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y;
  expect(apart(card, all), "карточка закрывает «Показать всё»").toBe(true);
  if (isPhone(page)) expect(apart(card, chosen), "карточка закрывает выбранный район").toBe(true);
  await page.locator(".layer-switch.on-map").getByRole("button", { name: "Объекты" }).click();
  await expect(page.locator(".pin").first()).toBeVisible();
  await expect(page.locator(".price-pin")).toHaveCount(0);
});

test("тёмная тема не теряет слой цен", async ({ page }) => {
  await page.goto(`/?layer=prices${isPhone(page) ? "&view=map" : ""}`);
  await expect(page.locator(".price-pin").first()).toBeVisible({ timeout: 20_000 });
  const before = await page.locator(".price-pin:not(.price-pin-none)").first().evaluate((e) => e.style.background);
  await page.getByRole("button", { name: /тему|тема/i }).click();
  await expect.poll(() => page.locator(".price-pin:not(.price-pin-none)").first().evaluate((e) => e.style.background)).not.toBe(before);
});

test("слой планов: метки не накрывают друг друга, контур можно нажать, карточка не закрывает выбранное", async ({ page }) => {
  const map = isPhone(page) ? "&view=map" : "";
  await page.goto(`/?layer=plans&d=limassol${map}`);
  const pins = page.locator(".plan-pin");
  await expect(pins.first()).toBeVisible({ timeout: 20_000 });
  await expect(page.locator(".map-wait")).toHaveCount(0, { timeout: 20_000 });
  await expect(page.locator(".pin, .price-pin")).toHaveCount(0);
  const { violations } = await new AxeBuilder({ page }).include(".map-slot").withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.slice(0, 3).map((n) => `${n.target.join(" ")} ${n.any[0]?.message ?? ""}`).join(" | ")}`)).toEqual([]);
  const boxes = await pins.evaluateAll((all) => all.map((e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom] as const; }));
  expect(boxes.some((a, i) => boxes.slice(i + 1).some((b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]))).toBe(false);

  // Контур: нажимаем рядом с меткой, а не на неё.
  await page.goto(`/?layer=plans&focus=limassol-greens${map}`);
  const card = page.locator(".plan-card");
  await expect(page.locator(".plan-pin[data-chosen]")).toHaveCount(1, { timeout: 20_000 });
  await expect(card).toContainText("Limassol Greens");
  const box = async (selector: string) => (await page.locator(selector).boundingBox())!;
  const [chosen, over] = [await box(".plan-pin[data-chosen]"), await box(".plan-card")];
  expect(chosen.x + chosen.width <= over.x || over.x + over.width <= chosen.x || chosen.y + chosen.height <= over.y || over.y + over.height <= chosen.y, "карточка закрывает выбранный проект").toBe(true);
  await card.getByRole("button", { name: "Закрыть" }).click();
  await expect(card).toHaveCount(0);
  await page.mouse.click(chosen.x + chosen.width / 2 + 26, chosen.y + chosen.height / 2 - 18);
  await expect(card).toContainText("Limassol Greens");

  await page.locator(".layer-switch.on-map").getByRole("button", { name: "Объекты" }).click();
  await page.getByRole("button", { name: "Показать всё" }).click(); // рядом с гольф-полем объектов может не быть
  await expect(page.locator(".pin").first()).toBeVisible();
  await expect(pins).toHaveCount(0);
});
