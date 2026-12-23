/** Телефон: на экране либо список, либо карта. Та же граница стоит в стилях. */
export const narrow = window.matchMedia("(max-width: 719px)");

let pointed = false;
window.addEventListener("pointerdown", () => { pointed = true; }, { capture: true, passive: true });
window.addEventListener("keydown", () => { pointed = false; }, true);
/** Переносит фокус за человеком. Safari рисует рамку и после касания, поэтому просим её только для клавиатуры. */
export const refocus = (node: HTMLElement | null | undefined): void =>
  node?.focus({ preventScroll: true, ...(pointed ? { focusVisible: false } : {}) } as FocusOptions);
