import { signal } from "@preact/signals";

type Theme = "light" | "dark";
const system = window.matchMedia("(prefers-color-scheme: dark)");
const saved = (): Theme | null => {
  try {
    const value = localStorage.getItem("theme");
    return value === "light" || value === "dark" ? value : null;
  } catch {
    return null; // хранилище запрещено настройками браузера
  }
};
export const theme = signal<Theme>(saved() ?? (system.matches ? "dark" : "light"));

export function applyTheme(value: Theme): void {
  theme.value = value;
  document.documentElement.dataset.theme = value;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", value === "dark" ? "#171d20" : "#ffffff");
}
export function toggleTheme(): void {
  const next = theme.value === "dark" ? "light" : "dark";
  applyTheme(next);
  try {
    // Совпало с системной — снова следуем за системой.
    if (next === (system.matches ? "dark" : "light")) localStorage.removeItem("theme");
    else localStorage.setItem("theme", next);
  } catch { /* выбор проживёт до закрытия вкладки */ }
}
export function startTheme(): void {
  applyTheme(theme.value);
  system.addEventListener("change", () => saved() ?? applyTheme(system.matches ? "dark" : "light"));
}
