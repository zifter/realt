import { readFileSync } from "node:fs";
import type { Plans } from "../src/plans-contract";
import { expect, isPhone, test } from "./base";

const plans = JSON.parse(readFileSync(new URL("../plans/plans.json", import.meta.url), "utf8")) as Plans;
const project = plans.projects.find((p) => p.slipped && p.status_note)!;
const growth = plans.growth[0]!;

test("список повторяет всё, что есть на карте, и у каждого проекта назван статус", async ({ page }) => {
  await page.goto("/?layer=plans");
  await expect(page.locator(".plan-row")).toHaveCount(plans.projects.length + plans.growth.length + plans.limits.length);
  await expect(page.locator(".plan-row .plan-status")).toHaveCount(plans.projects.length);
  await expect(page.getByText("наш вывод, не официальные зоны")).toBeVisible();
});

test("группа и округ сужают список и остаются в адресе", async ({ page }) => {
  await page.goto("/?layer=plans");
  await page.getByRole("group", { name: "Что показать" }).getByRole("button", { name: "Рост" }).click();
  await expect(page.locator(".plan-row")).toHaveCount(plans.growth.length);
  await page.getByRole("group", { name: "Округ" }).getByRole("button", { name: "Пафос" }).click();
  await expect(page.locator(".plan-row")).toHaveCount(plans.growth.filter((g) => g.region === "paphos").length);
  await expect(page).toHaveURL(/show=growth/);
  await expect(page).toHaveURL(/d=paphos/);
  await page.reload();
  await expect(page.locator(".plan-row")).toHaveCount(plans.growth.filter((g) => g.region === "paphos").length);
});

test("в карточке проекта: статус, срок, срыв срока, дата сведений, вывод отдельно от факта и ссылка на источник", async ({ page }) => {
  await page.goto("/?layer=plans");
  await page.locator(`[data-row="${project.id}"]`).click();
  const card = page.locator(".plan-card");
  await expect(card).toContainText(project.term!);
  await expect(card).toContainText(project.slipped!);
  await expect(card).toContainText(project.status_note!);
  await expect(card).toContainText(/Сведения\s*на \d+ \S+ 20\d\d/);
  await expect(card.locator(".plan-ours")).toContainText("наш вывод");
  await expect(card.locator(".plan-ours")).toContainText(project.effect);
  await expect(card).toContainText(/Место на карте (точное|примерное)/);
  const source = plans.sources.find((s) => s.id === project.sources[0])!;
  await expect(card.locator(`a[href="${source.url}"]`)).toHaveAttribute("rel", /noopener/);
  // Escape закрывает карточку и возвращает туда, откуда пришли.
  await card.getByRole("button", { name: "Закрыть" }).press("Escape");
  await expect(card).toHaveCount(0);
  await expect(isPhone(page) ? page.locator(".switch") : page.locator(`[data-row="${project.id}"]`)).toBeFocused();
});

test("из района роста можно перейти к его проекту", async ({ page }) => {
  await page.goto(`/?layer=plans&show=growth&focus=${growth.id}${isPhone(page) ? "&view=map" : ""}`);
  const card = page.locator(".plan-card");
  await expect(card).toContainText("Риски");
  await expect(card).toContainText("Это не граница из официального плана");
  const first = plans.projects.find((p) => p.id === growth.projects[0])!;
  await card.getByRole("button", { name: first.name }).click();
  await expect(card.getByRole("heading", { level: 2 })).toHaveText(first.name);
  await expect(page).not.toHaveURL(/show=/);
});

test("обзор рассказывает о трёх местах, помечает нашу оценку и ведёт на карту", async ({ page }) => {
  await page.goto("/plans");
  for (const name of ["Лимассол", "Между городами", "Пафос", "Какие районы перспективны", "Чего мы не нашли"]) await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
  await expect(page.locator(".plan-cite b").first()).toContainText("Наша оценка");
  await page.getByRole("link", { name: growth.name }).click();
  await expect(page.locator(".plan-card")).toContainText(growth.summary);
});

test("неизвестный план в адресе ничего не ломает", async ({ page }) => {
  await page.goto("/?layer=plans&focus=nowhere");
  await expect(page.locator(".plan-row").first()).toBeVisible();
  await expect(page.locator(".plan-card")).toHaveCount(0);
});

test("файл планов грузится, только когда слой открыли", async ({ page }) => {
  const asked: string[] = [];
  page.on("request", (r) => asked.push(new URL(r.url()).pathname));
  await page.goto("/");
  await expect(page.locator(".row").first()).toBeVisible();
  expect(asked.filter((p) => /plans|Plans/.test(p))).toEqual([]);
  // На телефоне переключатель слоёв стоит на карте, а без WebGL карты нет: сам он виден и там.
  if (isPhone(page)) await page.locator(".switch").click();
  await page.locator(".layer-switch.on-map").getByRole("button", { name: "Планы" }).click();
  await expect.poll(() => asked.includes("/data/plans.json")).toBe(true);
});

test("по ссылке видно выбранное: строку в списке и округ в фильтрах", async ({ page }) => {
  const last = plans.projects.filter((p) => p.region === "paphos").at(-1)!;
  await page.goto(`/?layer=plans&d=paphos&focus=${last.id}`);
  await expect(page.locator(`[data-row="${last.id}"]`)).toBeInViewport();
  await expect(page.getByRole("group", { name: "Округ" }).getByRole("button", { name: "Пафос" })).toBeInViewport({ ratio: 0.9 });
});
