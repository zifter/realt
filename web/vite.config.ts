import preact from "@preact/preset-vite";
import { createReadStream, existsSync, statSync } from "node:fs";
import { join, normalize } from "node:path";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";

/** Для разработки: данные и плитки берутся с диска, как их отдаёт хостинг. */
function localFiles(): Plugin {
  const roots: Record<string, string> = {
    "/data/": process.env.REALT_EXPORT ?? new URL(".synthetic/", import.meta.url).pathname,
    "/tiles/": new URL(".tiles/", import.meta.url).pathname,
  };
  return {
    name: "local-files",
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const path = decodeURIComponent((req.url ?? "").split("?")[0]!);
        const prefix = Object.keys(roots).find((p) => path.startsWith(p));
        if (!prefix) return next();
        // Планы лежат в репозитории, а не в выгрузке.
        const file = path === "/data/plans.json" ? new URL("plans/plans.json", import.meta.url).pathname : join(roots[prefix]!, normalize(`/${path.slice(prefix.length)}`));
        if (!existsSync(file) || !statSync(file).isFile()) {
          res.statusCode = 404;
          return res.end();
        }
        res.setHeader("content-type", file.endsWith(".json") ? "application/json" : "application/octet-stream");
        createReadStream(file).pipe(res);
      });
    },
  };
}

export default defineConfig({
  plugins: [preact(), localFiles()],
  build: {
    target: "es2023",
    // Больше обычного только карта, и она грузится отдельно от остального сайта.
    chunkSizeWarningLimit: 1200,
    rolldownOptions: {
      // Рабочий файл карты называем .js: не каждый хостинг знает тип .mjs.
      output: { assetFileNames: (asset) => (asset.names.some((n) => n.endsWith(".mjs")) ? "assets/[name]-[hash].js" : "assets/[name]-[hash][extname]") },
    },
  },
  test: { include: ["test/**/*.test.ts"] },
});
