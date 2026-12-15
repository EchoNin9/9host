#!/usr/bin/env node
// JIN-191 (C3) step 1 gate: contact sheet.
// - The three phone crops (X-crop-1080.webp) drawn at 358 CSS px x DPR 3 (1074 device px).
// - The three new desktop frames (X-1600.webp) at 675 CSS px x DPR 2 (1350 device px), beside today's
//   coral landing/img/X.webp at the same size.
// - features.html at 390 x DPR 3, first screen of #editor: today, and a local mock with the step-2
//   <picture> markup (crop <source> for <= 640 px) swapped in, served offline through page.route.
// The sheet itself is rendered at DPR 1 with every image drawn at its device-pixel size, which is
// the same pixels as drawing it at CSS size x DPR.
//
// Usage: node scripts/landing-thumbs/c3-contact-sheet.mjs --exports <dir> --old <dir> --out <dir>
// Env: PLAYWRIGHT_MODULE, CHROME_PATH.
import fs from "node:fs"
import path from "node:path"

const args = Object.fromEntries(process.argv.slice(2).reduce((a, v, i, all) => (v.startsWith("--") ? [...a, [v.slice(2), all[i + 1]]] : a), []))
const exp = path.resolve(args.exports), oldDir = path.resolve(args.old), outDir = path.resolve(args.out)
const landing = path.resolve("landing")
fs.mkdirSync(outDir, { recursive: true })
const pw = await import(process.env.PLAYWRIGHT_MODULE || "/tmp/jin179-pw/node_modules/playwright/index.mjs")
const browser = await pw.chromium.launch({ executablePath: process.env.CHROME_PATH || undefined })
const FRAMES = ["editor-blocks", "site-style", "section-patterns"]
const TYPES = { ".html": "text/html", ".css": "text/css", ".webp": "image/webp", ".png": "image/png", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".ico": "image/x-icon", ".js": "text/javascript" }

// ---- features.html mock at 390 x DPR 3 -----------------------------------------------------------
async function featuresShot(file, mock) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, colorScheme: "light" })
  const requested = []
  await ctx.route("http://landing.local/**", (route) => {
    const p = decodeURIComponent(new URL(route.request().url()).pathname)
    requested.push(p)
    const f = p.startsWith("/img/") && fs.existsSync(path.join(exp, path.basename(p))) ? path.join(exp, path.basename(p)) : path.join(landing, p === "/" ? "index.html" : p)
    if (!fs.existsSync(f)) return route.fulfill({ status: 404, body: "" })
    route.fulfill({ status: 200, body: fs.readFileSync(f), contentType: TYPES[path.extname(f)] || "application/octet-stream" })
  })
  await ctx.route(/^(?!http:\/\/landing\.local\/)/, (r) => r.abort()) // offline
  const page = await ctx.newPage()
  await page.goto("http://landing.local/features.html")
  if (mock) {
    await page.evaluate(() => {
      const img = document.querySelector("#editor .window img")
      const pic = document.createElement("picture")
      pic.innerHTML = `<source media="(max-width: 640px)" type="image/webp" srcset="/img/editor-blocks-crop-720.webp 720w, /img/editor-blocks-crop-1080.webp 1080w" sizes="92vw" width="1080" height="1295">`
      const n = img.cloneNode()
      n.src = "/img/editor-blocks-1600.webp"
      n.srcset = "/img/editor-blocks-800.webp 800w, /img/editor-blocks-1600.webp 1600w"
      n.sizes = "(max-width: 900px) 93vw, (max-width: 1264px) 53vw, 625px"
      pic.append(n)
      img.replaceWith(pic)
    })
  }
  await page.evaluate(() => document.querySelector("#editor").scrollIntoView({ block: "start" }))
  const img = page.locator("#editor .window img")
  await img.evaluate((i) => { i.loading = "eager"; return i.decode() })
  await page.waitForTimeout(500)
  await page.evaluate(() => document.querySelector("#editor").scrollIntoView({ block: "start" }))
  await page.waitForTimeout(300)
  const info = await img.evaluate((i) => ({ currentSrc: i.currentSrc.replace("http://landing.local", ""), drawnCssW: +i.getBoundingClientRect().width.toFixed(1), drawnCssH: +i.getBoundingClientRect().height.toFixed(1), natural: `${i.naturalWidth}x${i.naturalHeight}` }))
  await page.screenshot({ path: path.join(outDir, file) })
  await ctx.close()
  return { ...info, imgRequests: requested.filter((p) => p.includes("editor-blocks")) }
}
const featuresToday = await featuresShot("features-390-today.png", false)
const featuresMock = await featuresShot("features-390-mock.png", true)

// ---- the sheet -----------------------------------------------------------------------------------
const url = (f) => `data:${TYPES[path.extname(f)]};base64,${fs.readFileSync(f).toString("base64")}`
const kb = (f) => (fs.statSync(f).size / 1000).toFixed(1)
const html = `<!DOCTYPE html><html><head><meta charset="utf-8"><style>
body{margin:0;padding:40px;background:#e9eaee;font:20px/1.4 system-ui,sans-serif;color:#16171a}
h1{font-size:34px;margin:0 0 6px} p.note{margin:0 0 20px;color:#4a4d55;max-width:2600px}
h2{font-size:26px;margin:36px 0 14px} .row{display:flex;gap:28px;align-items:flex-start}
.card{flex:none;border-radius:14px;overflow:hidden;box-shadow:0 1px 2px rgb(0 0 0/.15),0 6px 18px rgb(0 0 0/.08);background:#fff}
.card img{display:block} .cap{font-size:18px;color:#4a4d55;margin-top:8px}
.tag{width:150px;flex:none;font-weight:600;padding-top:8px}
</style></head><body>
<h1>JIN-191 (C3) step 1 contact sheet</h1>
<p class="note">All six frames shot in one session from develop db53a4c (mint app), harnesses on a local Vite dev server. Sheet rendered at DPR 1, each image drawn at its device-pixel size (CSS size × DPR).</p>
<h2>Phone crops: X-crop-1080.webp drawn at 358 CSS px × DPR 3 (1074 px)</h2>
<div class="row">${FRAMES.map((f) => `<div><div class="card"><img src="${url(path.join(exp, `${f}-crop-1080.webp`))}" width="1074"></div><div class="cap">${f}-crop-1080.webp (${kb(path.join(exp, `${f}-crop-1080.webp`))} KB)</div></div>`).join("")}</div>
<h2>features.html at 390 × DPR 3, first screen of #editor (1170 px): today | local mock with the crop &lt;source&gt;</h2>
<div class="row">
<div><div class="card"><img src="${url(path.join(outDir, "features-390-today.png"))}" width="1170"></div><div class="cap">Today: ${featuresToday.currentSrc}, drawn ${featuresToday.drawnCssW}×${featuresToday.drawnCssH} CSS px</div></div>
<div><div class="card"><img src="${url(path.join(outDir, "features-390-mock.png"))}" width="1170"></div><div class="cap">Mock: ${featuresMock.currentSrc}, drawn ${featuresMock.drawnCssW}×${featuresMock.drawnCssH} CSS px; requests: ${featuresMock.imgRequests.join(", ")}</div></div>
</div>
<h2>Desktop frames at 675 CSS px × DPR 2 (1350 px): new (mint, db53a4c) | today (coral, d7967c4)</h2>
${FRAMES.map((f) => `<div class="row" style="margin-bottom:28px"><div class="tag">${f}</div>
<div><div class="card"><img src="${url(path.join(exp, `${f}-1600.webp`))}" width="1350"></div><div class="cap">New: ${f}-1600.webp (${kb(path.join(exp, `${f}-1600.webp`))} KB)</div></div>
<div><div class="card"><img src="${url(path.join(oldDir, `${f}.webp`))}" width="1350"></div><div class="cap">Today: landing/img/${f}.webp (${kb(path.join(oldDir, `${f}.webp`))} KB)</div></div></div>`).join("")}
</body></html>`
const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 1 })
const p = await ctx.newPage()
await p.setContent(html, { waitUntil: "load" })
await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode())))
const w = await p.evaluate(() => Math.ceil(Math.max(...[...document.querySelectorAll(".row")].map((r) => r.scrollWidth))) + 80)
await p.setViewportSize({ width: w, height: 1000 })
await p.screenshot({ path: path.join(outDir, "contact-sheet.png"), fullPage: true })
fs.writeFileSync(path.join(outDir, "features-mock.json"), JSON.stringify({ today: featuresToday, mock: featuresMock }, null, 2))
console.log(JSON.stringify({ today: featuresToday, mock: featuresMock }, null, 2))
await browser.close()
