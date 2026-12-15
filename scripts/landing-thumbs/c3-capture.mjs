// JIN-191 (C3) step 1: shoot the three product frames (desktop) and their phone crops from the app's
// own components, mounted by the local harnesses (not committed) on a Vite dev server of frontend/ at
// develop db53a4c. Usage:
//   (cd frontend && npx vite --port 5291 --strictPort --host 127.0.0.1) &
//   CHROME_PATH=... PLAYWRIGHT_MODULE=/tmp/jin179-pw/node_modules/playwright/index.mjs \
//     node scripts/landing-thumbs/c3-capture.mjs --base http://127.0.0.1:5291 --out jin191-deliverables/raw
// Writes raw-{frame}.png (desktop, native 1600 wide), raw-{frame}-crop.png (crop, native region x DPR),
// context-*.png (full viewport, for the record) and capture-report.json (region boxes, scale factors,
// computed font sizes of the smallest relied-on label, fonts loaded).
import fs from "node:fs"
import path from "node:path"

const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i > 0 ? process.argv[i + 1] : d }
const BASE = arg("base", "http://127.0.0.1:5291")
const OUT = arg("out", "jin191-deliverables/raw")
fs.mkdirSync(OUT, { recursive: true })
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "/tmp/jin179-pw/node_modules/playwright/index.mjs")
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined })
const report = { frontend: "develop db53a4c", frames: {} }
const CROP_W = 358 // max captured region width, app CSS px
const ASPECT = 1.2 // max height / width

async function open(url, w, h, dsf) {
  const page = await browser.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: dsf, colorScheme: "light", reducedMotion: "reduce" })
  page.on("pageerror", (e) => { throw new Error(`pageerror ${url}: ${e.message}`) })
  page.on("response", (r) => { if (r.status() >= 400) console.warn("HTTP", r.status(), r.url()) })
  await page.goto(BASE + url)
  await page.waitForLoadState("networkidle")
  await page.evaluate(() => document.fonts.ready)
  await page.waitForTimeout(800)
  return page
}
const fonts = (page) => page.evaluate(() => [...new Set([...document.fonts].filter((f) => f.status === "loaded").map((f) => f.family))])
const rect = (loc) => loc.evaluate((e) => { const r = e.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height, fs: parseFloat(getComputedStyle(e).fontSize) } })
const round = (b) => ({ x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.w), h: Math.round(b.h) })
async function shoot(page, file, clip) {
  await page.screenshot({ path: path.join(OUT, file), clip: clip && { x: clip.x, y: clip.y, width: clip.w, height: clip.h }, animations: "disabled", caret: "hide" })
}
function check(name, box, dsf) {
  if (box.w > CROP_W) throw new Error(`${name}: region ${box.w} > ${CROP_W}`)
  if (box.w * dsf < 1080) throw new Error(`${name}: native ${box.w * dsf} < 1080`)
  if (box.h > ASPECT * box.w + 1e-9) throw new Error(`${name}: height ${box.h} > ${ASPECT} x ${box.w}`)
}
function legibility(label, fsPx, regionW) {
  return { label, computedPx: fsPx, regionCssW: regionW, effectivePx: +(fsPx * (CROP_W / regionW)).toFixed(2) }
}

// ---- 1. block editor ------------------------------------------------------------------------------
const EDITOR = "/t52-harness.html?view=editor&page=c3&tpl=business-generic"
async function editorState(page, pickerTopLabel) {
  // Select the Testimonials block in the canvas iframe (Puck selects on click).
  const frame = page.frameLocator("iframe")
  await frame.getByText("What our customers say").click()
  await page.waitForTimeout(400)
  if (!(await page.getByText("Testimonials", { exact: true }).first().isVisible())) throw new Error("Testimonials not selected")
  // Canvas: scroll so the hero buttons sit at the top, as in the current frame.
  const canvas = page.frames().find((f) => f !== page.mainFrame())
  await canvas.evaluate(() => {
    const b = [...document.querySelectorAll("a")].find((a) => a.textContent.trim() === "Book a visit")
    window.scrollTo(0, b.getBoundingClientRect().top + scrollY - 14)
  })
  // Picker: scroll so the given label/heading is at the top of the picker.
  await page.evaluate((label) => {
    const sc = document.querySelector("[class*=_BlocksPlugin_]")
    const el = [...sc.querySelectorAll("*")].find((e) => e.childElementCount === 0 && e.textContent.trim().toLowerCase() === label.toLowerCase() && e.getBoundingClientRect().height > 0)
    sc.scrollTop += el.getBoundingClientRect().top - sc.getBoundingClientRect().top - 6
  }, pickerTopLabel)
  await page.mouse.move(1, 999) // no hover state on tiles
  await page.waitForTimeout(400)
}
{
  const page = await open(EDITOR, 1600, 1000, 1)
  await editorState(page, "Stats")
  await shoot(page, "raw-editor-blocks.png")
  report.frames["editor-blocks"] = { viewport: "1600x1000", dsf: 1, native: "1600x1000", fonts: await fonts(page) }
  await page.close()
}
{
  const dsf = 4
  // 1600x700: same desktop editor layout; the shorter picker can scroll "Media" to its top.
  const page = await open(EDITOR, 1600, 700, dsf)
  await editorState(page, "Media")
  const picker = await rect(page.locator("[class*=_BlocksPlugin_]"))
  const top = picker.y // just under the editor header
  const w = Math.ceil(picker.x + picker.w) + 1 // icon rail + picker, incl. its right border
  const box = { x: 0, y: top, w, h: Math.floor(ASPECT * w) }
  check("editor-blocks", box, dsf)
  // smallest relied-on label: the category headings (MEDIA, LISTS)
  const head = await rect(page.locator("[class*=_BlocksPlugin_] h3").filter({ hasText: /^Media$/ }).first())
  const tile = await rect(page.locator("[class*=_BlocksPlugin_] span.text-xs").filter({ hasText: /^Gallery$/ }).first())
  const inside = await page.evaluate((b) => [...document.querySelectorAll("[class*=_BlocksPlugin_] h3")].map((e) => [e.textContent.trim(), e.getBoundingClientRect().top]).filter(([, y]) => y >= b.y && y + 14 <= b.y + b.h).map(([t]) => t), box)
  await shoot(page, "raw-editor-blocks-crop.png", box)
  await shoot(page, "context-editor-blocks-crop.png")
  report.frames["editor-blocks-crop"] = { viewport: "1600x700", dsf, region: round(box), native: `${box.w * dsf}x${box.h * dsf}`, headingsInRegion: inside,
    legibility: [legibility("category heading (MEDIA)", head.fs, box.w), legibility("tile label (Gallery)", tile.fs, box.w)] }
  await page.close()
}

// ---- 2. site style --------------------------------------------------------------------------------
const STYLE = "/style-harness.html?renderer=business-generic&name=" + encodeURIComponent("Harbour & Co")
async function pickCoastal(page) {
  await page.getByRole("radio", { name: "Coastal palette" }).check({ force: true })
  await page.mouse.move(1, 1)
  await page.waitForTimeout(600)
}
{
  const page = await open(STYLE, 1600, 1000, 1)
  await pickCoastal(page)
  await shoot(page, "raw-site-style.png")
  report.frames["site-style"] = { viewport: "1600x1000", dsf: 1, native: "1600x1000", fonts: await fonts(page) }
  await page.close()
}
{
  const dsf = 4
  const page = await open(STYLE, 390, 844, dsf)
  await pickCoastal(page)
  const heading = page.getByText("Palettes", { exact: true }).first()
  await page.evaluate(() => { const h = [...document.querySelectorAll("*")].find((e) => e.childElementCount === 0 && e.textContent === "Palettes"); window.scrollTo(0, h.getBoundingClientRect().top + scrollY - (innerHeight - 429 - 8)) })
  await page.waitForTimeout(300)
  const h = await rect(heading)
  const tiles = page.locator("[role=radiogroup] > *")
  const row4 = await rect(tiles.nth(7))
  const g0 = await rect(tiles.nth(0)), g1 = await rect(tiles.nth(1))
  const gridL = g0.x, gridR = g1.x + g1.w
  const w = CROP_W
  const x = Math.round((gridL + gridR) / 2 - w / 2)
  const hMax = Math.floor(ASPECT * w)
  const y = Math.floor(h.y) - 1
  const box = { x, y, w, h: hMax }
  check("site-style", box, dsf)
  // nothing (e.g. the sticky preview) may cover the region: hit-test its corners
  const clear = await page.evaluate((b) => { const g = document.querySelector("[role=radiogroup]").closest("section, div[class*=rounded]") ?? document.body
    const hdr = [...document.querySelectorAll("*")].find((e) => e.childElementCount === 0 && e.textContent === "Palettes")
    const pts = [[b.x + 30, b.y + 4], [b.x + b.w - 30, b.y + 4], [b.x + 30, b.y + b.h - 4], [b.x + b.w - 30, b.y + b.h - 4]]
    const top = document.elementFromPoint(hdr.getBoundingClientRect().x + 5, hdr.getBoundingClientRect().y + 8)
    return top === hdr && pts.every(([x, y]) => g.contains(document.elementFromPoint(x, y))) }, box)
  if (!clear) throw new Error("site-style crop region is covered")
  const needed = row4.y + row4.h - h.y
  const label = await rect(tiles.nth(4).locator(".truncate"))
  const hint = await rect(page.getByText(/^One click sets/))
  await shoot(page, "raw-site-style-crop.png", box)
  await shoot(page, "context-site-style-crop.png")
  report.frames["site-style-crop"] = { viewport: "390x844", dsf, region: round(box), native: `${box.w * dsf}x${box.h * dsf}`,
    contentHeadingToRow4Bottom: +needed.toFixed(1), row4BottomCut: +(row4.y + row4.h - (box.y + box.h)).toFixed(1),
    coastalChecked: await tiles.nth(4).locator("input").isChecked(),
    legibility: [legibility("palette name (Coastal)", label.fs, box.w), legibility("hint line", hint.fs, box.w), legibility("Palettes heading", h.fs, box.w)] }
  await page.close()
}

// ---- 3. add a section -----------------------------------------------------------------------------
const PATTERNS = "/pattern-harness.html?renderer=business-generic"
async function openDialog(page, narrow) {
  // Select the hero first, so the dialog reads "after the selected block" as in the current frame.
  await page.frameLocator("iframe").getByText("Fernhill Studio").click()
  await page.waitForTimeout(300)
  if (narrow) { await page.getByText("Blocks", { exact: true }).last().click(); await page.waitForTimeout(400) }
  await page.getByRole("button", { name: /Add a section/ }).first().click()
  await page.waitForTimeout(1500)
  await page.mouse.move(1, 1)
}
{
  // Literal plan composition: 1600x1065 viewport at DPR 1 (dialog over the dimmed editor). Kept as an alternative.
  const page = await open(PATTERNS, 1600, 1065, 1)
  await openDialog(page, false)
  await shoot(page, "alt-section-patterns-viewport.png")
  // Current-frame composition (dialog only): the dialog's top 1280x852 CSS px at DPR 1.25 = 1600x1065 native.
  await page.close()
  const dsf = 1.25
  const p2 = await open(PATTERNS, 1600, 1065, dsf)
  await openDialog(p2, false)
  const d = await rect(p2.locator("[role=dialog]"))
  const box = { x: d.x, y: d.y, w: d.w, h: 1065 / dsf }
  await shoot(p2, "raw-section-patterns.png", box)
  report.frames["section-patterns"] = { viewport: "1600x1065", dsf, region: round(box), native: `${Math.round(box.w * dsf)}x${Math.round(box.h * dsf)}`, fonts: await fonts(p2),
    description: await p2.locator("[role=dialog] p").first().textContent() }
  await p2.close()
}
// Phone crop of the dialog: superseded in step 2 (JIN-230) by c3-section-crop.mjs, which scrolls to card 4
// ("Headline over a photo") instead of card 1 and overwrites raw-section-patterns-crop.png with --pick 4.
{
  const dsf = 4
  const page = await open(PATTERNS, 390, 844, dsf)
  await openDialog(page, true)
  const dlg = page.locator("[role=dialog]")
  const title = await rect(dlg.locator("h2"))
  const name = dlg.getByText("Contact page header", { exact: true })
  const desc = dlg.getByText(/^A short, left-aligned header/)
  const w = CROP_W
  const hMax = Math.floor(ASPECT * w)
  const y = Math.floor(title.y) - 8
  // Scroll the card list so the first card's name + description end just inside the crop.
  await desc.evaluate((e, bottom) => {
    let sc = e.parentElement; while (sc && !(sc.scrollHeight > sc.clientHeight && /(auto|scroll)/.test(getComputedStyle(sc).overflowY))) sc = sc.parentElement
    sc.scrollTop += e.getBoundingClientRect().bottom - bottom
  }, y + hMax - 20)
  await page.waitForTimeout(300)
  const d = await rect(dlg)
  const box = { x: Math.round(d.x + d.w / 2 - w / 2), y, w, h: hMax }
  check("section-patterns", box, dsf)
  const chip = await rect(dlg.getByText("37", { exact: true }))
  const dsc = await rect(desc), nm = await rect(name)
  if (dsc.y + dsc.h > box.y + box.h) throw new Error("card description not inside crop")
  await shoot(page, "raw-section-patterns-crop.png", box)
  await shoot(page, "context-section-patterns-crop.png")
  report.frames["section-patterns-crop"] = { viewport: "390x844", dsf, region: round(box), native: `${box.w * dsf}x${box.h * dsf}`,
    legibility: [legibility("chip count / card description", Math.min(chip.fs, dsc.fs), box.w), legibility("card name", nm.fs, box.w), legibility("dialog title", title.fs, box.w)] }
  await page.close()
}

fs.writeFileSync(path.join(OUT, "capture-report.json"), JSON.stringify(report, null, 2))
console.log(JSON.stringify(report, null, 2))
await browser.close()
