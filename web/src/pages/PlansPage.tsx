import "../styles/plans.css";
import type { Plans, PlanText } from "../plans-contract";
import { plansFile } from "../lib/data";
import { EMPTY, format } from "../lib/filters";
import { count } from "../lib/format";
import { planDay, planItems, sourcesOf, STATUS_MEANS, STATUSES } from "../lib/plans";
import { narrow } from "../lib/screen";
import { ConfidenceMeter, Ready } from "../ui/bits";
import { sourceGroups, SourceLinks, StatusBadge } from "../ui/planBits";

/** Адрес слоя с планами. На телефоне с выбранным местом открываем сразу карту. */
export const plansHref = (focus: string | null = null) => `/${format(EMPTY, { view: narrow.matches ? "map" : null, layer: "plans", focus })}`;

/** Абзац обзора: под ним видно, откуда он и чей это вывод. */
function Text({ text, plans }: { text: PlanText; plans: Plans }) {
  const sources = sourcesOf(plans, text.sources);
  return (
    <div class="plan-text">
      <p>{text.text}</p>
      {text.ours || sources.length ? <p class="plan-cite">{text.ours ? <b>Наша оценка{sources.length ? ", опирается на: " : ""}</b> : null}{sources.map((s, i) => <span key={s.id}>{i ? "; " : ""}<a href={s.url} target="_blank" rel="noopener noreferrer">{s.publisher}</a>{s.date ? `, ${planDay(s.date)}` : ""}</span>)}</p> : null}
    </div>
  );
}

function Overview({ plans }: { plans: Plans }) {
  const { overview } = plans;
  return (
    <>
      <section class="block" aria-label="Коротко">{overview.lead.map((t) => <Text key={t.text} text={t} plans={plans} />)}</section>
      {overview.regions.map((r) => (
        <section class="block" key={r.region} aria-labelledby={`h-${r.region}`}>
          <h2 id={`h-${r.region}`}>{r.title}</h2>
          {r.paragraphs.map((t) => <Text key={t.text} text={t} plans={plans} />)}
        </section>
      ))}
      <section class="block" aria-labelledby="h-growth">
        <h2 id="h-growth">Какие районы перспективны</h2>
        <p>Это наш вывод по стройкам, сетям и документам, не официальный план и не совет покупать.</p>
        <ul class="plan-grid">
          {planItems(plans, "growth").flatMap((x) => (x.role === "growth" ? [x.it] : [])).map((g) => (
            <li key={g.id}>
              <h3>{g.name}</h3>
              <ConfidenceMeter value={g.confidence} />
              <p>{g.summary}</p>
              <p class="muted">Риск: {g.risks[0]}</p>
              <a href={plansHref(g.id)}>Почему и где на карте<span class="sr-only"> {g.name}</span></a>
            </li>
          ))}
        </ul>
      </section>
      <section class="block" aria-labelledby="h-status">
        <h2 id="h-status">Что значат статусы</h2>
        <dl class="plan-words">{STATUSES.map((s) => <div key={s}><dt><StatusBadge status={s} /></dt><dd>{STATUS_MEANS[s]}{s === "frozen" && !plans.projects.some((p) => p.status === s) ? "; сейчас таких нет" : ""}</dd></div>)}</dl>
      </section>
      <section class="block" aria-labelledby="h-gaps">
        <h2 id="h-gaps">Чего мы не нашли</h2>
        {overview.gaps.map((t) => <Text key={t.text} text={t} plans={plans} />)}
      </section>
      <section class="block" aria-labelledby="h-plan-sources">
        <h2 id="h-plan-sources">Источники</h2>
        <p class="hint">Линии и контуры на карте наши, по OpenStreetMap (© участники OpenStreetMap, лицензия ODbL) и описаниям из источников.</p>
        {sourceGroups.map(([kind, title]) => {
          const list = plans.sources.filter((s) => s.kind === kind);
          return list.length ? <details key={kind}><summary>{title}: {count(list.length, "ссылка", "ссылки", "ссылок")}</summary><SourceLinks sources={list} /></details> : null;
        })}
      </section>
    </>
  );
}

export function PlansPage() {
  plansFile.load();
  const state = plansFile.signal.value;
  return (
    <main class="page plan-page" id="main">
      <header class="page-head">
        <h1>Куда растут Лимассол и Пафос</h1>
        <p>Что строят, что только обещают и какие районы могут вырасти за 15–20 лет.{state.state === "ready" ? ` Сведения на ${planDay(state.value.updated)}.` : ""}</p>
        <a class="button button-main" href={plansHref()}>Открыть на карте</a>
      </header>
      <Ready of={plansFile} what="планы развития" rows={10}>{(plans) => <Overview plans={plans} />}</Ready>
    </main>
  );
}
