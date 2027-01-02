import { computed, signal } from "@preact/signals";
import type { District } from "../contract";
import { type Filters, format, parse } from "./filters";

export type Page =
  | { name: "map" }
  | { name: "object"; id: number }
  | { name: "areas" }
  | { name: "area"; id: string }
  | { name: "market" }
  | { name: "picks"; district: District }
  | { name: "plans" }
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
  const picks = /^\/picks(?:\/(paphos|limassol))?$/.exec(clean);
  if (picks) return { name: "picks", district: (picks[1] as District | undefined) ?? "paphos" };
  if (clean === "/market") return { name: "market" };
  if (clean === "/plans") return { name: "plans" };
  if (clean === "/about") return { name: "about" };
  return { name: "missing" };
}

export const page = computed(() => pageOf(place.value.path));
export const search = computed(() => place.value.search);
export const query = computed(() => new URLSearchParams(place.value.search));
export const filters = computed(() => parse(place.value.search));
/** На телефоне экран показывает либо список, либо карту. */
export const mobileView = computed<"list" | "map">(() => (query.value.get("view") === "map" ? "map" : "list"));

export type Layer = "objects" | "prices" | "plans";
/** Какие планы показать: всё сразу или одну группу. */
export type PlanGroup = "projects" | "growth" | "limits";
const one = <T extends string>(key: string, values: readonly T[]): T | null => values.find((v) => v === query.value.get(key)) ?? null;
/** Что показывает карта: объекты, цены по районам или планы развития. У открытой карточки слой всегда с объектами. */
export const mapLayer = computed<Layer>(() => (page.value.name === "map" ? one("layer", ["prices", "plans"] as const) : null) ?? "objects");
export const planGroup = computed(() => one<PlanGroup>("show", ["projects", "growth", "limits"]));
/** Район, выбранный на карте цен, или объект на карте планов. */
export const focus = computed(() => (/^[a-z0-9_-]+$/.exec(query.value.get("focus") ?? "")?.[0] ?? null));

interface Entry { y?: number; fromList?: boolean }
const entry = () => (history.state ?? {}) as Entry;
/** Прокрутка окна, которую нужно поставить после смены страницы. */
export const restoreY = signal<number | null>(null);
let listY = 0;

export function go(href: string, { replace = false } = {}): void {
  if (replace) history.replaceState(history.state, "", href);
  else {
    const map = page.value.name === "map";
    const fromList = map || page.value.name === "picks";
    if (map) listY = window.scrollY;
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

type View = { view: "map" | null; layer: Exclude<Layer, "objects"> | null; show: PlanGroup | null; focus: string | null };
const extras = (): View => {
  const layer = one("layer", ["prices", "plans"] as const);
  return { view: query.value.get("view") === "map" ? "map" : null, layer, show: layer === "plans" ? planGroup.value : null, focus: layer && focus.value };
};
export const hrefFor = (f: Filters, path = "/") => `${path}${format(f, extras())}`;
export const objectHref = (id: number) => `/o/${id}${search.value}`;

/** Поменять фильтры на месте. Адрес обновляется без новой записи в истории: «Назад» ведёт на прошлую страницу. */
export function setFilters(patch: Partial<Filters>): void {
  go(hrefFor({ ...filters.value, ...patch }, window.location.pathname), { replace: true });
}

const setView = (patch: Partial<View>, filter: Partial<Filters> = {}, push = false) =>
  go(`${window.location.pathname}${format({ ...filters.value, ...filter }, { ...extras(), ...patch })}`, { replace: !push });

export const setMobileView = (view: "list" | "map", { push = false } = {}) => setView({ view: view === "map" ? "map" : null }, {}, push);
export const setMapLayer = (layer: Layer) => setView({ layer: layer === "objects" ? null : layer, show: null, focus: null }, { at: null });
export const setPlanGroup = (show: PlanGroup | null) => setView({ show, focus: null });
export const setFocus = (id: string | null, patch: Partial<Pick<View, "view" | "show">> = {}) => setView({ focus: id, ...patch });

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
