// JIN-191 (C3) step 2: redo of the phone crop of the "Add a section" dialog (replaces the
// section-patterns-crop block of c3-capture.mjs, whose slice was mostly the empty top of card 1's preview).
// Same rules as step 1: 390x844 viewport, DPR 4, region 358 CSS px wide, height <= 1.2 x width, "All sections"
// chip active, dialog title + search + chip row at the top of the region. The card list is scrolled so one
// card's name + description end just inside the bottom edge, leaving the lower part of its preview above them.
// One candidate per card (2, 3, 4); --pick N copies that candidate to raw-section-patterns-crop.png.
// Usage (dev server of frontend/ with the local harnesses, see c3-capture.mjs):
//   CHROME_PATH=... node scripts/landing-thumbs/c3-section-crop.mjs --base http://127.0.0.1:5291 --out jin191-deliverables/raw [--pick 2]
import fs from "node:fs"
import path from "node:path"

const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i > 0 ? process.argv[i + 1] : d }
const BASE = arg("base", "http://127.0.0.1:5291")
const OUT = arg("out", "jin191-deliverables/raw")
const PICK = arg("pick", null)
fs.mkdirSync(OUT, { recursive: true })
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "/tmp/jin179-pw/node_modules/playwright/index.mjs")
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined })
const CROP_W = 358, ASPECT = 1.2, DSF = 4
const CARDS = [
  { n: 2, name: "Headline beside a photo" },
  { n: 3, name: "Headline on brand colour" },
  { n: 4, name: "Headline over a photo" },
]
const rect = (loc) => loc.evaluate((e) => { const r = e.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height, fs: parseFloat(getComputedStyle(e).fontSize) } })
const round = (b) => ({ x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.w), h: Math.round(b.h) })

const report = { frontend: "develop db53a4c", viewport: "390x844", dsf: DSF, candidates: [] }
for (const card of CARDS) {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: DSF, colorScheme: "light", reducedMotion: "reduce" })
  page.on("pageerror", (e) => { throw new Error(`pageerror: ${e.message}`) })
  await page.goto(BASE + "/pattern-harness.html?renderer=business-generic")
  await page.waitForLoadState("networkidle")
  await page.evaluate(() => document.fonts.ready)
  await page.waitForTimeout(800)
  await page.frameLocator("iframe").getByText("Fernhill Studio").click()
  await page.waitForTimeout(300)
  await page.getByText("Blocks", { exact: true }).last().click()
  await page.waitForTimeout(400)
  await page.getByRole("button", { name: /Add a section/ }).first().click()
  await page.waitForTimeout(1500)
  await page.mouse.move(1, 1)
  const dlg = page.locator("[role=dialog]")
  const allChip = dlg.getByRole("button", { name: /All sections/ }).or(dlg.getByRole("tab", { name: /All sections/ })).or(dlg.getByRole("radio", { name: /All sections/ })).first()
  const chipState = await allChip.evaluate((e) => e.getAttribute("aria-pressed") ?? e.getAttribute("aria-selected") ?? e.getAttribute("aria-checked") ?? String(e.checked))
  const title = await rect(dlg.locator("h2"))
  const name = dlg.getByText(card.name, { exact: true })
  const desc = name.locator("xpath=following-sibling::*[1]")
  const y = Math.floor(title.y) - 8
  const h = Math.floor(ASPECT * CROP_W)
  await desc.evaluate((e, bottom) => {
    let sc = e.parentElement; while (sc && !(sc.scrollHeight > sc.clientHeight && /(auto|scroll)/.test(getComputedStyle(sc).overflowY))) sc = sc.parentElement
    sc.scrollTop += e.getBoundingClientRect().bottom - bottom
  }, y + h - 20)
  await page.waitForTimeout(400)
  const d = await rect(dlg)
  const box = { x: Math.round(d.x + d.w / 2 - CROP_W / 2), y, w: CROP_W, h }
  if (box.w * DSF < 1080) throw new Error("native too small")
  if (box.h > ASPECT * box.w) throw new Error("too tall")
  const nm = await rect(name), ds = await rect(desc)
  if (ds.y + ds.h > box.y + box.h) throw new Error(`card ${card.n}: description not inside crop`)
  // The card list's visible top (under the sticky chip row) and how much of this card's preview shows.
  const listTop = await page.evaluate(() => { const c = [...document.querySelectorAll("[role=dialog] *")].find((e) => e.scrollHeight > e.clientHeight + 4 && /(auto|scroll)/.test(getComputedStyle(e).overflowY)); return c.getBoundingClientRect().top })
  const previewShown = +(nm.y - Math.max(listTop, box.y)).toFixed(1)
  const file = `cand-section-patterns-crop-card${card.n}.png`
  await page.screenshot({ path: path.join(OUT, file), clip: { x: box.x, y: box.y, width: box.w, height: box.h }, animations: "disabled", caret: "hide" })
  await page.screenshot({ path: path.join(OUT, `context-section-patterns-crop-card${card.n}.png`), animations: "disabled", caret: "hide" })
  report.candidates.push({ card: card.n, name: card.name, description: (await desc.textContent()).trim(), file, region: round(box), native: `${box.w * DSF}x${box.h * DSF}`,
    allSectionsChip: chipState, listTopCss: +listTop.toFixed(1), previewSliceCss: previewShown, smallestLabelPx: Math.min(ds.fs, nm.fs) })
  console.log(card.n, card.name, round(box), "preview slice", previewShown, "chip", chipState)
  await page.close()
}
if (PICK) {
  const c = report.candidates.find((x) => String(x.card) === String(PICK))
  fs.copyFileSync(path.join(OUT, c.file), path.join(OUT, "raw-section-patterns-crop.png"))
  report.picked = c.card
}
fs.writeFileSync(path.join(OUT, "section-crop-report.json"), JSON.stringify(report, null, 2))
await browser.close()
