import type { ComponentChildren } from "preact";
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { Quantiles } from "../contract";

export function useWidth<T extends HTMLElement>(initial = 600) {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(initial);
  useEffect(() => {
    const node = ref.current!;
    const watcher = new ResizeObserver(([e]) => setWidth(Math.round(e!.contentRect.width)));
    watcher.observe(node);
    return () => watcher.disconnect();
  }, []);
  return [ref, width] as const;
}

/** Круглые деления оси: шаг 1, 2 или 5 на степень десяти. */
export function ticks(min: number, max: number, wanted = 4): number[] {
  if (max <= min) return [min];
  const raw = (max - min) / wanted;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((k) => k * power).find((s) => s >= raw)!;
  const result: number[] = [];
  for (let v = Math.ceil(min / step) * step; v <= max + step * 1e-6; v += step) result.push(+v.toFixed(10));
  return result;
}

export function DataTable({ head, rows, summary = "Показать таблицей" }: { head: string[]; rows: ComponentChildren[][]; summary?: string }) {
  return (
    <details class="as-table">
      <summary>{summary}</summary>
      <div class="table-scroll" tabIndex={0} role="group" aria-label="Таблица данных">
        <table>
          <thead><tr>{head.map((h) => <th key={h} scope="col">{h}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i}>{r.map((cell, j) => (j ? <td key={j}>{cell}</td> : <th key={j} scope="row">{cell}</th>))}</tr>)}</tbody>
        </table>
      </div>
    </details>
  );
}

export interface Point { x: number; label: string; y: number; note?: string }
export interface Series { id: string; name: string; tone: 1 | 2 | 3; points: Point[] }

/** Линии по времени: перекрестие по ближайшей дате, стрелки с клавиатуры, рядом таблица. */
export function LineChart({ series, show, axis, label, step = false, height = 220, until }: {
  series: Series[]; show: (y: number) => string; axis?: (y: number) => string; label: string; step?: boolean; height?: number; until?: number;
}) {
  const [holder, width] = useWidth<HTMLDivElement>();
  const [at, setAt] = useState<number | null>(null);
  const xs = useMemo(() => [...new Set(series.flatMap((s) => s.points.map((p) => p.x)))].sort((a, b) => a - b), [series]);
  const names = useMemo(() => new Map(series.flatMap((s) => s.points.map((p) => [p.x, p.label] as const))), [series]);
  if (!xs.length) return null;
  const ys = series.flatMap((s) => s.points.map((p) => p.y));
  const low = Math.min(...ys);
  const high = Math.max(...ys);
  const pad = (high - low || Math.abs(high) * 0.1 || 1) * 0.15;
  const yMin = low >= 0 ? Math.max(0, low - pad) : low - pad;
  const yMax = high + pad;
  const box = { left: 4, right: 58, top: 12, bottom: 24 };
  const x0 = xs[0]!;
  const x1 = Math.max(xs.at(-1)!, until ?? 0);
  const X = (x: number) => box.left + (x1 === x0 ? 0.5 : (x - x0) / (x1 - x0)) * (width - box.left - box.right);
  const Y = (y: number) => box.top + (1 - (y - yMin) / (yMax - yMin)) * (height - box.top - box.bottom);
  const path = (points: Point[]) => {
    const line = points.map((p, i) => (i === 0 ? `M${X(p.x)} ${Y(p.y)}` : step ? `H${X(p.x)}V${Y(p.y)}` : `L${X(p.x)} ${Y(p.y)}`)).join("");
    return step && until ? `${line}H${X(until)}` : line;
  };
  const active = at == null ? null : xs[at]!;
  const nearest = (clientX: number, rect: DOMRect) => {
    const px = ((clientX - rect.left) / rect.width) * width;
    let best = 0;
    xs.forEach((x, i) => { if (Math.abs(X(x) - px) < Math.abs(X(xs[best]!) - px)) best = i; });
    setAt(best);
  };
  const valueAt = (s: Series, x: number) => (step ? s.points.findLast((p) => p.x <= x) : s.points.find((p) => p.x === x));
  const every = Math.max(1, Math.ceil(xs.length / Math.max(2, Math.floor(width / 84))));
  // Подписи под осью не должны налезать друг на друга, даже если даты стоят неровно.
  const shown: number[] = [];
  const room = (x: number) => (shown.length ? X(x) - X(shown.at(-1)!) > (X(shown.at(-1)!) < 30 ? 100 : 76) : true);
  xs.forEach((x, i) => { if (i % every === 0 && room(x)) shown.push(x); });
  return (
    <figure class="chart">
      {series.length > 1 ? <figcaption class="chart-legend">{series.map((s) => <span key={s.id}><i class={`key tone-${s.tone}`} />{s.name}</span>)}</figcaption> : null}
      <div class="chart-holder" ref={holder}>
        <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label} tabindex={0}
          onPointerDown={(e) => nearest(e.clientX, e.currentTarget.getBoundingClientRect())} onPointerMove={(e) => nearest(e.clientX, e.currentTarget.getBoundingClientRect())}
          onPointerLeave={(e) => e.pointerType === "mouse" && setAt(null)} onPointerCancel={() => setAt(null)}
          onFocus={(e) => e.currentTarget.matches(":focus-visible") && setAt(xs.length - 1)} onBlur={() => setAt(null)}
          onKeyDown={(e) => {
            const move = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
            if (move) { e.preventDefault(); setAt((i) => Math.max(0, Math.min(xs.length - 1, (i ?? xs.length - 1) + move))); }
          }}>
          {ticks(yMin, yMax).map((t) => (
            <g key={t}><line class="grid" x1={box.left} x2={width - box.right} y1={Y(t)} y2={Y(t)} /><text class="tick" x={width - box.right + 8} y={Y(t) + 4}>{(axis ?? show)(t)}</text></g>
          ))}
          {shown.map((x) => <text key={x} class="tick" x={X(x)} y={height - 6} text-anchor={X(x) < 30 ? "start" : "middle"}>{names.get(x)}</text>)}
          {active == null ? null : <line class="cross" x1={X(active)} x2={X(active)} y1={box.top} y2={height - box.bottom} />}
          {series.map((s) => (
            <g key={s.id} class={`line tone-${s.tone}`}>
              <path d={path(s.points)} />
              {(s.points.length <= 14 ? s.points : s.points.slice(-1)).map((p) => <circle key={p.x} cx={X(p.x)} cy={Y(p.y)} r={4} />)}
              {active != null && valueAt(s, active) ? <circle cx={X(active)} cy={Y(valueAt(s, active)!.y)} r={5} /> : null}
            </g>
          ))}
        </svg>
        {active == null ? null : (
          <div class="tooltip" role="status" style={{ left: `${Math.max(0, Math.min(X(active) + 12, width - 190))}px` }}>
            <span class="tooltip-title">{names.get(active)}</span>
            {series.map((s) => { const p = valueAt(s, active); return p ? <span key={s.id}><i class={`key tone-${s.tone}`} /><b>{show(p.y)}</b> {series.length > 1 ? s.name : ""} {p.note ?? ""}</span> : null; })}
          </div>
        )}
      </div>
      <DataTable head={["Дата", ...series.map((s) => s.name)]} rows={xs.map((x) => [names.get(x), ...series.map((s) => { const p = s.points.find((q) => q.x === x); return p ? show(p.y) : "—"; })])} />
    </figure>
  );
}

/** Диапазон на общей шкале: тонкая линия — крайние 10 %, полоса — средняя половина, риска — медиана. */
export function RangeBar({ q, min, max, show }: { q: Quantiles; min: number; max: number; show: (n: number) => string }) {
  if (q.median == null) return <span class="rangebar rangebar-empty">мало данных</span>;
  const at = (v: number) => `${Math.max(0, Math.min(100, ((v - min) / (max - min || 1)) * 100))}%`;
  const width = (a: number, b: number) => `${Math.max(0.6, ((Math.min(b, max) - Math.max(a, min)) / (max - min || 1)) * 100)}%`;
  const text = [`медиана ${show(q.median)}`, q.p25 != null && q.p75 != null ? `половина от ${show(q.p25)} до ${show(q.p75)}` : null, q.p10 != null && q.p90 != null ? `80 % от ${show(q.p10)} до ${show(q.p90)}` : null].filter(Boolean).join(", ");
  return (
    <span class="rangebar" role="img" aria-label={text} title={text}>
      {q.p10 != null && q.p90 != null ? <i class="rangebar-line" style={{ left: at(q.p10), width: width(q.p10, q.p90) }} /> : null}
      {q.p25 != null && q.p75 != null ? <i class="rangebar-box" style={{ left: at(q.p25), width: width(q.p25, q.p75) }} /> : null}
      <i class="rangebar-mid" style={{ left: at(q.median) }} />
    </span>
  );
}

export interface Part { key: string; name: string; value: number; tone: string }
/** Из чего состоит целое. Числа стоят в подписи рядом, цвет только помогает. */
export function Parts({ parts, label, legend = true }: { parts: Part[]; label: string; legend?: boolean }) {
  const total = parts.reduce((s, p) => s + p.value, 0);
  if (!total) return null;
  const pct = (v: number) => `${Math.round((v / total) * 100)}\u00a0%`;
  return (
    <div class="parts">
      <span class="parts-bar" role="img" aria-label={`${label}: ${parts.map((p) => `${p.name} ${pct(p.value)}`).join(", ")}`}>
        {parts.filter((p) => p.value).map((p) => <i key={p.key} class={p.tone} style={{ flexGrow: p.value }} title={`${p.name}: ${p.value} (${pct(p.value)})`} />)}
      </span>
      {legend ? <ul class="parts-legend">{parts.map((p) => <li key={p.key}><i class={p.tone} />{p.name} <b>{pct(p.value)}</b></li>)}</ul> : null}
    </div>
  );
}

/** Столбики: распределение или счёт по дням. */
export function Columns({ items, label, show, height = 150, note }: { items: { key: string; label: string; value: number; tick?: string }[]; label: string; show: (n: number) => string; height?: number; note?: string }) {
  const top = Math.max(1, ...items.map((i) => i.value));
  return (
    <figure class="chart">
      <div class="columns" style={{ height: `${height}px` }} role="img" aria-label={label}>
        {items.map((i) => (
          <span class="column" key={i.key} title={`${i.label}: ${show(i.value)}`}>
            <i style={{ height: i.value ? `${Math.max(2, (i.value / top) * 100)}%` : "0" }} />
          </span>
        ))}
      </div>
      <div class="columns-axis" aria-hidden="true">{items.map((i) => <span key={i.key}>{i.tick ?? ""}</span>)}</div>
      {note ? <p class="hint">{note}</p> : null}
      <DataTable head={["", "Количество"]} rows={items.map((i) => [i.label, show(i.value)])} />
    </figure>
  );
}
