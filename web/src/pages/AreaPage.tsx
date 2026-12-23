import { useMemo } from "preact/hooks";
import type { Area, MarketRow } from "../contract";
import { areasFile, heatFile, marketFile, objectsFile } from "../lib/data";
import { count, euro, meters, num, objects as objectsWord, ppm2, signed } from "../lib/format";
import { beds, DISTRICT, KINDS, ZONE } from "../lib/labels";
import { dropsAnswer, EXPOSURE_NOTE, exposureAnswer, Market, MIN_SHARE, mixByArea, neighbours, qualityScore, scaleOf } from "../lib/market";
import { all } from "../lib/state";
import { Notice, Ready, Skeleton, Stat } from "../ui/bits";
import { Parts, RangeBar } from "../ui/charts";
import { AreaLevels } from "../ui/Prices";
import { WorthParts, WorthWait } from "./AreasPage";

export function AreaPage({ id }: { id: string }) {
  areasFile.load();
  marketFile.load();
  objectsFile.load();
  // Раздел «Цена одинакового жилья» стоит посередине страницы. Файл маленький и приходит раньше рынка, поэтому ждём и его.
  heatFile.load();
  const levels = heatFile.signal.value.state !== "loading";
  return (
    <main class="page" id="main">
      <p class="crumbs"><a href="/areas">Районы</a></p>
      <Ready of={areasFile} what="район" rows={6}>
        {({ areas }) => {
          const area = areas.find((a) => a.id === id);
          if (!area) return <Notice title="Такого района нет" actions={<a class="button" href="/areas">Все районы</a>} />;
          return <Ready of={marketFile} what="цены района" rows={6}>{({ rows }) => levels ? <Details area={area} areas={areas} rows={rows} /> : <Skeleton rows={6} label="Загружаем: цены района" />}</Ready>;
        }}
      </Ready>
    </main>
  );
}

function Details({ area, areas, rows }: { area: Area; areas: Area[]; rows: MarketRow[] }) {
  const market = useMemo(() => new Market(rows), [rows]);
  const mix = useMemo(() => mixByArea(all.value).get(area.id), [all.value, area]);
  const total = market.get({ district: area.district, area_id: area.id });
  const whole = market.get({ district: area.district });
  const shown = all.value.filter((o) => o.area_id === area.id).length;
  const objects = objectsFile.signal.value.state;
  const cuts = (["apartment", "house"] as const).flatMap((kind) => [
    { name: KINDS[kind], row: market.get({ district: area.district, area_id: area.id, kind }), strong: true },
    ...Array.from({ length: 7 }, (_, n) => ({ name: beds(n), row: market.get({ district: area.district, area_id: area.id, kind, bedrooms: n }), strong: false })),
  ]).filter((c) => c.row);
  const [min, max] = scaleOf(cuts.map((c) => c.row), "ppm2");
  const c = area.construction;
  const near = neighbours(area, areas).filter((a) => market.get({ district: a.district, area_id: a.id }));
  const against = total?.ppm2.median != null && whole?.ppm2.median != null ? (total.ppm2.median / whole.ppm2.median - 1) * 100 : null;
  const score = qualityScore(area.quality);
  return (
    <>
      <header class="page-head">
        <h1>{area.name}</h1>
        <p>{DISTRICT[area.district]}, {ZONE[area.zone]}</p>
        {shown || (total && objects !== "ready") ? <a class="button button-main" href={`/?area=${area.id}`}>Показать {shown ? objectsWord(shown) : "объекты"}</a> : null}
      </header>
      {total ? (
        <dl class="stats">
          <div><dt>Медиана цены</dt><dd>{total.price.median == null ? "мало данных" : euro(total.price.median)}</dd><dd class="muted">по {count(total.price.n, "объявлению", "объявлениям", "объявлениям")}</dd></div>
          <div><dt>Цена за м²</dt><dd>{total.ppm2.median == null ? "мало данных" : ppm2(total.ppm2.median)}</dd><dd class="muted">{against == null ? `по ${count(total.ppm2.n, "объявлению", "объявлениям", "объявлениям")}` : `${signed(against)} к округу ${DISTRICT[area.district]}`}</dd></div>
          <Stat name="Снижали цену" {...dropsAnswer(total.drops)} />
          <Stat name="Половину снимают за" {...exposureAnswer(total.exposure)} />
        </dl>
      ) : <Notice title="Сейчас объявлений нет"><p>Ниже то, что известно о самом районе.</p></Notice>}
      {total ? <p class="hint">{EXPOSURE_NOTE} Медианы здесь и в таблицах ниже — из объявлений: НДС, который идёт сверху, к ним не прибавлен.</p> : null}
      <AreaLevels id={area.id} district={area.district} />
      {cuts.length ? (
        <section class="block" aria-labelledby="h-cuts">
          <h2 id="h-cuts">Цена за м² по типу и спальням</h2>
          <div class="table-scroll" tabIndex={0} role="group" aria-label="Цена за м² по типу и спальням">
            <table class="cuts">
              <thead><tr><th scope="col">Жильё</th><th scope="col" class="num">Объявлений</th><th scope="col">€ за м²</th><th scope="col" class="num">Медиана цены</th></tr></thead>
              <tbody>{cuts.map((x, i) => <tr key={i} class={x.strong ? "strong" : ""}><th scope="row">{x.name}</th><td class="num">{num(x.row!.n)}</td><td class="with-bar">{x.row!.ppm2.median == null ? null : <b>{num(x.row!.ppm2.median)}</b>}<RangeBar q={x.row!.ppm2} min={min} max={max} show={num} /></td><td class="num">{x.row!.price.median == null ? "—" : euro(x.row!.price.median)}</td></tr>)}</tbody>
            </table>
          </div>
        </section>
      ) : null}
      <div class="columns-2">
        <section class="block" aria-labelledby="h-mix">
          <h2 id="h-mix">Цены относительно похожих</h2>
          {objects === "loading" ? <><WorthWait legend /><p class="hint wait" aria-hidden="true">Оценка</p></> : objects !== "ready" ? <p>Объекты не загрузились, доли показать не из чего.</p> : mix && mix.known >= MIN_SHARE ? <><WorthParts mix={mix} name={area.name} legend /><p class="hint">Оценка есть у {num(mix.known)} из {num(mix.known + mix.insufficient)} объектов.</p></> : <p>Оценённых объектов меньше {MIN_SHARE}, доли показывать рано.</p>}
        </section>
        <section class="block" aria-labelledby="h-build">
          <h2 id="h-build">Стройка</h2>
          {c.known ? (
            <>
              <Parts label="Состояние жилья" parts={[{ key: "o", name: "на этапе проекта", value: c.off_plan, tone: "build-1" }, { key: "u", name: "строится", value: c.under_construction, tone: "build-2" }, { key: "n", name: "новое", value: c.new, tone: "build-3" }, { key: "r", name: "вторичка", value: c.resale, tone: "build-0" }]} />
              <p class="hint">Состояние известно у {num(c.known)} из {num(c.n)} объявлений.{c.status === "insufficient" ? " Этого мало, чтобы судить обо всём районе." : ""} Агентства чаще рекламируют новостройки, поэтому их доля завышена.</p>
            </>
          ) : <p>Состояние жилья в объявлениях не указано.</p>}
        </section>
      </div>
      <section class="block" aria-labelledby="h-quality">
        <h2 id="h-quality">Что рядом{score == null ? "" : `: ${score} из 100`}</h2>
        {score == null ? <p>Центра этого района нет в справочнике, поэтому расстояния не посчитать.</p> : (
          <>
            <ul class="quality">
              {area.quality.components.map((x) => (
                <li key={x.code}>
                  <span class="quality-name">{x.label}</span>
                  <span class="quality-bar" aria-hidden="true"><i style={{ width: `${x.score ?? 0}%` }} /></span>
                  <span class="quality-score">{x.score == null ? "—" : Math.round(x.score)}</span>
                  <span class="muted">{x.value == null ? "нет данных" : x.unit === "m" ? meters(x.value) : `${num(x.value)} рядом`}{x.note ? `. ${x.note}` : ""}</span>
                </li>
              ))}
            </ul>
            <p class="hint">Расстояния по прямой от центра района, данные OpenStreetMap. Свои веса можно задать <a href="/areas">в общей таблице</a>.</p>
          </>
        )}
      </section>
      {near.length ? (
        <section class="block" aria-labelledby="h-near">
          <h2 id="h-near">Соседние районы</h2>
          <ul class="near">{near.map((a) => { const m = market.get({ district: a.district, area_id: a.id })!; return <li key={a.id}><a href={`/areas/${a.id}`}>{a.name}</a><span class="muted">{m.ppm2.median == null ? objectsWord(m.n) : ppm2(m.ppm2.median)}</span></li>; })}</ul>
          <p><a href={`/areas?compare=${[area, ...near].slice(0, 4).map((a) => a.id).join(",")}`}>Сравнить с соседями</a></p>
        </section>
      ) : null}
    </>
  );
}
