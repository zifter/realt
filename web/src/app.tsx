import { type ComponentType, lazy, Suspense } from "preact/compat";
import { useEffect, useLayoutEffect } from "preact/hooks";
import { manifest, objectsFile } from "./lib/data";
import { ago, dateTime } from "./lib/format";
import { page, restoreY } from "./lib/route";
import { freshness, now } from "./lib/state";
import { theme, toggleTheme } from "./lib/theme";
import { HomePage } from "./pages/HomePage";
import { Icon, Notice, Skeleton } from "./ui/bits";

const pick = <P,>(load: () => Promise<ComponentType<P>>) => lazy(() => load().then((c) => ({ default: c })));
const AreasPage = pick(() => import("./pages/AreasPage").then((m) => m.AreasPage));
const AreaPage = pick(() => import("./pages/AreaPage").then((m) => m.AreaPage));
const PicksPage = pick(() => import("./pages/PicksPage").then((m) => m.PicksPage));
const MarketPage = pick(() => import("./pages/MarketPage").then((m) => m.MarketPage));
const PlansPage = pick(() => import("./pages/PlansPage").then((m) => m.PlansPage));
const AboutPage = pick(() => import("./pages/AboutPage").then((m) => m.AboutPage));

const LINKS = [["/", "Карта"], ["/picks", "Рекомендации"], ["/areas", "Районы"], ["/market", "Рынок"], ["/about", "О данных"]] as const;
const TITLES = { map: "Realt: жильё в Пафосе и Лимассоле", object: null, areas: "Районы — Realt", area: "Район — Realt", market: "Рынок — Realt", picks: null, plans: "Куда растут Лимассол и Пафос — Realt", about: "О данных — Realt", missing: "Нет такой страницы — Realt" };

function Header() {
  const p = page.value;
  const at = { map: "/", object: "/", areas: "/areas", area: "/areas", market: "/market", picks: "/picks", plans: "/areas", about: "/about", missing: "" }[p.name];
  const fresh = freshness.value;
  return (
    <header class="top">
      <a class="skip" href="#main">К содержанию</a>
      <a class="logo" href="/" aria-label="Realt, на главную"><span class="logo-mark" aria-hidden="true" />Realt</a>
      <nav aria-label="Разделы">{LINKS.map(([href, name]) => <a key={href} href={href} data-name={name} aria-current={at === href ? "page" : undefined}>{name}</a>)}</nav>
      {fresh ? <a class="fresh" href="/about" data-stale={fresh.stale ? "" : undefined} title={`Обход закончился ${dateTime(fresh.at)}`}>обновлено {ago(fresh.at, now.value)}</a> : <span class="fresh" />}
      <button type="button" class="icon-button" aria-label={theme.value === "dark" ? "Светлая тема" : "Тёмная тема"} onClick={toggleTheme}><Icon name={theme.value === "dark" ? "sun" : "moon"} /></button>
    </header>
  );
}

function Banners() {
  const fresh = freshness.value;
  if (!fresh?.synthetic && !fresh?.stale) return null;
  return (
    <aside class="banners" aria-label="Состояние данных">
      {fresh.synthetic ? <p class="banner banner-test">Тестовые данные: объекты и цены придуманы</p> : null}
      {fresh.stale ? <p class="banner" role="status">Данные устарели: последний обход закончился {dateTime(fresh.at)}. Цены и наличие могли измениться.</p> : null}
    </aside>
  );
}

export function App() {
  const p = page.value;
  useEffect(() => {
    manifest.load();
    const tick = () => (now.value = Date.now());
    const timer = setInterval(tick, 60_000);
    document.addEventListener("visibilitychange", tick);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", tick); };
  }, []);
  useEffect(() => { const t = TITLES[p.name]; if (t) document.title = t; }, [p.name]);
  const y = restoreY.value;
  const ready = objectsFile.signal.value.state;
  useLayoutEffect(() => {
    if (y == null) return;
    window.scrollTo(0, y);
    restoreY.value = null;
  }, [y, ready]);
  const home = p.name === "map" || p.name === "object";
  return (
    <>
      <Header />
      <Banners />
      {home ? <HomePage /> : (
        <Suspense fallback={<main class="page" id="main"><Skeleton rows={8} /></main>}>
          {p.name === "areas" ? <AreasPage /> : p.name === "area" ? <AreaPage key={p.id} id={p.id} /> : p.name === "market" ? <MarketPage /> : p.name === "picks" ? <PicksPage district={p.district} /> : p.name === "plans" ? <PlansPage /> : p.name === "about" ? <AboutPage /> : (
            <main class="page" id="main"><Notice main title="Такой страницы нет" actions={<a class="button button-main" href="/">Открыть карту</a>}><p>Проверьте адрес или вернитесь к объектам.</p></Notice></main>
          )}
        </Suspense>
      )}
    </>
  );
}
