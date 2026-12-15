#!/usr/bin/env node
// JIN-194: measures how legible the Site style and Menu live previews are, and checks the Menu
// page's header crop. Same mocked API as run.mjs (no credentials), plus:
// - the site's template can be switched (--template), so the smallest-nav case (musician-band) is covered;
// - POST .../chrome-preview is rendered by this repo's Python chrome (api/templates/chrome.py) from
//   the request body, so a label edit really changes the preview header.
//
//   node readable-previews.mjs --base http://localhost:4173 --out <dir> [--template musician-band]
//     [--browser chromium|webkit] [--scrollbars] [--label after] [--checks]
//
// --checks runs the Menu header-crop assertions (they need the JIN-194 build). Exit 1 when a
// measured value or check fails. Writes <out>/<label>-<template>[-<browser>].json and screenshots.
import fs from "node:fs"
import path from "node:path"
import { execFileSync } from "node:child_process"
import { fileURLToPath } from "node:url"
import { loadPlaywright } from "./lib.mjs"
import { installAppMocks, FIXED_NOW } from "./mock-api.mjs"
import * as F from "./fixtures.mjs"

const HERE = path.dirname(fileURLToPath(import.meta.url))
const REPO = path.resolve(HERE, "../../..")
const args = process.argv.slice(2)
const opt = (k, d) => { const i = args.indexOf(`--${k}`); return i >= 0 ? args[i + 1] : d }
const flag = (k) => args.includes(`--${k}`)
const BASE = (opt("base") || "").replace(/\/$/, "")
const OUT = path.resolve(opt("out", "readable-previews-out"))
const TEMPLATE = opt("template", "business-generic")
const BROWSER = opt("browser", "chromium")
const LABEL = opt("label", "run")
const SCROLLBARS = flag("scrollbars")
const CHECKS = flag("checks")
const FLOOR = 12
if (!BASE) { console.error("usage: node readable-previews.mjs --base <url> --out <dir> [--template slug] [--browser chromium|webkit] [--scrollbars] [--label name] [--checks]"); process.exit(2) }

const T = "/northwind"
const SITE = F.sites[0].id
const TAG = `${LABEL}-${TEMPLATE}${BROWSER === "chromium" ? "" : `-${BROWSER}`}${SCROLLBARS ? "-scrollbars" : ""}`
fs.mkdirSync(OUT, { recursive: true })
const shot = (name) => path.join(OUT, `${TAG}-${name}.png`)

// --- chrome-preview from Python -------------------------------------------------------------------
const PAGE_TITLES = Object.fromEntries(F.pages.map((p) => [p.path, p.title]))
function resolveItem(i) {
  const l = i.link || {}
  let href = "", label = i.label || ""
  if (l.kind === "home") { href = "/"; label ||= "Home" }
  else if (l.kind === "page") { href = `/${l.path}/`; label ||= PAGE_TITLES[l.path] || l.path }
  else if (l.kind === "blog") { href = "/blog/"; label ||= "Blog" }
  else if (l.kind === "events") { href = "/events/"; label ||= "Events" }
  else if (l.kind === "gallery") { href = "/gallery/"; label ||= "Gallery" }
  else if (l.kind === "external") { href = l.url || ""; label ||= l.url || "" }
  const children = (i.children || []).filter((c) => !c.hidden).map(resolveItem)
  return { label, href: children.length ? "" : href, source: "listed", resolved: true, hidden: !!i.hidden, children }
}
const AUTO = [{ link: { kind: "page", path: "about" } }, { link: { kind: "page", path: "work" } }, { link: { kind: "page", path: "services" } }, { link: { kind: "page", path: "contact" } }, { link: { kind: "blog" } }]
const PY = `
import json, sys
from templates.chrome import Chrome, ChromeLink, render_header, render_footer
d = json.load(sys.stdin)
def link(e): return ChromeLink(e["label"], e["href"], False, tuple(link(c) for c in e["children"]))
c = Chrome(header={"layout": d["layout"], "sticky": False}, nav=tuple(link(e) for e in d["nav"]), footer_layout="simple")
sys.stdout.write(json.dumps({"header_html": render_header(c, d["name"], ""), "footer_html": render_footer(c, d["name"], "2026")}))
`
function chromePreview(body) {
  const items = body?.nav?.items ?? F.sites[0].nav.items ?? AUTO
  const nav = items.filter((i) => !i.hidden).map(resolveItem)
  const layout = body?.header?.layout || "classic"
  const out = JSON.parse(execFileSync(process.env.PYTHON || "python3", ["-c", PY], { cwd: path.join(REPO, "api"), input: JSON.stringify({ nav, layout, name: F.sites[0].name }) }))
  return { ...out, nav }
}

// --- page helpers -------------------------------------------------------------------------------
/** Font size × fit scale of matching elements inside a preview iframe, with visibility and in-pane checks. */
function frameText({ title, selector }) {
  const iframe = [...document.querySelectorAll("iframe")].find((f) => f.title === title)
  if (!iframe) return { error: "no iframe" }
  const doc = iframe.contentDocument
  if (!doc) return { error: "no contentDocument" }
  const pane = iframe.parentElement.getBoundingClientRect()
  const fr = iframe.getBoundingClientRect()
  const scale = fr.width / iframe.offsetWidth
  const items = [...doc.querySelectorAll(selector)].map((el) => {
    const cs = doc.defaultView.getComputedStyle(el)
    const r = el.getBoundingClientRect()
    const visible = (el.checkVisibility ? el.checkVisibility() : true) && cs.display !== "none" && cs.visibility !== "hidden" && r.width > 0 && r.height > 0
    const box = { top: fr.top + r.top * scale, bottom: fr.top + r.bottom * scale, left: fr.left + r.left * scale, right: fr.left + r.right * scale }
    const inside = box.top >= pane.top - 0.5 && box.bottom <= pane.bottom + 0.5 && box.left >= pane.left - 0.5 && box.right <= pane.right + 0.5
    const fontSize = parseFloat(cs.fontSize)
    return { text: el.textContent.trim().slice(0, 40), fontSize, effective: +(fontSize * scale).toFixed(2), visible, inside }
  }).filter((x) => x.visible)
  const se = doc.scrollingElement
  return {
    scale: +scale.toFixed(4), frameWidth: iframe.offsetWidth, frameHeight: iframe.offsetHeight, pane: { w: pane.width, h: pane.height },
    innerScroll: { x: se.scrollWidth - se.clientWidth, y: se.scrollHeight - se.clientHeight },
    menuOpen: doc.querySelector("details.site-menu")?.open ?? null,
    items,
  }
}
const panelHeight = (page) => page.evaluate(() => document.querySelector('section[aria-label="Live preview"]').getBoundingClientRect().height)
// Click the visible icon (the label), as a user does; the radio itself is visually hidden.
const device = async (page, name) => { await page.locator(`[aria-label="Preview width"] label[title="${name}"]`).click(); await page.waitForTimeout(600) }
const checked = (page) => page.evaluate(() => [...document.querySelectorAll('[aria-label="Preview width"] input')].find((i) => i.checked)?.getAttribute("aria-label"))

const STYLE = { title: "Preview of your site with this style", selector: ".b-richtext p, .b-richtext li, .b-hero__subheading" }
const MENU_SEL = "header.site-header .site-nav a, header.site-header .site-nav summary, .site-menu__nav a, .site-menu__nav summary"
const summarize = (m) => m.items?.length ? { min: Math.min(...m.items.map((i) => i.effective)), max: Math.max(...m.items.map((i) => i.effective)), allInside: m.items.every((i) => i.inside), n: m.items.length } : { n: 0 }

// --- run ----------------------------------------------------------------------------------------
const pw = await loadPlaywright()
const browserType = pw[BROWSER]
const browser = await browserType.launch(BROWSER === "chromium" ? { args: ["--no-sandbox"], ...(SCROLLBARS ? { ignoreDefaultArgs: ["--hide-scrollbars"] } : {}) } : {})
const log = { unhandled: new Set(), blocked: new Set() }
const result = { tag: TAG, base: BASE, template: TEMPLATE, browser: BROWSER, scrollbars: SCROLLBARS, floor: FLOOR, ranAt: new Date().toISOString(), pages: {}, checks: [], errors: [] }
const check = (name, ok, detail) => { result.checks.push({ name, ok: !!ok, detail }); console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail !== undefined ? `  ${JSON.stringify(detail)}` : ""}`) }

async function open(route, { width = 1440, height = 900 } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 1, reducedMotion: "no-preference" })
  await installAppMocks(ctx, { base: BASE, cacheDir: path.join(OUT, ".template-css"), log })
  await ctx.route(/\/api\/tenant\/sites\/[^/]+$/, (r) => r.request().method() === "GET"
    ? r.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify({ site: { ...F.sites[0], template_id: TEMPLATE, base_renderer: TEMPLATE } }) })
    : r.fallback())
  await ctx.route(/chrome-preview$/, (r) => r.request().method() === "POST"
    ? r.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(chromePreview(r.request().postDataJSON())) })
    : r.fallback())
  const page = await ctx.newPage()
  if (page.clock) await page.clock.setFixedTime(FIXED_NOW)
  const errors = []
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`))
  page.on("console", (m) => { if (m.type() === "error" || /ResizeObserver/.test(m.text())) errors.push(`console: ${m.text().slice(0, 200)}`) })
  await page.goto(BASE + T + `/sites/${SITE}/` + route, { waitUntil: "domcontentloaded" })
  await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {})
  await page.waitForSelector('section[aria-label="Live preview"] iframe', { timeout: 15000 })
  await page.waitForTimeout(1500)
  return { ctx, page, errors }
}

try {
  // Site style
  {
    const { ctx, page, errors } = await open("style")
    const m = await page.evaluate(frameText, STYLE)
    result.pages.style = { device: await checked(page), ...summarize(m), scale: m.scale, frameWidth: m.frameWidth }
    await page.screenshot({ path: shot("style-1440") })
    // The tablet/phone frame shows the real Menu button (closed), not the hidden desktop nav.
    result.pages.style.menuButton = await page.evaluate(() => {
      const d = [...document.querySelectorAll("iframe")].find((f) => f.title.startsWith("Preview of your site with"))?.contentDocument
      const s = d?.querySelector(".site-menu__toggle")
      return s ? s.checkVisibility() : null
    })
    if (CHECKS) {
      check("style: tablet is the default", result.pages.style.device === "Tablet", result.pages.style.device)
      check(`style: body text ≥ ${FLOOR}px`, result.pages.style.min >= FLOOR, result.pages.style)
      check("style: measured body text is inside the pane", result.pages.style.allInside)
      check("style: Menu button visible at tablet", result.pages.style.menuButton === true)
    }
    result.errors.push(...errors.map((e) => `style: ${e}`))
    await ctx.close()
  }

  // Menu
  {
    const { ctx, page, errors } = await open("menu")
    const menu = { title: (await page.locator('section[aria-label="Live preview"] iframe').getAttribute("title")), selector: MENU_SEL }
    const m = await page.evaluate(frameText, menu)
    const h0 = await panelHeight(page)
    result.pages.menu = { device: await checked(page), ...summarize(m), scale: m.scale, frameHeight: m.frameHeight, panelHeight: h0, innerScroll: m.innerScroll, menuOpen: m.menuOpen, items: m.items.map((i) => `${i.text} ${i.effective}`) }
    await page.screenshot({ path: shot("menu-1440") })
    if (CHECKS) {
      check("menu: tablet is the default", result.pages.menu.device === "Tablet", result.pages.menu.device)
      check("menu: Menu panel open by default", m.menuOpen === true)
      check(`menu: item labels ≥ ${FLOOR}px`, result.pages.menu.min >= FLOOR, { min: result.pages.menu.min, max: result.pages.menu.max, n: result.pages.menu.n })
      check("menu: last menu item inside the pane", m.items.at(-1)?.inside === true, m.items.at(-1))
      check("menu: no inner scrollbar in the iframe", m.innerScroll.x <= 0 && m.innerScroll.y <= 0, m.innerScroll)
      const fallback = m.frameHeight === 480
      result.pages.menu.measured = !fallback
      check("menu: frame height measured (not the 480 fallback)", !fallback, m.frameHeight)

      // Close the menu: the panel shrinks.
      const toggle = page.frameLocator('section[aria-label="Live preview"] iframe').locator("summary.site-menu__toggle")
      await toggle.click()
      await page.waitForTimeout(500)
      const h1 = await panelHeight(page)
      check("menu: closing the menu shrinks the panel", h1 < h0 - 20, { open: h0, closed: h1 })
      await page.screenshot({ path: shot("menu-1440-closed") })
      await toggle.click()
      await page.waitForTimeout(500)
      const h2 = await panelHeight(page)
      check("menu: reopening restores the panel", Math.abs(h2 - h0) <= 1, { reopened: h2 })

      // Edit a label: the preview updates and the menu stays open.
      const label = page.getByRole("textbox", { name: /^Label for / }).first()
      await label.fill("Our work and portfolio")
      await page.waitForFunction(() => {
        const d = document.querySelector('section[aria-label="Live preview"] iframe')?.contentDocument
        return d?.querySelector(".site-menu__nav")?.textContent.includes("Our work and portfolio")
      }, null, { timeout: 10000 }).catch(() => {})
      await page.waitForTimeout(600)
      const e = await page.evaluate(frameText, menu)
      check("menu: editing a label updates the preview", e.items.some((i) => i.text.includes("Our work and portfolio")))
      check("menu: editing a label keeps the menu open", e.menuOpen === true)
      check("menu: still no inner scrollbar after the edit", e.innerScroll.x <= 0 && e.innerScroll.y <= 0, e.innerScroll)
      await page.screenshot({ path: shot("menu-1440-edited") })

      // Phone width
      await device(page, "Mobile")
      const p = await page.evaluate(frameText, menu)
      result.pages.menuPhone = { ...summarize(p), scale: p.scale, frameHeight: p.frameHeight, panelHeight: await panelHeight(page), innerScroll: p.innerScroll, menuOpen: p.menuOpen }
      check("menu @ phone width: menu open, last item inside the pane", p.menuOpen === true && p.items.at(-1)?.inside === true, result.pages.menuPhone)
      check("menu @ phone width: no inner scrollbar", p.innerScroll.x <= 0 && p.innerScroll.y <= 0, p.innerScroll)
      await page.screenshot({ path: shot("menu-1440-phone") })

      // Desktop width: the inline nav, with a dropdown opened.
      await device(page, "Desktop")
      const d = await page.evaluate(frameText, menu)
      result.pages.menuDesktop = { ...summarize(d), scale: d.scale, frameHeight: d.frameHeight, panelHeight: await panelHeight(page), innerScroll: d.innerScroll }
      check("menu @ desktop width: no inner scrollbar", d.innerScroll.x <= 0 && d.innerScroll.y <= 0, d.innerScroll)
      await page.screenshot({ path: shot("menu-1440-desktop") })

      const re = errors.filter((x) => /ResizeObserver/.test(x))
      check("menu: no ResizeObserver loop errors", re.length === 0, re)
    }
    result.errors.push(...errors.map((e) => `menu: ${e}`))
    await ctx.close()
  }

  // Capped: a short window, so the header and open menu are taller than the panel's max height. The
  // pane scrolls, the last item is reachable, and the fit scale doesn't jitter.
  if (CHECKS) {
    const { ctx, page, errors } = await open("menu", { width: 1440, height: 380 })
    const title = await page.locator('section[aria-label="Live preview"] iframe').getAttribute("title")
    const samples = await page.evaluate(() => new Promise((done) => {
      const box = document.querySelector('[data-testid="chrome-preview-box"]')
      const iframe = box.querySelector("iframe")
      const seen = new Set()
      let n = 0
      const tick = () => { seen.add(`${box.clientWidth}|${iframe.getBoundingClientRect().width.toFixed(2)}|${box.offsetHeight}`); if (++n < 60) requestAnimationFrame(tick); else done({ seen: [...seen], scrollH: box.scrollHeight, clientH: box.clientHeight, gutter: getComputedStyle(box).scrollbarGutter }) }
      requestAnimationFrame(tick)
    }))
    result.pages.menuCapped = samples
    check("menu capped: the pane scrolls", samples.scrollH > samples.clientH, samples)
    check("menu capped: no jitter over 60 frames", samples.seen.length === 1, samples.seen)
    await page.evaluate(() => { const b = document.querySelector('[data-testid="chrome-preview-box"]'); b.scrollTop = b.scrollHeight })
    await page.waitForTimeout(300)
    const m = await page.evaluate(frameText, { title, selector: MENU_SEL })
    check("menu capped: last item reachable by scrolling the pane", m.items.at(-1)?.inside === true, m.items.at(-1))
    // Reported, not gated: the floor is for the default 1440×900 state. A capped pane with classic
    // scrollbars gives up the scrollbar's width (about 15 px) to the gutter.
    result.pages.menuCapped.labels = summarize(m)
    console.log(`INFO  menu capped: labels ${JSON.stringify(summarize(m))}`)
    await page.screenshot({ path: shot("menu-1440x380-capped") })
    result.errors.push(...errors.map((e) => `menu capped: ${e}`))
    await ctx.close()
  }

  // Header and footer (should be unchanged: desktop)
  {
    const { ctx, page, errors } = await open("header-footer")
    result.pages.headerFooter = { device: await checked(page) }
    await page.screenshot({ path: shot("header-footer-1440") })
    if (CHECKS) check("header & footer: desktop is the default", result.pages.headerFooter.device === "Desktop", result.pages.headerFooter.device)
    result.errors.push(...errors.map((e) => `header-footer: ${e}`))
    await ctx.close()
  }

  // Menu at 1024 and 390
  for (const [w, h] of [[1024, 768], [390, 844]]) {
    const { ctx, page, errors } = await open("menu", { width: w, height: h })
    const m = await page.evaluate(frameText, { title: await page.locator('section[aria-label="Live preview"] iframe').getAttribute("title"), selector: MENU_SEL })
    result.pages[`menu${w}`] = { device: await checked(page), ...summarize(m), scale: m.scale, frameHeight: m.frameHeight, panelHeight: await panelHeight(page), innerScroll: m.innerScroll }
    await page.screenshot({ path: shot(`menu-${w}`) })
    if (w === 1024) {
      // The 30rem form column must still fit the menu editor rows (no horizontal overflow in the form).
      result.pages.menu1024.formOverflow = await page.evaluate(() => [...document.querySelectorAll('ul[aria-label="Menu items"] li')].filter((li) => li.scrollWidth > li.clientWidth + 1).length)
      if (CHECKS) check("menu @ 1024: editor rows fit the 30rem column", result.pages.menu1024.formOverflow === 0, result.pages.menu1024.formOverflow)
    }
    result.errors.push(...errors.map((e) => `menu@${w}: ${e}`))
    await ctx.close()
  }
} catch (e) {
  result.failed = String(e.stack || e)
  console.error(result.failed)
} finally {
  await browser.close()
}
result.unhandledApi = [...log.unhandled]
fs.writeFileSync(path.join(OUT, `${TAG}.json`), JSON.stringify(result, null, 1))
console.log(JSON.stringify(result.pages, null, 1))
process.exit(result.failed || result.checks.some((c) => !c.ok) ? 1 : 0)
