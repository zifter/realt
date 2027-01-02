// Сгенерировано из contracts/plans.schema.json командой npm run types. Не править руками.

export type Id = string;
export type Short = string;
export type PlanKind =
  | "road"
  | "transit"
  | "airport"
  | "port"
  | "coast"
  | "plan"
  | "housing"
  | "resort"
  | "business"
  | "school"
  | "health"
  | "park"
  | "water"
  | "power";
export type PlanRegion = "limassol" | "between" | "paphos";
/**
 * building — работы идут; funded — решение принято и деньги выделены, работ ещё нет; approved — план или разрешение есть, денег на стройку нет или они не подтверждены; proposed — обсуждают, изучают или ищут исполнителя; frozen — остановлено без срока.
 */
export type PlanStatus = "building" | "funded" | "approved" | "proposed" | "frozen";
export type Note = string | null;
/**
 * Районы из src/realt/data/areas.json.
 */
export type Ids = Id[];
/**
 * exact — объект есть в OpenStreetMap или на открытой карте; approx — место или контур примерные.
 */
export type PlanPrecision = "exact" | "approx";
export type PlanGeometry =
  | {
      type: "Point";
      coordinates: Point;
    }
  | {
      type: "LineString";
      coordinates: Point[];
    }
  | {
      type: "Polygon" | "MultiLineString";
      coordinates: Point[][];
    };
/**
 * Долгота, широта.
 */
export type Point = number[];
export type Text = string;
export type Ids1 = Id[];
export type PlanLimitKind = "military" | "nature" | "flood" | "landslide" | "rules";
export type Day = string;

/**
 * Планы развития территорий: web/plans/plans.json. Файл ведут руками, он не зависит от ежедневной выгрузки.
 */
export interface Plans {
  /**
   * Когда файл проверяли целиком.
   */
  updated: string;
  /**
   * @minItems 1
   */
  sources: [PlanSource, ...PlanSource[]];
  projects: PlanProject[];
  growth: PlanGrowth[];
  limits: PlanLimit[];
  overview: PlanOverview;
}
export interface PlanSource {
  id: Id;
  publisher: Short;
  title: Short;
  url: string;
  /**
   * Дата публикации. null — на странице её нет.
   */
  date: string | null;
  /**
   * developer — сообщение застройщика о самом себе.
   */
  kind: "official" | "eu" | "professional" | "press" | "developer";
}
export interface PlanProject {
  id: Id;
  name: Short;
  kind: PlanKind;
  region: PlanRegion;
  place: Short;
  status: PlanStatus;
  status_note: Note;
  /**
   * Срок из источника.
   */
  term: string | null;
  /**
   * Какой срок сорван или не подтверждён.
   */
  slipped: string | null;
  /**
   * На какую дату верны статус и срок.
   */
  as_of: string;
  /**
   * Факты из источников.
   */
  what: string;
  /**
   * Наш вывод: что это значит для жилья рядом.
   */
  effect: string;
  areas: Ids;
  /**
   * @minItems 1
   */
  sources: [Id, ...Id[]];
  precision: PlanPrecision;
  precision_note: string;
  geometry: PlanGeometry;
}
/**
 * Наш вывод, а не официальная зона. Контур всегда примерный.
 */
export interface PlanGrowth {
  id: Id;
  name: Short;
  region: PlanRegion;
  confidence: "low" | "medium" | "high";
  horizon: Short;
  summary: Text;
  /**
   * @minItems 1
   */
  why: [Text, ...Text[]];
  /**
   * @minItems 1
   */
  risks: [Text, ...Text[]];
  projects: Ids1;
  areas: Ids1;
  /**
   * @minItems 1
   */
  sources: [Id, ...Id[]];
  geometry: PlanGeometry;
}
export interface PlanLimit {
  id: Id;
  name: Short;
  kind: PlanLimitKind;
  region: PlanRegion;
  as_of: Day;
  what: Text;
  effect: Text;
  areas: Ids1;
  /**
   * @minItems 1
   */
  sources: [Id, ...Id[]];
  precision: PlanPrecision;
  precision_note: string;
  geometry: PlanGeometry;
}
export interface PlanOverview {
  lead: PlanText[];
  regions: {
    region: PlanRegion;
    title: Short;
    paragraphs: PlanText[];
  }[];
  /**
   * Что не нашли или не подтвердили.
   */
  gaps: PlanText[];
}
export interface PlanText {
  text: Text;
  sources: Ids1;
  /**
   * true — наш вывод, а не факт из источника.
   */
  ours: boolean;
}
