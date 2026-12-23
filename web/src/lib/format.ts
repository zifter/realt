const whole = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 });
const tenth = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 });

export const NBSP = "\u00a0";
export const num = (value: number) => whole.format(value);
export const euro = (value: number) => `${whole.format(value)}${NBSP}€`;
export const ppm2 = (value: number) => `${whole.format(value)}${NBSP}€/м²`;
export const m2 = (value: number) => `${whole.format(value)}${NBSP}м²`;
export const share = (value: number) => `${whole.format(value * 100)}${NBSP}%`;

/** 285 000 → «285к», 1 250 000 → «1,25 млн». Для подписей на карте. */
export function shortEuro(value: number): string {
  if (value >= 1_000_000) return `${new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(value / 1_000_000)}${NBSP}млн`;
  return `${Math.round(value / 1000)}к`;
}

/** Проценты: до 10 с десятыми, дальше целые. Знак — отдельным словом «дешевле» или «дороже». */
export function percent(value: number): string {
  const abs = Math.abs(value);
  return `${(abs < 10 ? tenth : whole).format(abs)}${NBSP}%`;
}

/**
 * Отличие от похожих: только целые, ровно половина — к чётному. Так же округляет выгрузка в своих пояснениях,
 * иначе заголовок говорит «31 %», а текст под ним «30 %».
 */
export function wholePercent(value: number): string {
  const abs = Math.abs(value);
  const low = Math.floor(abs);
  return `${whole.format(abs - low === 0.5 ? low + (low % 2) : abs)}${NBSP}%`;
}

export function signed(value: number): string {
  return `${value < 0 ? "−" : value > 0 ? "+" : ""}${percent(value)}`;
}

export function plural(n: number, one: string, few: string, many: string): string {
  const tens = Math.abs(n) % 100;
  const units = tens % 10;
  if (tens > 10 && tens < 20) return many;
  if (units === 1) return one;
  if (units >= 2 && units <= 4) return few;
  return many;
}

export const count = (n: number, one: string, few: string, many: string) => `${num(n)}${NBSP}${plural(n, one, few, many)}`;
export const objects = (n: number) => count(n, "объект", "объекта", "объектов");

export function meters(value: number): string {
  if (value < 1000) return `${whole.format(Math.round(value / 10) * 10)}${NBSP}м`;
  return `${tenth.format(value / 1000)}${NBSP}км`;
}

/** Готовые фразы из выгрузки: число не должно рваться между разрядами и единицей. */
export const tidy = (text: string) => text.replace(/(\d) (?=\d{3}(?!\d))/g, `$1${NBSP}`).replace(/(\d) (?=[€%])/g, `$1${NBSP}`);

const dayMonth = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "long", timeZone: "Asia/Nicosia" });
const dayMonthYear = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "long", year: "numeric", timeZone: "Asia/Nicosia" });
const dayShort = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "short", timeZone: "Asia/Nicosia" });
const withTime = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Nicosia" });

export const DAY_MS = 86_400_000;
const time = (value: string | number) => (typeof value === "number" ? value : Date.parse(value.length === 10 ? `${value}T12:00:00Z` : value));

export function date(value: string | number, now = Date.now()): string {
  const at = time(value);
  return (Math.abs(now - at) > 300 * DAY_MS ? dayMonthYear : dayMonth).format(at).replace(" г.", "");
}
export const dateShort = (value: string | number) => dayShort.format(time(value)).replace(".", "");
export const dateTime = (value: string) => withTime.format(time(value));

export function ago(value: string, now = Date.now()): string {
  const hours = (now - time(value)) / 3_600_000;
  if (hours < 1) return "меньше часа назад";
  if (hours < 24) return `${count(Math.floor(hours), "час", "часа", "часов")} назад`;
  const days = Math.floor(hours / 24);
  if (days === 1) return "вчера";
  if (days < 31) return `${count(days, "день", "дня", "дней")} назад`;
  return date(value, now);
}
