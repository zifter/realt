import type { ComponentType } from "preact";
import { lazy, Suspense } from "preact/compat";
import { useEffect, useRef, useState } from "preact/hooks";
import { areasFile, heatFile, objectsFile, plansFile } from "../lib/data";
import { num } from "../lib/format";
import { title } from "../lib/labels";
import { filters, focus, go, hrefFor, mapLayer, mobileView, objectHref, page, setFilters, setMobileView } from "../lib/route";
import { narrow, refocus } from "../lib/screen";
import { byId, listed } from "../lib/state";
import { Icon, Notice, Scale, Skeleton, VerdictText } from "../ui/bits";
import { FilterBar } from "../ui/FilterBar";
import { ObjectList } from "../ui/ObjectList";
import { PriceLine, where } from "../ui/ObjectRow";
import { LayerSwitch, PlanBar, PriceBar, PriceCard, PriceList } from "../ui/Prices";
import { ObjectPage } from "./ObjectPage";

// Планы нужны не всем: код и данные приходят, только когда слой открыли.
const PlanList = lazy(() => import("../ui/Plans").then((m) => ({ default: m.PlanList })));
const PlanCard = lazy(() => import("../ui/Plans").then((m) => ({ default: m.PlanCard })));
/** Слой карты: фильтры, заголовок страницы и название кнопки «Список» на телефоне. */
const LAYERS = {
  objects: { Bar: FilterBar, title: "Жильё на продажу", list: null },
  prices: { Bar: PriceBar, title: "Цены на жильё по районам", list: "Список районов" },
  plans: { Bar: PlanBar, title: "Планы развития", list: "Список планов" },
} as const;

type MapComponent = ComponentType<{ onReady: () => void }>;

/** Карта весит больше всего остального сайта, поэтому приходит после списка, а на телефоне — только по запросу. */
function MapSlot() {
  const [View, setView] = useState<MapComponent | null>(null);
  const [failed, setFailed] = useState(false);
  const [ready, setReady] = useState(false);
  const [phone, setPhone] = useState(narrow.matches);
  const [tryNumber, setTry] = useState(0);
  useEffect(() => {
    const change = () => setPhone(narrow.matches);
    narrow.addEventListener("change", change);
    return () => narrow.removeEventListener("change", change);
  }, []);
  const wanted = !phone || mobileView.value === "map";
  const loaded = objectsFile.signal.value.state !== "loading";
  useEffect(() => {
    if (!wanted || !loaded || View) return;
    let alive = true;
    setFailed(false);
    const canvas = document.createElement("canvas");
    if (!canvas.getContext("webgl2")) return setFailed(true);
    import("../map/MapView").then((m) => alive && setView(() => m.default), () => alive && setFailed(true));
    return () => { alive = false; };
  }, [wanted, loaded, tryNumber]);
  if (failed)
    return (
      <Notice title="Карта не открылась" actions={<button type="button" class="button" onClick={() => setTry((n) => n + 1)}>Повторить</button>}>
        <p>Список и фильтры работают без неё.</p>
      </Notice>
    );
  return (
    <>
      {View && wanted ? <View onReady={() => setReady(true)} /> : null}
      {ready ? null : <p class="map-wait" role="status">Загружаем карту</p>}
    </>
  );
}

/** На телефоне выбранный на карте объект показываем карточкой внизу, не закрывая карту. */
function Peek({ id }: { id: number }) {
  const o = byId.value.get(id);
  if (!o) return null;
  return (
    <div class="peek">
      <a class="peek-link" href={objectHref(id).replace(/([?&])view=map&?/, "$1").replace(/[?&]$/, "")}>
        <PriceLine o={o} />
        <span>{title(o)}</span>
        <span class="muted">{where(o)}</span>
        <span class="peek-worth"><Scale diff={o.valuation.diff_pct} verdict={o.valuation.verdict} confidence={o.valuation.confidence} /><VerdictText o={o} /></span>
      </a>
      <button type="button" class="icon-button" aria-label="Закрыть" onClick={() => go(hrefFor(filters.peek()), { replace: true })}><Icon name="close" /></button>
    </div>
  );
}

export function HomePage() {
  objectsFile.load();
  areasFile.load();
  const p = page.value;
  const id = p.name === "object" ? p.id : null;
  const view = mobileView.value;
  const layer = mapLayer.value;
  const { Bar, title: heading, list } = LAYERS[layer];
  if (layer === "prices") heatFile.load();
  if (layer === "plans") plansFile.load();
  const last = useRef<number | null>(null);
  useEffect(() => {
    // Закрыли карточку: фокус возвращается на строку, с которой её открыли.
    if (id == null && last.current != null) refocus(document.getElementById(`o${last.current}`));
    last.current = id;
  }, [id]);
  useEffect(() => {
    // Нажали на точку, где стоят все объекты района: показываем их списком.
    const stack = (e: Event) => {
      const at = (e as CustomEvent<[number, number]>).detail;
      if (narrow.matches) go(hrefFor({ ...filters.peek(), at }).replace(/([?&])view=map/, "$1").replace(/[?&]$/, "").replace("?&", "?"));
      else {
        if (page.peek().name === "object") go(hrefFor({ ...filters.peek(), at }));
        else setFilters({ at });
        document.querySelector(".list-pane")?.scrollTo(0, 0);
      }
    };
    document.addEventListener("realt:stack", stack);
    return () => document.removeEventListener("realt:stack", stack);
  }, []);
  return (
    <div class="home" data-view={view} data-object={id == null ? undefined : ""} data-layer={layer}>
      <Bar />
      <main class="split" id="main">
        {id == null ? <h1 class="sr-only">{heading}: Пафос и Лимассол</h1> : null}
        <div class="list-pane" hidden={id != null}>{layer === "objects" ? <ObjectList /> : layer === "prices" ? <PriceList /> : <Suspense fallback={<Skeleton rows={8} />}><PlanList /></Suspense>}</div>
        {id == null ? null : <div class="object-pane" key={id}><ObjectPage id={id} /></div>}
        <section class="map-slot" aria-label="Карта"><MapSlot />{id == null ? <LayerSwitch className="on-map" /> : null}<div aria-live="polite">{!focus.value ? null : layer === "prices" ? <PriceCard /> : layer === "plans" ? <Suspense fallback={null}><PlanCard /></Suspense> : null}</div>{id != null && view === "map" ? <Peek id={id} /> : null}</section>
      </main>
      <button type="button" class="switch only-narrow" onClick={() => setMobileView(view === "map" ? "list" : "map")}>
        <Icon name={view === "map" ? "list" : "map"} />{view !== "map" ? "Карта" : (list ?? `Список · ${num(listed.value.length)}`)}
      </button>
    </div>
  );
}
