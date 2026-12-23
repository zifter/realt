import { useEffect } from "preact/hooks";
import type { District, FeedCity, FeedFile, FeedItem } from "../contract";
import { areasFile, feedFile } from "../lib/data";
import { ago, count, DAY_MS, num } from "../lib/format";
import { DISTRICT, isNewBuild, title } from "../lib/labels";
import { go } from "../lib/route";
import { now, sourceName } from "../lib/state";
import { ConfidenceMeter, Icon, Notice, Ready, Scale } from "../ui/bits";
import { PriceLine, where } from "../ui/ObjectRow";

const CITIES = ["paphos", "limassol"] as const;
const GROUPS: Record<FeedCity["groups"][number]["code"], [name: string, about: string]> = {
  below: ["Дешевле похожих", "Просят меньше, чем за похожее жильё, и сравнение надёжное."],
  new: ["Новые за неделю", "Появились за последние семь дней и стоят не дороже похожих."],
  dropped: ["Подешевели", "Цена снизилась за последний месяц и теперь не выше, чем у похожих."],
};

export function PicksPage({ district }: { district: District }) {
  feedFile.load();
  areasFile.load();
  useEffect(() => {
    document.title = `Рекомендации: ${DISTRICT[district]} — Realt`;
    // У каждого города свой адрес, общий ведёт на первый.
    if (window.location.pathname.replace(/\/+$/, "") === "/picks") go(`/picks/${district}`, { replace: true });
  }, [district]);
  return (
    <main class="page" id="main">
      <header class="page-head">
        <h1>Рекомендации: {DISTRICT[district]}</h1>
        <nav class="segments" aria-label="Город">{CITIES.map((d) => <a key={d} href={`/picks/${d}`} aria-current={d === district ? "page" : undefined}>{DISTRICT[d]}</a>)}</nav>
      </header>
      <Ready of={feedFile} what="рекомендации" rows={8}>
        {(file) => {
          const city = file.cities.find((c) => c.district === district);
          return city?.groups.length ? <City key={district} city={city} file={file} /> : <Empty file={file} city={city} />;
        }}
      </Ready>
    </main>
  );
}

function City({ city, file }: { city: FeedCity; file: FeedFile }) {
  const total = city.groups.reduce((sum, g) => sum + g.items.length, 0);
  return (
    <>
      <p class="picks-lead">{count(total, "вариант", "варианта", "вариантов")} из {num(city.checked)}. Отобрала программа по общим правилам, без рекламы. Это повод посмотреть, а не совет покупать.</p>
      <Rules file={file} city={city} />
      {city.groups.map(({ code, items }) => (
        <section class="picks-group" key={code} aria-labelledby={`h-${code}`}>
          <h2 id={`h-${code}`}>{GROUPS[code][0]}</h2>
          <p class="hint">{GROUPS[code][1]}</p>
          <ul class="picks">{items.map((item) => <Pick key={item.object.id} item={item} />)}</ul>
        </section>
      ))}
    </>
  );
}

function Pick({ item: { object: o, why, ask, source, url } }: { item: FeedItem }) {
  const about = [where(o), o.year_built ? String(o.year_built) : "год не указан", o.condition ? (isNewBuild(o.condition) ? "новостройка" : "вторичка") : null].filter(Boolean);
  const old = now.value - Date.parse(o.checked_at) > 2 * DAY_MS;
  return (
    <li class="pick">
      <h3><a href={`/o/${o.id}`}>{title(o)}</a></h3>
      <PriceLine o={o} />
      <p class="row-about">{about.join(" · ")}</p>
      <p class="pick-why">{why}</p>
      <p class="pick-worth"><Scale diff={o.valuation.diff_pct} verdict={o.valuation.verdict} confidence={o.valuation.confidence} /><ConfidenceMeter value={o.valuation.confidence} /></p>
      {ask.length ? <p class="pick-ask"><span class="muted">Уточнить:</span> {ask.join(", ")}</p> : null}
      <p class="pick-source">
        <a href={url} target="_blank" rel="noopener noreferrer nofollow">{sourceName(source)}<Icon name="out" /><span class="sr-only">, объявление откроется в новой вкладке</span></a>
        <span class={old ? "pick-old" : "muted"}>проверено {ago(o.checked_at, now.value)}</span>
      </p>
    </li>
  );
}

function Rules({ file, city }: { file: FeedFile; city: FeedCity }) {
  const { cheap, unsure, stale } = city.held;
  const held = [
    cheap ? `${num(cheap)} — слишком дёшево` : null, unsure ? `${num(unsure)} — сравнение неточное` : null, stale ? `${num(stale)} — давно не проверяли` : null,
  ].filter(Boolean);
  return (
    <details class="picks-rules">
      <summary>Как отбираем</summary>
      <ul>{file.rules.map((rule) => <li key={rule}>{rule}</li>)}</ul>
      {held.length ? <p>Отсеяны сразу, хотя выглядят дешевле похожих: {held.join(", ")}. Они есть в <a href={`/?d=${city.district}&deal=below`}>общем списке</a>.</p> : null}
    </details>
  );
}

function Empty({ file, city }: { file: FeedFile; city: FeedCity | undefined }) {
  return (
    <>
      <Notice title="Сейчас рекомендовать нечего" actions={<a class="button button-main" href={city ? `/?d=${city.district}` : "/"}>Открыть все объекты</a>}>
        <p>Ни один вариант не прошёл отбор: свежая проверка, понятная цена и надёжное сравнение.</p>
      </Notice>
      {city ? <Rules file={file} city={city} /> : null}
    </>
  );
}
