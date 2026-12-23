import { useEffect } from "preact/hooks";
import type { District, FeedCard, FeedFile, FeedItem, FeedSlice } from "../contract";
import { areasFile, feedFile } from "../lib/data";
import { ago, count, DAY_MS, num } from "../lib/format";
import { DISTRICT, isNewBuild, KINDS, title } from "../lib/labels";
import { go, query } from "../lib/route";
import { now, sourceName } from "../lib/state";
import { ConfidenceMeter, Icon, Notice, Ready, Scale } from "../ui/bits";
import { PriceLine, where } from "../ui/ObjectRow";

type Kind = FeedSlice["kind"];
type Beds = FeedSlice["beds"];
interface Choice { kind: Kind; beds: Beds }

const CITIES = ["paphos", "limassol"] as const;
const KIND_OPTIONS: [Kind, string][] = [[null, "Всё"], ["apartment", KINDS.apartment], ["house", KINDS.house]];
// Короткая надпись на кнопке, полная для чтения с экрана и окончание фразы «87 домов …».
const BEDS_OPTIONS: [value: Beds, short: string, name: string, tail: string][] = [
  [null, "Любые", "Любые", ""], [1, "до 1", "до 1 спальни или студия", " до одной спальни"], [2, "2", "2 спальни", " с двумя спальнями"],
  [3, "3", "3 спальни", " с тремя спальнями"], [4, "4+", "4+ спальни", " от четырёх спален"],
];
const GROUPS: Record<FeedSlice["groups"][number]["code"], [name: string, about: string]> = {
  below: ["Дешевле похожих", "Просят меньше, чем за похожее жильё, и сравнение надёжное."],
  new: ["Новые за неделю", "Появились за последние семь дней и стоят не дороже похожих."],
  dropped: ["Подешевели", "Цена снизилась за последний месяц и теперь не выше, чем у похожих."],
};

const choiceOf = (q: URLSearchParams): Choice => ({
  kind: KIND_OPTIONS.find(([v]) => v === q.get("kind"))?.[0] ?? null,
  beds: BEDS_OPTIONS.find(([v]) => v != null && String(v) === q.get("beds"))?.[0] ?? null,
});
const hrefOf = (district: District, { kind, beds }: Choice) => {
  const q = [kind ? `kind=${kind}` : null, beds ? `beds=${beds}` : null].filter(Boolean).join("&");
  return `/picks/${district}${q ? `?${q}` : ""}`;
};
/** Общий список с тем же выбором: там студия и одна спальня — два разных значения. */
const listHref = (district: District, { kind, beds }: Choice, deal = false) =>
  `/?d=${district}${kind ? `&kind=${kind}` : ""}${beds ? `&beds=${beds === 1 ? "0,1" : beds}` : ""}${deal ? "&deal=below" : ""}`;
const picked = (slice: FeedSlice | undefined) => slice?.groups.reduce((sum, g) => sum + g.items.length, 0) ?? 0;
const checked = ({ kind, beds, checked: n }: FeedSlice) =>
  (kind === "apartment" ? count(n, "квартира", "квартиры", "квартир") : kind === "house" ? count(n, "дом", "дома", "домов") : count(n, "вариант", "варианта", "вариантов")) + BEDS_OPTIONS.find(([v]) => v === beds)![3];

export function PicksPage({ district }: { district: District }) {
  feedFile.load();
  areasFile.load();
  const choice = choiceOf(query.value);
  useEffect(() => {
    document.title = `Рекомендации: ${DISTRICT[district]} — Realt`;
    // У каждого города свой адрес, общий ведёт на первый.
    if (window.location.pathname.replace(/\/+$/, "") === "/picks") go(`/picks/${district}${window.location.search}`, { replace: true });
  }, [district]);
  return (
    <main class="page" id="main">
      <header class="page-head">
        <h1>Рекомендации: {DISTRICT[district]}</h1>
        <nav class="segments" aria-label="Город">{CITIES.map((d) => <a key={d} href={hrefOf(d, choice)} aria-current={d === district ? "page" : undefined}>{DISTRICT[d]}</a>)}</nav>
      </header>
      <Ready of={feedFile} what="рекомендации" rows={8}>{(file) => <Feed file={file} district={district} choice={choice} />}</Ready>
    </main>
  );
}

function Feed({ file, district, choice }: { file: FeedFile; district: District; choice: Choice }) {
  const slices = file.cities.find((c) => c.district === district)?.slices ?? [];
  const at = ({ kind, beds }: Choice) => slices.find((s) => s.kind === kind && s.beds === beds);
  const slice = at(choice);
  const total = picked(slice);
  const cards = new Map(file.cards.map((c) => [c.object.id, c]));
  const option = (next: Choice, short: string, name: string, now: boolean) => {
    const empty = !picked(at(next));
    return (
      <button type="button" key={short} aria-pressed={now} aria-label={`${name}${empty ? ", сейчас рекомендаций нет" : ""}`} data-empty={empty ? "" : undefined}
        onClick={() => go(hrefOf(district, next), { replace: true })}>{short}</button>
    );
  };
  return (
    <>
      <div class="picks-choice">
        <div class="segments" role="group" aria-label="Вид жилья">{KIND_OPTIONS.map(([kind, name]) => option({ ...choice, kind }, name, name, kind === choice.kind))}</div>
        <div class="picks-beds"><span class="muted" aria-hidden="true">Спальни</span><div class="segments" role="group" aria-label="Спальни">{BEDS_OPTIONS.map(([beds, short, name]) => option({ ...choice, beds }, short, name, beds === choice.beds))}</div></div>
      </div>
      <p class={total ? "picks-lead" : "sr-only"} role="status">
        {total && slice ? <>{count(total, "вариант", "варианта", "вариантов")} из {num(slice.checked)}. Отобрала программа по общим правилам, без рекламы. Это повод посмотреть, а не совет покупать.</> : "Сейчас рекомендовать нечего."}
      </p>
      {slice && total ? (
        <>
          <Rules file={file} district={district} slice={slice} />
          {slice.groups.some((g) => g.code === "below") ? null : <p class="picks-none">Дешевле похожих здесь сейчас ничего нет: ни один вариант не прошёл проверку.</p>}
          {slice.groups.map(({ code, items }) => (
            <section class="picks-group" key={code} aria-labelledby={`h-${code}`}>
              <h2 id={`h-${code}`}>{GROUPS[code][0]}</h2>
              <p class="hint">{GROUPS[code][1]}</p>
              <ul class="picks">{items.map((item) => <Pick key={item.id} item={item} card={cards.get(item.id)} />)}</ul>
            </section>
          ))}
        </>
      ) : <Empty file={file} district={district} choice={choice} slice={slice} />}
    </>
  );
}

function Pick({ item, card }: { item: FeedItem; card: FeedCard | undefined }) {
  if (!card) return null;
  const { object: o, ask, source, url } = card;
  const about = [where(o), o.year_built ? String(o.year_built) : "год не указан", o.condition ? (isNewBuild(o.condition) ? "новостройка" : "вторичка") : null].filter(Boolean);
  const old = now.value - Date.parse(o.checked_at) > 2 * DAY_MS;
  return (
    <li class="pick">
      <h3><a href={`/o/${o.id}`}>{title(o)}</a></h3>
      <PriceLine o={o} />
      <p class="row-about">{about.join(" · ")}</p>
      <p class="pick-why">{item.why}</p>
      <p class="pick-worth"><Scale diff={o.valuation.diff_pct} verdict={o.valuation.verdict} confidence={o.valuation.confidence} /><ConfidenceMeter value={o.valuation.confidence} /></p>
      {ask.length ? <p class="pick-ask"><span class="muted">Уточнить:</span> {ask.join(", ")}</p> : null}
      <p class="pick-source">
        <a href={url} target="_blank" rel="noopener noreferrer nofollow">{sourceName(source)}<Icon name="out" /><span class="sr-only">, объявление откроется в новой вкладке</span></a>
        <span class={old ? "pick-old" : "muted"}>проверено {ago(o.checked_at, now.value)}</span>
      </p>
    </li>
  );
}

function heldBack({ held: { cheap, unsure, stale } }: FeedSlice): string {
  return [
    cheap ? `${num(cheap)} — слишком дёшево` : null, unsure ? `${num(unsure)} — сравнение неточное` : null,
    stale ? `${num(stale)} — давно не проверяли` : null,
  ].filter(Boolean).join(", ");
}

/** У этих и в карточке вывод «как у похожих», поэтому среди «дешевле похожих» их нет. */
const usualHere = ({ held: { usual } }: FeedSlice) =>
  usual ? `Ещё ${count(usual, "вариант стоит", "варианта стоят", "вариантов стоят")} ниже середины похожих, но рядом почти за те же деньги есть такое же жильё. Это обычная цена, а не выгодная.` : null;

function Rules({ file, district, slice }: { file: FeedFile; district: District; slice: FeedSlice | undefined }) {
  const held = slice && heldBack(slice);
  return (
    <details class="picks-rules">
      <summary>Как отбираем</summary>
      <ul>{file.rules.map((rule) => <li key={rule}>{rule}</li>)}</ul>
      {slice && held ? <p>Выглядят дешевле похожих, но выгодными не названы: {held}. Они есть в <a href={listHref(district, slice, true)}>общем списке</a>.</p> : null}
      {slice && usualHere(slice) ? <p>{usualHere(slice)}</p> : null}
    </details>
  );
}

function Empty({ file, district, choice, slice }: { file: FeedFile; district: District; choice: Choice; slice: FeedSlice | undefined }) {
  const held = slice && heldBack(slice);
  return (
    <>
      <Notice title="Хороших вариантов сейчас нет" actions={(
        <>
          <a class="button button-main" href={listHref(district, choice)}>Открыть все объекты</a>
          {choice.kind || choice.beds ? <button type="button" class="button" onClick={() => go(`/picks/${district}`, { replace: true })}>Сбросить выбор</button> : null}
        </>
      )}>
        <p>{slice?.checked ? `${DISTRICT[district]}: проверили ${checked(slice)}, отбор никто не прошёл.` : `${DISTRICT[district]}: такого жилья в продаже нет.`}</p>
        {held ? <p>Выглядят дешевле похожих, но выгодными не названы: {held}.</p> : null}
        {slice && usualHere(slice) ? <p>{usualHere(slice)}</p> : null}
      </Notice>
      <Rules file={file} district={district} slice={undefined} />
    </>
  );
}
