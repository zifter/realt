import type { ComponentChildren } from "preact";
import { useEffect, useId, useMemo, useRef, useState } from "preact/hooks";
import type { District, Kind, RealtObject, Verdict } from "../contract";
import { areasFile } from "../lib/data";
import { activeCount, cleared, EMPTY, type Filters, matches, MAX_BEDS, type Range } from "../lib/filters";
import { count, euro, num, objects as objectsWord } from "../lib/format";
import { DISTRICT, KINDS } from "../lib/labels";
import { type Basis, BASIS, meterOf, priceOf } from "../lib/price";
import { filters, setFilters } from "../lib/route";
import { all, areaName, matched, now } from "../lib/state";
import { Icon } from "./bits";

const set = (patch: Partial<Filters>) => setFilters(patch);

export function Choice<T extends string>({ label, value, options, onChange }: { label: string; value: T | null; options: [T | null, string][]; onChange: (v: T | null) => void }) {
  return (
    <div class="segments" role="group" aria-label={label}>
      {options.map(([v, text]) => <button type="button" key={text} aria-pressed={value === v} onClick={() => onChange(v)}>{text}</button>)}
    </div>
  );
}

function Toggle({ on, children, onClick }: { on: boolean; children: ComponentChildren; onClick: () => void }) {
  return <button type="button" class="chip" aria-pressed={on} onClick={onClick}>{children}</button>;
}

const DistrictChoice = () => (
  <Choice<District> label="Округ" value={filters.value.district} onChange={(district) => set({ district, areas: [], at: null, box: null })}
    options={[[null, "Оба округа"], ["paphos", DISTRICT.paphos], ["limassol", DISTRICT.limassol]]} />
);
const KindChoice = () => (
  <Choice<Kind> label="Тип жилья" value={filters.value.kind} onChange={(kind) => set({ kind })} options={[[null, "Любой"], ["apartment", KINDS.apartment], ["house", KINDS.house]]} />
);
const BuildChoice = () => (
  <Choice<"new" | "resale"> label="Новостройка или вторичка" value={filters.value.build} onChange={(build) => set({ build })} options={[[null, "Любое"], ["new", "Новостройка"], ["resale", "Вторичка"]]} />
);

/** Переключает всё сразу: крупную цену, границу, порядок, медианы и метки на карте. */
export const BasisChoice = () => (
  <Choice<Basis> label="Какие цены показывать" value={filters.value.by} onChange={(by) => by && set({ by })} options={Object.entries(BASIS) as [Basis, string][]} />
);

function BedsChoice() {
  const beds = filters.value.beds;
  return (
    <div class="segments" role="group" aria-label="Спальни">
      {Array.from({ length: MAX_BEDS + 1 }, (_, n) => (
        <button type="button" key={n} aria-pressed={beds.includes(n)} aria-label={n === 0 ? "Студия" : n === MAX_BEDS ? "4 спальни и больше" : count(n, "спальня", "спальни", "спален")}
          onClick={() => set({ beds: beds.includes(n) ? beds.filter((b) => b !== n) : [...beds, n].sort() })}>
          {n === 0 ? "Студия" : n === MAX_BEDS ? "4+" : n}
        </button>
      ))}
    </div>
  );
}

const DEALS: [Verdict, string][] = [["below", "Дешевле похожих"], ["near", "Как у похожих"], ["above", "Дороже похожих"], ["insufficient", "Мало данных"]];
function DealChoice() {
  const deal = filters.value.deal;
  return (
    <div class="checks" role="group" aria-label="Цена относительно похожих">
      {DEALS.map(([v, text]) => (
        <label class="check" key={v}>
          <input type="checkbox" checked={deal.includes(v)} onChange={() => set({ deal: deal.includes(v) ? deal.filter((x) => x !== v) : [...deal, v] })} />
          <i class={`mix-${v}`} />{text}
        </label>
      ))}
    </div>
  );
}

type RangeKey = "price" | "size" | "ppm2" | "year";
const RANGES: Record<RangeKey, { label: string; unit: string; step: number; get: (o: RealtObject, by: Basis) => number | null; show: (n: number) => string }> = {
  price: { label: "Цена", unit: "€", step: 5000, get: priceOf, show: euro },
  size: { label: "Крытая площадь", unit: "м²", step: 5, get: (o) => o.covered_m2, show: num },
  ppm2: { label: "Цена за м²", unit: "€/м²", step: 100, get: meterOf, show: num },
  year: { label: "Год постройки", unit: "", step: 1, get: (o) => o.year_built, show: String },
};

/** Поле границы. Пока человек печатает, текст не трогаем: адрес обновляется через полсекунды, а поле — когда из него вышли. */
function Bound({ name, side, hint }: { name: RangeKey; side: 0 | 1; hint: number }) {
  const { label, unit, step } = RANGES[name];
  const value = filters.value[name][side];
  const input = useRef<HTMLInputElement>(null);
  const timer = useRef(0);
  const show = () => {
    const now = filters.peek()[name][side];
    input.current!.value = now == null ? "" : name === "year" ? String(now) : num(now);
  };
  const save = () => {
    if (!timer.current) return;
    clearTimeout(timer.current);
    timer.current = 0;
    const digits = input.current!.value.replace(/\D/g, "").slice(0, 9);
    const next = [...filters.peek()[name]] as [number | null, number | null];
    next[side] = digits ? Number(digits) : null;
    set({ [name]: next as Range });
  };
  useEffect(() => { if (document.activeElement !== input.current) show(); }, [value]);
  useEffect(() => () => clearTimeout(timer.current), []);
  return (
    <label class="number">
      <span class="sr-only">{`${label}, ${side ? "до" : "от"}`}</span>
      <span aria-hidden="true">{side ? "до" : "от"}</span>
      <input ref={input} type="text" inputMode="numeric" enterKeyHint="done" autoComplete="off" placeholder={name === "year" ? String(hint) : num(Math.round(hint / step) * step)}
        onInput={() => { clearTimeout(timer.current); timer.current = window.setTimeout(save, 500); }}
        onBlur={() => { save(); show(); }} onKeyDown={(e) => e.key === "Enter" && save()} />
      {unit ? <span aria-hidden="true">{unit}</span> : null}
    </label>
  );
}

/** Два числа и гистограмма: видно, сколько объектов отсекает граница. */
function RangeInput({ name }: { name: RangeKey }) {
  const { label, get } = RANGES[name];
  const [low, high] = filters.value[name];

  const others = useMemo(() => all.value.filter((o) => matches(o, { ...filters.value, [name]: EMPTY[name] }, now.value)).map((o) => get(o, filters.value.by)).filter((v): v is number => v != null).sort((a, b) => a - b), [all.value, filters.value]);
  const from = others[Math.floor(others.length * 0.01)] ?? 0;
  const to = others[Math.ceil(others.length * 0.99) - 1] ?? 1;
  const bins = useMemo(() => {
    const result = Array<number>(24).fill(0);
    for (const v of others) result[Math.max(0, Math.min(23, Math.floor(((v - from) / (to - from || 1)) * 24)))]!++;
    return result;
  }, [others]);
  const top = Math.max(1, ...bins);
  const inRange = (i: number) => {
    const a = from + ((to - from) * i) / 24;
    const b = from + ((to - from) * (i + 1)) / 24;
    return (low == null || b > low) && (high == null || a < high);
  };
  return (
    <fieldset class="range">
      <legend>{label}{name === "ppm2" && filters.value.by === "full" ? " с НДС" : ""}</legend>
      {name === "price" ? <BasisChoice /> : null}
      {others.length > 20 ? <div class="bins" aria-hidden="true">{bins.map((n, i) => <i key={i} data-in={inRange(i) ? "" : undefined} style={{ height: `${Math.max(n ? 6 : 0, (n / top) * 100)}%` }} />)}</div> : null}
      <div class="range-row"><Bound name={name} side={0} hint={from} /><Bound name={name} side={1} hint={to} /></div>
    </fieldset>
  );
}

function AreaChoice() {
  const [text, setText] = useState("");
  const f = filters.value;
  const state = areasFile.signal.value;
  const counts = useMemo(() => {
    const m = new Map<string, number>();
    for (const o of all.value) if (o.area_id && matches(o, { ...f, areas: [] }, now.value)) m.set(o.area_id, (m.get(o.area_id) ?? 0) + 1);
    return m;
  }, [all.value, f]);
  if (state.state !== "ready") return <p class="hint">Список районов загружается.</p>;
  const wanted = text.trim().toLowerCase().replaceAll("ё", "е");
  const found = state.value.areas
    .filter((a) => (!f.district || a.district === f.district) && (f.areas.includes(a.id) || counts.has(a.id)) && (!wanted || a.name.toLowerCase().replaceAll("ё", "е").includes(wanted) || a.id.includes(wanted)))
    .sort((a, b) => Number(f.areas.includes(b.id)) - Number(f.areas.includes(a.id)) || (counts.get(b.id) ?? 0) - (counts.get(a.id) ?? 0));
  return (
    <div class="area-choice">
      <input class="field" type="search" placeholder="Найти район" aria-label="Найти район" value={text} onInput={(e) => setText(e.currentTarget.value)} />
      <div class="area-list">
        {found.length ? found.map((a) => (
          <label class="check" key={a.id}>
            <input type="checkbox" checked={f.areas.includes(a.id)} onChange={() => set({ areas: f.areas.includes(a.id) ? f.areas.filter((x) => x !== a.id) : [...f.areas, a.id], at: null, box: null })} />
            <span>{a.name}</span>
            <span class="check-count">{counts.get(a.id) ?? 0}</span>
          </label>
        )) : <p class="hint">Такого района нет среди подходящих объектов.</p>}
      </div>
    </div>
  );
}

const FreshToggle = () => <Toggle on={filters.value.fresh != null} onClick={() => set({ fresh: filters.value.fresh ? null : 7 })}>Новые за неделю</Toggle>;
const DropToggle = () => <Toggle on={filters.value.dropped} onClick={() => set({ dropped: !filters.value.dropped })}>Подешевели</Toggle>;
const DealToggle = () => {
  const on = filters.value.deal.length === 1 && filters.value.deal[0] === "below";
  return <Toggle on={on} onClick={() => set({ deal: on ? [] : ["below"] })}>Дешевле похожих</Toggle>;
};

/** Кнопка с панелью. Открытие, Esc и клик мимо отдаёт браузеру атрибут popover. */
function Menu({ label, active, children, wide }: { label: string; active: boolean; wide?: boolean; children: ComponentChildren }) {
  const id = useId().replaceAll(":", "");
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const node = panel.current!;
    const place = () => {
      const r = button.current!.getBoundingClientRect();
      const width = node.offsetWidth;
      node.style.top = `${r.bottom + 6}px`;
      node.style.left = `${Math.max(8, Math.min(r.left, window.innerWidth - width - 8))}px`;
    };
    const toggle = (e: Event) => {
      const now = (e as ToggleEvent).newState === "open";
      setOpen(now);
      if (now) requestAnimationFrame(place);
    };
    node.addEventListener("beforetoggle", toggle);
    window.addEventListener("resize", place);
    return () => { node.removeEventListener("beforetoggle", toggle); window.removeEventListener("resize", place); };
  }, []);
  return (
    <>
      <button type="button" class="chip" ref={button} popovertarget={id} data-active={active ? "" : undefined}>{label}<Icon name="down" /></button>
      <div popover="auto" id={id} ref={panel} class={`panel ${wide ? "panel-wide" : ""}`} role="dialog" aria-label={label}>{open ? children : null}</div>
    </>
  );
}

function rangeLabel(name: RangeKey, short: string): string {
  const [low, high] = filters.value[name];
  const { show, unit } = RANGES[name];
  const text = (n: number) => (name === "price" && n >= 1000 ? `${num(n / 1000)}к` : name === "price" ? num(n) : show(n));
  if (low == null && high == null) return short;
  // Граница по полной цене и по цене из объявления — разные условия, поэтому кнопка их различает.
  const tail = name === "price" && filters.value.by === "full" ? `${unit} с НДС` : unit;
  if (low != null && high != null) return `${text(low)}–${text(high)} ${tail}`.trim();
  return `${low != null ? "от" : "до"} ${text((low ?? high)!)} ${tail}`.trim();
}

function Section({ title, children }: { title: string; children: ComponentChildren }) {
  return <section class="filter-section"><h3>{title}</h3>{children}</section>;
}

const reset = () => setFilters(cleared(filters.peek()));

export function FilterBar() {
  const f = filters.value;
  const active = activeCount(f);
  const areas = f.areas.length === 1 ? (areaName(f.areas[0]!) ?? "Район") : f.areas.length ? count(f.areas.length, "район", "района", "районов") : "Район";
  const bedsText = f.beds.length ? f.beds.map((n) => (n === 0 ? "студия" : n === MAX_BEDS ? "4+" : n)).join(", ") + (f.beds.some((n) => n > 0) ? " сп." : "") : null;
  const kindText = [f.kind ? KINDS[f.kind] : null, bedsText].filter(Boolean).join(", ") || "Тип и спальни";
  const more = [f.size, f.ppm2, f.year].filter((r) => r[0] != null || r[1] != null).length + (f.build ? 1 : 0);
  return (
    <div class="filterbar" role="search" aria-label="Фильтры">
      <FilterSheet active={active} />
      <div class="filterbar-wide">
        <DistrictChoice />
        <Menu label={areas} active={f.areas.length > 0}><AreaChoice /></Menu>
        <Menu label={rangeLabel("price", "Цена")} active={f.price[0] != null || f.price[1] != null}><RangeInput name="price" /></Menu>
        <Menu label={kindText} active={Boolean(f.kind || f.beds.length)}><Section title="Тип"><KindChoice /></Section><Section title="Спальни"><BedsChoice /></Section></Menu>
        <Menu label={f.deal.length ? `Оценка · ${f.deal.length}` : "Оценка"} active={f.deal.length > 0}><DealChoice /></Menu>
        <Menu label={more ? `Ещё · ${more}` : "Ещё"} active={more > 0} wide>
          <RangeInput name="size" /><RangeInput name="ppm2" /><RangeInput name="year" /><Section title="Состояние"><BuildChoice /></Section>
        </Menu>
      </div>
      <div class="filterbar-quick">
        <span class="only-narrow"><DealToggle /></span><DropToggle /><FreshToggle />
      </div>
      {active ? <button type="button" class="link reset" onClick={reset}>Сбросить</button> : null}
    </div>
  );
}

function FilterSheet({ active }: { active: number }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" class="chip chip-main only-narrow" data-active={active ? "" : undefined} aria-haspopup="dialog" onClick={() => { setOpen(true); dialog.current!.showModal(); }}>
        <Icon name="filters" />Фильтры{active ? ` · ${active}` : ""}
      </button>
      <dialog class="sheet" ref={dialog} aria-label="Фильтры" onClose={() => setOpen(false)} onClick={(e) => e.target === dialog.current && dialog.current!.close()}>
        {open ? (
          <div class="sheet-body">
            <header class="sheet-head"><h2>Фильтры</h2><button type="button" class="icon-button" aria-label="Закрыть" onClick={() => dialog.current!.close()}><Icon name="close" /></button></header>
            <div class="sheet-scroll">
              <Section title="Округ"><DistrictChoice /></Section>
              <RangeInput name="price" />
              <Section title="Тип"><KindChoice /></Section>
              <Section title="Спальни"><BedsChoice /></Section>
              <Section title="Цена относительно похожих"><DealChoice /></Section>
              <Section title="События"><div class="chips"><DropToggle /><FreshToggle /></div></Section>
              <Section title="Состояние"><BuildChoice /></Section>
              <RangeInput name="size" /><RangeInput name="ppm2" /><RangeInput name="year" />
              <Section title="Район"><AreaChoice /></Section>
            </div>
            <footer class="sheet-foot">
              <button type="button" class="button button-quiet" onClick={reset} disabled={!active}>Сбросить</button>
              <button type="button" class="button button-main" onClick={() => dialog.current!.close()}>Показать {objectsWord(matched.value.length)}</button>
            </footer>
          </div>
        ) : null}
      </dialog>
    </>
  );
}
