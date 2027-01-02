import { useMemo } from "preact/hooks";
import type { Area, District, Kind, MarketRow, QualityCode } from "../contract";
import { areasFile, heatFile, marketFile, objectsFile } from "../lib/data";
import { euro, num, plural, share } from "../lib/format";
import { layerOf } from "../lib/heat";
import { DISTRICT, KINDS, ZONE } from "../lib/labels";
import { Market, MIN_SHARE, type Mix, mixByArea, qualityScore, scaleOf, type Weights } from "../lib/market";
import { go, query } from "../lib/route";
import { all } from "../lib/state";
import { Notice, Ready } from "../ui/bits";
import { Parts, RangeBar } from "../ui/charts";
import { DISTRICTS, PriceNotes, pricesHref, Ranking } from "../ui/Prices";

const MAX_COMPARE = 4;
const SORTS = { n: "По числу объектов", ppm2: "По цене за м²", price: "По цене", build: "По доле новостроек", quality: "По удобству", name: "По названию" } as const;
type SortKey = keyof typeof SORTS;

interface Row { area: Area; row: MarketRow | null; mix: Mix | undefined; score: number | null }

function change(patch: Record<string, string | null>): void {
  const q = new URLSearchParams(window.location.search);
  for (const [k, v] of Object.entries(patch)) if (v) q.set(k, v); else q.delete(k);
  const text = q.toString().replaceAll("%2C", ",").replaceAll("%3A", ":");
  go(`/areas${text ? `?${text}` : ""}`, { replace: true });
}

export function parseWeights(text: string | null): Weights {
  const result: Weights = {};
  for (const part of (text ?? "").split(",")) {
    const [code, value] = part.split(":");
    if (code && /^[a-z_]+$/.test(code) && value && /^\d{1,2}$/.test(value)) result[code as QualityCode] = Number(value);
  }
  return result;
}

function Segments<T extends string>({ label, now, name, options }: { label: string; now: T | null; name: string; options: [T | null, string][] }) {
  return <div class="segments" role="group" aria-label={label}>{options.map(([v, t]) => <button type="button" key={t} aria-pressed={now === v} onClick={() => change({ [name]: v })}>{t}</button>)}</div>;
}
const districtOf = (q: URLSearchParams) => DISTRICTS.find((d) => d === q.get("d")) ?? null;
const kindOf = (q: URLSearchParams) => (["apartment", "house"] as const).find((k) => k === q.get("kind")) ?? null;

export function AreasPage() {
  const prices = query.value.get("view") === "prices";
  areasFile.load();
  objectsFile.load();
  if (prices) heatFile.load();
  else marketFile.load();
  return (
    <main class="page" id="main">
      <header class="page-head"><h1>Районы</h1><p>Сколько просят, где строят и что рядом. Цены взяты из объявлений, это не цены сделок. <a href="/plans">Куда растут города</a></p></header>
      <div class="page-filters"><Segments<"prices"> label="Вид страницы" now={prices ? "prices" : null} name="view" options={[[null, "Сводка"], ["prices", "От дорогих к дешёвым"]]} /></div>
      <Ready of={areasFile} what="районы" rows={10}>{(areas) => prices ? <Levels /> : <Ready of={marketFile} what="цены по районам" rows={10}>{(market) => <Table areas={areas.areas} rows={market.rows} />}</Ready>}</Ready>
    </main>
  );
}

/** Карта цен списком: тот же расчёт для тех, кому карта неудобна. */
function Levels() {
  const district = districtOf(query.value);
  const kind = kindOf(query.value) ?? "apartment";
  return (
    <>
      <div class="page-filters">
        <Segments<Kind> label="Тип жилья" now={kind} name="kind" options={[["apartment", KINDS.apartment], ["house", KINDS.house]]} />
        <Segments<District> label="Округ" now={district} name="d" options={[[null, "Оба округа"], ["paphos", DISTRICT.paphos], ["limassol", DISTRICT.limassol]]} />
        <a href={pricesHref({ kind, district })}>На карте</a>
      </div>
      <Ready of={heatFile} what="цены по районам" rows={10}>
        {(file) => {
          const layer = layerOf(file, kind);
          return layer && (
            <>
              <PriceNotes file={file} layer={layer} />
              <div class="price-cities">
                {DISTRICTS.filter((d) => !district || d === district).map((d) => <Ranking key={d} layer={layer} district={d} wrap={(r, inside) => <a class="price-row" href={`/areas/${r.area_id}`}>{inside}</a>} />)}
              </div>
            </>
          );
        }}
      </Ready>
    </>
  );
}

function Table({ areas, rows }: { areas: Area[]; rows: MarketRow[] }) {
  const q = query.value;
  const district = districtOf(q);
  const kind = kindOf(q);
  const sort: SortKey = q.get("sort") && q.get("sort")! in SORTS ? (q.get("sort") as SortKey) : "n";
  const weights = parseWeights(q.get("w"));
  const chosen = (q.get("compare") ?? "").split(",").filter((id) => areas.some((a) => a.id === id)).slice(0, MAX_COMPARE);
  const market = useMemo(() => new Market(rows), [rows]);
  const mixes = useMemo(() => mixByArea(all.value.filter((o) => !kind || o.kind === kind)), [all.value, kind]);

  const list: Row[] = areas.filter((a) => !district || a.district === district)
    .map((area) => ({ area, row: market.get({ district: area.district, area_id: area.id, kind }), mix: mixes.get(area.id), score: qualityScore(area.quality, weights) }));
  const offered = list.filter((r) => (r.row?.n ?? 0) > 0);
  const value: Record<Exclude<SortKey, "name">, (r: Row) => number | null> = {
    n: (r) => r.row?.n ?? 0, ppm2: (r) => r.row?.ppm2.median ?? null, price: (r) => r.row?.price.median ?? null, build: (r) => r.area.construction.share_new_build, quality: (r) => r.score,
  };
  offered.sort((a, b) => sort === "name" ? a.area.name.localeCompare(b.area.name, "ru") : (value[sort](b) ?? -1) - (value[sort](a) ?? -1) || a.area.name.localeCompare(b.area.name, "ru"));
  // Столбец из одних прочерков не нужен: показываем, когда доля известна хотя бы у трети районов.
  const building = offered.filter((r) => r.area.construction.share_new_build != null).length * 3 >= offered.length;
  const [min, max] = scaleOf(offered.map((r) => r.row), "ppm2");
  const toggle = (id: string) => change({ compare: (chosen.includes(id) ? chosen.filter((x) => x !== id) : [...chosen, id]).join(",") });
  return (
    <>
      <div class="page-filters">
        <Segments<District> label="Округ" now={district} name="d" options={[[null, "Оба округа"], ["paphos", DISTRICT.paphos], ["limassol", DISTRICT.limassol]]} />
        <Segments<Kind> label="Тип жилья" now={kind} name="kind" options={[[null, "Всё жильё"], ["apartment", KINDS.apartment], ["house", KINDS.house]]} />
        <label class="sort"><span class="sr-only">Порядок</span><select value={sort} onChange={(e) => change({ sort: e.currentTarget.value === "n" ? null : e.currentTarget.value })}>{Object.entries(SORTS).map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></label>
      </div>
      <WeightsForm areas={areas} weights={weights} />
      {chosen.length ? <Compare items={chosen.map((id) => list.find((r) => r.area.id === id) ?? { area: areas.find((a) => a.id === id)!, row: market.get({ district: areas.find((a) => a.id === id)!.district, area_id: id, kind }), mix: mixes.get(id), score: qualityScore(areas.find((a) => a.id === id)!.quality, weights) })} /> : null}
      {offered.length ? (
        <div class="table-scroll" tabIndex={0} role="group" aria-label="Районы">
          <table class="areas">
            <thead>
              <tr><th scope="col"><span class="sr-only">Сравнить</span></th><th scope="col">Район</th><th scope="col" class="num">Объектов</th><th scope="col">Цена за м², €</th><th scope="col" class="num">Медиана цены</th><th scope="col">К похожим</th>{building ? <th scope="col" class="num">Новостройки</th> : null}<th scope="col" class="num">Удобство</th></tr>
            </thead>
            <tbody>
              {offered.map(({ area, row, mix, score }) => (
                <tr key={area.id} data-chosen={chosen.includes(area.id) ? "" : undefined}>
                  <td class="pick-cell"><label><input type="checkbox" aria-label={`Сравнить: ${area.name}`} checked={chosen.includes(area.id)} disabled={!chosen.includes(area.id) && chosen.length >= MAX_COMPARE} onChange={() => toggle(area.id)} /></label></td>
                  <th scope="row"><a href={`/areas/${area.id}`}>{area.name}</a><span class="muted">{DISTRICT[area.district]}, {ZONE[area.zone]}</span></th>
                  <td class="num">{num(row!.n)}</td>
                  <td class="with-bar">{row!.ppm2.median == null ? null : <b>{num(row!.ppm2.median)}</b>}<RangeBar q={row!.ppm2} min={min} max={max} show={num} /></td>
                  <td class="num">{row!.price.median == null ? "—" : euro(row!.price.median)}</td>
                  <td class="mix-cell"><WorthCell mix={mix} name={area.name} /></td>
                  {building ? <td class="num">{area.construction.share_new_build == null ? "—" : share(area.construction.share_new_build)}</td> : null}
                  <td class="num">{score ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Notice title="Объявлений нет"><p>Выберите другой тип жилья или округ.</p></Notice>}
      <p class="hint">
        Полоса показывает среднюю половину цен, тонкая линия — 80 % цен, риска — медиану. «К похожим»: какая часть объектов дешевле и дороже похожих.
        {list.length > offered.length ? ` Ещё в ${num(list.length - offered.length)} ${plural(list.length - offered.length, "районе", "районах", "районах")} справочника сейчас нет объявлений.` : ""}
      </p>
    </>
  );
}

/** Доли в ячейке. Объекты приходят последними: пока их нет, «мало данных» было бы неправдой. */
function WorthCell({ mix, name, legend }: { mix: Mix | undefined; name: string; legend?: boolean }) {
  const { state } = objectsFile.signal.value;
  if (state === "loading") return <WorthWait legend={legend} />;
  if (state !== "ready") return <span class="muted">не загрузилось</span>;
  return mix && mix.known >= MIN_SHARE ? <WorthParts mix={mix} name={name} legend={legend} /> : <span class="muted">мало данных</span>;
}

const ANY_MIX: Mix = { below: 1, near: 1, above: 1, insufficient: 0, known: 3 };
/** Место под доли, пока грузятся объекты: та же высота, что у готовых. */
export const WorthWait = ({ legend }: { legend?: boolean }) => <div class="wait" aria-hidden="true"><WorthParts mix={ANY_MIX} name="" legend={legend} /></div>;

export function WorthParts({ mix, name, legend = false }: { mix: Mix; name: string; legend?: boolean }) {
  return <Parts legend={legend} label={`${name}, цена относительно похожих`} parts={[{ key: "b", name: "дешевле", value: mix.below, tone: "mix-below" }, { key: "n", name: "как у похожих", value: mix.near, tone: "mix-near" }, { key: "a", name: "дороже", value: mix.above, tone: "mix-above" }]} />;
}

function WeightsForm({ areas, weights }: { areas: Area[]; weights: Weights }) {
  const sample = areas.find((a) => a.quality.components.length);
  if (!sample) return null;
  const custom = Object.keys(weights).length > 0;
  const save = (code: QualityCode, value: number) => {
    const next = { ...Object.fromEntries(sample.quality.components.map((c) => [c.code, Math.round(weights[c.code] ?? toPoints(c.weight))])), [code]: value };
    change({ w: Object.entries(next).map(([k, v]) => `${k}:${v}`).join(",") });
  };
  const total = sample.quality.components.reduce((s, c) => s + c.weight, 0);
  const toPoints = (w: number) => (w / total) * 100;
  return (
    <details class="weights" open={custom}>
      <summary>Что для вас важно в районе{custom ? ": свои веса" : ""}</summary>
      <div class="weights-grid">
        {sample.quality.components.map((c) => {
          const value = Math.round(weights[c.code] ?? toPoints(c.weight));
          return <label key={c.code}><span>{c.label}</span><input type="range" min={0} max={40} step={1} value={value} onChange={(e) => save(c.code, Number(e.currentTarget.value))} /><output>{value}</output></label>;
        })}
      </div>
      <p class="hint">Балл «Удобство» пересчитывается сразу. Ноль исключает составляющую.{custom ? <> <button type="button" class="link" onClick={() => change({ w: null })}>Вернуть обычные веса</button></> : null}</p>
    </details>
  );
}

function Compare({ items }: { items: Row[] }) {
  const [min, max] = scaleOf(items.map((r) => r.row), "ppm2");
  const [pMin, pMax] = scaleOf(items.map((r) => r.row), "price");
  const cell = (r: Row, f: (row: MarketRow) => preact.ComponentChildren) => (r.row ? f(r.row) : <span class="muted">нет объявлений</span>);
  const lines: [string, (r: Row) => preact.ComponentChildren][] = [
    ["Объектов", (r) => cell(r, (m) => num(m.n))],
    ["Цена", (r) => cell(r, (m) => <span class="with-bar"><b>{m.price.median == null ? "" : euro(m.price.median)}</b><RangeBar q={m.price} min={pMin} max={pMax} show={euro} /></span>)],
    ["Цена за м²", (r) => cell(r, (m) => <span class="with-bar"><b>{m.ppm2.median == null ? "" : `${num(m.ppm2.median)} €`}</b><RangeBar q={m.ppm2} min={min} max={max} show={num} /></span>)],
    ["Площадь, медиана", (r) => cell(r, (m) => (m.covered_m2.median == null ? "—" : `${num(m.covered_m2.median)} м²`))],
    ["К похожим", (r) => <WorthCell mix={r.mix} name={r.area.name} legend />],
    ["Снижали цену за 30 дней", (r) => cell(r, (m) => (m.drops.share == null ? <span class="muted">данных пока недостаточно</span> : `${share(m.drops.share)} из ${num(m.drops.tracked)}`))],
    ["Новостройки", (r) => (r.area.construction.share_new_build == null ? <span class="muted">мало данных</span> : `${share(r.area.construction.share_new_build)} из ${num(r.area.construction.known)}`)],
    ["Удобство", (r) => (r.score == null ? <span class="muted">нет данных</span> : `${r.score} из 100`)],
  ];
  return (
    <section class="compare" aria-labelledby="h-compare">
      <div class="compare-head"><h2 id="h-compare">Сравнение</h2><button type="button" class="link" onClick={() => change({ compare: null })}>Убрать</button></div>
      <div class="table-scroll" tabIndex={0} role="group" aria-label="Сравнение районов">
        <table>
          <thead><tr><td />{items.map((r) => <th key={r.area.id} scope="col"><a href={`/areas/${r.area.id}`}>{r.area.name}</a></th>)}</tr></thead>
          <tbody>{lines.map(([name, f]) => <tr key={name}><th scope="row">{name}</th>{items.map((r) => <td key={r.area.id}>{f(r)}</td>)}</tr>)}</tbody>
        </table>
      </div>
      {items.length === 1 ? <p class="hint">Отметьте ещё один район в таблице ниже.</p> : null}
    </section>
  );
}

