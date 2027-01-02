import type { ComponentChildren } from "preact";
import { useEffect, useRef } from "preact/hooks";
import "../styles/plans.css";
import type { PlanGrowth, PlanLimit, PlanProject, Plans } from "../plans-contract";
import { areasFile, plansFile } from "../lib/data";
import { LIMIT_KIND, PLAN_KIND, planDay, type PlanItem, planItems, isOld, REGIONS, sourcesOf } from "../lib/plans";
import { filters, focus, planGroup, setFocus } from "../lib/route";
import { narrow } from "../lib/screen";
import { area as areaOf, now } from "../lib/state";
import { ConfidenceMeter, Ready } from "./bits";
import { placeText, PlanIcon, SourceLinks, StatusBadge } from "./planBits";
import { SideCard } from "./Prices";

const shownItems = (plans: Plans) => planItems(plans, planGroup.value, filters.value.district);

function Row({ id, icon, name, note, side }: { id: string; icon: ComponentChildren; name: string; note: string; side: ComponentChildren }) {
  const chosen = focus.value === id;
  return (
    <li>
      <button type="button" class="price-row plan-row" data-row={id} aria-pressed={chosen} onClick={() => (chosen && !narrow.matches ? setFocus(null) : setFocus(id, narrow.matches ? { view: "map" } : {}))}>
        {icon}<span class="price-name">{name}<span class="muted">{note}</span></span><span class="plan-side">{side}</span>
      </button>
    </li>
  );
}

const Group = ({ id, title, note, children }: { id: string; title: string; note?: string; children: ComponentChildren }) => (
  <section class="price-city" aria-labelledby={`h-plans-${id}`}>
    <header><h2 id={`h-plans-${id}`}>{title}</h2>{note ? <p class="muted">{note}</p> : null}</header>
    <ul class="price-rows">{children}</ul>
  </section>
);

/** Список рядом с картой планов: полностью повторяет её, поэтому клавиатуре и читалке карта не нужна. */
export function PlanList() {
  const chosen = focus.value;
  const loaded = plansFile.signal.value.state;
  const pane = useRef<HTMLDivElement>(null);
  // По ссылке на план список приходит позже выбора, поэтому ждём и его.
  useEffect(() => { if (chosen) pane.current?.querySelector(`[data-row="${chosen}"]`)?.scrollIntoView({ block: "nearest" }); }, [chosen, loaded]);
  return (
    <Ready of={plansFile} what="планы развития" rows={8}>
      {(plans) => {
        const items = shownItems(plans);
        const growth = items.flatMap((x) => (x.role === "growth" ? [x.it] : []));
        const projects = items.flatMap((x) => (x.role === "project" ? [x.it] : []));
        const limits = items.flatMap((x) => (x.role === "limit" ? [x.it] : []));
        return (
          <div class="price-list" ref={pane}>
            <h2 class="price-title">Куда растут города</h2>
            <div class="price-notes">
              <p>Дороги, стройки и районы роста от Пафоса до Лимассола. Сведения на {planDay(plans.updated)}.</p>
              <p><a href="/plans">Обзор: куда растут Лимассол и Пафос</a></p>
            </div>
            {growth.length ? <Group id="growth" title="Районы роста" note="наш вывод, не официальные зоны">{growth.map((g) => <Row key={g.id} id={g.id} icon={<i class="plan-key plan-key-growth" aria-hidden="true" />} name={g.name} note={g.horizon} side={<ConfidenceMeter value={g.confidence} />} />)}</Group> : null}
            {REGIONS.map(([region, title]) => {
              const here = projects.filter((p) => p.region === region);
              return here.length ? <Group key={region} id={region} title={`Проекты: ${title}`}>{here.map((p) => <Row key={p.id} id={p.id} icon={<PlanIcon kind={p.kind} />} name={p.name} note={p.place} side={<StatusBadge status={p.status} />} />)}</Group> : null;
            })}
            {limits.length ? <Group id="limits" title="Что мешает росту">{limits.map((l) => <Row key={l.id} id={l.id} icon={<PlanIcon kind={l.kind} />} name={l.name} note={LIMIT_KIND[l.kind]} side={null} />)}</Group> : null}
          </div>
        );
      }}
    </Ready>
  );
}

const Areas = ({ ids }: { ids: readonly string[] }) => {
  const known = ids.flatMap((id) => areaOf(id) ?? []);
  return known.length ? <p class="plan-areas">Районы: {known.map((a, i) => <span key={a.id}>{i ? ", " : ""}<a href={`/areas/${a.id}`}>{a.name}</a></span>)}</p> : null;
};
const Ours = ({ title, children }: { title: string; children: ComponentChildren }) => <div class="plan-ours"><h3>{title} <span>наш вывод</span></h3>{children}</div>;
const AsOf = ({ day }: { day: string }) => <div><dt>Сведения</dt><dd>на {planDay(day)}{isOld(day, now.value) ? <span class="plan-late">Больше года назад: статус мог измениться</span> : null}</dd></div>;

const Project = ({ p, plans }: { p: PlanProject; plans: Plans }) => (
  <>
    <p class="plan-top"><StatusBadge status={p.status} /><span class="muted">{PLAN_KIND[p.kind]}. {p.place}</span></p>
    {p.status_note ? <p>{p.status_note}</p> : null}
    <dl class="plan-dates">
      <div><dt>Срок</dt><dd>{p.term}{p.slipped ? <span class="plan-late">{p.slipped}</span> : null}</dd></div>
      <AsOf day={p.as_of} />
    </dl>
    <p>{p.what}</p>
    <Ours title="Что это значит для жилья рядом"><p>{p.effect}</p></Ours>
    <p class="hint">{placeText(p.precision)} {p.precision_note}</p>
    <Areas ids={p.areas} />
    <h3>Источники</h3>
    <SourceLinks sources={sourcesOf(plans, p.sources)} />
  </>
);

const Growth = ({ g, plans }: { g: PlanGrowth; plans: Plans }) => (
  <>
    <p class="plan-top"><span class="plan-status"><i class="plan-key plan-key-growth" aria-hidden="true" />Район роста, наш вывод</span><ConfidenceMeter value={g.confidence} /></p>
    <p>{g.summary}</p>
    <dl class="plan-dates"><div><dt>Когда</dt><dd>{g.horizon}</dd></div></dl>
    <h3>Почему</h3>
    <ul class="plan-points">{g.why.map((x) => <li key={x}>{x}</li>)}</ul>
    <h3>Риски</h3>
    <ul class="plan-points">{g.risks.map((x) => <li key={x}>{x}</li>)}</ul>
    {g.projects.length ? (
      <>
        <h3>Проекты здесь</h3>
        <ul class="plan-near">{g.projects.map((id) => { const p = plans.projects.find((x) => x.id === id)!; return <li key={id}><button type="button" class="link" onClick={() => setFocus(id, { show: null })}>{p.name}</button><StatusBadge status={p.status} /></li>; })}</ul>
      </>
    ) : null}
    <p class="hint">Контур нарисовали мы, примерно. Это не граница из официального плана.</p>
    <Areas ids={g.areas} />
    <h3>Источники</h3>
    <SourceLinks sources={sourcesOf(plans, g.sources)} />
  </>
);

const Limit = ({ l, plans }: { l: PlanLimit; plans: Plans }) => (
  <>
    <p class="plan-top"><span class="plan-status"><i class="plan-key plan-key-limit" aria-hidden="true" />{LIMIT_KIND[l.kind]}</span></p>
    <p>{l.what}</p>
    <dl class="plan-dates"><AsOf day={l.as_of} /></dl>
    <Ours title="Что это значит для покупки"><p>{l.effect}</p></Ours>
    <p class="hint">{placeText(l.precision)} {l.precision_note}</p>
    <Areas ids={l.areas} />
    <h3>Источники</h3>
    <SourceLinks sources={sourcesOf(plans, l.sources)} />
  </>
);

const Body = ({ item, plans }: { item: PlanItem; plans: Plans }) => (item.role === "project" ? <Project p={item.it} plans={plans} /> : item.role === "growth" ? <Growth g={item.it} plans={plans} /> : <Limit l={item.it} plans={plans} />);

export function PlanCard() {
  areasFile.load();
  const state = plansFile.signal.value;
  const item = state.state === "ready" ? shownItems(state.value).find((x) => x.it.id === focus.value) : null;
  if (!item || state.state !== "ready") return null;
  return <SideCard id={item.it.id} label={`План: ${item.it.name}`} title={item.it.name} className="plan-card"><div class="plan-body" key={item.it.id}><Body item={item} plans={state.value} /></div></SideCard>;
}
