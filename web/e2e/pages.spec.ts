import AxeBuilder from "@axe-core/playwright";
import { data, expect, test } from "./base";

const first = data.objects.objects[0]!;
const [a, b] = data.areas.areas;
const level = data.heat.layers[0]!.areas.find((r) => r.ppm2 != null)!;
const PAGES: [string, string, RegExp][] = [
  ["список", "/", /объект/],
  ["объект", `/o/${first.id}`, /История/],
  ["районы со сравнением", `/areas?compare=${a!.id},${b!.id}`, /Сравнение/],
  ["район", `/areas/${a!.id}`, /Что рядом/],
  ["районы от дорогих к дешёвым", "/areas?view=prices", /отличие от медианы своего города/],
  ["цены рядом с картой", `/?layer=prices&focus=${level.area_id}`, /Где дороже, где дешевле/],
  ["цены на карте телефона", `/?layer=prices&view=map&focus=${level.area_id}`, /к медиане|как медиана/],
  ["рекомендации", "/picks/limassol", /Как отбираем/],
  ["рекомендации, дома с тремя спальнями", "/picks/paphos?kind=house&beds=3", /Как отбираем/],
  ["рынок", "/market", /Официальная статистика/],
  ["о данных", "/about", /Как считаем/],
  ["нет страницы", "/nowhere", /Такой страницы нет/],
];

for (const [name, path, sign] of PAGES)
  for (const theme of ["light", "dark"] as const)
    test(`${name}, ${theme === "dark" ? "тёмная" : "светлая"} тема: открывается, помещается в экран и доступна`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await page.goto(path);
      await expect(page.locator("main")).toContainText(sign);
      await expect(page.locator(".skeleton")).toHaveCount(0);
      const { wide, h1 } = await page.evaluate(() => ({ wide: document.documentElement.scrollWidth - document.documentElement.clientWidth, h1: [...document.querySelectorAll("h1")].filter((h) => !h.closest("[hidden]")).length }));
      expect(wide, "страница шире экрана").toBeLessThanOrEqual(0);
      expect(h1).toBe(1);
      const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]).analyze();
      expect(violations.map((v) => `${v.id}: ${v.nodes.slice(0, 3).map((n) => `${n.target.join(" ")} ${n.any[0]?.message ?? ""}`).join(" | ")}`)).toEqual([]);
    });

test("тестовый набор нельзя принять за настоящий", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Тестовые данные: объекты и цены придуманы")).toBeVisible();
});

test("хостинг просит поисковики не индексировать сайт", async ({ request }) => {
  const response = await request.get("/");
  expect(response.headers()["x-robots-tag"]).toBe("noindex");
  expect(await response.text()).toContain('name="robots" content="noindex"');
});
