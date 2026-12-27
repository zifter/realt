// Сгенерировано из contracts/export.schema.json командой npm run types. Не править руками.

/**
 * Момент времени в UTC, ISO 8601: 2026-12-22T07:00:00Z или +00:00.
 */
export type Time = string;
export type Day = string;
export type Url = string;
export type Kind = "apartment" | "house";
export type District = "paphos" | "limassol";
export type Slug = string;
export type Confidence = "high" | "medium" | "low" | null;
export type Euro = number;
export type NumberOrNull = number | null;
export type Condition = "new" | "under_construction" | "off_plan" | "resale" | null;
export type Verdict = "below" | "near" | "above" | "insufficient";
export type Count = number;
export type EuroOrNull = number | null;
/**
 * extra — цена без НДС; included — с НДС; none — НДС нет; null — неизвестно.
 */
export type Vat = "extra" | "included" | "none" | null;
export type FactField =
  | "price_eur"
  | "vat"
  | "kind"
  | "subtype"
  | "bedrooms"
  | "bathrooms"
  | "covered_m2"
  | "plot_m2"
  | "year_built"
  | "condition"
  | "title_deed"
  | "furnished"
  | "pool"
  | "floor"
  | "energy"
  | "area_id";
export type FactValue = string | number | boolean;
export type Text = string;
export type QualityCode =
  | "sea"
  | "school"
  | "kindergarten"
  | "supermarket"
  | "pharmacy"
  | "clinic"
  | "hospital"
  | "food"
  | "park"
  | "bus"
  | "motorway_access"
  | "motorway_noise";
/**
 * @minItems 2
 * @maxItems 2
 */
export type LatLng = [number, number];
export type ShareOrNull = number | null;
/**
 * insufficient — выборки не хватает, числа рядом равны null.
 */
export type SampleStatus = "ok" | "insufficient";
/**
 * Доля 0..1.
 */
export type Share = number;

/**
 * Выгрузка Realt, версия 1, дополнение 3. Каждое свойство корня — отдельный файл каталога выгрузки: manifest → manifest.json, objects → objects.json и так далее; object → objects/<id>.json.
 */
export interface Export {
  manifest: Manifest;
  objects: ObjectsFile;
  object: ObjectFile;
  areas: AreasFile;
  market: MarketFile;
  heat?: HeatFile;
  feed?: FeedFile;
  trends: TrendsFile;
  official: OfficialFile;
  method: MethodFile;
  sources: SourcesFile;
}
export interface Manifest {
  contract: 1;
  /**
   * Дополнение внутри версии: растёт, когда появляются необязательные поля. 1 — полная цена с НДС, 2 — карта цен, 3 — рекомендации, 4 — обычная цена и большая площадь в оценке, 5 — неназванный НДС у похожих, 6 — изменение набора источников, 7 — объявления вероятного двойника. Нет поля — выгрузка без дополнений.
   */
  revision?: number;
  /**
   * true только у тестового набора. Сборка сайта для публикации такой набор отвергает.
   */
  synthetic: boolean;
  generated_at: Time;
  /**
   * Момент времени в UTC, ISO 8601: 2026-12-22T07:00:00Z или +00:00.
   */
  data_at: string;
  /**
   * Через сколько часов после data_at сайт предупреждает, что данные устарели.
   */
  stale_after_hours: number;
  vat?: VatRules;
  /**
   * Подпись геоданных, например «OpenStreetMap contributors, ODbL 1.0, 2026-12-21».
   */
  geo_source: string;
}
/**
 * Ставки и пределы, по которым посчитаны полная цена и льгота. Сайт берёт числа отсюда, а не хранит свои.
 */
export interface VatRules {
  /**
   * Обычная ставка, %.
   */
  standard_pct: number;
  /**
   * Льготная ставка, %.
   */
  reduced_pct: number;
  /**
   * Льгота действует на столько первых м².
   */
  reduced_m2: number;
  /**
   * Льгота действует на столько первых евро цены без НДС.
   */
  reduced_eur: number;
  /**
   * Больше этой площади льготы нет совсем.
   */
  limit_m2: number;
  /**
   * Дороже этой цены льготы нет совсем.
   */
  limit_eur: number;
  checked_on: Day;
  source_url: Url;
}
/**
 * Все объекты со статусом active и missing.
 */
export interface ObjectsFile {
  objects: RealtObject[];
  /**
   * Склеенные объекты: старый id → действующий id.
   */
  aliases: {
    [k: string]: number;
  };
}
/**
 * Объект целиком для карты, списка и фильтров. null — неизвестно.
 */
export interface RealtObject {
  /**
   * Постоянный номер: на нём держатся ссылки /o/<id> из Telegram.
   */
  id: number;
  /**
   * missing — пропал из каталога, но источник не подтвердил снятие. removed бывает только в objects/<id>.json.
   */
  status: "active" | "missing" | "removed";
  kind: Kind;
  subtype: string | null;
  district: District;
  area_id: Slug | null;
  geo: Geo | null;
  /**
   * Цена из объявления.
   */
  price_eur: number | null;
  /**
   * Относится к price_eur: если источники спорят об одной и той же сумме, стоит extra.
   */
  vat: "extra" | "included" | "none" | null;
  /**
   * Полная цена. vat = extra — прибавлена обычная ставка, иначе равна price_eur. vat = null — налог мог не войти, ничего не прибавлено.
   */
  full_eur?: number | null;
  /**
   * НДС не указан, а жильё новое: налог, скорее всего, добавится к цене.
   */
  vat_likely?: boolean;
  /**
   * Последнее изменение цены: была from_eur, стала price_eur.
   */
  price_change: {
    at: Time;
    from_eur: Euro;
    /**
     * Прежняя полная цена: from_eur с тем же налогом, что у full_eur.
     */
    from_full_eur?: number | null;
  } | null;
  bedrooms: number | null;
  covered_m2: NumberOrNull;
  plot_m2: NumberOrNull;
  /**
   * Цена за м² крытой площади, €.
   */
  ppm2: number | null;
  /**
   * То же по полной цене.
   */
  full_ppm2?: number | null;
  year_built: number | null;
  condition: Condition;
  /**
   * Когда объявление появилось. null, если оно уже висело при первом обходе источника: тогда мы этого не знаем.
   */
  listed_at: Time | null;
  first_seen: Time;
  /**
   * Момент времени в UTC, ISO 8601: 2026-12-22T07:00:00Z или +00:00.
   */
  checked_at: string;
  /**
   * id источников с живыми объявлениями этого объекта.
   *
   * @minItems 1
   */
  sources: [Slug, ...Slug[]];
  valuation: ValuationBrief;
}
export interface Geo {
  lat: number;
  lng: number;
  /**
   * approx — точку дал источник; area — точки нет, взят центр района.
   */
  precision: "approx" | "area";
  /**
   * Насколько точка может отстоять от настоящего места.
   */
  radius_m: number;
  /**
   * Что известно: здание или комплекс, улица, квартал, район.
   */
  level?: "complex" | "street" | "quarter" | "area";
  /**
   * name — комплекс назван в объявлении и есть на открытой карте; agree — точки двух агентств сошлись; street — улица из адреса; source — точка агентства; project — точка другого агентства для того же проекта; area — центр района.
   */
  method?: "name" | "agree" | "street" | "source" | "project" | "area";
  confidence?: Confidence;
  /**
   * Точка огрублена нарочно: точный адрес жилья от собственника не раскрываем.
   */
  blurred?: boolean;
}
export interface ValuationBrief {
  verdict: Verdict;
  confidence: Confidence;
  /**
   * Отклонение цены от похожих, %; минус — дешевле.
   */
  diff_pct: number | null;
  n: Count;
}
/**
 * objects/<id>.json. Есть у каждого объекта из objects.json и ещё 180 дней у снятых, чтобы старые ссылки открывались.
 */
export interface ObjectFile {
  object: RealtObject;
  /**
   * Есть, только когда НДС сверху.
   */
  reduced?: Reduced | null;
  /**
   * @minItems 1
   */
  listings: [Listing, ...Listing[]];
  /**
   * Живые объявления других агентств, похоже, о том же жилье: район, спальни и площадь те же, цена та же или почти та же, но доказать это нечем. Отдельного объекта у них нет, в цену, факты и оценку они не входят.
   */
  maybe_same?: Listing[];
  /**
   * По возрастанию времени.
   */
  prices: PricePoint[];
  /**
   * По возрастанию времени.
   */
  events: Event[];
  facts: Fact[];
  valuation: Valuation;
  places: Place[];
}
/**
 * Цена, если покупателю положена льгота. Имеет ли он на неё право, выгрузка не знает. eur = null — посчитать нельзя или льготы нет, причина в why_not.
 */
export interface Reduced {
  eur: EuroOrNull;
  /**
   * no_area — площадь не указана; over_area и over_price — больше предела.
   */
  why_not: "no_area" | "over_area" | "over_price" | null;
}
export interface Listing {
  source: Slug;
  url: Url;
  status: "active" | "missing" | "removed";
  price_eur: EuroOrNull;
  vat: Vat;
  first_seen: Time;
  checked_at: Time;
}
export interface PricePoint {
  at: Time;
  price_eur: Euro;
  source: Slug;
}
export interface Event {
  at: Time;
  kind: "new" | "price_down" | "price_up" | "changed" | "missing" | "removed" | "returned";
  source: Slug;
  field: FactField | null;
  old: FactValue | null;
  new: FactValue | null;
}
/**
 * Действующее значение поля и откуда оно. Поле, которого нет в списке, сайт показывает как неизвестное.
 */
export interface Fact {
  field: FactField;
  value: FactValue;
  source: Slug;
  /**
   * structured, detail, list — отдельное поле источника; text — разобрано из описания; legacy — из прежнего монитора.
   */
  origin: "structured" | "detail" | "list" | "text" | "legacy";
  /**
   * Другие источники, где значение отличается.
   */
  others: {
    source: Slug;
    value: FactValue;
  }[];
}
export interface Valuation {
  verdict: Verdict;
  confidence: Confidence;
  diff_pct: NumberOrNull;
  /**
   * Ожидаемая цена в тех же условиях, что price_eur: если там НДС сверху, то и здесь без него.
   */
  expected_eur: number | null;
  /**
   * Ожидаемая полная цена. Сравнение идёт по полным ценам. null и при готовой оценке: НДС не назван, его прибавили только для сравнения, и полной цены у объекта нет. Тогда смотрите expected_eur: она без НДС.
   */
  expected_full_eur?: number | null;
  /**
   * [низ, верх] обычной полной цены похожих. null — как у expected_full_eur.
   */
  range_full_eur?: [Euro, Euro] | null;
  /**
   * [низ, верх] обычной цены похожих в тех же условиях, что price_eur.
   */
  range_eur: [Euro, Euro] | null;
  n: Count;
  /**
   * Где искали похожие: в районе, в поясе (берег, город, пригород, деревни, холмы, горы) или по всему округу.
   */
  level: "area" | "zone" | "district" | null;
  /**
   * @maxItems 12
   */
  peers: Peer[];
  factors: {
    code: "size" | "age" | "condition" | "plot" | "bedrooms" | "area" | "vat" | "kind";
    pct: number;
  }[];
  /**
   * Готовые предложения по-русски, без разметки.
   *
   * @maxItems 8
   */
  reasons: Text[];
  warnings: (
    | "vat_unknown"
    | "vat_extra"
    | "area_ambiguous"
    | "size_ambiguous"
    | "size_large"
    | "usual_price"
    | "approx_location"
    | "size_missing"
    | "outlier"
  )[];
  /**
   * Такое же или более просторное жильё того же района, без поправок: сколько всего (all) и сколько стоит почти столько же или меньше (same). Считается, когда цена выглядит низкой.
   */
  twins?: {
    same: Count;
    all: Count;
  } | null;
  /**
   * Почему оценки нет. Заполнено только при verdict = insufficient.
   */
  refusal: "no_price" | "no_size" | "no_area" | "few_peers" | "outlier" | "wide_spread" | "removed" | null;
}
export interface Peer {
  id: number;
  price_eur: Euro;
  ppm2: EuroOrNull;
  bedrooms: number | null;
  covered_m2: NumberOrNull;
  year_built: number | null;
  area_id: Slug | null;
  vat?: Vat;
  full_eur?: EuroOrNull;
  full_ppm2?: EuroOrNull;
  /**
   * НДС не назван, а жильё новое. full_eur здесь без налога, но в сравнении он учтён.
   */
  vat_likely?: boolean;
}
export interface Place {
  code: QualityCode;
  /**
   * По прямой от точки объекта; при precision = area — от центра района.
   */
  meters: number;
}
/**
 * Все районы справочника, в том числе без объявлений. Цены по району лежат в market.json.
 */
export interface AreasFile {
  areas: Area[];
  /**
   * Веса по умолчанию: код → вес.
   */
  quality_weights: {
    [k: string]: number;
  };
}
export interface Area {
  id: Slug;
  district: District;
  name: Text;
  zone: "coast" | "city" | "suburb" | "village" | "hills" | "mountains";
  center: LatLng | null;
  construction: Construction;
  quality: Quality;
}
/**
 * Стройка по объявлениям. known — у скольких из n известно состояние.
 */
export interface Construction {
  n: Count;
  known: Count;
  new: Count;
  under_construction: Count;
  off_plan: Count;
  resale: Count;
  share_new_build: ShareOrNull;
  status: SampleStatus;
}
/**
 * score = сумма(score × weight) / сумма(weight) по известным компонентам.
 */
export interface Quality {
  score: number | null;
  coverage: Share;
  components: QualityComponent[];
}
export interface QualityComponent {
  code: QualityCode;
  label: Text;
  value: NumberOrNull;
  unit: "m" | "count";
  score: number | null;
  weight: number;
  note: string | null;
}
export interface MarketFile {
  rows: MarketRow[];
  /**
   * Последний день, когда изменился набор источников. Медианы и число объявлений до и после него не сравнивать: ряд в trends.json начат с этого дня, а в activity добавленных источников нет.
   */
  change?: {
    day: Day;
    /**
     * Объяснение для посетителя.
     */
    text: string;
  } | null;
}
/**
 * Один срез. null в area_id, kind, bedrooms, age — «все». Срезы: округ; округ+тип; округ+тип+спальни; округ+тип+возраст; район; район+тип; район+тип+спальни.
 */
export interface MarketRow {
  district: District;
  area_id: Slug | null;
  kind: "apartment" | "house" | null;
  bedrooms: number | null;
  age: "new_build" | "y0_5" | "y6_15" | "y16_30" | "y31_plus" | "unknown" | null;
  n: Count;
  status: SampleStatus;
  reason: string | null;
  price: Quantiles;
  ppm2: Quantiles;
  covered_m2: Quantiles;
  /**
   * Через сколько дней снимают половину объявлений. n — сколько объявлений появилось при нас, только по ним и считаем. censored — доля ещё не снятых: их срок не завершён. median_days = null, пока половина не снята.
   */
  exposure: {
    n: Count;
    median_days: NumberOrNull;
    basis: "published" | "first_seen" | null;
    censored: ShareOrNull;
  };
  /**
   * Снижения за последние 30 дней: n из tracked объявлений, которые видели всё это время. share = null, если таких мало.
   */
  drops: {
    n: Count;
    tracked: Count;
    share: ShareOrNull;
    median_pct: NumberOrNull;
  };
}
export interface Quantiles {
  n: Count;
  p10: NumberOrNull;
  p25: NumberOrNull;
  median: NumberOrNull;
  p75: NumberOrNull;
  p90: NumberOrNull;
}
/**
 * Карта цен: сколько просят за м² одинакового жилья. Учтены все собранные цены price_eur, а не только показанные на сайте.
 */
export interface HeatFile {
  /**
   * Начало шестиугольной сетки и радиус ячейки.
   */
  grid: {
    lat: number;
    lng: number;
    radius_m: number;
  };
  /**
   * @minItems 2
   * @maxItems 2
   */
  price_eur: [Euro, Euro];
  layers: HeatLayer[];
}
export interface HeatLayer {
  kind: Kind;
  /**
   * Образец, к которому приведены цены: новое жильё, цена с НДС.
   */
  home: {
    covered_m2: number;
    bedrooms: Count;
    plot_m2: NumberOrNull;
    vat_pct: number;
  };
  /**
   * [от, до]: жильё другой площади не учитываем.
   *
   * @minItems 2
   * @maxItems 2
   */
  size_m2: [Count, Count];
  /**
   * У какой доли новостроек НДС не указан или пометка сомнительна, поэтому он предположен.
   */
  vat_assumed: number | null;
  /**
   * Границы ступеней шкалы, €/м², по возрастанию. Ступеней на одну больше.
   *
   * @maxItems 8
   */
  breaks: Euro[];
  districts: {
    district: District;
    n: Count;
    ppm2: EuroOrNull;
  }[];
  /**
   * От дорогих к дешёвым, затем районы без уровня.
   */
  areas: HeatArea[];
}
/**
 * Район на карте цен. Уровень есть только при status = ok.
 */
export interface HeatArea {
  area_id: Slug;
  /**
   * Сколько разных объявлений учтено: одинаковые квартиры одного проекта считаются за одну.
   */
  n: number;
  status: SampleStatus;
  /**
   * few — объявлений мало; spread — цены слишком разные, середина ничего не говорит.
   */
  reason: "few" | "spread" | null;
  /**
   * Медиана цены м², приведённой к образцу layer.home, €.
   */
  ppm2: number | null;
  /**
   * [низ, верх]: между ними половина приведённых цен района.
   */
  half: [Euro, Euro] | null;
  /**
   * Отличие от медианы своего округа, %.
   */
  diff_pct: number | null;
  /**
   * Число примерное: объявлений меньше 20 или больше половины в одной точке.
   */
  rough: boolean;
  /**
   * Больше половины объявлений в одной точке: возможно, это один проект.
   */
  one_spot: boolean;
  /**
   * Многие объявления стоят у верхней границы сбора: настоящий уровень выше.
   */
  capped: boolean;
  /**
   * Ячейки сетки grid, где стоят объявления района: осевые координаты [q, r] шестиугольников вершиной вверх. Пусто, если своей точки нет ни у одного.
   */
  cells: [number, number][];
}
/**
 * Лента «Рекомендации»: отбор по общим правилам, без личных условий. В одном срезе объект стоит один раз.
 */
export interface FeedFile {
  /**
   * Правила отбора словами, числа взяты из кода.
   *
   * @minItems 1
   */
  rules: [string, ...string[]];
  cards: FeedCard[];
  cities: FeedCity[];
}
/**
 * Рекомендованный объект и что спросить у продавца.
 */
export interface FeedCard {
  object: RealtObject;
  /**
   * @maxItems 12
   */
  ask: string[];
  /**
   * Источник объявления, из которого взята цена.
   */
  source: string;
  url: Url;
}
/**
 * Срезы города: каждый вид жилья с каждым числом спален, включая «любые».
 */
export interface FeedCity {
  district: District;
  /**
   * @minItems 1
   */
  slices: [FeedSlice, ...FeedSlice[]];
}
/**
 * Лента для одного выбора. Отбор идёт внутри среза, поэтому это не часть общей ленты.
 */
export interface FeedSlice {
  /**
   * null — и квартиры, и дома.
   */
  kind: "apartment" | "house" | null;
  /**
   * 1 — студия или одна спальня, 4 — четыре и больше, null — любое число.
   */
  beds: 1 | 2 | 3 | 4 | null;
  /**
   * Из скольких вариантов выбирали.
   */
  checked: number;
  /**
   * Выглядят дешевле похожих, но выгодными не названы: stale — давно не проверяли, cheap — слишком дёшево, unsure — сравнение неточное, usual — рядом такие же по той же цене.
   */
  held: {
    stale: Count;
    cheap: Count;
    unsure: Count;
    usual: Count;
  };
  groups: FeedGroup[];
}
/**
 * below — дешевле похожих при надёжном сравнении; new — появились за неделю; dropped — подешевели за месяц. Пустых групп нет, порядок — от лучших.
 */
export interface FeedGroup {
  code: "below" | "new" | "dropped";
  /**
   * @minItems 1
   */
  items: [FeedItem, ...FeedItem[]];
}
/**
 * Место в ленте: номер объекта из cards и почему он здесь.
 */
export interface FeedItem {
  id: number;
  why: string;
}
export interface TrendsFile {
  series: TrendSeries[];
}
export interface TrendSeries {
  district: District;
  kind: "apartment" | "house" | null;
  status: SampleStatus;
  need_days: Count;
  have_days: Count;
  points: {
    day: Day;
    n: Count;
    median_ppm2: NumberOrNull;
    /**
     * Индекс по одним и тем же объектам, первый день = 100.
     */
    matched_index: number | null;
    mix_effect_pct: NumberOrNull;
  }[];
}
export interface OfficialFile {
  series: OfficialSeries[];
}
export interface OfficialSeries {
  id: Slug;
  title: Text;
  publisher: Text;
  url: Url;
  period: Text;
  published: Day | null;
  retrieved: Day;
  licence: Text;
  limits: Text;
  /**
   * Подпись единицы: «€/м²», «2010 = 100», «сделок», «%».
   */
  unit: string;
  points: {
    /**
     * 2026, 2026-Q3 или 2026-11.
     */
    period: string;
    district: "paphos" | "limassol" | null;
    value: number;
  }[];
}
export interface MethodFile {
  version: Text;
  notes: {
    title: Text;
    text: string;
  }[];
  model_check: ModelCheckRow[];
}
/**
 * Ошибка оценки на отложенных объектах. null в district и kind — «все».
 */
export interface ModelCheckRow {
  district: "paphos" | "limassol" | null;
  kind: "apartment" | "house" | null;
  n: Count;
  /**
   * Половина оценок ошибается не больше чем на столько процентов.
   */
  median_ape: number | null;
  p80_ape: NumberOrNull;
  refused_share: ShareOrNull;
}
export interface SourcesFile {
  sources: Source[];
  activity: ActivityDay[];
}
export interface Source {
  id: Slug;
  name: Text;
  kind: "portal" | "agency" | "telegram" | "legacy";
  homepage: Url;
  /**
   * connected — собираем; closed — источник закрыт для программ; manual — нужно действие владельца.
   */
  status: "connected" | "closed" | "manual";
  policy: Text;
  checked_on: Day;
  /**
   * Итог последнего обхода; null у неподключённых.
   */
  health: "ok" | "partial" | "blocked" | "backoff" | "failed" | "never" | null;
  last_ok_at: Time | null;
  /**
   * Короткое объяснение сбоя для посетителя. Без адресов серверов, путей и текста исключений.
   */
  problem: string | null;
  /**
   * Живых объявлений.
   */
  active: number;
  /**
   * Доля живых объявлений, где поле известно.
   */
  coverage: {
    [k: string]: Share;
  };
}
/**
 * Сколько событий за день по всем источникам, только в целевых ценах: соседние обходим раз в неделю.
 */
export interface ActivityDay {
  day: Day;
  /**
   * Без первого обхода источника: он не новинки.
   */
  new: number;
  price_down: Count;
  price_up: Count;
  removed: Count;
  returned: Count;
}
