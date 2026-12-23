// До первой отрисовки, чтобы тёмная тема не мигала светлым: ни страница, ни строка браузера над ней.
try {
  var t = localStorage.getItem("theme");
} catch (e) {}
document.documentElement.dataset.theme = t === "light" || t === "dark" ? t : matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
if (document.documentElement.dataset.theme === "dark") document.querySelector('meta[name="theme-color"]').content = "#171d20";
