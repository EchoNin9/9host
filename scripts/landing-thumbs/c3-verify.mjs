// JIN-191 (C3) step 2: browser checks of the <picture> markup on landing/index.html and landing/features.html.
// Serves a landing folder with the enforced landing CSP header (infra/cloudfront.tf csp_landing_template) and:
//   matrix   currentSrc per image, viewports x DPRs, a fresh browser context per cell (no cache): drawn CSS width,
//            currentSrc, file px, ratio = file / (drawn x DPR), files requested per image. Pass rules from the plan.
//   cls      layout shift while scrolling each image into view (390 and 1440)
//   csp      console errors / securitypolicyviolation events
//   payload  image bytes per page after a full scroll (390 DPR 3, 1440 DPR 2)
//   shots    the three sections per page (390 DPR 3 light + dark, 1440 DPR 2 light + dark)
//   firefox  currentSrc spot check at 390 DPR 3 and 1440 DPR 2
// Usage: CHROME_PATH=... PLAYWRIGHT_BROWSERS_PATH=... node scripts/landing-thumbs/c3-verify.mjs --root landing --out <dir>
//          [--only matrix,cls,csp,payload,shots,firefox] [--label after] [--port 5391]
import fs from "node:fs"
import path from "node:path"
import http from "node:http"

const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i > 0 ? process.argv[i + 1] : d }
const ROOT = path.resolve(arg("root", "landing"))
const OUT = path.resolve(arg("out", "c3-verify"))
const LABEL = arg("label", "after")
const ONLY = new Set(arg("only", "matrix,cls,csp,payload,shots,firefox").split(","))
const PORT = +arg("port", 5391)
fs.mkdirSync(OUT, { recursive: true })
const CSP = "default-src 'self'; script-src 'none'; style-src 'self'; font-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
const TYPES = { ".html": "text/html; charset=utf-8", ".css": "text/css", ".webp": "image/webp", ".png": "image/png", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".jpg": "image/jpeg" }
const server = http.createServer((req, res) => {
  let p = decodeURIComponent(new URL(req.url, "http://x").pathname); if (p.endsWith("/")) p += "index.html"
  const f = path.join(ROOT, p)
  if (!f.startsWith(ROOT) || !fs.existsSync(f)) { res.writeHead(404); return res.end() }
  res.writeHead(200, { "content-type": TYPES[path.extname(f)] || "application/octet-stream", "content-security-policy": CSP, "cache-control": "no-store" })
  fs.createReadStream(f).pipe(res)
}).listen(PORT, "127.0.0.1")
const BASE = `http://127.0.0.1:${PORT}`

const pw = await import(process.env.PLAYWRIGHT_MODULE || "/tmp/jin179-pw/node_modules/playwright/index.mjs")
const chrome = await pw.chromium.launch({ executablePath: process.env.CHROME_PATH || undefined })
const PAGES = ["index.html", "features.html"]
const FAMILIES = ["editor-blocks", "site-style", "section-patterns"]
const famOf = (u) => FAMILIES.find((f) => new RegExp(`/img/${f}[-.]`).test(u))
const file = (u) => (u ? u.split("/").pop() : null)
const pxOf = (u) => { const m = /-(\d+)\.webp$/.exec(u || ""); return m ? +m[1] : null }

async function newPage(browser, w, dsf, scheme = "light") {
  const ctx = await browser.newContext({ viewport: { width: w, height: w <= 640 ? 844 : 900 }, deviceScaleFactor: dsf, colorScheme: scheme, reducedMotion: "reduce" })
  const page = await ctx.newPage()
  const reqs = [], errors = []
  page.on("request", (r) => { if (r.url().includes("/img/")) reqs.push(r.url()) })
  page.on("console", (m) => { if (m.type() === "error" || m.type() === "warning") errors.push(`${m.type()}: ${m.text()}`) })
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`))
  return { ctx, page, reqs, errors }
}
async function visit(page, url) {
  await page.goto(BASE + "/" + url, { waitUntil: "load" })
  await page.evaluate(() => { window.__csp = []; document.addEventListener("securitypolicyviolation", (e) => window.__csp.push(`${e.violatedDirective} ${e.blockedURI}`)) })
}
// Scroll each picture into view, wait for its image to finish, return per-image data.
async function inspect(page, dsf) {
  const out = []
  for (const fam of FAMILIES) {
    const img = page.locator(`picture img[src*="/img/${fam}-"]`)
    if (!(await img.count())) continue
    await img.scrollIntoViewIfNeeded()
    await img.evaluate((e) => (e.complete && e.naturalWidth ? null : new Promise((r) => { e.addEventListener("load", r, { once: true }); e.addEventListener("error", r, { once: true }) })))
    const d = await img.evaluate((e) => ({ drawn: e.getBoundingClientRect().width, drawnH: e.getBoundingClientRect().height, currentSrc: e.currentSrc, natural: e.naturalWidth, naturalH: e.naturalHeight, ctx: e.closest("picture").parentElement.className }))
    // naturalWidth is density-corrected for w-descriptor candidates, so the file's own px width comes from its name
    // (every candidate is named X-<px>.webp and exported at exactly that width).
    const filePx = pxOf(d.currentSrc)
    out.push({ fam, ...d, filePx, ratio: +(filePx / (d.drawn * dsf)).toFixed(3) })
  }
  await page.waitForTimeout(300)
  return out
}

const results = { label: LABEL, csp: CSP }

if (ONLY.has("matrix")) {
  const cells = []
  for (const w of [1440, 1024, 900, 768, 641, 640, 390]) for (const dsf of [1, 2, 3, ...(w === 1024 ? [1.5] : [])]) cells.push([w, dsf])
  const rows = []
  for (const pg of PAGES) for (const [w, dsf] of cells) {
    const { ctx, page, reqs, errors } = await newPage(chrome, w, dsf)
    await visit(page, pg)
    const imgs = await inspect(page, dsf)
    for (const im of imgs) {
      const asked = reqs.filter((u) => famOf(u) === im.fam).map(file)
      const set = w <= 640 ? [720, 1080] : [800, 1600]
      const largerExists = pxOf(im.currentSrc) < Math.max(...set)
      const fails = []
      if (im.ratio > 2.2) fails.push("ratio>2.2")
      if (largerExists && im.ratio < 1.0) fails.push("ratio<1 with larger candidate")
      if (w <= 640 && !/-crop-/.test(im.currentSrc)) fails.push("<=640 not crop")
      if (w >= 641 && asked.some((a) => /-crop-/.test(a))) fails.push(">=641 requested crop")
      if (asked.length !== 1) fails.push(`requests=${asked.length}`)
      if (asked.some((a) => /^(editor-blocks|site-style|section-patterns)\.webp$/.test(a))) fails.push("old file requested")
      rows.push({ page: pg, w, dsf, img: im.fam, drawn: +im.drawn.toFixed(1), drawnH: +im.drawnH.toFixed(1), currentSrc: file(im.currentSrc), filePx: im.filePx, densityCorrectedNaturalW: im.natural, ratio: im.ratio, requested: asked, pass: fails.length === 0, fails })
    }
    if (errors.length) rows.push({ page: pg, w, dsf, consoleErrors: errors })
    await ctx.close()
  }
  results.matrix = rows
  const bad = rows.filter((r) => r.pass === false)
  console.log(`matrix: ${rows.filter((r) => "pass" in r).length} image cells, ${bad.length} failing`)
  const md = ["| page | vw | DPR | image | drawn CSS w | currentSrc | file px | ratio | requested | pass |", "|---|---|---|---|---|---|---|---|---|---|"]
  for (const r of rows) if ("pass" in r) md.push(`| ${r.page} | ${r.w} | ${r.dsf} | ${r.img} | ${r.drawn} | ${r.currentSrc} | ${r.filePx} | ${r.ratio} | ${r.requested.join(", ")} | ${r.pass ? "PASS" : "FAIL " + r.fails.join("; ")} |`)
  fs.writeFileSync(path.join(OUT, `matrix-${LABEL}.md`), md.join("\n") + "\n")
}

if (ONLY.has("cls") || ONLY.has("csp") || ONLY.has("payload")) {
  results.cls = []; results.cspCheck = []; results.payload = []
  for (const pg of PAGES) for (const [w, dsf] of [[390, 3], [1440, 2]]) {
    const { ctx, page, errors } = await newPage(chrome, w, dsf)
    const bytes = {}
    page.on("response", async (r) => { if (r.request().resourceType() === "image") { try { bytes[file(r.url())] = (await r.body()).length } catch {} } })
    await page.addInitScript(() => { window.__cls = 0; window.__shifts = []; new PerformanceObserver((l) => l.getEntries().forEach((e) => { if (!e.hadRecentInput) { window.__cls += e.value; window.__shifts.push(+e.value.toFixed(4)) } })).observe({ type: "layout-shift", buffered: true }) })
    await visit(page, pg)
    await page.waitForTimeout(500)
    const atLoad = await page.evaluate(() => window.__cls)
    // Scroll slowly from the top to the bottom so every lazy image loads in view.
    const H = await page.evaluate(() => document.documentElement.scrollHeight)
    for (let y = 0; y <= H; y += 200) { await page.evaluate((yy) => window.scrollTo(0, yy), y); await page.waitForTimeout(60) }
    await page.waitForTimeout(800)
    // Then each picture's image: did its box size change between before-load and after-load? (layout box is set by width/height)
    const cls = await page.evaluate(() => ({ total: +window.__cls.toFixed(4), shifts: window.__shifts }))
    const csp = await page.evaluate(() => window.__csp)
    results.cls.push({ page: pg, w, dsf, clsAtLoad: +atLoad.toFixed(4), clsAfterScroll: cls.total, shifts: cls.shifts })
    results.cspCheck.push({ page: pg, w, dsf, consoleErrors: errors, violations: csp })
    const imgBytes = Object.values(bytes).reduce((a, b) => a + b, 0)
    const ours = Object.fromEntries(Object.entries(bytes).filter(([k]) => famOf("/img/" + k)))
    results.payload.push({ page: pg, w, dsf, imageBytesTotal: imgBytes, productFrameBytes: Object.values(ours).reduce((a, b) => a + b, 0), productFrames: ours, imageFiles: Object.keys(bytes).length })
    console.log(pg, w, dsf, "CLS", cls.total, "csp", csp.length, "errors", errors.length, "img bytes", imgBytes)
    await ctx.close()
  }
}

if (ONLY.has("shots")) {
  const dir = path.join(OUT, `shots-${LABEL}`); fs.mkdirSync(dir, { recursive: true })
  for (const pg of PAGES) for (const [w, dsf, scheme] of [[390, 3, "light"], [390, 3, "dark"], [1440, 2, "light"], [1440, 2, "dark"]]) {
    const { ctx, page } = await newPage(chrome, w, dsf, scheme)
    await visit(page, pg)
    await inspect(page, dsf)
    for (const fam of FAMILIES) {
      const sec = page.locator(`picture img[src*="/img/${fam}-"], img[src="/img/${fam}.webp"]`).first().locator("xpath=ancestor::*[self::section or contains(@class,'feature-row')][1]")
      if (!(await sec.count())) continue
      await sec.scrollIntoViewIfNeeded(); await page.waitForTimeout(200)
      await sec.screenshot({ path: path.join(dir, `${pg.replace(".html", "")}-${fam}-${w}x${dsf}-${scheme}.png`), animations: "disabled" })
    }
    await ctx.close()
  }
}

if (ONLY.has("firefox")) {
  results.firefox = []
  const ff = await pw.firefox.launch()
  for (const pg of PAGES) for (const [w, dsf] of [[390, 3], [1440, 2]]) {
    const { ctx, page, reqs } = await newPage(ff, w, dsf)
    await visit(page, pg)
    for (const im of await inspect(page, dsf)) results.firefox.push({ page: pg, w, dsf, img: im.fam, drawn: +im.drawn.toFixed(1), currentSrc: file(im.currentSrc), filePx: im.filePx, ratio: im.ratio, requested: reqs.filter((u) => famOf(u) === im.fam).map(file) })
    await ctx.close()
  }
  await ff.close()
  for (const r of results.firefox) console.log("firefox", r.page, r.w, r.dsf, r.img, r.currentSrc, r.ratio, r.requested.join(","))
}

fs.writeFileSync(path.join(OUT, `verify-${LABEL}.json`), JSON.stringify(results, null, 2))
await chrome.close()
server.close()
