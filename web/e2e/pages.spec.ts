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
  ["планы рядом с картой", "/?layer=plans&focus=kourion", /Куда растут города/],
  ["планы на карте телефона", "/?layer=plans&view=map&focus=north-bypass-laniti", /Утверждено/],
  ["обзор планов", "/plans", /Чего мы не нашли/],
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

test("меню целиком видно сразу и не сдвигается: до данных, после них и на каждой странице", async ({ page }) => {
  const NAMES = ["Карта", "Рекомендации", "Районы", "Рынок", "О данных"];
  const menu = page.getByRole("navigation", { name: "Разделы" });
  const places = () => menu.locator("a").evaluateAll((all) => all.map((a) => { const r = a.getBoundingClientRect(); return [r.left, r.top, r.width].map((n) => Math.round(n * 10) / 10); }));
  let release = () => {};
  const gate = new Promise<void>((resolve) => { release = resolve; });
  await page.route("**/data/**", async (route) => { await gate; await route.continue(); });
  await page.goto("/", { waitUntil: "commit" });
  await expect(menu.getByRole("link")).toHaveText(NAMES);
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  const before = await places();
  const width = page.viewportSize()!.width;
  expect(before.every(([left, , w]) => left! >= 0 && left! + w! <= width), "меню не помещается").toBe(true);
  release();
  await expect(page.locator(".skeleton")).toHaveCount(0);
  expect(await places()).toEqual(before);
  for (const path of ["/?layer=prices", "/?layer=plans", "/plans", `/o/${first.id}`, "/picks", "/areas", "/market", "/about"]) {
    await page.goto(path);
    await expect(page.locator(".skeleton")).toHaveCount(0);
    await expect(menu.getByRole("link", { name: "Рекомендации" })).toBeVisible();
    expect(await places(), path).toEqual(before);
  }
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

test("«Рынок» объясняет, что медиану сдвинули новые источники, а не цены", async ({ page }) => {
  await page.goto("/market");
  await expect(page.getByText("поэтому медиана стала выше. Цены при этом не росли")).toBeVisible();
  await expect(page.getByText(/Историю считаем с \d+ [а-я]+: в этот день добавились новые источники/)).toBeVisible();
});

test("на вероятного двойника ведёт ссылка с карточки, а без него раздела нет", async ({ page, request }) => {
  const { objects } = await (await request.get("/data/objects.json")).json();
  const file = async (id: number) => (await request.get(`/data/objects/${id}.json`)).json();
  const files = await Promise.all(objects.slice(0, 12).map((o: { id: number }) => file(o.id)));
  const [twin, alone] = [files.find((f) => f.maybe_same.length), files.find((f) => !f.maybe_same.length)];
  await page.goto(`/o/${twin.object.id}`);
  await expect(page.getByRole("heading", { name: "Похоже, это же жильё" })).toBeVisible();
  await expect(page.locator(`a[href="${twin.maybe_same[0].url}"]`)).toBeVisible();
  await page.goto(`/o/${alone.object.id}`);
  await expect(page.getByRole("heading", { name: /Где продаётся|Источник/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Похоже, это же жильё" })).toHaveCount(0);
});
