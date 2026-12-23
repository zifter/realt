import { useEffect, useRef, useState } from "preact/hooks";
import { objectsFile } from "../lib/data";
import { activeCount, cleared, EMPTY, type Filters, matches, median, SORTS, type Sort } from "../lib/filters";
import { euro, num, objects as objectsWord, ppm2 } from "../lib/format";
import { meterOf, priceOf } from "../lib/price";
import { filters, setFilters } from "../lib/route";
import { levelOf } from "../lib/place";
import { all, areaName, listed, matched, now, withoutPlace } from "../lib/state";
import { Notice, Ready } from "./bits";
import { BasisChoice } from "./FilterBar";
import { ObjectRow } from "./ObjectRow";

const PAGE = 30;

export function ObjectList() {
  const { state } = objectsFile.signal.value;
  // Пока данные в пути, порядок и вид цены уже на своих местах: список встаёт на место заготовки и ничего не сдвигает.
  if (state === "loading" || state === "ready") return <Listed waiting={state === "loading"} />;
  return <Ready of={objectsFile} what="объекты">{() => null}</Ready>;
}

function Listed({ waiting }: { waiting: boolean }) {
  const items = listed.value;
  const f = filters.value;
  const [limit, setLimit] = useState(PAGE);
  const more = useRef<HTMLButtonElement>(null);
  const signature = JSON.stringify(f);
  useEffect(() => setLimit(PAGE), [signature]);
  useEffect(() => {
    const node = more.current;
    if (!node) return;
    const watcher = new IntersectionObserver((e) => e[0]!.isIntersecting && setLimit((n) => n + PAGE), { rootMargin: "600px" });
    watcher.observe(node);
    return () => watcher.disconnect();
  }, [limit, signature, items.length > limit]);

  const price = median(items.map((o) => priceOf(o, f.by)));
  const meter = median(items.map((o) => meterOf(o, f.by)));
  return (
    <>
      <div class="list-head">
        <p class="list-count" role="status">
          {waiting ? <span class="wait"><strong>0 000 объектов</strong></span> : <strong>{objectsWord(items.length)}</strong>}
          {waiting ? <span class="wait">медиана</span> : null}
          {price == null ? null : <span>медиана {euro(price)}{meter == null ? null : <span class="list-ppm2">, {ppm2(meter)}</span>}</span>}
        </p>
        <label class="sort">
          <span class="sr-only">Порядок</span>
          <select value={f.sort} onChange={(e) => setFilters({ sort: e.currentTarget.value as Sort })}>
            {Object.entries(SORTS).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
          </select>
        </label>
      </div>
      <div class="basis"><span aria-hidden="true">Цены</span><BasisChoice /></div>
      {waiting ? null : <PlaceNote />}
      {waiting ? (
        <div class="skeleton skeleton-rows" role="status" aria-label="Загружаем: объекты">{Array.from({ length: 8 }, (_, i) => <span key={i} />)}</div>
      ) : items.length ? (
        <ol class="rows">{items.slice(0, limit).map((o) => <ObjectRow key={o.id} o={o} />)}</ol>
      ) : (
        <Nothing />
      )}
      {items.length > limit ? (
        <button type="button" class="button more" ref={more} onClick={() => setLimit((n) => n + PAGE)}>Показать ещё</button>
      ) : null}
    </>
  );
}

/** Почему в списке не всё, что подошло: карта, общая точка района или неизвестное место. */
function PlaceNote() {
  const f = filters.value;
  const lost = withoutPlace.value.length;
  if (f.at === "none")
    return <p class="place-note">Место этих объектов неизвестно, на карте их нет. <button type="button" class="link" onClick={() => setFilters({ at: null })}>Вернуться к карте</button></p>;
  if (f.at) {
    const names = [...new Set(listed.value.map((o) => areaName(o.area_id)).filter(Boolean))];
    const vague = listed.value.every((o) => o.geo && levelOf(o.geo) === "area");
    return (
      <p class="place-note">
        {names.length === 1 ? `Район ${names[0]}.` : "Одна точка."}{" "}
        {vague ? "Точного места в объявлениях нет, поэтому они стоят в центре района." : "У этих объектов одно место: это один проект или соседние дома."}{" "}
        <button type="button" class="link" onClick={() => setFilters({ at: null })}>Показать соседние</button>
      </p>
    );
  }
  if (!f.box) return null;
  const outside = matched.value.length - listed.value.length - lost;
  if (!outside && !lost) return null;
  return (
    <p class="place-note">
      Показано то, что видно на карте.{" "}
      {outside > 0 ? <button type="button" class="link" onClick={() => setFilters({ box: null })}>Ещё {num(outside)} вне карты</button> : null}
      {outside > 0 && lost ? ", " : null}
      {lost ? <button type="button" class="link" onClick={() => setFilters({ at: "none" })}>{outside > 0 ? "" : "Ещё "}{num(lost)} без точного района</button> : null}
    </p>
  );
}

const PARTS: [string, Partial<Filters>][] = [
  ["округа", { district: null }], ["района", { areas: [] }], ["типа жилья", { kind: null }], ["цены", { price: EMPTY.price }], ["числа спален", { beds: [] }], ["площади", { size: EMPTY.size }],
  ["цены за м²", { ppm2: EMPTY.ppm2 }], ["года", { year: EMPTY.year }], ["новостройки или вторички", { build: null }], ["оценки", { deal: [] }], ["снижения цены", { dropped: false }], ["новизны", { fresh: null }],
];

function Nothing() {
  const f = filters.value;
  if (matched.value.length)
    return (
      <Notice title="В этой части карты ничего нет" actions={<button type="button" class="button" onClick={() => setFilters({ box: null, at: null })}>Показать {objectsWord(matched.value.length)}</button>}>
        <p>Подходящие объекты есть в других местах.</p>
      </Notice>
    );
  // Какое одно условие мешает больше всего.
  const hints = PARTS.map(([name, patch]) => ({ name, patch, n: JSON.stringify({ ...f, ...patch }) === JSON.stringify(f) ? 0 : all.value.filter((o) => matches(o, { ...f, ...patch }, now.value)).length }))
    .filter((h) => h.n > 0)
    .sort((a, b) => b.n - a.n)
    .slice(0, 3);
  return (
    <Notice title="Под такие условия ничего нет" actions={activeCount(f) ? <button type="button" class="button" onClick={() => setFilters(cleared(f))}>Сбросить все условия</button> : null}>
      {hints.length ? (
        <ul class="hints">
          {hints.map((h) => <li key={h.name}><button type="button" class="link" onClick={() => setFilters({ ...h.patch, box: null, at: null })}>Без {h.name}: {objectsWord(h.n)}</button></li>)}
        </ul>
      ) : <p>Попробуйте убрать часть условий.</p>}
    </Notice>
  );
}
