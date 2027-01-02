import { signal, type ReadonlySignal } from "@preact/signals";
import type { Plans } from "../plans-contract";
import type { AreasFile, Export, FeedFile, HeatFile, Manifest, MarketFile, MethodFile, ObjectFile, ObjectsFile, OfficialFile, SourcesFile, TrendsFile } from "../contract";

export type Loaded<T> = { state: "loading" } | { state: "ready"; value: T } | { state: "missing" } | { state: "error" };
export interface Resource<T> { signal: ReadonlySignal<Loaded<T>>; load(): void; retry(): void }

class Missing extends Error {}

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(`/data/${path}`, { signal: AbortSignal.timeout(20_000) });
  // Хостинг одностраничного сайта отвечает на неизвестный адрес страницей index.html с кодом 200.
  if (response.status === 404 || response.headers.get("content-type")?.includes("html")) throw new Missing();
  if (!response.ok) throw new Error(String(response.status));
  return (await response.json()) as T;
}

function resource<T>(path: string): Resource<T> {
  const state = signal<Loaded<T>>({ state: "loading" });
  let started = false;
  const run = async () => {
    try {
      state.value = { state: "ready", value: await getJson<T>(path) };
    } catch (error) {
      // Сами не повторяем: load() зовут при отрисовке, и без сети запросы пошли бы по кругу. Повтор — по кнопке.
      state.value = { state: error instanceof Missing ? "missing" : "error" };
    }
  };
  return {
    signal: state,
    load() {
      if (!started) {
        started = true;
        void run();
      }
    },
    retry() {
      state.value = { state: "loading" };
      started = true;
      void run();
    },
  };
}

export const manifest = resource<Manifest>("manifest.json");
export const objectsFile = resource<ObjectsFile>("objects.json");
export const areasFile = resource<AreasFile>("areas.json");
export const marketFile = resource<MarketFile>("market.json");
export const heatFile = resource<HeatFile>("heat.json");
export const feedFile = resource<FeedFile>("feed.json");
export const trendsFile = resource<TrendsFile>("trends.json");
export const officialFile = resource<OfficialFile>("official.json");
export const methodFile = resource<MethodFile>("method.json");
export const sourcesFile = resource<SourcesFile>("sources.json");
/** Планы развития: файл из репозитория, с ежедневной выгрузкой не связан. */
export const plansFile = resource<Plans>("plans.json");

const cards = new Map<number, Resource<ObjectFile>>();
export function card(id: number): Resource<ObjectFile> {
  let found = cards.get(id);
  if (!found) cards.set(id, (found = resource<ObjectFile>(`objects/${id}.json`)));
  return found;
}

export type { Export };
