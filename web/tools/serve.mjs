// Отдаёт собранный сайт так же, как хостинг: заголовки из _headers, неизвестный адрес — index.html.
// node tools/serve.mjs [каталог] [порт]
import { createReadStream, existsSync, readFileSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join, normalize, resolve } from "node:path";
import { createGzip } from "node:zlib";

const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".gz": "application/gzip" };
const root = resolve(process.argv[2] ?? "dist");
const port = Number(process.argv[3] ?? 4173);

const rules = [];
for (const line of readFileSync(join(root, "_headers"), "utf8").split("\n")) {
  if (line.startsWith("/")) rules.push({ prefix: line.replace(/\*$/, ""), headers: [] });
  else if (line.trim()) rules.at(-1).headers.push(line.trim().split(/:\s(.*)/s).slice(0, 2));
}

createServer((req, res) => {
  const path = decodeURIComponent(new URL(req.url, "http://localhost").pathname);
  let file = join(root, normalize(path));
  if (!file.startsWith(root) || !existsSync(file) || !statSync(file).isFile()) file = join(root, "index.html");
  for (const { prefix, headers } of rules) if (path.startsWith(prefix)) for (const [k, v] of headers) res.setHeader(k, v);
  const type = TYPES[extname(file)] ?? "application/octet-stream";
  res.setHeader("Content-Type", type);
  const squeeze = /text|json|javascript|svg/.test(type) && /gzip/.test(req.headers["accept-encoding"] ?? "");
  if (squeeze) res.setHeader("Content-Encoding", "gzip");
  const body = createReadStream(file);
  (squeeze ? body.pipe(createGzip()) : body).pipe(res);
}).listen(port, "127.0.0.1", () => console.log(`http://127.0.0.1:${port}`));
