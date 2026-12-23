import type { ComponentChildren } from "preact";
import type { Confidence, RealtObject, Verdict } from "../contract";
import type { Loaded, Resource } from "../lib/data";
import { wholePercent } from "../lib/format";
import { CONFIDENCE } from "../lib/labels";

const PATHS = {
  list: "M4 6h16M4 12h16M4 18h10",
  map: "M9 4 3 6.5v13L9 17l6 3 6-2.5v-13L15 7 9 4Zm0 0v13m6-10v13",
  filters: "M4 7h9m5 0h2M4 17h2m5 0h9M15.5 4.5v5M8.5 14.5v5",
  back: "M15 5l-7 7 7 7",
  out: "M8 6h10v10M18 6 6 18",
  sun: "M12 3v2m0 14v2M3 12h2m14 0h2M5.6 5.6 7 7m10 10 1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z",
  moon: "M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5Z",
  down: "m6 9 6 6 6-6",
  close: "M6 6l12 12M18 6 6 18",
  pin: "M12 21s7-6.2 7-11.5A7 7 0 0 0 5 9.5C5 14.8 12 21 12 21Zm0-9a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z",
} as const;

export function Icon({ name }: { name: keyof typeof PATHS }) {
  return (
    <svg class="icon" viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
      <path d={PATHS[name]} />
    </svg>
  );
}

const LIMIT = 30;
/** Линейка: где цена объекта относительно похожих. Шкала одна у всех карточек, поэтому список читается столбцом. */
export function Scale({ diff, verdict, confidence }: { diff: number | null; verdict: Verdict; confidence: Confidence }) {
  if (diff == null || verdict === "insufficient") return <span class="scale scale-empty" aria-hidden="true" />;
  const at = 50 + (Math.max(-LIMIT, Math.min(LIMIT, diff)) / LIMIT) * 46;
  return (
    <span class="scale" aria-hidden="true">
      <span class={`scale-mark mark-${verdict} ${confidence === "low" ? "mark-low" : ""}`} style={{ left: `${at}%` }} />
    </span>
  );
}

export function VerdictText({ o }: { o: RealtObject }) {
  const { verdict, diff_pct, confidence } = o.valuation;
  if (verdict === "insufficient" || diff_pct == null) return <span class="verdict verdict-insufficient">мало данных</span>;
  if (verdict === "near") return <span class="verdict">как у похожих</span>;
  const rough = confidence === "low";
  return <span class={`verdict verdict-${verdict}`} title={rough ? "Оценка грубая: похожих мало, они сильно различаются или неясно, входит ли НДС" : undefined}>{rough ? "≈" : "на"} {wholePercent(diff_pct)} {verdict === "below" ? "дешевле" : "дороже"}</span>;
}

export function ConfidenceMeter({ value }: { value: Confidence }) {
  if (!value) return null;
  const level = { low: 1, medium: 2, high: 3 }[value];
  return (
    <span class="confidence">
      <span class="confidence-bars" aria-hidden="true">{[1, 2, 3].map((i) => <i key={i} data-on={i <= level ? "" : undefined} />)}</span>
      Уверенность {CONFIDENCE[value]}
    </span>
  );
}

export function Skeleton({ rows = 6, label = "Загружаем" }: { rows?: number; label?: string }) {
  return (
    <div class="skeleton" role="status" aria-label={label}>
      {Array.from({ length: rows }, (_, i) => <span key={i} />)}
    </div>
  );
}

/** Число с подписью. Когда числа нет, так и пишем: пустое место читается как ошибка. */
export function Stat({ name, value, note }: { name: string; value: string | null; note?: string | null }) {
  return <div><dt>{name}</dt><dd class={value == null ? "stat-none" : undefined}>{value ?? "данных пока недостаточно"}</dd>{note ? <dd class="muted">{note}</dd> : null}</div>;
}

export function Notice({ title, children, actions, main }: { title: string; main?: boolean; children?: ComponentChildren; actions?: ComponentChildren }) {
  return (
    <div class="notice">
      {main ? <h1>{title}</h1> : <h2>{title}</h2>}
      {children}
      {actions ? <div class="notice-actions">{actions}</div> : null}
    </div>
  );
}

/** Общий вид загрузки и ошибки. Содержимое рисуется, только когда данные на месте. */
export function Ready<T>({ of, what, children, rows }: { of: Resource<T>; what: string; rows?: number; children: (value: T) => ComponentChildren }) {
  const state: Loaded<T> = of.signal.value;
  if (state.state === "loading") return <Skeleton rows={rows} label={`Загружаем: ${what}`} />;
  if (state.state === "ready") return <>{children(state.value)}</>;
  return (
    <Notice title={`Не удалось загрузить: ${what}`} actions={<button type="button" class="button" onClick={() => of.retry()}>Повторить</button>}>
      <p>{state.state === "missing" ? "В текущей выгрузке этих данных нет." : "Проверьте интернет и попробуйте ещё раз."}</p>
    </Notice>
  );
}
