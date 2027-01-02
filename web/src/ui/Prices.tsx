import type { ComponentChildren } from "preact";
import { useEffect, useRef } from "preact/hooks";
import type { District, HeatArea, HeatFile, HeatLayer, Kind } from "../contract";
import { areasFile, heatFile } from "../lib/data";
import { EMPTY, format } from "../lib/filters";
import { count, num, objects as objectsWord, plural, ppm2, signed } from "../lib/format";
import { halfText, homeText, layerOf, levelText, limitText, middleOf, tone } from "../lib/heat";
import { DISTRICT, KINDS } from "../lib/labels";
import { filters, focus, mapLayer, type PlanGroup, planGroup, setFilters, setFocus, setMapLayer, setPlanGroup } from "../lib/route";
import { narrow, refocus } from "../lib/screen";
import { all, area as areaOf } from "../lib/state";
import { theme } from "../lib/theme";
import { Icon, Ready } from "./bits";
import { Choice } from "./FilterBar";

const adverts = (n: number) => count(n, "объявлению", "объявлениям", "объявлениям");
export const DISTRICTS: District[] = ["paphos", "limassol"];
const CITY: Record<District, string> = { paphos: "Пафоса", limassol: "Лимассола" };
const isDistrict = (row: HeatArea, d: District) => areaOf(row.area_id)?.district === d;

export function LayerSwitch({ className = "" }: { className?: string }) {
  return (
    <div class={`segments layer-switch ${className}`} role="group" aria-label="Что показать на карте">
      {([["objects", "Объекты"], ["prices", "Цены"], ["plans", "Планы"]] as const).map(([v, text]) => <button type="button" key={v} aria-pressed={mapLayer.value === v} onClick={() => setMapLayer(v)}>{text}</button>)}
    </div>
  );
}

/** Адрес карты цен. */
export const pricesHref = ({ kind = "apartment", district = null, area = null }: { kind?: Kind; district?: District | null; area?: string | null }) =>
  `/${format({ ...EMPTY, kind, district }, { view: narrow.matches ? "map" : null, layer: "prices", focus: area })}`;

export const kindShown = (): Kind => filters.value.kind ?? "apartment";
const pickDistrict = (district: District | null) => {
  if (district && focus.peek() && areaOf(focus.peek())?.district !== district) setFocus(null);
  setFilters({ district, areas: [], at: null, box: null });
};
const DistrictChoice = () => <Choice<District> label="Округ" value={filters.value.district} onChange={pickDistrict} options={[[null, "Оба"], ["paphos", DISTRICT.paphos], ["limassol", DISTRICT.limassol]]} />;
const KindChoice = () => <Choice<Kind> label="Тип жилья" value={kindShown()} onChange={(kind) => setFilters({ kind })} options={[["apartment", KINDS.apartment], ["house", KINDS.house]]} />;

/** Вместо фильтров: на карту цен действуют только округ и тип жилья. */
export function PriceBar() {
  return (
    <div class="filterbar price-bar" role="region" aria-label="Какие цены показать">
      <LayerSwitch className="only-list" />
      <div class="price-filters"><KindChoice /><DistrictChoice /></div>
    </div>
  );
}

/** Планы от объявлений не зависят: выбрать можно только, что показать и в каком округе. */
export function PlanBar() {
  const row = useRef<HTMLDivElement>(null);
  // На телефоне фильтры не помещаются в строку: округ из ссылки должен быть виден сразу.
  useEffect(() => { if (filters.peek().district && row.current) row.current.scrollLeft = row.current.scrollWidth; }, []);
  return (
    <div class="filterbar price-bar" role="region" aria-label="Какие планы показать">
      <LayerSwitch className="only-list" />
      <div class="price-filters" ref={row}>
        <Choice<PlanGroup> label="Что показать" value={planGroup.value} onChange={setPlanGroup} options={[[null, "Всё"], ["growth", "Рост"], ["projects", "Проекты"], ["limits", "Преграды"]]} />
        <DistrictChoice />
      </div>
    </div>
  );
}

const Swatch = ({ row, breaks }: { row: HeatArea; breaks: readonly number[] }) => (
  <span class={row.ppm2 == null ? "swatch swatch-none" : "swatch"} style={row.ppm2 == null ? undefined : { background: tone(row.ppm2, breaks, theme.value).fill }} aria-hidden="true" />
);

/** Районы от дорогих к дешёвым. Одна строка — одна кнопка или ссылка: что она делает, решает страница. */
export function Ranking({ layer, district, wrap }: { layer: HeatLayer; district: District; wrap: (row: HeatArea, inside: ComponentChildren) => ComponentChildren }) {
  const rows = layer.areas.filter((r) => isDistrict(r, district));
  const known = rows.filter((r) => r.ppm2 != null);
  const rest = rows.filter((r) => r.ppm2 == null);
  const middle = middleOf(layer, district);
  const name = (r: HeatArea) => areaOf(r.area_id)?.name ?? r.area_id;
  return (
    <section class="price-city" aria-labelledby={`h-prices-${district}`}>
      <header>
        <h2 id={`h-prices-${district}`}>{DISTRICT[district]}</h2>
        <p class="muted">{middle == null ? "Объявлений мало, медианы нет" : <>медиана {ppm2(middle)} по {adverts(layer.districts.find((d) => d.district === district)!.n)}</>}</p>
      </header>
      {known.length ? (
        <ol class="price-rows">
          {known.map((r) => (
            <li key={r.area_id}>
              {wrap(r, <>
                <Swatch row={r} breaks={layer.breaks} />
                <span class="price-name">{name(r)}<span class="muted">по {adverts(r.n)}{r.one_spot ? ", почти все в одной точке" : ""}</span></span>
                <span class="price-value"><b>{levelText(r)}</b><span class="muted">{r.diff_pct == null ? "" : signed(r.diff_pct)}</span></span>
              </>)}
            </li>
          ))}
        </ol>
      ) : <p>Ни в одном районе нет хотя бы восьми похожих объявлений.</p>}
      {rest.length ? (
        <details class="price-rest">
          <summary>Мало данных: ещё {count(rest.length, "район", "района", "районов")}</summary>
          <p>{rest.map((r, i) => <span key={r.area_id}>{i ? ", " : ""}<a href={`/areas/${r.area_id}`}>{name(r)}</a> ({r.reason === "spread" ? "цены слишком разные" : num(r.n)})</span>)}</p>
        </details>
      ) : null}
    </section>
  );
}

export function PriceNotes({ file, layer }: { file: HeatFile; layer: HeatLayer }) {
  return (
    <div class="price-notes">
      <p>Сколько просят за одинаковое жильё: {homeText(layer)}. Проценты — отличие от медианы своего города.</p>
      <p class="hint">{limitText(file)} «≈» — число примерное: объявлений мало или почти все в одном месте.{layer.vat_assumed ? ` У ${Math.round(layer.vat_assumed * 100)} % новостроек НДС не указан или пометка сомнительна: считаем, что он добавится.` : ""} <a href="/about#method">Как считаем</a></p>
    </div>
  );
}

/** Список рядом с картой цен. */
export function PriceList() {
  const chosen = focus.value;
  const pane = useRef<HTMLDivElement>(null);
  useEffect(() => { if (chosen) pane.current?.querySelector(`[data-row="${chosen}"]`)?.scrollIntoView({ block: "nearest" }); }, [chosen]);
  return (
    <Ready of={heatFile} what="цены по районам" rows={8}>
      {(file) => <Ready of={areasFile} what="районы" rows={8}>{() => {
        const layer = layerOf(file, kindShown());
        if (!layer) return null;
        const only = filters.value.district;
        return (
          <div class="price-list" ref={pane}>
            <h2 class="price-title">Где дороже, где дешевле</h2>
            <PriceNotes file={file} layer={layer} />
            <p class="price-more"><a href={`/areas?view=prices${layer.kind === "house" ? "&kind=house" : ""}${only ? `&d=${only}` : ""}`}>Весь список на отдельной странице</a></p>
            {DISTRICTS.filter((d) => !only || d === only).map((d) => (
              <Ranking key={d} layer={layer} district={d} wrap={(r, inside) => (
                <button type="button" class="price-row" data-row={r.area_id} aria-pressed={chosen === r.area_id} onClick={() => (chosen === r.area_id && !narrow.matches ? setFocus(null) : setFocus(r.area_id, narrow.matches ? { view: "map" } : {}))}>{inside}</button>
              )} />
            ))}
          </div>
        );
      }}</Ready>}
    </Ready>
  );
}

function closeCard(): void {
  const id = focus.peek();
  setFocus(null);
  // Фокус возвращаем на строку списка, а на телефоне, где списка не видно, — на кнопку «Список».
  requestAnimationFrame(() => {
    const row = document.querySelector<HTMLElement>(`[data-row="${id}"]`);
    refocus(row?.offsetParent ? row : document.querySelector<HTMLElement>(".switch"));
  });
}

/** Карточка выбранного на карте: слева сверху, на телефоне — снизу. Escape закрывает. */
export function SideCard({ id, label, title, className = "", children }: { id: string; label: string; title: string; className?: string; children: ComponentChildren }) {
  const close = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    // Нажали в списке телефона, и список спрятался: фокус не должен пропасть.
    const at = document.activeElement as HTMLElement | null;
    if (!at?.offsetParent) refocus(close.current);
  }, [id]);
  return (
    <section class={`price-card ${className}`} aria-label={label} onKeyDown={(e) => { if (e.key === "Escape") closeCard(); }}>
      <header>
        <h2>{title}</h2>
        <button type="button" class="icon-button" ref={close} aria-label="Закрыть" onClick={closeCard}><Icon name="close" /></button>
      </header>
      {children}
    </section>
  );
}

/** Выбранный район: цена, выборка и куда идти дальше. */
export function PriceCard() {
  const id = focus.value;
  const state = heatFile.signal.value;
  const layer = state.state === "ready" ? layerOf(state.value, kindShown()) : null;
  const row = layer?.areas.find((r) => r.area_id === id);
  const area = areaOf(id);
  if (!layer || !area) return null;
  const middle = middleOf(layer, area.district);
  const here = all.value.filter((o) => o.area_id === id && o.kind === layer.kind).length;
  return (
    <SideCard id={area.id} label={`Цены: ${area.name}`} title={area.name}>
      {row?.ppm2 == null ? (
        <p>{!row ? `Похожих ${layer.kind === "apartment" ? "квартир" : "домов"} сейчас нет.` : row.reason === "spread" ? `Цены в ${num(row.n)} ${plural(row.n, "объявлении", "объявлениях", "объявлениях")} слишком разные, среднее ничего не скажет.` : `Мало данных: похожих объявлений ${num(row.n)}, а нужно хотя бы 8.`}</p>
      ) : (
        <>
          <p class="price-level"><strong>{levelText(row)} €/м²</strong> {row.diff_pct == null || middle == null ? null : <span>{Math.abs(row.diff_pct) < 1 ? `как медиана ${CITY[area.district]}` : `${signed(row.diff_pct)} к медиане ${CITY[area.district]}`}</span>}</p>
          <p class="muted">{KINDS[layer.kind]}, по {adverts(row.n)}. Половина объявлений — {halfText(row)} за м².</p>
          {row.capped ? <p class="muted">Много объявлений у верхней границы сбора, на деле район дороже.</p> : null}
          {row.one_spot ? <p class="muted">Больше половины объявлений в одной точке: возможно, это один проект.</p> : row.rough ? <p class="muted">Объявлений мало, число примерное.</p> : null}
        </>
      )}
      <p class="price-links">
        {here ? <a class="button button-main" href={`/${format({ ...EMPTY, areas: [area.id], kind: layer.kind })}`}>Показать {objectsWord(here)}</a> : null}
        <a class="button" href={`/areas/${area.id}`}>О районе</a>
      </p>
    </SideCard>
  );
}

export function PriceLegend() {
  const state = heatFile.signal.value;
  const layer = state.state === "ready" ? layerOf(state.value, kindShown()) : null;
  if (!layer || state.state !== "ready") return null;
  const { breaks } = layer;
  const steps = [0, ...breaks];
  return (
    <div class="price-legend">
      <p>€ за м²: {homeText(layer)}</p>
      <div class="ramp" role="img" aria-label={breaks.length ? `Шкала цен: ${theme.value === "dark" ? "темнее — дешевле, светлее — дороже" : "светлее — дешевле, темнее — дороже"}, границы ${breaks.map(num).join(", ")} €` : "Шкала цен"}>
        {steps.map((level) => <i key={level} style={{ background: tone(level, breaks, theme.value).fill }} />)}
        {breaks.map((b, i) => <span key={b} style={{ left: `${((i + 1) / steps.length) * 100}%` }}>{num(b)}</span>)}
      </div>
      <p class="legend-signs"><span><i class="swatch-none" />мало данных</span><span>≈ примерно</span><span>+ на деле дороже</span></p>
      <p class="legend-limit">Дороже {num(state.value.price_eur[1] / 1000)} тысяч € не собираем</p>
    </div>
  );
}

/** На странице района: сколько здесь стоит то же самое жильё, что и в остальных. */
export function AreaLevels({ id, district }: { id: string; district: District }) {
  heatFile.load();
  const state = heatFile.signal.value;
  if (state.state !== "ready") return null;
  const lines = state.value.layers.flatMap((layer) => {
    const row = layer.areas.find((r) => r.area_id === id);
    return row?.ppm2 == null ? [] : [{ layer, row }];
  });
  if (!lines.length) return null;
  return (
    <section class="block" aria-labelledby="h-levels">
      <h2 id="h-levels">Цена одинакового жилья</h2>
      <ul class="price-same">
        {lines.map(({ layer, row }) => (
          <li key={layer.kind}>
            <b>{levelText(row)} €/м²</b>
            <span>{homeText(layer)}</span>
            <span class="muted">{row.diff_pct == null ? "" : `${signed(row.diff_pct)} к медиане ${CITY[district]}, `}по {adverts(row.n)}. <a href={pricesHref({ kind: layer.kind, area: id })}>На карте</a></span>
          </li>
        ))}
      </ul>
      <p class="hint">Так районы можно сравнивать между собой: площадь, спальни, возраст и налог одинаковые.{lines.some(({ row }) => row.capped) ? " «+» — на деле дороже: объявления выше границы сбора мы не видим." : ""}{lines.some(({ row }) => row.rough) ? " «≈» — число примерное." : ""}</p>
    </section>
  );
}
