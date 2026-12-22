import { signal } from "@preact/signals";

/** Похожие объекты открытой карточки: карта их подсвечивает. */
export const peers = signal<ReadonlySet<number>>(new Set());
