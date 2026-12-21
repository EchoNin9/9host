// JIN-225: build echo9.net's 1200×630 share card, landing/og-image-v2.png, from og-card.html.
//
// Serves this worktree's landing/ at / and scripts/landing-thumbs/ at /__og/ from a local static
// server, renders /__og/og-card.html in Chromium (1200×630, DPR 1, dark, reduced motion), checks the
// layout, screenshots the full frame and encodes it as a 256-colour palette PNG with sharp.
// Any failed check exits non-zero and writes nothing. Usage (from the repo root):
//
//   PLAYWRIGHT_MODULE=/tmp/jin179-pw/node_modules/playwright/index.mjs \
//   SHARP_MODULE=/tmp/jin190-tools/node_modules/sharp \
//   PLAYWRIGHT_BROWSERS_PATH=/home/adam/.cache/ms-playwright \
//     node scripts/landing-thumbs/og-capture.mjs [--out landing/og-image-v2.png] [--raw /tmp/og-raw.png]
import crypto from "node:crypto"
import fs from "node:fs"
import http from "node:http"
import path from "node:path"
import { createRequire } from "node:module"
import { fileURLToPath } from "node:url"

const HERE = path.dirname(fileURLToPath(import.meta.url))
const ROOT = path.resolve(HERE, "../..")
const LANDING = path.join(ROOT, "landing")
const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i > 0 ? process.argv[i + 1] : d }
const OUT = path.resolve(ROOT, arg("out", "landing/og-image-v2.png"))
const RAW = arg("raw", null)

const W = 1200, H = 630
const MAX_BYTES = 208 * 1024
const EXPECTED_STEMS = ["resume", "musician", "services", "business"] // left to right (JIN-225 brief)
const MIN_W_FRAC = 0.7, MIN_H_PX = 150
const HEADLINE_BAND = 0.35 // each thumbnail's headline sits in its top ~30%; this band must be in frame

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright")
const sharp = createRequire(import.meta.url)(process.env.SHARP_MODULE || "sharp")

// ---- static server: landing/ at /, this folder at /__og/ -------------------------------------------
const TYPES = { ".html": "text/html; charset=utf-8", ".css": "text/css", ".woff2": "font/woff2", ".webp": "image/webp", ".svg": "image/svg+xml", ".png": "image/png" }
const server = http.createServer((req, res) => {
  const url = decodeURIComponent(new URL(req.url, "http://x").pathname)
  const [base, rel] = url.startsWith("/__og/") ? [HERE, url.slice(6)] : [LANDING, url.slice(1)]
  const file = path.resolve(base, rel)
  if (!file.startsWith(base + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
    res.writeHead(404).end(); return
  }
  res.writeHead(200, { "content-type": TYPES[path.extname(file)] || "application/octet-stream" })
  fs.createReadStream(file).pipe(res)
})
await new Promise((r) => server.listen(0, "127.0.0.1", r))
const BASE = `http://127.0.0.1:${server.address().port}`

const failures = []
const fail = (m) => failures.push(m)
let browser
try {
  browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined })
  const page = await browser.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: 1, colorScheme: "dark", reducedMotion: "reduce" })
  page.on("pageerror", (e) => fail(`pageerror: ${e.message}`))
  page.on("response", (r) => { if (r.status() >= 400) fail(`HTTP ${r.status()} ${r.url()}`) })
  await page.goto(`${BASE}/__og/og-card.html`, { waitUntil: "load" })
  await page.evaluate(() => document.fonts.ready)
  await page.waitForFunction(() => [...document.images].every((i) => i.complete && i.naturalWidth > 0))
  const info = await page.evaluate(() => {
    const r = (e) => { const b = e.getBoundingClientRect(); return { x: b.x, y: b.y, w: b.width, h: b.height } }
    return {
      fonts: [...new Set([...document.fonts].filter((f) => f.status === "loaded").map((f) => `${f.family} ${f.style}`))],
      h1: r(document.querySelector("h1")),
      cards: [...document.querySelectorAll(".og-card img")].map((img) => ({
        stem: img.getAttribute("src").match(/template-(.+)-\d+\.webp$/)[1],
        label: img.parentElement.querySelector(".showcase-label")?.textContent ?? "",
        natural: img.naturalWidth,
        ...r(img),
      })),
    }
  })

  // ---- built-in check -----------------------------------------------------------------------------
  const inClip = (b) => ({
    w: Math.max(0, Math.min(b.x + b.w, W) - Math.max(b.x, 0)),
    h: Math.max(0, Math.min(b.y + b.h, H) - Math.max(b.y, 0)),
  })
  const rows = info.cards.map((c) => {
    const v = inClip(c)
    return { ...c, visW: v.w, visH: v.h, wFrac: v.w / c.w, headlineIn: c.y >= 0 && c.y + HEADLINE_BAND * c.h <= H }
  })
  if (rows.length !== 4) fail(`expected exactly 4 cards, found ${rows.length}`)
  if (new Set(rows.map((r) => r.stem)).size !== rows.length) fail(`repeated stems: ${rows.map((r) => r.stem).join(",")}`)
  if (rows.map((r) => r.stem).join(",") !== EXPECTED_STEMS.join(",")) fail(`order ${rows.map((r) => r.stem)} ≠ ${EXPECTED_STEMS}`)
  for (const r of rows) {
    if (r.natural !== 1120) fail(`${r.stem}: naturalWidth ${r.natural}, expected the -1120 file`)
    if (r.wFrac < MIN_W_FRAC) fail(`${r.stem}: only ${(r.wFrac * 100).toFixed(1)}% of width in frame`)
    if (r.visH < MIN_H_PX) fail(`${r.stem}: only ${r.visH}px of height in frame`)
    if (!r.headlineIn) fail(`${r.stem}: headline band (top ${HEADLINE_BAND * 100}%) not fully in frame`)
  }
  for (let i = 0; i < rows.length; i++) for (let j = i + 1; j < rows.length; j++) {
    const a = rows[i], b = rows[j]
    if (a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h) fail(`${a.stem} overlaps ${b.stem}`)
  }
  const h = info.h1
  const h1In = h.x >= 0 && h.y >= 0 && h.x + h.w <= W && h.y + h.h <= H
  if (!h1In) fail(`h1 not fully in frame: ${JSON.stringify(h)}`)
  for (const f of ["Geist normal", "Instrument Serif italic"]) if (!info.fonts.includes(f)) fail(`font not loaded: ${f}`)

  const n = (v) => String(Math.round(v * 10) / 10).padStart(6)
  console.log(`fonts loaded: ${info.fonts.join(", ")}`)
  console.log("card | stem      | label                 |      x |      y |      w |      h | in-frame w | in-frame h | headline in")
  rows.forEach((r, i) => console.log(
    `  ${i + 1}  | ${r.stem.padEnd(9)} | ${r.label.padEnd(21)} | ${n(r.x)} | ${n(r.y)} | ${n(r.w)} | ${n(r.h)} | ${(r.wFrac * 100).toFixed(1).padStart(9)}% | ${n(r.visH)}px   | ${r.headlineIn ? "yes" : "NO"}`))
  console.log(`h1   | x ${n(h.x)} y ${n(h.y)} w ${n(h.w)} h ${n(h.h)} | fully in frame: ${h1In ? "yes" : "NO"}`)
  console.log(`overlaps: ${failures.some((f) => f.includes("overlaps")) ? "YES" : "none"}`)
  if (failures.length) throw new Error(`check failed:\n  - ${failures.join("\n  - ")}`)

  // ---- screenshot and encode ----------------------------------------------------------------------
  const shot = await page.screenshot({ clip: { x: 0, y: 0, width: W, height: H }, animations: "disabled", caret: "hide" })
  if (RAW) fs.writeFileSync(RAW, shot)
  // palette: true is deliberate (256 colours, sharp's default dither); see the README.
  const png = await sharp(shot).png({ palette: true, colours: 256, effort: 10, compressionLevel: 9 }).toBuffer()
  const meta = await sharp(png).metadata()
  if (meta.format !== "png" || meta.width !== W || meta.height !== H) throw new Error(`output is ${meta.format} ${meta.width}×${meta.height}`)
  if (!meta.isPalette) throw new Error(`output is not a palette PNG: ${JSON.stringify({ channels: meta.channels, isPalette: meta.isPalette })}`)
  if (png.length > MAX_BYTES) throw new Error(`output is ${png.length} B > ${MAX_BYTES} B`)
  fs.writeFileSync(OUT, png)
  const sha = crypto.createHash("sha256").update(png).digest("hex")
  console.log(`wrote ${path.relative(ROOT, OUT)}: ${meta.width}×${meta.height} palette PNG (isPalette ${meta.isPalette}, bitsPerSample ${meta.bitsPerSample}), ${png.length} B (${(png.length / 1024).toFixed(1)} KB ≤ 208 KB)`)
  console.log(`sha256 ${sha}`)
} finally {
  await browser?.close()
  server.close()
}
