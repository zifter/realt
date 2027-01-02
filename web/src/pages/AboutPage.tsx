import { useEffect } from "preact/hooks";
import type { MethodFile, Source, SourcesFile } from "../contract";
import { manifest, methodFile, objectsFile, sourcesFile } from "../lib/data";
import { TOO_GOOD } from "../lib/filters";
import { ago, date, dateTime, num, share, tidy } from "../lib/format";
import { DISTRICT, HEALTH, KINDS, SOURCE_KIND } from "../lib/labels";
import { all, freshness, now } from "../lib/state";
import { Ready } from "../ui/bits";

const FIELDS: [keyof Source["coverage"], string][] = [["price_eur", "Цена"], ["area_id", "Район"], ["geo", "Точка"], ["covered_m2", "Площадь"], ["bedrooms", "Спальни"], ["year_built", "Год"], ["condition", "Состояние"], ["vat", "НДС"]];

export function AboutPage() {
  for (const f of [manifest, methodFile, sourcesFile, objectsFile]) f.load();
  const fresh = freshness.value;
  return (
    <main class="page" id="main">
      <header class="page-head">
        <h1>О данных</h1>
        {fresh ? <p>{fresh.stale ? "Данные устарели: последний обход закончился" : "Последний обход закончился"} {dateTime(fresh.at)} ({ago(fresh.at, now.value)}).{all.value.length ? ` На сайте ${num(all.value.length)} живых объектов.` : objectsFile.signal.value.state === "loading" ? <span class="wait" aria-hidden="true"> На сайте 0 000 живых объектов.</span> : ""}</p>
          : manifest.signal.value.state === "loading" ? <p class="wait" aria-hidden="true">Последний обход закончился 00 декабря в 00:00 (0 часов назад). На сайте 0 000 живых объектов.</p> : null}
      </header>
      <Ready of={sourcesFile} what="источники" rows={12}>{(value) => <Sources file={value} />}</Ready>
      <Ready of={methodFile} what="методика" rows={8}>{(value) => <Method file={value} />}</Ready>
      <section class="block" aria-labelledby="h-limits">
        <h2 id="h-limits">Чего здесь нет</h2>
        <ul class="plain">
          <li>Фото, полных описаний и контактов продавцов. Их смотрите у источника.</li>
          <li>Цен настоящих сделок по конкретным домам.</li>
          <li>Точных адресов: у большинства объектов известен квартал или только район. Насколько точна точка, видно по форме метки и в карточке.</li>
          <li>Советов покупать. Оценка сравнивает объявления между собой и не заменяет осмотр, юриста и оценщика.</li>
        </ul>
        {manifest.signal.value.state === "ready" ? <p class="hint">Карта, районы и расстояния: {manifest.signal.value.value.geo_source}. Подложка карты: Protomaps.</p> : null}
        <p class="hint">Планы развития собраны вручную из документов и новостей: <a href="/plans">обзор и источники</a>.</p>
      </section>
    </main>
  );
}

function Sources({ file }: { file: SourcesFile }) {
  const live = file.sources.filter((s) => s.status === "connected").sort((a, b) => b.active - a.active);
  const closed = file.sources.filter((s) => s.status !== "connected");
  return (
    <>
      <section class="block" aria-labelledby="h-live">
        <h2 id="h-live">Источники</h2>
        <div class="table-scroll" tabIndex={0} role="group" aria-label="Подключённые источники">
          <table class="about-sources">
            <thead><tr><th scope="col">Источник</th><th scope="col" class="num">Объявлений</th><th scope="col">Состояние</th>{FIELDS.map(([k, t]) => <th scope="col" class="num" key={k}>{t}</th>)}</tr></thead>
            <tbody>
              {live.map((s) => (
                <tr key={s.id}>
                  <th scope="row"><a href={s.homepage} target="_blank" rel="noopener noreferrer nofollow">{s.name}</a><span class="muted">{SOURCE_KIND[s.kind]}</span></th>
                  <td class="num">{num(s.active)}</td>
                  <td><span class={`health health-${s.health ?? "never"}`}>{s.active && (s.health ?? "never") === "never" ? "Первый обход ещё идёт" : HEALTH[s.health ?? "never"]}</span><span class="muted">{s.last_ok_at ? ago(s.last_ok_at, now.value) : ""}{s.problem ? ` ${s.problem}` : ""}</span></td>
                  {FIELDS.map(([k]) => <td class="num" key={k}>{!s.active || s.coverage[k] == null ? "—" : share(s.coverage[k])}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p class="hint">Проценты показывают, у какой части объявлений источника известно поле. Одно жильё из разных источников на сайте склеено в один объект.</p>
      </section>
      <section class="block" aria-labelledby="h-policy">
        <h2 id="h-policy">Условия источников</h2>
        <dl class="policies">{live.map((s) => <div key={s.id}><dt>{s.name}</dt><dd>{s.policy} <span class="muted">Проверено {date(s.checked_on, now.value)}.</span></dd></div>)}</dl>
      </section>
      {closed.length ? (
        <section class="block" aria-labelledby="h-closed">
          <h2 id="h-closed">Что подключить не удалось</h2>
          <dl class="policies">{closed.map((s) => <div key={s.id}><dt><a href={s.homepage} target="_blank" rel="noopener noreferrer nofollow">{s.name}</a></dt><dd>{s.policy} <span class="muted">Проверено {date(s.checked_on, now.value)}.</span></dd></div>)}</dl>
        </section>
      ) : null}
    </>
  );
}

function Method({ file }: { file: MethodFile }) {
  // По ссылке «Как считаем» приходят прямо сюда, но раздел появляется позже страницы.
  useEffect(() => { if (window.location.hash === "#method") document.getElementById("method")?.scrollIntoView(); }, []);
  return (
    <>
      <section class="block" aria-labelledby="method">
        <h2 id="method">Как считаем</h2>
        <dl class="policies">{file.notes.map((n) => <div key={n.title}><dt>{n.title}</dt><dd>{tidy(n.text)}</dd></div>)}
          <div><dt>Порядок «Сначала выгодные»</dt><dd>Выше стоят объекты, которые заметно дешевле похожих и оценены надёжнее. Если цена ниже больше чем на {TOO_GOOD}&nbsp;%, причина чаще в ошибке или особых условиях, поэтому такие объекты стоят ниже и помечены.</dd></div>
        </dl>
      </section>
      {file.model_check.length ? (
        <section class="block" aria-labelledby="h-check">
          <h2 id="h-check">Насколько ошибается оценка</h2>
          <div class="table-scroll" tabIndex={0} role="group" aria-label="Проверка оценки">
            <table>
              <thead><tr><th scope="col">Жильё</th><th scope="col" class="num">Проверено</th><th scope="col" class="num">Обычная ошибка</th><th scope="col" class="num">У 80 % не больше</th><th scope="col" class="num">Без оценки</th></tr></thead>
              <tbody>{file.model_check.map((r, i) => (
                <tr key={i}><th scope="row">{[r.kind ? KINDS[r.kind] : "Всё жильё", r.district ? DISTRICT[r.district] : null].filter(Boolean).join(", ")}</th><td class="num">{num(r.n)}</td>
                  <td class="num">{r.median_ape == null ? "—" : `${r.median_ape.toLocaleString("ru-RU")} %`}</td><td class="num">{r.p80_ape == null ? "—" : `${r.p80_ape.toLocaleString("ru-RU")} %`}</td><td class="num">{r.refused_share == null ? "—" : share(r.refused_share)}</td></tr>
              ))}</tbody>
            </table>
          </div>
          <p class="hint">Прячем часть объявлений, оцениваем их по остальным и сравниваем с настоящей ценой. Версия методики: {file.version}.</p>
        </section>
      ) : null}
    </>
  );
}
