import { computed } from "@preact/signals";
import { useMemo } from "preact/hooks";
import type { RealtObject } from "../contract";
import { count, DAY_MS, euro, ppm2, shortEuro } from "../lib/format";
import { tooGood } from "../lib/filters";
import { DISTRICT, isNewBuild, title } from "../lib/labels";
import { objectHref } from "../lib/route";
import { areaName, hot, now, setHot } from "../lib/state";
import { Scale, VerdictText } from "./bits";

export const NEW_DAYS = 7;

export function PriceLine({ o }: { o: RealtObject }) {
  const change = o.price_change && o.price_eur != null ? o.price_eur - o.price_change.from_eur : 0;
  return (
    <span class="row-price">
      <strong>{o.price_eur == null ? "Цена не указана" : euro(o.price_eur)}</strong>
      {o.vat === "extra" && o.price_eur != null ? <span class="vat">+ НДС</span> : null}
      {change ? <span class={change < 0 ? "delta delta-down" : "delta"}>{change < 0 ? "−" : "+"}{shortEuro(Math.abs(change))}</span> : null}
    </span>
  );
}

function tags(o: RealtObject): string[] {
  const found: string[] = [];
  if (o.status === "missing") found.push("пропало из каталога");
  if (tooGood(o)) found.push("слишком дёшево, проверьте");
  if (o.listed_at) {
    const days = Math.floor((now.value - Date.parse(o.listed_at)) / DAY_MS);
    if (days < 1) found.push("новое сегодня");
    else if (days <= NEW_DAYS) found.push(`новое, ${count(days, "день", "дня", "дней")}`);
  }
  if (o.sources.length > 1) found.push(count(o.sources.length, "источник", "источника", "источников"));
  return found;
}

export function where(o: RealtObject): string {
  const area = areaName(o.area_id);
  // Справочник районов ещё в пути: район известен, но назвать его пока нечем.
  if (o.area_id && !area) return DISTRICT[o.district];
  return area ? (area.includes(DISTRICT[o.district]) ? area : `${area}, ${DISTRICT[o.district]}`) : `${DISTRICT[o.district]}, район неизвестен`;
}

export function ObjectRow({ o }: { o: RealtObject }) {
  const isHot = useMemo(() => computed(() => (hot.value.has(o.id) ? "" : undefined)), [o.id]);
  const about = [where(o), o.year_built ? String(o.year_built) : null, o.condition ? (isNewBuild(o.condition) ? "новостройка" : "вторичка") : null].filter(Boolean);
  const labels = tags(o);
  return (
    <li>
      <a
        class="row"
        id={`o${o.id}`}
        href={objectHref(o.id)}
        data-hot={isHot}
        onPointerEnter={(e) => e.pointerType === "mouse" && setHot([o.id])}
        onPointerLeave={() => setHot([])}
        onFocus={() => setHot([o.id])}
        onBlur={() => setHot([])}
      >
        <span class="row-main">
          <PriceLine o={o} />
          <span class="row-title">{title(o)}</span>
          <span class="row-about">{about.join(" · ")}</span>
          {labels.length ? <span class="row-tags">{labels.map((t) => <span class="tag" key={t}>{t}</span>)}</span> : null}
        </span>
        <span class="row-side">
          <span class="row-ppm2">{o.ppm2 == null ? "площадь неизвестна" : ppm2(o.ppm2)}</span>
          <Scale diff={o.valuation.diff_pct} verdict={o.valuation.verdict} confidence={o.valuation.confidence} />
          <VerdictText o={o} />
        </span>
      </a>
    </li>
  );
}

