import type { ComponentType } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { areasFile, objectsFile } from "../lib/data";
import { euro, num } from "../lib/format";
import { title } from "../lib/labels";
import { filters, go, hrefFor, mobileView, objectHref, page, setFilters, setMobileView } from "../lib/route";
import { byId, listed } from "../lib/state";
import { Icon, Notice, Scale, VerdictText } from "../ui/bits";
import { FilterBar } from "../ui/FilterBar";
import { ObjectList } from "../ui/ObjectList";
import { where } from "../ui/ObjectRow";
import { ObjectPage } from "./ObjectPage";

const narrow = window.matchMedia("(max-width: 719px)");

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
        <span class="peek-price">{o.price_eur == null ? "Цена не указана" : euro(o.price_eur)}</span>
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
  const last = useRef<number | null>(null);
  useEffect(() => {
    // Закрыли карточку: фокус возвращается на строку, с которой её открыли.
    if (id == null && last.current != null) document.getElementById(`o${last.current}`)?.focus({ preventScroll: true });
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
    <div class="home" data-view={view} data-object={id == null ? undefined : ""}>
      <FilterBar />
      <main class="split" id="main">
        {id == null ? <h1 class="sr-only">Жильё на продажу: Пафос и Лимассол</h1> : null}
        <div class="list-pane" hidden={id != null}><ObjectList /></div>
        {id == null ? null : <div class="object-pane" key={id}><ObjectPage id={id} /></div>}
        <section class="map-slot" aria-label="Карта"><MapSlot />{id != null && view === "map" ? <Peek id={id} /> : null}</section>
      </main>
      <button type="button" class="switch only-narrow" onClick={() => setMobileView(view === "map" ? "list" : "map")}>
        <Icon name={view === "map" ? "list" : "map"} />{view === "map" ? `Список · ${num(listed.value.length)}` : "Карта"}
      </button>
    </div>
  );
}
