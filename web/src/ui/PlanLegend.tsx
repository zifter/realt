import { useState } from "preact/hooks";
import "../styles/plans.css";
import { STATUS, STATUSES } from "../lib/plans";
import { Icon } from "./bits";
import { LineSample } from "./planBits";

/** Обозначения планов. На телефоне свёрнуты в строку, как у карты объектов. */
export function PlanLegend() {
  const [open, setOpen] = useState(false);
  return (
    <div class="legend plan-legend" data-open={open ? "" : undefined}>
      <button type="button" class="legend-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Свернуть" : "Обозначения"}<Icon name="down" /></button>
      <p>Чем полнее круг, тем ближе стройка</p>
      <ul aria-label="Статус проекта">
        {STATUSES.map((s) => <li key={s} class={`plan-${s}`}><LineSample status={s} /><i class="plan-sign" aria-hidden="true" />{STATUS[s].toLowerCase()}</li>)}
      </ul>
      <ul aria-label="Контуры">
        <li><i class="plan-key plan-key-growth" aria-hidden="true" />район роста, наш вывод</li>
        <li><i class="plan-key plan-key-limit" aria-hidden="true" />мешает росту</li>
        <li><i class="plan-key plan-key-approx" aria-hidden="true" />граница примерная</li>
      </ul>
    </div>
  );
}
