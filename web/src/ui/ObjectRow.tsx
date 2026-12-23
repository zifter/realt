import { computed } from "@preact/signals";
import { useMemo } from "preact/hooks";
import type { RealtObject } from "../contract";
import { count, DAY_MS, euro, ppm2, shortEuro } from "../lib/format";
import { tooGood } from "../lib/filters";
import { DISTRICT, isNewBuild, title } from "../lib/labels";
import { change, meterOf, priceOf, taxed, vatNote, withVat } from "../lib/price";
import { objectHref } from "../lib/route";
import { areaName, basis, hot, now, setHot, vatRules } from "../lib/state";
import { Scale, VerdictText } from "./bits";

export const NEW_DAYS = 7;

/** Две цены: крупно та, что выбрана главной, под ней вторая. Одной суммы без пометки об НДС не бывает. */
export function PriceLine({ o }: { o: RealtObject }) {
  const by = basis.value;
  const price = priceOf(o, by);
  if (price == null || o.price_eur == null) return <span class="price"><span class="row-price"><strong>Цена не указана</strong></span></span>;
  const diff = change(o, by);
  const two = taxed(o);
  const full = withVat(vatRules.value);
  return (
    <span class="price">
      <span class="row-price">
        <strong>{euro(price)}</strong>
        <span class={o.vat_likely ? "vat vat-likely" : "vat"}>{two && by === "full" ? full : vatNote(o)}</span>
        {diff ? <span class={diff < 0 ? "delta delta-down" : "delta"}>{diff < 0 ? "−" : "+"}{shortEuro(Math.abs(diff))}</span> : null}
      </span>
      {two ? <span class="price-other">{by === "full" ? <>в объявлении {euro(o.price_eur)} + НДС</> : <>{full} {euro(o.full_eur!)}</>}</span> : null}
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
  const meter = meterOf(o, basis.value);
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
          <span class="row-ppm2">{meter == null ? "площадь неизвестна" : ppm2(meter)}</span>
          <Scale diff={o.valuation.diff_pct} verdict={o.valuation.verdict} confidence={o.valuation.confidence} />
          <VerdictText o={o} />
        </span>
      </a>
    </li>
  );
}

