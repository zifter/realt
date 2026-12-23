import { useEffect, useMemo, useRef } from "preact/hooks";
import type { FactField, Listing, ObjectFile, RealtObject, Reduced, Valuation, VatRules } from "../contract";
import { card, manifest, objectsFile, sourcesFile } from "../lib/data";
import { ago, date, dateShort, dateTime, euro, m2, num, ppm2, signed, tidy } from "../lib/format";
import { away, explain } from "../lib/place";
import { beds, FACT, FACTOR, factValue, ORIGIN, PLACE, REFUSAL, title, VAT, verdictText, WARNING } from "../lib/labels";
import { peers } from "../lib/peers";
import { meterOf, priceOf, priceText, taxed } from "../lib/price";
import { closeObject, go, objectHref, search, setMobileView } from "../lib/route";
import { areaName, basis, byId, now, setHot, sourceName, vatRules } from "../lib/state";
import { ConfidenceMeter, Icon, Notice, Skeleton } from "../ui/bits";
import { LineChart, type Series } from "../ui/charts";
import { PriceLine, where } from "../ui/ObjectRow";

export function ObjectPage({ id }: { id: number }) {
  const files = objectsFile.signal.value;
  const target = files.state === "ready" ? files.value.aliases[String(id)] : undefined;
  useEffect(() => { if (target) go(`/o/${target}${search.peek()}`, { replace: true }); }, [target]);

  const file = card(id);
  // Карточка маленькая, список ждать незачем. Но «такого объекта нет» говорим, только когда список подтвердил, что замены номеру нет.
  useEffect(() => file.load(), [id]);
  const loaded = file.signal.value;
  // Названия источников и ставки НДС приходят почти одновременно с карточкой: ждём их, чтобы кнопки не меняли ширину, а раздел о налоге не раздвигал страницу.
  const waiting = (loaded.state === "missing" && (files.state === "loading" || target)) || (loaded.state === "ready" && [sourcesFile, manifest].some((f) => f.signal.value.state === "loading"));
  const state = waiting ? { state: "loading" as const } : loaded;
  const heading = useRef<HTMLDivElement>(null);
  useEffect(() => { heading.current?.focus({ preventScroll: true }); }, [id]);

  const o = state.state === "ready" ? state.value.object : byId.value.get(id);
  const by = basis.value;
  useEffect(() => {
    if (!o) return;
    const old = document.title;
    document.title = `${o.price_eur == null ? "" : `${priceText(o, by)}. `}${title(o)} — Realt`;
    return () => { document.title = old; };
  }, [o, by]);

  return (
    <article class="object">
      <div class="object-bar">
        <button type="button" class="link back" onClick={closeObject}><Icon name="back" />К списку</button>
        {o?.geo ? <button type="button" class="link only-narrow" onClick={() => setMobileView("map", { push: true })}><Icon name="map" />На карте</button> : null}
      </div>
      <div ref={heading} tabIndex={-1} class="object-focus">
        {o ? <Head o={o} /> : null}
        {state.state === "ready" ? <Body file={state.value} /> : state.state === "loading" ? <Skeleton rows={5} label="Загружаем карточку" /> : state.state === "missing" ? (
          <Notice title="Такого объекта нет" actions={<a class="button" href="/">Открыть все объекты</a>}><p>Ссылка могла устареть: снятые объявления хранятся полгода.</p></Notice>
        ) : (
          <Notice title="Карточка не загрузилась" actions={<button type="button" class="button" onClick={() => file.retry()}>Повторить</button>}><p>Проверьте интернет и попробуйте ещё раз.</p></Notice>
        )}
      </div>
    </article>
  );
}

function Head({ o }: { o: RealtObject }) {
  const meter = meterOf(o, basis.value);
  return (
    <header class="object-head">
      {o.status === "removed" ? <p class="status status-removed">Снято с продажи. Последний раз видели {date(o.checked_at, now.value)}</p> : null}
      {o.status === "missing" ? <p class="status">Пропало из каталога источника. Снятие пока не подтверждено</p> : null}
      <p class="object-price"><PriceLine o={o} /></p>
      <h1>{title(o)}</h1>
      <p class="object-where">
        <span>{o.area_id && areaName(o.area_id) ? <a href={`/areas/${o.area_id}`}>{where(o)}</a> : where(o)}</span>
        <span>{[meter == null ? null : `${ppm2(meter)}${taxed(o) ? (basis.value === "full" ? " с НДС" : " без НДС") : ""}`, o.year_built ? `${o.year_built} год` : null].filter(Boolean).join(" · ")}</span>
      </p>
      <p class="object-checked">Проверено {ago(o.checked_at, now.value)}{o.listed_at ? `, на рынке с ${date(o.listed_at, now.value)}` : `, следим с ${date(o.first_seen, now.value)}`}</p>
    </header>
  );
}

function Body({ file }: { file: ObjectFile }) {
  return (
    <>
      <Sources file={file} />
      <Tax o={file.object} reduced={file.reduced ?? null} rules={vatRules.value} />
      <Worth v={file.valuation} o={file.object} />
      <History file={file} />
      <Facts file={file} />
      <Place file={file} />
    </>
  );
}

function Sources({ file }: { file: ObjectFile }) {
  const live = file.listings.filter((l) => l.status !== "removed");
  return (
    <section class="block" aria-labelledby="h-sources">
      <h2 id="h-sources">{live.length > 1 ? "Где продаётся" : "Источник"}</h2>
      <Offers listings={file.listings} main={live[0]} />
      {file.maybe_same?.length ? (
        <>
          <h3>Похоже, это же жильё</h3>
          <p class="hint">Район, спальни и площадь те же, цена та же или почти та же. Точно ли это оно, мы не знаем: сравните этаж и веранду или спросите продавца.</p>
          <Offers listings={file.maybe_same} />
        </>
      ) : null}
      <p class="hint">Фото и описание смотрите у источника.</p>
    </section>
  );
}

function Offers({ listings, main }: { listings: Listing[]; main?: Listing }) {
  return (
    <ul class="sources">
      {listings.map((l) => (
        <li key={l.url}>
          <a class={`button ${l === main ? "button-main" : ""}`} href={l.url} target="_blank" rel="noopener noreferrer nofollow">
            {sourceName(l.source)}<Icon name="out" /><span class="sr-only">, откроется в новой вкладке</span>
          </a>
          <span class="source-note">
            {l.price_eur == null ? "цена не указана" : euro(l.price_eur)}{l.vat ? `, ${VAT[l.vat]}` : ""}
            <br />{l.status === "removed" ? "снято" : l.status === "missing" ? "нет в каталоге" : `проверено ${dateTime(l.checked_at)}`}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Почему льготной цены нет. Пределы приходят из выгрузки вместе с расчётом. */
function whyNot(code: Reduced["why_not"], rules: VatRules): string {
  if (code === "over_price") return `Льготы ${rules.reduced_pct} % здесь нет: цена в объявлении больше ${euro(rules.limit_eur)}.`;
  if (code === "over_area") return `Обычной льготы ${rules.reduced_pct} % здесь нет: площадь больше ${m2(rules.limit_m2)}.`;
  return `Льготную цену не посчитать: площадь не указана, а льгота ${rules.reduced_pct} % от неё зависит.`;
}

/** Из чего сложилась полная цена. Льгота — отдельной строкой: положена ли она покупателю, мы не знаем. */
function Tax({ o, reduced, rules }: { o: RealtObject; reduced: Reduced | null; rules: VatRules | undefined }) {
  if (!rules || o.price_eur == null) return null;
  if (o.vat_likely)
    return (
      <section class="block" aria-labelledby="h-tax">
        <h2 id="h-tax">НДС не указан</h2>
        <p class="tax-ask">Жильё новое, поэтому к цене, скорее всего, добавится НДС {rules.standard_pct}&nbsp;%. Мы ничего не прибавили: спросите продавца, входит ли налог в {euro(o.price_eur)}.</p>
      </section>
    );
  if (!taxed(o)) return null;
  return (
    <section class="block" aria-labelledby="h-tax">
      <h2 id="h-tax">Полная цена</h2>
      <dl class="sum">
        <div><dt>В объявлении</dt><dd>{euro(o.price_eur)}</dd></div>
        <div><dt>НДС {rules.standard_pct}&nbsp;%</dt><dd>+ {euro(o.full_eur! - o.price_eur)}</dd></div>
        <div class="sum-total"><dt>Вместе</dt><dd>{euro(o.full_eur!)}</dd></div>
      </dl>
      <div class="eased">
        {reduced?.eur != null ? <p>Если вам положена льгота {rules.reduced_pct}&nbsp;%, выйдет примерно <b>{euro(reduced.eur)}</b></p> : reduced?.why_not ? <p>{tidy(whyNot(reduced.why_not, rules))}</p> : null}
        <p class="hint">
          {rules.reduced_pct}&nbsp;% платят за единственное основное жильё, где покупатель живёт сам: с первых {m2(rules.reduced_m2)} и первых {euro(rules.reduced_eur)}, остальное по {rules.standard_pct}&nbsp;%. Дороже {euro(rules.limit_eur)} или больше {m2(rules.limit_m2)} льготы нет. Право на неё подтверждает налоговая, мы его не проверяем.{" "}
          <a href="/about#method">Как считаем</a>, <a href={rules.source_url} target="_blank" rel="noopener noreferrer nofollow">правила на сайте налоговой<span class="sr-only">, откроется в новой вкладке</span></a>
        </p>
      </div>
    </section>
  );
}

/** Та же линейка, что в списке, но с подписями: обычный диапазон, середина и цена объекта. */
function WorthScale({ v, o }: { v: Valuation; o: RealtObject }) {
  // Обе тройки чисел в одних условиях внутри себя: или всё с налогом, или всё как в объявлении.
  const full = basis.value === "full" && v.expected_full_eur != null;
  const price = priceOf(o, full ? "full" : "listing");
  const mid = full ? v.expected_full_eur : v.expected_eur;
  const range = full ? v.range_full_eur : v.range_eur;
  if (price == null || mid == null || v.diff_pct == null) return null;
  // Шкала раздвигается под диапазон: подписи под ней называют суммы, поэтому сравнивать длину с соседями не нужно.
  const reach = Math.max(0.12, ...[price, ...(range ?? [])].map((eur) => Math.abs(eur / mid - 1))) * 1.35;
  const at = (eur: number) => 50 + ((eur / mid - 1) / reach) * 50;
  // Узкий диапазон на телефоне: две суммы налезли бы друг на друга, поэтому они расходятся в стороны от его середины.
  const tight = range != null && at(range[1]) - at(range[0]) < 24;
  const middle = range && (at(range[0]) + at(range[1])) / 2;
  return (
    <div class="worth" role="img" aria-label={`Цена ${euro(price)}, похожие в среднем ${euro(mid)}${range ? `, обычно от ${euro(range[0])} до ${euro(range[1])}` : ""}`}>
      <span class="worth-price" style={{ left: `${at(price)}%` }}><b>{euro(price)}</b></span>
      <span class="worth-rail">
        {range ? <i class="worth-range" style={{ left: `${at(range[0])}%`, right: `${100 - at(range[1])}%` }} /> : null}
        <i class="worth-mid" />
        <i class={`worth-dot mark-${v.verdict}`} style={{ left: `${at(price)}%` }} />
      </span>
      {range ? (
        <span class="worth-labels" data-tight={tight && range[0] !== range[1] ? "" : undefined}>
          <span style={{ left: `${tight ? middle : at(range[0])}%` }}>{euro(range[0])}</span>
          {range[0] === range[1] ? null : <span style={{ left: `${tight ? middle : at(range[1])}%` }}>{euro(range[1])}</span>}
        </span>
      ) : null}
    </div>
  );
}

function Worth({ v, o }: { v: Valuation; o: RealtObject }) {
  useEffect(() => {
    peers.value = new Set(v.peers.map((p) => p.id));
    return () => { peers.value = new Set(); };
  }, [v]);
  const enough = v.verdict !== "insufficient";
  // О налоге карточка уже сказала выше, об обычной цене — в пояснении: второй раз не предупреждаем.
  const warnings = v.warnings.filter((w) => w !== "usual_price" && !(w === "vat_extra" && taxed(o)) && !(w === "vat_unknown" && o.vat_likely));
  return (
    <section class="block" aria-labelledby="h-worth">
      <h2 id="h-worth">{verdictText(v.verdict, v.diff_pct)}</h2>
      {enough ? <WorthScale v={v} o={o} /> : null}
      {enough ? <p class="worth-note"><ConfidenceMeter value={v.confidence} /></p> : v.refusal ? <p>{REFUSAL[v.refusal]}</p> : null}
      {v.reasons.length ? <ul class="reasons">{v.reasons.map((r) => <li key={r}>{tidy(r)}</li>)}</ul> : null}
      {warnings.length ? <ul class="warnings">{warnings.map((w) => <li key={w}>{WARNING[w]}</li>)}</ul> : null}
      {v.factors.length ? (
        <details>
          <summary>Что учли в оценке</summary>
          <dl class="pairs">{v.factors.map((f) => <div key={f.code}><dt>{FACTOR[f.code]}</dt><dd>{signed(f.pct)}</dd></div>)}</dl>
          <p class="hint">На столько каждое свойство сдвигает ожидаемую цену м² относительно похожих.</p>
        </details>
      ) : null}
      {v.peers.length ? <Peers v={v} o={o} /> : null}
      <p class="hint">Сравниваем цены из объявлений, а не цены сделок. <a href="/about#method">Как считаем</a></p>
    </section>
  );
}

function Peers({ v, o }: { v: Valuation; o: RealtObject }) {
  const mixed = v.peers.some((p) => p.area_id !== o.area_id);
  // Если полной ожидаемой цены нет, шкала выше в ценах из объявлений: таблица — в тех же.
  const by = v.expected_full_eur == null ? "listing" : basis.value;
  const show = (x: { price_eur: number | null; full_eur?: number | null; vat?: RealtObject["vat"] }) => {
    const price = priceOf({ price_eur: x.price_eur, full_eur: x.full_eur }, by);
    return price == null ? "—" : euro(price);
  };
  // Налог у одних внутри, у других нет, у третьих о нём молчат: без пометки цены не сравнить.
  const mark = (x: { vat?: RealtObject["vat"]; vat_likely?: boolean }) => (x.vat_likely ? <span class="muted"> НДС?</span> : by === "listing" && x.vat === "extra" ? <span class="muted"> + НДС</span> : null);
  const silent = o.vat_likely || v.peers.some((p) => p.vat_likely);
  const meter = (x: { ppm2: number | null; full_ppm2?: number | null }) => { const value = meterOf(x, by); return value == null ? "—" : num(value); };
  return (
    <div class="table-scroll" tabIndex={0} role="group" aria-label="Похожие объекты">
      <table class="peers">
        <caption>Самые похожие, цены {by === "full" ? "с НДС" : "из объявлений"}</caption>
        <thead><tr><th scope="col">Цена</th><th scope="col">За м²</th><th scope="col">Объект</th>{mixed ? <th scope="col">Район</th> : null}</tr></thead>
        <tbody>
          <tr class="peer-self"><th scope="row">{show(o)}{mark(o)}</th><td>{meter(o)}</td><td>этот объект</td>{mixed ? <td>{areaName(o.area_id) ?? "—"}</td> : null}</tr>
          {v.peers.map((p) => (
            <tr key={p.id} onPointerEnter={() => setHot([p.id])} onPointerLeave={() => setHot([])}>
              <th scope="row">{byId.value.has(p.id) ? <a href={objectHref(p.id)}>{show(p)}</a> : show(p)}{mark(p)}</th>
              <td>{meter(p)}</td>
              <td>{[p.bedrooms == null ? null : beds(p.bedrooms), p.covered_m2 == null ? null : m2(p.covered_m2), p.year_built].filter(Boolean).join(", ") || "—"}</td>
              {mixed ? <td>{areaName(p.area_id) ?? "—"}</td> : null}
            </tr>
          ))}
        </tbody>
      </table>
      {silent ? <p class="hint">«НДС?» — о налоге в объявлении не сказано. Здесь цена как в объявлении, а в сравнении мы считаем, что налог добавится.</p> : null}
    </div>
  );
}

const EVENT = { new: "Появилось", price_down: "Подешевело", price_up: "Подорожало", changed: "Изменилось", missing: "Пропало из каталога", removed: "Снято с продажи", returned: "Вернулось" } as const;

function History({ file }: { file: ObjectFile }) {
  const series = useMemo<Series[]>(() => {
    const by = new Map<string, Series>();
    for (const p of file.prices) {
      if (!by.has(p.source) && by.size === 3) continue;
      const s = by.get(p.source) ?? { id: p.source, name: sourceName(p.source), tone: (by.size + 1) as 1 | 2 | 3, points: [] };
      s.points.push({ x: Date.parse(p.at), label: dateShort(p.at), y: p.price_eur });
      by.set(p.source, s);
    }
    return [...by.values()];
  }, [file]);
  const changed = series.some((s) => s.points.length > 1);
  const events = file.events.filter((e) => e.kind !== "changed" || (e.field && e.new != null)).toReversed();
  const first = file.prices[0];
  return (
    <section class="block" aria-labelledby="h-history">
      <h2 id="h-history">История</h2>
      {changed ? (
        <LineChart series={series} show={euro} axis={(y) => `${num(y / 1000)}к`} label="История цены" step until={Date.parse(file.object.checked_at)} height={190} />
      ) : first ? <p>Цена не менялась с {date(first.at, now.value)}, когда мы увидели объявление.</p> : <p>Цену ни разу не указывали.</p>}
      {taxed(file.object) && file.prices.length ? <p class="hint">Здесь цены из объявлений, НДС к ним не прибавлен.</p> : null}
      <ol class="events">
        {events.slice(0, 12).map((e, i) => (
          <li key={i}>
            <time dateTime={e.at}>{date(e.at, now.value)}</time>
            <span>
              {e.kind === "changed" && e.field ? `${FACT[e.field]}: ${e.old == null ? "не было" : factValue(e.field, e.old, (id) => areaName(id) ?? id)} → ${factValue(e.field, e.new!, (id) => areaName(id) ?? id)}` : EVENT[e.kind]}
              {(e.kind === "price_down" || e.kind === "price_up") && typeof e.old === "number" && typeof e.new === "number" ? `: ${euro(e.old)} → ${euro(e.new)}` : ""}
              {file.object.sources.length > 1 ? <span class="muted"> · {sourceName(e.source)}</span> : null}
            </span>
          </li>
        ))}
      </ol>
    </section>
  );
}

const sentence = (parts: string[]) => { const text = parts.join(", "); return `${text.charAt(0).toUpperCase()}${text.slice(1)}`; };
const IMPORTANT: FactField[] = ["price_eur", "vat", "bedrooms", "covered_m2", "year_built", "condition", "title_deed", "area_id"];
const ORDER: FactField[] = ["kind", "subtype", "bedrooms", "bathrooms", "covered_m2", "plot_m2", "floor", "year_built", "condition", "title_deed", "vat", "furnished", "pool", "energy"];

function Facts({ file }: { file: ObjectFile }) {
  const by = new Map(file.facts.map((f) => [f.field, f]));
  const rows = ORDER.flatMap((field) => by.get(field) ?? []);
  const wanted = file.object.kind === "house" ? [...IMPORTANT, "plot_m2" as const] : IMPORTANT;
  const unknown = wanted.filter((field) => !by.has(field));
  const name = (id: string) => areaName(id) ?? id;
  return (
    <section class="block" aria-labelledby="h-facts">
      <h2 id="h-facts">Что известно</h2>
      <dl class="facts">
        {rows.map((f) => (
          <div key={f.field}>
            <dt>{FACT[f.field]}</dt>
            <dd>
              {factValue(f.field, f.value, name)}
              {f.origin === "text" || f.origin === "legacy" ? <span class="muted"> {ORIGIN[f.origin]}</span> : null}
              {f.others.map((x) => <span class="differs" key={x.source}>{sourceName(x.source)}: {factValue(f.field, x.value, name)}</span>)}
            </dd>
          </div>
        ))}
      </dl>
      {unknown.length ? (
        <div class="unknown"><h3>Чего мы не знаем</h3><p>{sentence(unknown.map((f) => (f === "title_deed" ? "есть ли титул" : f === "vat" ? "входит ли НДС" : f === "area_id" ? "район" : FACT[f].toLowerCase())))}</p><p class="hint">Уточните у продавца.</p></div>
      ) : null}
    </section>
  );
}

function Place({ file }: { file: ObjectFile }) {
  const { geo, area_id } = file.object;
  const area = areaName(area_id);
  return (
    <section class="block" aria-labelledby="h-place">
      <h2 id="h-place">Место</h2>
      <p>{explain(geo, area)}</p>
      {geo && file.places.length ? (
        <dl class="pairs">{file.places.toSorted((a, b) => a.meters - b.meters).map((p) => <div key={p.code}><dt>{PLACE[p.code]}</dt><dd>{away(p.meters, geo.radius_m)}</dd></div>)}</dl>
      ) : null}
      {geo && file.places.length ? <p class="hint">По прямой, с учётом неточности места. Данные OpenStreetMap.</p> : null}
      {area_id && area ? <p><a href={`/areas/${area_id}`}>Район {area}: цены, стройка и что рядом</a></p> : null}
    </section>
  );
}

