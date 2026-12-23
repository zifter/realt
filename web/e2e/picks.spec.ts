import type { FeedSlice } from "../src/contract";
import { data, expect, full, inText, test } from "./base";

const { cities, cards, rules } = data.feed;
const slice = (district: string, kind: FeedSlice["kind"] = null, beds: FeedSlice["beds"] = null) =>
  cities.find((c) => c.district === district)!.slices.find((s) => s.kind === kind && s.beds === beds)!;
const of = (district: string) => slice(district).groups;
const ids = (s: FeedSlice) => s.groups.flatMap((g) => g.items.map((i) => i.id));
const card = (id: number) => cards.find((c) => c.object.id === id)!;
const NAMES = { below: "Дешевле похожих", new: "Новые за неделю", dropped: "Подешевели" };

test("меню ведёт в рекомендации, у каждого города своя лента и свой адрес", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Рекомендации" }).click();
  await expect(page).toHaveURL(/\/picks\/paphos$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Рекомендации: Пафос");
  await expect(page.locator(".pick h3 a").first()).toHaveAttribute("href", `/o/${of("paphos")[0]!.items[0]!.id}`);
  const city = page.getByRole("navigation", { name: "Город" });
  await expect(city.getByRole("link", { name: "Пафос" })).toHaveAttribute("aria-current", "page");
  await city.getByRole("link", { name: "Лимассол" }).focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/picks\/limassol$/);
  await expect(page).toHaveTitle("Рекомендации: Лимассол — Realt");
  await page.reload();
  await expect(page.locator(".pick h3 a").first()).toHaveAttribute("href", `/o/${of("limassol")[0]!.items[0]!.id}`);
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Рекомендации: Пафос");
  await page.goto("/picks/nicosia");
  await expect(page.getByRole("heading", { name: "Такой страницы нет" })).toBeVisible();
});

test("показаны все варианты выгрузки по порядку и только непустые группы", async ({ page }) => {
  for (const { district } of cities) {
    const { groups } = slice(district);
    await page.goto(`/picks/${district}`);
    await expect(page.getByRole("heading", { level: 2 })).toHaveText(groups.map((g) => NAMES[g.code]));
    const shown = await page.locator(".pick h3 a").evaluateAll((links) => links.map((a) => Number(a.getAttribute("href")!.split("/").pop())));
    expect(shown).toEqual(ids(slice(district)));
  }
});

test("у варианта есть причина, вопросы, источник и дата проверки, правила открываются с клавиатуры", async ({ page }) => {
  const { id, why } = of("limassol")[0]!.items[0]!;
  const { object, ask, url } = card(id);
  await page.goto("/picks/limassol");
  const first = page.locator(".pick").first();
  await expect(first).toContainText(why);
  await expect(first).toContainText(/Уверенность (высокая|средняя)/);
  await expect(first).toContainText(object.year_built ? String(object.year_built) : "год не указан");
  if (ask.length) await expect(first).toContainText(`Уточнить: ${ask.join(", ")}`);
  await expect(first).toContainText("проверено");
  const source = first.getByRole("link", { name: /откроется в новой вкладке/ });
  await expect(source).toHaveAttribute("href", url);
  await expect(source).toHaveAttribute("rel", /noopener/);
  await expect(page.getByText(rules[0]!)).toBeHidden();
  await page.locator(".picks-rules summary").focus();
  await page.keyboard.press("Enter");
  for (const rule of rules) await expect(page.getByText(rule)).toBeVisible();
});

test("полная цена крупно, цена из объявления рядом, неясный НДС помечен", async ({ page }) => {
  const taxed = cities.flatMap((c) => c.slices.flatMap((s) => ids(s).map((id) => ({ s, district: c.district, o: card(id).object })))).find(({ o }) => o.vat === "extra")!;
  await page.goto(`/picks/${taxed.district}?${new URLSearchParams({ ...(taxed.s.kind && { kind: taxed.s.kind }), ...(taxed.s.beds && { beds: String(taxed.s.beds) }) })}`);
  const price = page.locator(".pick", { has: page.locator(`h3 a[href="/o/${taxed.o.id}"]`) }).locator(".price");
  await expect(price.locator("strong")).toHaveText(inText(full(taxed.o)!));
  await expect(price.locator(".price-other")).toHaveText(new RegExp(`в объявлении.*${inText(taxed.o.price_eur!).source}`));
  const silent = cities.flatMap((c) => ids(slice(c.district)).map((id) => ({ district: c.district, o: card(id).object }))).find(({ o }) => o.vat_likely);
  if (silent) {
    await page.goto(`/picks/${silent.district}`);
    await expect(page.locator(".pick", { has: page.locator(`h3 a[href="/o/${silent.o.id}"]`) }).locator(".vat-likely")).toBeVisible();
  }
});

test("вид жилья и спальни меняют отбор, живут в адресе и не теряются при смене города", async ({ page }) => {
  const shown = () => page.locator(".pick h3 a").evaluateAll((links) => links.map((a) => Number(a.getAttribute("href")!.split("/").pop())));
  await page.goto("/picks/paphos");
  const kind = page.getByRole("group", { name: "Вид жилья" });
  await kind.getByRole("button", { name: "Дома" }).click();
  await expect(page).toHaveURL(/\/picks\/paphos\?kind=house$/);
  await expect.poll(shown).toEqual(ids(slice("paphos", "house")));
  await page.getByRole("navigation", { name: "Город" }).getByRole("link", { name: "Лимассол" }).click();
  await expect(page).toHaveURL(/\/picks\/limassol\?kind=house$/);
  await expect.poll(shown).toEqual(ids(slice("limassol", "house")));
  await kind.getByRole("button", { name: "Квартиры" }).click();
  const beds = page.getByRole("group", { name: "Спальни" }).getByRole("button", { name: "2 спальни" });
  await beds.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/picks\/limassol\?kind=apartment&beds=2$/);
  await expect(beds).toHaveAttribute("aria-pressed", "true");
  await expect(beds).toBeFocused();
  await page.reload();
  await expect.poll(shown).toEqual(ids(slice("limassol", "apartment", 2)));
  // Незнакомые значения адреса не ломают страницу.
  await page.goto("/picks/limassol?kind=castle&beds=9");
  await expect.poll(shown).toEqual(ids(slice("limassol")));
});

test("в пустой группе сказано, что хороших вариантов нет и что отсеяно", async ({ page }) => {
  const bare = { ...slice("paphos", "house", 4), checked: 8, groups: [] };
  const feed = { ...data.feed, cities: cities.map((c) => ({ ...c, slices: c.slices.map((s) => (s.kind === "house" && s.beds === 4 ? bare : s)) })) };
  await page.route("**/feed.json*", (route) => route.fulfill({ json: feed }));
  await page.goto("/picks/paphos?kind=house&beds=4");
  await expect(page.getByRole("heading", { name: "Хороших вариантов сейчас нет" })).toBeVisible();
  await expect(page.locator(".notice")).toContainText(/проверили 8\sдомов от четырёх спален/);
  await expect(page.locator(".notice")).toContainText(/слишком дёшево, 7 — сравнение неточное/);
  await expect(page.locator(".notice")).toContainText(/Ещё 2\sварианта стоят ниже середины похожих.*Это обычная цена, а не выгодная/);
  await expect(page.getByRole("link", { name: "Открыть все объекты" })).toHaveAttribute("href", "/?d=paphos&kind=house&beds=4");
  await expect(page.getByRole("button", { name: "4+ спальни, сейчас рекомендаций нет" })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Сбросить выбор" }).click();
  await expect(page).toHaveURL(/\/picks\/paphos$/);
  await expect(page.locator(".pick").first()).toBeVisible();
});

test("вывод о цене в ленте и в карточке объекта один и тот же", async ({ page }) => {
  const shown = cities.flatMap((c) => c.slices.flatMap((s) => s.groups.flatMap((g) => g.items.map((i) => ({ ...i, code: g.code, at: `/picks/${c.district}?${new URLSearchParams({ ...(s.kind && { kind: s.kind }), ...(s.beds && { beds: String(s.beds) }) })}` })))));
  const usual = shown.find((i) => i.why.toLowerCase().includes("цена обычная для района"))!;
  const good = shown.find((i) => i.code === "below")!;
  for (const [{ id, at, why }, verdict] of [[usual, /^Как у похожих$/], [good, /дешевле похожих$/]] as const) {
    await page.goto(at);
    const pick = page.locator(".pick", { has: page.locator(`h3 a[href="/o/${id}"]`) });
    await expect(pick).toContainText(why);
    await pick.locator("h3 a").click();
    await expect(page.locator("#h-worth")).toHaveText(verdict);
  }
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
  await page.route("**/feed.json*", (route) => route.fulfill({ json: { rules, cards: [], cities: cities.map((c) => ({ ...c, slices: c.slices.map((s) => ({ ...s, groups: [] })) })) } }));
  await page.goto("/picks/paphos");
  await expect(page.getByRole("heading", { name: "Хороших вариантов сейчас нет" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Открыть все объекты" })).toHaveAttribute("href", "/?d=paphos");
  await page.unroute("**/feed.json*");
  await page.route("**/feed.json*", (route) => route.abort());
  await page.reload();
  await expect(page.getByRole("button", { name: "Повторить" })).toBeVisible();
  problems.length = 0;
});
