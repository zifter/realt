import "maplibre-gl/dist/maplibre-gl.css";
import { computed, effect, signal, untracked } from "@preact/signals";
import { addProtocol, AttributionControl, LngLat, Map as MapLibre, Marker, setWorkerUrl, type GeoJSONSource, type LngLatBoundsLike, type TransformConstrainFunction } from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import { useEffect, useRef, useState } from "preact/hooks";
import type { RealtObject } from "../contract";
import type { Box } from "../lib/filters";
import { euro, num, objects as objectsWord, shortEuro } from "../lib/format";
import { title, verdictText } from "../lib/labels";
import { heatFile, plansFile } from "../lib/data";
import { boundsOf, layerOf } from "../lib/heat";
import { type Basis, priceOf, priceText, taxed, withVat } from "../lib/price";
import { planBox, planItem, planItems } from "../lib/plans";
import { filters, focus, go, mapLayer, objectHref, page, planGroup, setFilters, setFocus } from "../lib/route";
import { narrow } from "../lib/screen";
import { area, areaName, basis, byId, hot, matched, setHot, vatRules } from "../lib/state";
import { theme } from "../lib/theme";
import { peers } from "../lib/peers";
import { LEVEL } from "../lib/place";
import { Icon } from "../ui/bits";
import { PlanLegend } from "../ui/PlanLegend";
import { PriceLegend } from "../ui/Prices";
import { circle, Clusters, DEEPEST, type Pin, spread } from "./clusters";
import { PlanLayer } from "./plans";
import { PriceLayer } from "./prices";
import { mapStyle } from "./style";

setWorkerUrl(workerUrl);
addProtocol("gz", async ({ url }, abort) => {
  const response = await fetch(`/${url.slice("gz://".length)}.mvt.gz`, { signal: abort.signal });
  // Пустых плиток в наборе нет: за границей региона хостинг отвечает страницей сайта.
  if (!response.ok || response.headers.get("content-type")?.includes("html")) return { data: new ArrayBuffer(0) };
  // Одни серверы отдают файл как есть, другие сами снимают сжатие. Смотрим на первые байты.
  const body = await response.arrayBuffer();
  const head = new Uint8Array(body, 0, Math.min(2, body.byteLength));
  if (head[0] !== 0x1f || head[1] !== 0x8b) return { data: body };
  return { data: await new Response(new Blob([body]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer() };
});

export const REGION: Box = [34.6, 32.28, 35.07, 33.32];
const toBounds = ([s, w, n, e]: Box): LngLatBoundsLike => [[w, s], [e, n]];
/** Не даёт увести карту туда, где нет плиток: край подложки выглядел бы морем. */
const EDGE = { west: 32.1, east: 33.55, south: 34.42, north: 35.25, widest: 1.9 };
function constrain(size: () => { width: number; height: number }): TransformConstrainFunction {
  const fit = (value: number, low: number, high: number) => (low > high ? (low + high) / 2 : Math.max(low, Math.min(high, value)));
  return (center, zoom) => {
    const { width, height } = size();
    const z = Math.max(7.6, Math.log2((width * 360) / (512 * EDGE.widest)), Math.min(DEEPEST, zoom));
    const halfLng = (width / (512 * 2 ** z)) * 180;
    const halfLat = (height / (512 * 2 ** z)) * 180 * Math.cos((34.8 * Math.PI) / 180);
    return { center: new LngLat(fit(center.lng, EDGE.west + halfLng, EDGE.east - halfLng), fit(center.lat, EDGE.south + halfLat, EDGE.north - halfLat)), zoom: z };
  };
}
const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function boxOf(items: readonly RealtObject[]): Box | null {
  const geo = items.flatMap((o) => (o.geo ? [o.geo] : []));
  if (!geo.length) return null;
  const lat = geo.map((g) => g.lat);
  const lng = geo.map((g) => g.lng);
  const pad = 0.004;
  return [Math.min(...lat) - pad, Math.min(...lng) - pad, Math.max(...lat) + pad, Math.max(...lng) + pad];
}

function describe(pin: Pin, by: Basis): string {
  if (pin.object) {
    const o = pin.object;
    return [priceText(o, by), title(o), areaName(o.area_id), verdictText(o.valuation.verdict, o.valuation.diff_pct), LEVEL[pin.level]].filter(Boolean).join(", ");
  }
  return `${objectsWord(pin.ids.length)}${pin.minPrice == null ? "" : `, от ${euro(pin.minPrice)}`}${pin.level === "area" ? `, ${LEVEL.area}${pin.vague < pin.ids.length ? ` у ${num(pin.vague)}` : ""}` : ""}`;
}

/** Вторая строка метки: другая цена того же объекта или вопрос о налоге. Главная цена всегда первая и крупнее. */
function second(o: RealtObject, by: Basis): string | null {
  if (taxed(o)) return by === "full" ? `${shortEuro(o.price_eur!)} + НДС` : `${shortEuro(o.full_eur!)} с НДС`;
  return o.vat_likely && o.price_eur != null ? "НДС?" : null;
}

function draw(button: HTMLButtonElement, pin: Pin, by: Basis): void {
  const text = document.createElement("span");
  if (pin.object) {
    const price = priceOf(pin.object, by);
    const more = second(pin.object, by);
    button.className = `pin pin-${pin.object.valuation.verdict}`;
    text.textContent = price == null ? "?" : shortEuro(price);
    button.replaceChildren(text);
    if (more) {
      const small = document.createElement("small");
      small.textContent = more;
      button.append(small);
    }
  } else {
    button.className = "pin pin-many";
    const n = document.createElement("b");
    n.textContent = num(pin.ids.length);
    text.textContent = pin.minPrice == null ? "" : `от ${shortEuro(pin.minPrice)}`;
    const mix = document.createElement("i");
    for (const v of ["below", "near", "above", "insufficient"] as const) {
      if (!pin.mix[v]) continue;
      const part = document.createElement("span");
      part.className = `mix-${v}`;
      part.style.flexGrow = String(pin.mix[v]);
      mix.append(part);
    }
    button.replaceChildren(n, text, mix);
  }
  // Форма говорит о точности: с хвостиком — дом или улица, без него — квартал, пунктир — только район.
  button.classList.add(`pin-${pin.level}`);
  button.setAttribute("aria-label", describe(pin, by));
}

const pointed = (pin: Pin) => pin.object != null && (pin.level === "complex" || pin.level === "street");

/** Просьба извне: показать на карте все подходящие объекты. */
export const showAll = signal(0);

export default function MapView({ onReady }: { onReady: () => void }) {
  const holder = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const start = filters.peek().box;
    const node = holder.current!;
    const map = new MapLibre({
      container: node,
      style: mapStyle(theme.peek()),
      bounds: toBounds(start ?? REGION),
      transformConstrain: constrain(() => ({ width: node.clientWidth || 600, height: node.clientHeight || 600 })),
      maxZoom: DEEPEST,
      attributionControl: false,
      dragRotate: false,
      pitchWithRotate: false,
      touchPitch: false,
      fadeDuration: 0,
      locale: { "Map.Title": "Карта объектов", "AttributionControl.ToggleAttribution": "Источники карты" },
    });
    map.touchZoomRotate.disableRotation();
    map.keyboard.disableRotation();
    map.addControl(new AttributionControl({ compact: true }), "bottom-right");

    let clusters = new Clusters([]);
    const prices = new PriceLayer(map, setFocus);
    const plans = new PlanLayer(map, setFocus);
    const markers = new Map<string, { marker: Marker; button: HTMLButtonElement; pin: Pin }>();
    const ready = signal(false);
    let silent = false; // карту двигает код, а не человек: адрес не трогаем
    let resized = false;
    let zoomLevel = NaN;

    const box = (): Box => {
      const b = map.getBounds();
      return [b.getSouth(), b.getWest(), b.getNorth(), b.getEast()];
    };

    const press = (key: string) => {
      const pin = markers.get(key)?.pin;
      if (!pin) return;
      if (pin.object) return go(objectHref(pin.object.id));
      const target = pin.stacked ? DEEPEST + 1 : clusters.expansionZoom(pin.clusterId!);
      if (pin.stacked || target <= map.getZoom()) {
        const geo = byId.peek().get(pin.ids[0]!)!.geo!;
        document.dispatchEvent(new CustomEvent("realt:stack", { detail: [geo.lat, geo.lng] }));
      } else map.easeTo({ center: [pin.lng, pin.lat], zoom: target + 0.2, animate: !calm(), duration: 450 });
    };

    const highlight = () => {
      const p = page.peek();
      const chosen = p.name === "object" ? p.id : null;
      const ids = hot.peek();
      const near = peers.peek();
      for (const { button, pin } of markers.values()) {
        button.toggleAttribute("data-hot", ids.size > 0 && pin.ids.some((id) => ids.has(id)));
        button.toggleAttribute("data-chosen", chosen != null && pin.ids.includes(chosen));
        button.toggleAttribute("data-peer", near.size > 0 && pin.ids.some((id) => near.has(id)));
      }
      node.toggleAttribute("data-dim", chosen != null);
    };

    const render = () => {
      const view = box();
      const dLat = (view[2] - view[0]) * 0.15;
      const dLng = (view[3] - view[1]) * 0.15;
      const pins = clusters.pins([view[0] - dLat, view[1] - dLng, view[2] + dLat, view[3] + dLng], map.getZoom());
      const keep = new Set(pins.map((p) => p.key));
      for (const [key, { marker }] of markers) if (!keep.has(key)) { marker.remove(); markers.delete(key); }
      for (const pin of pins) {
        const known = markers.get(pin.key);
        if (known) {
          known.pin = pin;
          known.marker.setLngLat([pin.lng, pin.lat]);
          continue;
        }
        const button = document.createElement("button");
        button.type = "button";
        // Клавиатура ходит по списку: он полностью повторяет карту, и сотня остановок Tab не нужна.
        button.tabIndex = -1;
        draw(button, pin, basis.peek());
        button.addEventListener("click", (e) => { e.stopPropagation(); press(pin.key); });
        button.addEventListener("pointerenter", (e) => e.pointerType === "mouse" && setHot(markers.get(pin.key)?.pin.ids ?? []));
        button.addEventListener("pointerleave", () => setHot([]));
        const marker = new Marker({ element: button, anchor: pointed(pin) ? "bottom" : "center" }).setLngLat([pin.lng, pin.lat]).addTo(map);
        markers.set(pin.key, { marker, button, pin });
      }
      const shown = [...markers.values()];
      const shift = spread(shown.map(({ pin }) => {
        const { x, y } = map.project([pin.lng, pin.lat]);
        return { x, y, many: pin.object == null, two: pin.object != null && second(pin.object, basis.peek()) != null };
      }));
      shown.forEach(({ marker }, i) => marker.setOffset([0, shift[i]!]));
      zoomLevel = Math.floor(map.getZoom());
      highlight();
    };

    map.on("zoom", () => {
      if (Math.floor(map.getZoom()) === zoomLevel) return;
      render();
      prices.label();
      plans.label();
    });
    map.on("moveend", () => {
      render();
      prices.label();
      plans.label();
      // Экран поменял размер: выбранная область остаётся точной, но сама по себе не появляется.
      const skip = silent || (resized && !filters.peek().box);
      silent = resized = false;
      if (!skip) setFilters({ box: box().map((v) => +v.toFixed(4)) as unknown as Box, at: null });
    });
    map.on("resize", () => { resized = true; });
    map.once("load", () => { ready.value = true; onReady(); });

    /** Кнопки и источники карты сверху, легенда снизу не должны закрывать место, на которое смотрим. */
    const margins = () => {
      const legend = node.parentElement?.querySelector<HTMLElement>(".legend, .price-legend")?.offsetHeight ?? 0;
      // Метки объектов собраны в группы и терпят соседство с кнопками, а лишние поля отодвинули бы карту и слили группы.
      if (mapLayer.peek() === "objects") return node.clientHeight < 360 ? 20 : narrow.matches ? { top: 60, bottom: 72, left: 40, right: 40 } : { top: 48, bottom: legend + 28, left: 48, right: 48 };
      const side = narrow.matches ? 40 : 100;
      return node.clientHeight < legend + 330 || node.clientWidth < side * 3 ? 20 : { top: narrow.matches ? 104 : 70, bottom: legend + (narrow.matches ? 90 : 30), left: side, right: side };
    };
    const move = (target: Box, animate = !calm()) => {
      silent = true;
      map.fitBounds(toBounds(target), { padding: margins(), maxZoom: 15, animate, duration: 500 });
    };

    /** Подводит карту к точке, если её не видно: она за краем, а на телефоне ещё под кнопками сверху или под карточкой снизу. */
    const approach = ([lat, lng]: readonly [number, number], least: number, zoom: number, card: number, quiet: boolean) => {
      const height = node.clientHeight;
      const [top, bottom] = narrow.matches && height > card + 280 ? [104, height - card - 100] : [0, height];
      const { x, y } = map.project([lng, lat]);
      if (map.getZoom() >= least && x > 0 && x < node.clientWidth && y > top && y < bottom) return;
      if (quiet) silent = true;
      map.easeTo({ center: [lng, lat], zoom: Math.max(map.getZoom(), zoom), offset: [0, (top + bottom - height) / 2], animate: !calm(), duration: 500 });
    };

    /** Показывает линию или контур целиком, не пряча под карточкой: она слева на широком экране и снизу на узком. */
    const reveal = (box: Box) => {
      const [width, height] = [node.clientWidth, node.clientHeight];
      // Место карточки повторяет plans.css.
      const padding = window.matchMedia("(min-width: 1180px)").matches ? { top: 70, bottom: 60, left: 410, right: 70 }
        : height <= 420 ? 20
          : narrow.matches ? { top: 60, bottom: Math.min(window.innerHeight * 0.42, height - 200) + 90, left: 24, right: 130 } : { top: 110, bottom: height * 0.48 + 24, left: 40, right: 40 };
      const camera = map.cameraForBounds(toBounds(box), { padding, maxZoom: 14 });
      if (!camera?.center) return;
      const [sw, ne] = [map.project([box[1], box[0]]), map.project([box[3], box[2]])];
      const edge = typeof padding === "number" ? { top: 20, bottom: 20, left: 20, right: 20 } : padding;
      const seen = sw.x >= edge.left && ne.x <= width - edge.right && ne.y >= edge.top && sw.y <= height - edge.bottom;
      // Уже видно и не мелко: вид, который выбрал человек, не трогаем.
      if (seen && map.getZoom() >= Math.min(12, camera.zoom! - 1.5)) return;
      map.easeTo({ ...camera, animate: !calm(), duration: 500 });
    };

    const spot = (o: RealtObject | null) => {
      const source = map.getSource("spot") as GeoJSONSource | undefined;
      source?.setData({
        type: "FeatureCollection",
        features: o?.geo ? [{ type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [circle(o.geo.lat, o.geo.lng, o.geo.radius_m)] } }] : [],
      });
    };

    // Отдельно от остальных фильтров: область карты в адресе меняется при каждом движении, а слой — нет.
    const kind = computed(() => filters.value.kind);
    const district = computed(() => filters.value.district);
    const heat = () => {
      const state = heatFile.signal.value;
      const layer = mapLayer.value === "prices" && state.state === "ready" ? layerOf(state.value, kind.value) : null;
      if (!layer || state.state !== "ready") return null;
      const areas = layer.areas.filter((r) => !district.value || area(r.area_id)?.district === district.value);
      return { file: state.value, layer: { ...layer, areas } };
    };
    const planned = computed(() => {
      const state = plansFile.signal.value;
      return mapLayer.value === "plans" && state.state === "ready" ? planItems(state.value, planGroup.value, district.value) : null;
    });
    /** Всё, что сейчас на карте: подходящие объекты, районы с ценами или планы. Заповедник и база больше городов, по ним не равняемся. */
    const everything = (): Box | null => {
      if (planned.value) return planBox(planned.value.filter((x) => x.role !== "limit" || planGroup.value === "limits").map((x) => x.it.geometry));
      const shown = heat();
      return shown ? boundsOf(shown.layer.areas, area, district.value, shown.file.grid) : boxOf(matched.value);
    };

    let shownFocus: string | null = null;
    let shownPlan: string | null = null;
    let shownScope = `${filters.peek().district}|${filters.peek().areas}`;
    let shownObject: number | null = null;
    let shownTheme = theme.peek();
    let shownBasis = basis.peek();
    // Ссылка с округом или районом, но без области карты: открываемся сразу на нём.
    let settled = Boolean(start) || !(filters.peek().district || filters.peek().areas.length);
    const stop = [
      effect(() => {
        // Готовые метки живут, пока состав тот же. Сменилась главная цена — рисуем их заново.
        if (basis.value !== shownBasis) {
          shownBasis = basis.value;
          for (const { marker } of markers.values()) marker.remove();
          markers.clear();
        }
        clusters = new Clusters(mapLayer.value === "objects" ? matched.value : [], basis.value);
        render();
      }),
      effect(() => {
        const shown = heat();
        if (!ready.value) return;
        const chosen = shown && focus.value;
        prices.show(shown && { ...shown, theme: theme.value, chosen, area });
        const center = chosen && chosen !== shownFocus ? area(chosen)?.center : null;
        shownFocus = chosen;
        // Область попадает в адрес: переключив слой на объекты, человек увидит те, что рядом с этим районом.
        if (center) approach([center[0]!, center[1]!], 11, 12, 200, false);
      }),
      effect(() => {
        const items = planned.value;
        if (!ready.value) return;
        const chosen = items && focus.value;
        plans.show(items && { items, chosen, theme: theme.value });
        const state = plansFile.signal.peek();
        const item = chosen && chosen !== shownPlan && state.state === "ready" ? planItem(state.value, chosen) : null;
        shownPlan = chosen;
        if (item) reveal(planBox([item.it.geometry], 0.002)!);
      }),
      effect(() => {
        const target = settled || !ready.value ? null : everything();
        if (!target) return;
        settled = true;
        if (!focus.peek() && page.peek().name !== "object") move(target, false);
      }),
      effect(() => { void hot.value; void peers.value; void page.value; highlight(); }),
      // Выбор округа или района — единственный фильтр, который сам двигает карту.
      effect(() => {
        const f = filters.value;
        const scope = `${f.district}|${f.areas}`;
        if (scope === shownScope) return;
        shownScope = scope;
        const target = f.district || f.areas.length ? untracked(everything) : REGION;
        if (target) move(target);
      }),
      effect(() => {
        if (!showAll.value) return;
        const target = untracked(everything);
        if (target) move(target);
      }),
      effect(() => {
        const p = page.value;
        const o = p.name === "object" ? byId.value.get(p.id) : undefined;
        if (!ready.value) return;
        spot(o ?? null);
        if (!o?.geo || shownObject === o.id) { if (!o) shownObject = null; return; }
        shownObject = o.id;
        // Карту не трогаем, если объект и так виден: человек уже выбрал удобный вид.
        approach([o.geo.lat, o.geo.lng], 12, 13, 150, true);
      }),
      effect(() => {
        if (theme.value === shownTheme) return;
        shownTheme = theme.value;
        map.setStyle(mapStyle(shownTheme));
        map.once("styledata", () => { const p = page.peek(); spot(p.name === "object" ? (byId.peek().get(p.id) ?? null) : null); prices.paint(); plans.paint(); });
      }),
    ];
    const zoom = (event: Event) => {
      const step = (event as CustomEvent<number>).detail;
      map.easeTo({ zoom: map.getZoom() + step, duration: 200, animate: !calm() });
    };
    node.addEventListener("realt:zoom", zoom);
    return () => {
      node.removeEventListener("realt:zoom", zoom);
      stop.forEach((f) => f());
      setHot([]);
      map.remove();
    };
  }, []);

  return (
    <div class="map-pane">
      <div class="map-canvas" ref={holder} />
      <div class="map-tools">
        <button type="button" class="tool" aria-label="Приблизить" onClick={() => holder.current?.dispatchEvent(new CustomEvent("realt:zoom", { detail: 1 }))}>+</button>
        <button type="button" class="tool" aria-label="Отдалить" onClick={() => holder.current?.dispatchEvent(new CustomEvent("realt:zoom", { detail: -1 }))}>−</button>
        <button type="button" class="tool tool-wide" onClick={() => (setFilters({ ...filters.peek(), box: null, at: null }), showAll.value++)}>Показать всё</button>
      </div>
      {mapLayer.value === "prices" ? <PriceLegend /> : mapLayer.value === "plans" ? <PlanLegend /> : <Legend />}
    </div>
  );
}

/** На телефоне легенда свёрнута в одну строку: целиком она закрывала бы метки в углу карты. */
function Legend() {
  const [open, setOpen] = useState(false);
  return (
    <div class="legend" data-open={open ? "" : undefined}>
      <button type="button" class="legend-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Свернуть" : <><i class="mix-below" />дешевле<i class="mix-above" />дороже<span class="sr-only">, все обозначения</span></>}<Icon name="down" />
      </button>
      <p>{basis.value === "full" ? `Цены ${withVat(vatRules.value)}` : "Цены из объявлений"}</p>
      <ul aria-label="Цвет — цена относительно похожих, форма — точность места">
        <li><i class="mix-below" />дешевле похожих</li>
        <li><i class="mix-near" />как у похожих</li>
        <li><i class="mix-above" />дороже</li>
        <li><i class="mix-insufficient" />мало данных</li>
        <li class="only-wide"><b class="mark mark-exact" />дом или улица</li>
        <li class="only-wide"><b class="mark" />квартал</li>
        <li><b class="mark mark-area" />только район</li>
      </ul>
    </div>
  );
}

