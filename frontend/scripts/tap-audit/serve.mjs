#!/usr/bin/env node
// Minimal static server for landing mode: `node serve.mjs <dir> [port]` (default 8099).
// "/" serves index.html, "/x" falls back to "/x.html", anything else missing gets 404.html with
// a 404 status (as on echo9.net). Listens on 127.0.0.1 only.
import http from "node:http"
import fs from "node:fs"
import path from "node:path"

const ROOT = path.resolve(process.argv[2] || "landing")
const PORT = +(process.argv[3] || 8099)
const TYPES = { ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript", ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".jpg": "image/jpeg", ".avif": "image/avif", ".woff2": "font/woff2", ".ico": "image/x-icon", ".json": "application/json", ".txt": "text/plain" }

http.createServer((req, res) => {
  let p = decodeURIComponent(new URL(req.url, "http://x").pathname)
  if (p.endsWith("/")) p += "index.html"
  let f = path.join(ROOT, path.normalize(p))
  if (!f.startsWith(ROOT)) { res.writeHead(403).end(); return }
  if (!fs.existsSync(f) && fs.existsSync(f + ".html")) f += ".html"
  let status = 200
  if (!fs.existsSync(f) || fs.statSync(f).isDirectory()) { f = path.join(ROOT, "404.html"); status = 404 }
  res.writeHead(status, { "content-type": TYPES[path.extname(f)] || "application/octet-stream" })
  fs.createReadStream(f).pipe(res)
}).listen(PORT, "127.0.0.1", () => console.log(`serving ${ROOT} on http://127.0.0.1:${PORT}`))
