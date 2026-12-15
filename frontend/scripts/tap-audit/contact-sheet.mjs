#!/usr/bin/env node
// Before/after contact sheet of the 390 coarse screenshots.
//
//   node contact-sheet.mjs --before <run-dir> [--after <run-dir>] --out <dir> [--viewport 390] [--full] [--per-page 8]
//
// Writes <out>/contact-sheet.html (all rows, links to the PNGs) and <out>/contact-sheet-NN.png
// (pages of --per-page rows: screen name | before | after). --full uses the full-page captures.
import fs from "node:fs"
import path from "node:path"
import { pathToFileURL } from "node:url"
import { loadPlaywright } from "./lib.mjs"

const args = process.argv.slice(2)
const opt = (k, d) => { const i = args.indexOf(`--${k}`); return i >= 0 ? args[i + 1] : d }
const BEFORE = opt("before") && path.resolve(opt("before"))
const AFTER = opt("after") && path.resolve(opt("after"))
const OUT = path.resolve(opt("out", "contact-sheet"))
const VP = opt("viewport", "390")
const FULL = args.includes("--full")
const PER = +opt("per-page", 8)
if (!BEFORE) { console.error("usage: node contact-sheet.mjs --before <run-dir> [--after <run-dir>] --out <dir> [--viewport 390] [--full]"); process.exit(2) }

const suffix = `@${VP}${FULL ? "-full" : ""}.png`
const metaOf = (d) => { try { return JSON.parse(fs.readFileSync(path.join(d, "meta.json"), "utf8")) } catch { return {} } }
const order = metaOf(BEFORE).screens || []
const names = new Set(fs.readdirSync(path.join(BEFORE, "png")).filter((f) => f.endsWith(suffix)).map((f) => f.slice(0, -suffix.length)))
if (AFTER) for (const f of fs.readdirSync(path.join(AFTER, "png"))) if (f.endsWith(suffix)) names.add(f.slice(0, -suffix.length))
const rows = [...order.filter((n) => names.has(n)), ...[...names].filter((n) => !order.includes(n)).sort()]
const counts = (d, n) => { try { const r = JSON.parse(fs.readFileSync(path.join(d, "json", `${n}@${VP}.json`), "utf8")); return r.counts ? `${r.counts.small} small · ${r.counts.theft} theft` : r.unreached || r.failed || "" } catch { return "" } }
const img = (d, n) => { const f = d && path.join(d, "png", n + suffix); return f && fs.existsSync(f) ? `<img src="${pathToFileURL(f).href}">` : `<div class=missing>no capture</div>` }
const html = (list) => `<!doctype html><meta charset=utf-8><style>
body{margin:0;padding:16px;font:13px system-ui,sans-serif;background:#f3f3f1;color:#111}
table{border-collapse:collapse} td,th{padding:6px 10px;vertical-align:top;text-align:left}
th{font-weight:600} tr+tr td{border-top:1px solid #ccc} img{width:300px;display:block;border:1px solid #bbb;background:#fff}
.n{width:170px;font-weight:600;word-break:break-word} .c{font-weight:400;color:#555;margin-top:4px} .missing{width:300px;height:80px;display:grid;place-items:center;border:1px dashed #999;color:#777}
</style><table><tr><th>screen @${VP}</th><th>before<div class=c>${BEFORE}</div></th>${AFTER ? `<th>after<div class=c>${AFTER}</div></th>` : ""}</tr>
${list.map((n) => `<tr><td class=n>${n}<div class=c>${counts(BEFORE, n)}${AFTER ? `<br>→ ${counts(AFTER, n)}` : ""}</div></td><td>${img(BEFORE, n)}</td>${AFTER ? `<td>${img(AFTER, n)}</td>` : ""}</tr>`).join("\n")}</table>`

fs.mkdirSync(OUT, { recursive: true })
fs.writeFileSync(path.join(OUT, "contact-sheet.html"), html(rows))
const { chromium } = await loadPlaywright()
const browser = await chromium.launch({ args: ["--no-sandbox", "--allow-file-access-from-files"] })
const page = await browser.newPage({ viewport: { width: AFTER ? 820 : 520, height: 800 } })
let n = 0
for (let i = 0; i < rows.length; i += PER) {
  const f = path.join(OUT, `page-${String(++n).padStart(2, "0")}.html`)
  fs.writeFileSync(f, html(rows.slice(i, i + PER)))
  await page.goto(pathToFileURL(f).href)
  await page.waitForLoadState("load")
  await page.screenshot({ path: path.join(OUT, `contact-sheet-${String(n).padStart(2, "0")}.png`), fullPage: true })
  fs.unlinkSync(f)
}
await browser.close()
console.log(`${rows.length} rows → ${OUT}/contact-sheet.html and ${n} PNG page(s)`)
