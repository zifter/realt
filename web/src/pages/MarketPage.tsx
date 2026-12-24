import { useMemo } from "preact/hooks";
import type { Area, District, MarketFile, MarketRow, OfficialSeries, TrendSeries } from "../contract";
import { areasFile, marketFile, objectsFile, officialFile, sourcesFile, trendsFile } from "../lib/data";
import { count, date, dateShort, euro, num, plural, ppm2 } from "../lib/format";
import { AGE, beds, DISTRICT, KINDS } from "../lib/labels";
import { dropsAnswer, EXPOSURE_NOTE, exposureAnswer, Market, MIN_SHARE, mixByArea, scaleOf } from "../lib/market";
import { all, now } from "../lib/state";
import { Ready, Stat } from "../ui/bits";
import { Columns, LineChart, Parts, RangeBar, type Series } from "../ui/charts";
import { WorthParts, WorthWait } from "./AreasPage";

const DISTRICTS: District[] = ["paphos", "limassol"];
const TONE = { paphos: 1, limassol: 2 } as const;

export function MarketPage() {
  for (const f of [areasFile, marketFile, objectsFile, officialFile, sourcesFile, trendsFile]) f.load();
  return (
    <main class="page" id="main">
      <header class="page-head"><h1>Рынок</h1><p>Что просят в объявлениях Пафоса и Лимассола. Отдельно внизу — официальная статистика сделок.</p></header>
      <Ready of={marketFile} what="срезы рынка" rows={8}>{({ rows, change }) => <><Changed change={change} /><Prices rows={rows} /></>}</Ready>
      <Worth />
      <Building />
      <Ready of={trendsFile} what="динамика" rows={3}>{({ series }) => <Trends series={series} />}</Ready>
      <Activity />
      <Ready of={officialFile} what="официальная статистика" rows={4}>{({ series }) => <Official series={series} />}</Ready>
    </main>
  );
}

const CHANGE_DAYS = 45;
const changeOf = () => { const s = marketFile.signal.value; return s.state === "ready" ? s.value.change ?? null : null; };

/** Набор источников изменился: медиана сдвинулась, а цены нет. Через полтора месяца напоминать уже незачем. */
function Changed({ change }: { change: MarketFile["change"] }) {
  if (!change || now.value - Date.parse(change.day) > CHANGE_DAYS * 86_400_000) return null;
  return <p class="changed">{change.text}</p>;
}

function Prices({ rows }: { rows: MarketRow[] }) {
  const market = useMemo(() => new Market(rows), [rows]);
  const kinds = ["apartment", "house"] as const;
  const cuts = DISTRICTS.flatMap((district) => kinds.flatMap((kind) => [
    { key: `${district}${kind}`, name: `${KINDS[kind]}, ${DISTRICT[district]}`, row: market.get({ district, kind }), strong: true },
    ...[0, 1, 2, 3, 4, 5].map((n) => ({ key: `${district}${kind}${n}`, name: beds(n), row: market.get({ district, kind, bedrooms: n }), strong: false })),
  ])).filter((c) => c.row);
  const ages = DISTRICTS.flatMap((district) => [
    { key: district, name: `Квартиры, ${DISTRICT[district]}`, row: null as MarketRow | null, strong: true },
    ...(Object.keys(AGE) as (keyof typeof AGE)[]).map((age) => ({ key: district + age, name: AGE[age], row: market.get({ district, kind: "apartment", age }), strong: false })).filter((x) => x.row),
  ]);
  return (
    <>
      <dl class="stats">
        {DISTRICTS.map((d) => {
          const r = market.get({ district: d });
          return r ? (
            <div key={d}><dt>{DISTRICT[d]}</dt><dd>{r.ppm2.median == null ? "мало данных" : ppm2(r.ppm2.median)}</dd><dd class="muted">медиана по {count(r.ppm2.n, "объявлению", "объявлениям", "объявлениям")}{r.price.median == null ? "" : `, цена ${euro(r.price.median)}`}</dd></div>
          ) : null;
        })}
      </dl>
      <Cuts id="h-size" title="Цена за м² по типу и спальням" rows={cuts} />
      <Cuts id="h-age" title="Цена за м² по возрасту" rows={ages} note="Год постройки указан далеко не везде, поэтому выборка здесь меньше." />
      <Dynamics market={market} />
    </>
  );
}

function Cuts({ id, title, rows, note }: { id: string; title: string; note?: string; rows: { key: string; name: string; row: MarketRow | null; strong: boolean }[] }) {
  const [min, max] = scaleOf(rows.map((c) => c.row), "ppm2");
  return (
    <section class="block" aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      <div class="table-scroll" tabIndex={0} role="group" aria-label={title}>
        <table class="cuts">
          <thead><tr><th scope="col">Жильё</th><th scope="col" class="num">Объявлений</th><th scope="col">€ за м²</th><th scope="col" class="num">Медиана цены</th></tr></thead>
          <tbody>
            {rows.map((c) => c.row ? (
              <tr key={c.key} class={c.strong ? "strong" : ""}>
                <th scope="row">{c.name}</th><td class="num">{num(c.row.n)}</td>
                <td class="with-bar">{c.row.ppm2.median == null ? null : <b>{num(c.row.ppm2.median)}</b>}<RangeBar q={c.row.ppm2} min={min} max={max} show={num} /></td>
                <td class="num">{c.row.price.median == null ? "—" : euro(c.row.price.median)}</td>
              </tr>
            ) : <tr key={c.key} class="strong"><th scope="rowgroup" colSpan={4}>{c.name}</th></tr>)}
          </tbody>
        </table>
      </div>
      <p class="hint">Полоса — средняя половина цен, тонкая линия — 80 % цен, риска — медиана. Цены из объявлений: НДС, который идёт сверху, к ним не прибавлен.{note ? ` ${note}` : ""}</p>
    </section>
  );
}

function Dynamics({ market }: { market: Market }) {
  const rows = DISTRICTS.map((d) => ({ d, row: market.get({ district: d }) })).filter((r) => r.row);
  return (
    <section class="block" aria-labelledby="h-drops">
      <h2 id="h-drops">Снижения и срок продажи</h2>
      <dl class="stats">
        {rows.map(({ d, row }) => <Stat key={d} name={`${DISTRICT[d]}: снижали цену`} {...dropsAnswer(row!.drops)} />)}
        {rows.map(({ d, row }) => <Stat key={`${d}e`} name={`${DISTRICT[d]}: половину снимают за`} {...exposureAnswer(row!.exposure)} />)}
      </dl>
      <p class="hint">{EXPOSURE_NOTE}</p>
    </section>
  );
}

function useAreas(): Map<string, Area> {
  const s = areasFile.signal.value;
  return useMemo(() => new Map(s.state === "ready" ? s.value.areas.map((a) => [a.id, a]) : []), [s]);
}

function Worth() {
  const areas = useAreas();
  const rows = useMemo(() => [...mixByArea(all.value)].flatMap(([id, mix]) => { const area = areas.get(id); return area && mix.known >= 20 ? [{ area, mix, low: mix.below / mix.known, high: mix.above / mix.known }] : []; }), [all.value, areas]);
  const waiting = objectsFile.signal.value.state === "loading";
  if (!rows.length && !waiting) return null;
  const list = (title: string, items: typeof rows) => (
    <div>
      <h3>{title}</h3>
      <ol class="ranking" aria-busy={waiting}>{waiting ? Array.from({ length: 8 }, (_, i) => <li key={i}><span /><WorthWait /><span /></li>) : items.map(({ area, mix }) => <li key={area.id}><a href={`/areas/${area.id}`}>{area.name}</a><WorthParts mix={mix} name={area.name} /><span class="muted">{num(mix.known)}</span></li>)}</ol>
    </div>
  );
  return (
    <section class="block" aria-labelledby="h-worth">
      <h2 id="h-worth">Где просят больше и меньше, чем за похожее</h2>
      <div class="columns-2">
        {list("Больше всего дешёвых", rows.toSorted((a, b) => b.low - a.low).slice(0, 8))}
        {list("Больше всего дорогих", rows.toSorted((a, b) => b.high - a.high).slice(0, 8))}
      </div>
      <ul class="parts-legend"><li><i class="mix-below" />дешевле похожих</li><li><i class="mix-near" />как у похожих</li><li><i class="mix-above" />дороже похожих</li></ul>
      <p class="hint">Районы, где оценено не меньше 20 объектов; число справа — сколько. Доля дешёвых не значит, что район недооценён: вид, ремонт и срочность продажи объявления не раскрывают.</p>
    </section>
  );
}

function Building() {
  const areas = useAreas();
  const rows = [...areas.values()].filter((a) => a.construction.status === "ok" && a.construction.known >= MIN_SHARE).map((a) => ({ a, fresh: a.construction.new + a.construction.under_construction + a.construction.off_plan })).sort((x, y) => y.fresh - x.fresh).slice(0, 12);
  if (!rows.length) return null;
  return (
    <section class="block" aria-labelledby="h-build">
      <h2 id="h-build">Где строят</h2>
      <ol class="ranking ranking-wide">
        {rows.map(({ a, fresh }) => (
          <li key={a.id}><a href={`/areas/${a.id}`}>{a.name}</a>
            <Parts legend={false} label={`${a.name}, состояние жилья`} parts={[{ key: "o", name: "на этапе проекта", value: a.construction.off_plan, tone: "build-1" }, { key: "u", name: "строится", value: a.construction.under_construction, tone: "build-2" }, { key: "n", name: "новое", value: a.construction.new, tone: "build-3" }, { key: "r", name: "вторичка", value: a.construction.resale, tone: "build-0" }]} />
            <span class="muted">{num(fresh)}</span></li>
        ))}
      </ol>
      <ul class="parts-legend"><li><i class="build-1" />на этапе проекта</li><li><i class="build-2" />строится</li><li><i class="build-3" />новое</li><li><i class="build-0" />вторичка</li></ul>
      <p class="hint">Число справа — сколько новостроек в объявлениях. Считаем только объявления, где состояние указано; агентства чаще рекламируют новое.</p>
    </section>
  );
}

function Trends({ series }: { series: TrendSeries[] }) {
  const usable = series.filter((s) => s.kind === "apartment" && s.points.some((p) => p.median_ppm2 != null));
  const have = Math.max(0, ...series.map((s) => s.have_days));
  const need = Math.max(0, ...series.map((s) => s.need_days));
  const enough = usable.length > 0 && usable.every((s) => s.status === "ok");
  const change = changeOf();
  const lines: Series[] = usable.map((s) => ({
    id: s.district, name: DISTRICT[s.district], tone: TONE[s.district],
    points: s.points.filter((p) => p.median_ppm2 != null).map((p) => ({ x: Date.parse(p.day), label: dateShort(p.day), y: p.median_ppm2!, note: `по ${num(p.n)}` })),
  }));
  return (
    <section class="block" aria-labelledby="h-trend">
      <h2 id="h-trend">{enough ? "Как меняется цена за м² квартир" : "О тренде говорить рано"}</h2>
      {enough ? null : <p>Своя история — {count(have, "день", "дня", "дней")}, а для тренда нужно не меньше {num(need)}.{lines.some((l) => l.points.length > 1) ? " Ниже отдельные срезы: разница между ними может объясняться тем, какие объявления попали в выборку." : ""}</p>}
      {lines.some((l) => l.points.length > 1) ? <LineChart series={lines} show={(y) => ppm2(Math.round(y))} axis={(y) => num(y)} label="Медиана цены за м² квартир по дням" /> : null}
      {change ? <p class="hint">Историю считаем с {date(change.day)}: в этот день добавились новые источники, и прежние дни с нынешними не сравнить.</p> : null}
    </section>
  );
}

function Activity() {
  const s = sourcesFile.signal.value;
  if (s.state !== "ready") return null;
  const days = s.value.activity.filter((d) => d.new + d.price_down + d.price_up + d.removed + d.returned > 0);
  if (days.length < 7) return null;
  const sum = (f: "new" | "price_down" | "price_up" | "removed") => days.reduce((n, d) => n + d[f], 0);
  return (
    <section class="block" aria-labelledby="h-activity">
      <h2 id="h-activity">Новые объявления по дням</h2>
      <Columns label={`Новые объявления за ${num(s.value.activity.length)} дней`} show={num} items={s.value.activity.map((d, i, a) => ({ key: d.day, label: date(d.day), value: d.new, tick: i === 0 || i === a.length - 1 ? dateShort(d.day) : "" }))} />
      <p>За это время {count(sum("price_down"), "снижение", "снижения", "снижений")} и {count(sum("price_up"), "повышение", "повышения", "повышений")} цены, {num(sum("removed"))} {plural(sum("removed"), "объявление снято", "объявления сняты", "объявлений снято")}.{changeOf() ? " Источники, добавленные недавно, здесь пока не учтены." : ""}</p>
    </section>
  );
}

function periodX(period: string): number {
  const [year, rest] = period.split("-");
  if (!rest) return Date.UTC(+year!, 6, 1);
  return Date.UTC(+year!, rest.startsWith("Q") ? (+rest[1]! - 1) * 3 + 1 : +rest - 1, 15);
}
const MONTHS = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
function periodLabel(period: string): string {
  const [year, rest] = period.split("-");
  if (!rest) return year!;
  return rest.startsWith("Q") ? `${rest[1]} кв. ${year}` : `${MONTHS[+rest - 1]} ${year}`;
}

/** Цены и число договоров показываем сразу, остальное — по запросу: одиннадцать графиков подряд не читают. */
const MAIN = /ppm2|index|contracts|test/;

function Official({ series }: { series: OfficialSeries[] }) {
  if (!series.length) return null;
  const main = series.filter((s) => MAIN.test(s.id));
  const rest = series.filter((s) => !MAIN.test(s.id));
  const chart = (s: OfficialSeries) => {
      const lines: Series[] = (["paphos", "limassol"] as const).flatMap((d) => { const points = s.points.filter((p) => p.district === d); return points.length ? [{ id: d, name: DISTRICT[d], tone: TONE[d], points: points.map((p) => ({ x: periodX(p.period), label: periodLabel(p.period), y: p.value })) }] : []; });
      const country = s.points.filter((p) => p.district == null);
      // Кипр целиком рядом с округами сплющил бы их линии, поэтому показываем его, только когда округов нет.
      if (!lines.length && country.length) lines.push({ id: "all", name: "Кипр", tone: 3, points: country.map((p) => ({ x: periodX(p.period), label: periodLabel(p.period), y: p.value })) });
      for (const l of lines) l.points.sort((a, b) => a.x - b.x);
      return (
        <article key={s.id}>
          <h3>{s.title}</h3>
          <p class="muted">{s.unit}</p>
          <LineChart series={lines} show={(y) => y.toLocaleString("ru-RU", { maximumFractionDigits: 1 })} label={`${s.title}, ${s.unit}`} height={190} />
          <p class="hint">{s.limits} <a href={s.url} target="_blank" rel="noopener noreferrer">{s.publisher}</a>{s.published ? `, ${date(s.published)}` : ""}. {s.licence}</p>
        </article>
      );
  };
  return (
    <section class="block" aria-labelledby="h-official">
      <h2 id="h-official">Официальная статистика</h2>
      <p>Это сделки, индексы и разрешения на строительство по всему рынку. С ценами объявлений их напрямую сравнивать нельзя: мы собираем не все цены, а только часть диапазона.</p>
      <div class="official">{main.map(chart)}</div>
      {rest.length ? <details><summary>Ещё {count(rest.length, "график", "графика", "графиков")}: {rest.map((s) => s.title.charAt(0).toLowerCase() + s.title.slice(1)).join(", ")}</summary><div class="official official-more">{rest.map(chart)}</div></details> : null}
    </section>
  );
}
