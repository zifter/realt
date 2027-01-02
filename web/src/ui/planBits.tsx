import type { PlanKind, PlanLimitKind, PlanSource, PlanStatus } from "../plans-contract";
import { PLAN_SOURCE, planDay, STATUS } from "../lib/plans";
import { PLAN_ICONS } from "./planIcons";

export const PlanIcon = ({ kind }: { kind: PlanKind | PlanLimitKind }) => (
  <svg class="icon" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d={PLAN_ICONS[kind]} /></svg>
);

/** Знак статуса: чем полнее круг, тем ближе стройка. Слово рядом обязательно: одного рисунка мало. */
export const StatusBadge = ({ status }: { status: PlanStatus }) => <span class={`plan-status plan-${status}`}><i class="plan-sign" aria-hidden="true" />{STATUS[status]}</span>;

/** Образец линии с карты. */
export const LineSample = ({ status }: { status: PlanStatus }) => <svg class={`plan-line plan-${status}`} viewBox="0 0 30 8" width="30" height="8" aria-hidden="true"><path d="M3 4h24" /></svg>;

export const SourceLinks = ({ sources }: { sources: readonly PlanSource[] }) => (
  <ul class="plan-sources">
    {sources.map((s) => (
      <li key={s.id}><a href={s.url} target="_blank" rel="noopener noreferrer">{s.publisher}: {s.title}</a><span class="muted">{s.date ? planDay(s.date) : "без даты"}, {SOURCE_KIND[s.kind]}</span></li>
    ))}
  </ul>
);
const SOURCE_KIND: Record<PlanSource["kind"], string> = { official: "официальный источник", eu: "документ ЕС", professional: "палата или юристы", press: "пресса", developer: "застройщик о себе" };
export const sourceGroups = Object.entries(PLAN_SOURCE) as [PlanSource["kind"], string][];

/** Точное место или нет — словами: по рисунку на карте этого можно не заметить. */
export const placeText = (precision: "exact" | "approx") => `Место на карте ${precision === "exact" ? "точное" : "примерное"}.`;
