#!/usr/bin/env node
// Tap-target audit for app.echo9.net and echo9.net (JIN-183 D0). See README.md.
//
//   node run.mjs --mode app     --base http://localhost:4173 --out <dir> [--diff <baseline-dir>]
//   node run.mjs --mode landing --base http://localhost:8099 --out <dir>
//
// Options: --only a,b (screen names)  --viewports 390,320  --jobs 3  --strict (GREW fails too)
import fs from "node:fs"
import path from "node:path"
import { loadPlaywright } from "./lib.mjs"
import { installAppMocks, installLandingRoutes, FIXED_NOW, templateCssNote } from "./mock-api.mjs"
import { audit, scrollExtents, diffExtents } from "./probe.mjs"
import { APP_SCREENS, LANDING_SCREENS, VIEWPORTS } from "./screens.mjs"
import { writeSummary } from "./summary.mjs"

const args = process.argv.slice(2)
const opt = (k, d) => { const i = args.indexOf(`--${k}`); return i >= 0 ? args[i + 1] : d }
const flag = (k) => args.includes(`--${k}`)
const MODE = opt("mode", "app")
const BASE = (opt("base") || "").replace(/\/$/, "")
const OUT = path.resolve(opt("out", "tap-audit-out"))
const ONLY = opt("only") ? opt("only").split(",") : null
const VPS = opt("viewports") ? VIEWPORTS.filter((v) => opt("viewports").split(",").includes(v.id)) : VIEWPORTS
const JOBS = +opt("jobs", 3)
const DIFF = opt("diff")
if (!BASE || !["app", "landing"].includes(MODE)) {
  console.error("usage: node run.mjs --mode app|landing --base <url> --out <dir> [--only a,b] [--viewports 390,320] [--jobs N] [--diff <baseline-dir>] [--strict]")
  process.exit(2)
}

const screens = (MODE === "app" ? APP_SCREENS : LANDING_SCREENS).filter((s) => !ONLY || ONLY.includes(s.name))
fs.mkdirSync(path.join(OUT, "json"), { recursive: true })
fs.mkdirSync(path.join(OUT, "png"), { recursive: true })
const log = { unhandled: new Set(), blocked: new Set() }
const { chromium } = await loadPlaywright()
const browser = await chromium.launch({ args: ["--no-sandbox"] })
let aborted = null

async function settle(page) {
  await page.waitForLoadState("networkidle", { timeout: 10000 }).catch(() => {})
  await page.evaluate(() => document.fonts && document.fonts.ready).catch(() => {})
  // Every image loaded and decoded before any screenshot: lazy (and decoding=async) images were
  // still loading in some full-page 1440 captures, so the pixel diff wasn't repeatable (JIN-240).
  // Width/height attributes fix the boxes, so this doesn't change layout or the probes.
  await page.evaluate(() => Promise.all([...document.images].map((i) => {
    i.loading = "eager"
    const done = i.complete ? Promise.resolve() : new Promise((r) => { i.addEventListener("load", r, { once: true }); i.addEventListener("error", r, { once: true }) })
    return Promise.race([done.then(() => i.decode()).catch(() => {}), new Promise((r) => setTimeout(r, 10000))])
  }))).catch(() => {})
  await page.waitForTimeout(1500)
}

async function capture(s, vp) {
  const tag = `${s.name}@${vp.id}`
  const ctx = await browser.newContext({
    viewport: { width: vp.width, height: vp.height },
    deviceScaleFactor: vp.coarse && vp.width < 500 ? 2 : 1,
    hasTouch: vp.coarse, isMobile: vp.coarse,
    colorScheme: s.theme === "dark" ? "dark" : "light",
    reducedMotion: "no-preference",
  })
  if (MODE === "app") await installAppMocks(ctx, { base: BASE, auth: s.auth !== false, superadmin: !!s.superadmin, theme: s.theme || "light", cacheDir: path.join(OUT, ".template-css"), log })
  else await installLandingRoutes(ctx, { base: BASE, log })
  const page = await ctx.newPage()
  await page.clock.setFixedTime(FIXED_NOW)
  const errors = []
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 300)) })
  page.on("pageerror", (e) => errors.push("pageerror: " + String(e.message).slice(0, 300)))
  const rec = { screen: s.name, viewport: vp.id, size: `${vp.width}x${vp.height}`, pointer: vp.coarse ? "coarse" : "fine", url: BASE + s.path }
  try {
    await page.goto(BASE + s.path, { waitUntil: "domcontentloaded", timeout: 30000 })
    await settle(page)
    // The media query must match the context, or every coarse rule would be measured wrongly.
    const mq = await page.evaluate(() => ({ coarse: matchMedia("(pointer: coarse)").matches, fine: matchMedia("(pointer: fine)").matches, hoverNone: matchMedia("(hover: none)").matches }))
    rec.mediaQuery = mq
    if (mq.coarse !== vp.coarse) { aborted = `${tag}: matchMedia('(pointer: coarse)') is ${mq.coarse}, expected ${vp.coarse}`; throw new Error(aborted) }
    const want = new URL(BASE + s.path).pathname.replace(/\/$/, "")
    rec.finalUrl = new URL(page.url()).pathname + new URL(page.url()).search
    if (MODE === "app" && new URL(page.url()).pathname.replace(/\/$/, "") !== want) rec.unreached = `redirected to ${rec.finalUrl}`
    if (s.action && !rec.unreached) {
      try { await s.action(page) } catch (e) {
        const m = String(e.message).split("\n")[0]
        if (m.startsWith("n/a:")) rec.notApplicable = m.slice(4).trim()
        else rec.unreached = `state not reached: ${m}`
      }
    }
    rec.heading = await page.evaluate(() => [...document.querySelectorAll("h1,h2")].slice(0, 3).map((h) => h.textContent.trim()).join(" | ")).catch(() => "")
    if (!rec.notApplicable) await page.screenshot({ path: path.join(OUT, "png", `${tag}.png`), animations: "disabled", caret: "hide" })
    if (!rec.notApplicable && (vp.id === "390" || !vp.coarse)) await page.screenshot({ path: path.join(OUT, "png", `${tag}-full.png`), fullPage: true, animations: "disabled", caret: "hide" })
    if (vp.coarse && !rec.notApplicable) {
      // Freeze infinite animations (the landing marquee) at their start so probes don't depend
      // on timing; finite ones are finished. Same idea as screenshot({ animations: "disabled" }).
      rec.pausedAnimations = await page.evaluate(() => { let n = 0; for (const a of document.getAnimations()) { const t = a.effect && a.effect.getTiming(); if (t && t.iterations === Infinity) { a.pause(); a.currentTime = 0; n++ } else { try { a.finish() } catch { a.pause() } } } return n })
      rec.scroll = await page.evaluate(scrollExtents)
      const a = await page.evaluate(audit, { overlay: s.overlay || null })
      Object.assign(rec, { counts: a.counts, small: a.small, theft: a.theft, covered: a.covered, exempt: a.exempt, skipped: a.skipped, skippedList: a.skippedList })
    }
  } catch (e) {
    rec.failed = String(e.message).split("\n")[0]
  } finally {
    rec.consoleErrors = errors
    fs.writeFileSync(path.join(OUT, "json", `${tag}.json`), JSON.stringify(rec, null, 1))
    const c = rec.counts
    console.log(tag.padEnd(40), rec.failed ? `FAILED ${rec.failed}` : rec.notApplicable ? `n/a (${rec.notApplicable})` : rec.unreached ? `UNREACHED ${rec.unreached}` : c ? `small ${c.small}  theft ${c.theft}  extents ${rec.scroll.elements.length}${rec.scroll.document.extentX ? " +docX" : ""}` : "screenshots")
    await ctx.close()
  }
}

const queue = []
for (const s of screens) for (const vp of VPS) queue.push([s, vp])
await Promise.all(Array.from({ length: JOBS }, async () => {
  while (queue.length && !aborted) { const [s, vp] = queue.shift(); await capture(s, vp) }
}))
await browser.close()

const meta = {
  mode: MODE, base: BASE, ranAt: new Date().toISOString(), browserClock: FIXED_NOW.toISOString(),
  viewports: VPS, screens: screens.map((s) => s.name),
  unhandledApi: [...log.unhandled], blockedRequests: [...log.blocked], templateCss: templateCssNote() || "generated from api/templates",
  aborted,
}
fs.writeFileSync(path.join(OUT, "meta.json"), JSON.stringify(meta, null, 1))
if (aborted) { console.error(`ABORTED: ${aborted}`); process.exit(3) }

let failDiff = false
if (DIFF) {
  const report = {}
  for (const f of fs.readdirSync(path.join(OUT, "json"))) {
    const cur = JSON.parse(fs.readFileSync(path.join(OUT, "json", f), "utf8"))
    if (!cur.scroll) continue
    const bf = path.join(path.resolve(DIFF), "json", f)
    if (!fs.existsSync(bf)) { report[f.replace(/\.json$/, "")] = { missingBaseline: true }; continue }
    const base = JSON.parse(fs.readFileSync(bf, "utf8"))
    const d = diffExtents(base.scroll, cur.scroll)
    if (d.new.length || d.grew.length) report[f.replace(/\.json$/, "")] = d
    if (d.new.length || (flag("strict") && d.grew.length)) failDiff = true
  }
  fs.writeFileSync(path.join(OUT, "scroll-diff.json"), JSON.stringify(report, null, 1))
  const n = Object.values(report).reduce((a, d) => a + (d.new ? d.new.length : 0), 0)
  const g = Object.values(report).reduce((a, d) => a + (d.grew ? d.grew.length : 0), 0)
  console.log(`scroll-extent diff vs ${DIFF}: ${n} NEW, ${g} GREW${failDiff ? "  → FAIL" : ""}`)
}
writeSummary(OUT)
console.log(`summary: ${path.join(OUT, "summary.md")}`)
process.exit(failDiff ? 1 : 0)
