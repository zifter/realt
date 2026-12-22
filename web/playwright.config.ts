import { defineConfig } from "@playwright/test";

const PORT = 4174;
/** Проверки идут на собранном сайте с тестовым набором и заголовками хостинга. */
export default defineConfig({
  testDir: "e2e",
  outputDir: "test-results",
  // Карта на WebGL легко занимает все ядра, поэтому больше двух браузеров сразу не открываем.
  workers: 2,
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  timeout: 30_000,
  reporter: process.env.CI ? [["list"], ["github"]] : [["list"]],
  use: { baseURL: `http://127.0.0.1:${PORT}`, locale: "ru-RU", timezoneId: "Asia/Nicosia", trace: "off" },
  webServer: {
    command: `node tools/synthetic.mjs && node tools/build-site.mjs .synthetic --allow-synthetic && node tools/serve.mjs dist-test ${PORT}`,
    url: `http://127.0.0.1:${PORT}`,
    timeout: 120_000,
    reuseExistingServer: !process.env.CI,
  },
  projects: [
    { name: "phone", use: { channel: "chromium", viewport: { width: 375, height: 740 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 } },
    { name: "tablet", use: { channel: "chromium", viewport: { width: 768, height: 1024 } } },
    { name: "desktop", use: { channel: "chromium", viewport: { width: 1440, height: 900 } } },
    // Safari на айфоне. Карту на WebGL здесь не проверяем: в сборке WebKit без экрана она работает иначе, чем на телефоне.
    { name: "iphone", testIgnore: "map.spec.ts", use: { browserName: "webkit", viewport: { width: 390, height: 664 }, hasTouch: true, isMobile: true, deviceScaleFactor: 3 } },
  ],
});
