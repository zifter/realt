import { computed, signal } from "@preact/signals";
import { type Filters, format, parse } from "./filters";

export type Page =
  | { name: "map" }
  | { name: "object"; id: number }
  | { name: "areas" }
  | { name: "area"; id: string }
  | { name: "market" }
  | { name: "about" }
  | { name: "missing" };

const read = () => ({ path: window.location.pathname, search: window.location.search });
const place = signal(read());

export function pageOf(path: string): Page {
  const clean = path.replace(/\/+$/, "") || "/";
  if (clean === "/") return { name: "map" };
  const object = /^\/o\/(\d{1,9})$/.exec(clean);
  if (object) return { name: "object", id: Number(object[1]) };
  const area = /^\/areas\/([a-z0-9_-]+)$/.exec(clean);
  if (area) return { name: "area", id: area[1]! };
  if (clean === "/areas") return { name: "areas" };
  if (clean === "/market") return { name: "market" };
  if (clean === "/about") return { name: "about" };
  return { name: "missing" };
}

export const page = computed(() => pageOf(place.value.path));
export const search = computed(() => place.value.search);
export const query = computed(() => new URLSearchParams(place.value.search));
export const filters = computed(() => parse(place.value.search));
/** На телефоне экран показывает либо список, либо карту. */
export const mobileView = computed<"list" | "map">(() => (query.value.get("view") === "map" ? "map" : "list"));

interface Entry { y?: number; fromList?: boolean }
const entry = () => (history.state ?? {}) as Entry;
/** Прокрутка окна, которую нужно поставить после смены страницы. */
export const restoreY = signal<number | null>(null);
let listY = 0;

export function go(href: string, { replace = false } = {}): void {
  if (replace) history.replaceState(history.state, "", href);
  else {
    const fromList = page.value.name === "map";
    if (fromList) listY = window.scrollY;
    history.replaceState({ ...entry(), y: window.scrollY }, "");
    history.pushState({ fromList } satisfies Entry, "", href);
    restoreY.value = window.location.pathname === "/" ? listY : 0;
  }
  place.value = read();
}

/** «К списку»: шаг назад, если карточку открыли из списка, иначе новый переход с теми же фильтрами. */
export function closeObject(): void {
  if (entry().fromList) history.back();
  else go(`/${window.location.search}`);
}

const extras = () => ({ view: query.value.get("view") });
export const hrefFor = (f: Filters, path = "/") => `${path}${format(f, extras())}`;
export const objectHref = (id: number) => `/o/${id}${search.value}`;

/** Поменять фильтры на месте. Адрес обновляется без новой записи в истории: «Назад» ведёт на прошлую страницу. */
export function setFilters(patch: Partial<Filters>): void {
  go(hrefFor({ ...filters.value, ...patch }, window.location.pathname), { replace: true });
}

export function setMobileView(view: "list" | "map", { push = false } = {}): void {
  const path = window.location.pathname;
  go(`${path}${format(filters.value, { view: view === "map" ? "map" : null })}`, { replace: !push });
}

export function startRouter(): void {
  history.scrollRestoration = "manual";
  window.addEventListener("popstate", () => {
    restoreY.value = entry().y ?? 0;
    place.value = read();
  });
  // Обычные ссылки внутри сайта открываем без перезагрузки.
  document.addEventListener("click", (event) => {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const link = (event.target as Element).closest?.("a");
    if (!link || link.target || link.hasAttribute("download") || link.origin !== window.location.origin) return;
    if (link.pathname === window.location.pathname && link.hash) return;
    event.preventDefault();
    go(link.pathname + link.search + link.hash);
  });
}
