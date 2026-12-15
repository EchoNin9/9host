#!/usr/bin/env node
// Pixel diff of the 1440 fine screenshots between two runs, threshold 0 (any differing pixel,
// or a different image size, is a diff).
//
//   node pixel-diff.mjs --before <run-dir> --after <run-dir> --out <dir> [--viewport 1440] [--viewport-only]
//
// Compares <screen>@1440-full.png (and <screen>@1440.png with --viewport-only instead). Writes
// <out>/pixel-diff.json and, for each differing screen, <out>/<screen>.diff.png (differing pixels
// in red over a faded "before"). Exit 1 when anything differs. Decoding happens in Chromium, so
// no PNG library is needed.
import fs from "node:fs"
import path from "node:path"
import { loadPlaywright } from "./lib.mjs"

const args = process.argv.slice(2)
const opt = (k, d) => { const i = args.indexOf(`--${k}`); return i >= 0 ? args[i + 1] : d }
const BEFORE = opt("before") && path.resolve(opt("before"))
const AFTER = opt("after") && path.resolve(opt("after"))
const OUT = path.resolve(opt("out", "pixel-diff"))
const VP = opt("viewport", "1440")
const suffix = `@${VP}${args.includes("--viewport-only") ? "" : "-full"}.png`
if (!BEFORE || !AFTER) { console.error("usage: node pixel-diff.mjs --before <run-dir> --after <run-dir> --out <dir> [--viewport 1440] [--viewport-only]"); process.exit(2) }

const list = (d) => fs.readdirSync(path.join(d, "png")).filter((f) => f.endsWith(suffix))
const names = [...new Set([...list(BEFORE), ...list(AFTER)])].sort()
const { chromium } = await loadPlaywright()
const browser = await chromium.launch({ args: ["--no-sandbox"] })
const page = await browser.newPage()
await page.setContent("<!doctype html><body></body>")
fs.mkdirSync(OUT, { recursive: true })
const report = []
for (const f of names) {
  const screen = f.slice(0, -suffix.length)
  const a = path.join(BEFORE, "png", f), b = path.join(AFTER, "png", f)
  if (!fs.existsSync(a) || !fs.existsSync(b)) { report.push({ screen, missing: !fs.existsSync(a) ? "before" : "after" }); continue }
  const r = await page.evaluate(async ([A, B]) => {
    const load = (b64) => new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = rej; i.src = "data:image/png;base64," + b64 })
    const [ia, ib] = await Promise.all([load(A), load(B)])
    const px = (img) => { const c = document.createElement("canvas"); c.width = img.width; c.height = img.height; const x = c.getContext("2d", { willReadFrequently: true }); x.drawImage(img, 0, 0); return x.getImageData(0, 0, c.width, c.height) }
    const da = px(ia), db = px(ib)
    const w = Math.max(da.width, db.width), h = Math.max(da.height, db.height)
    const out = new ImageData(w, h)
    let diff = 0, minY = Infinity, maxY = -1
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      const o = (y * w + x) * 4
      const inA = x < da.width && y < da.height, inB = x < db.width && y < db.height
      const ia4 = (y * da.width + x) * 4, ib4 = (y * db.width + x) * 4
      const same = inA && inB && da.data[ia4] === db.data[ib4] && da.data[ia4 + 1] === db.data[ib4 + 1] && da.data[ia4 + 2] === db.data[ib4 + 2] && da.data[ia4 + 3] === db.data[ib4 + 3]
      if (same) { const g = 255 - (255 - (da.data[ia4] + da.data[ia4 + 1] + da.data[ia4 + 2]) / 3) * 0.25; out.data[o] = out.data[o + 1] = out.data[o + 2] = g; out.data[o + 3] = 255 }
      else { diff++; minY = Math.min(minY, y); maxY = Math.max(maxY, y); out.data[o] = 230; out.data[o + 1] = 0; out.data[o + 2] = 0; out.data[o + 3] = 255 }
    }
    let png = null
    if (diff) { const c = document.createElement("canvas"); c.width = w; c.height = h; c.getContext("2d").putImageData(out, 0, 0); png = c.toDataURL("image/png").split(",")[1] }
    return { sizeBefore: `${da.width}x${da.height}`, sizeAfter: `${db.width}x${db.height}`, diffPixels: diff, rows: diff ? [minY, maxY] : null, png }
  }, [fs.readFileSync(a).toString("base64"), fs.readFileSync(b).toString("base64")])
  if (r.png) fs.writeFileSync(path.join(OUT, `${screen}.diff.png`), Buffer.from(r.png, "base64"))
  delete r.png
  report.push({ screen, ...r })
  console.log(screen.padEnd(36), r.diffPixels ? `DIFF ${r.diffPixels} px (rows ${r.rows.join("–")}) ${r.sizeBefore} → ${r.sizeAfter}` : "identical")
}
await browser.close()
fs.writeFileSync(path.join(OUT, "pixel-diff.json"), JSON.stringify(report, null, 1))
const bad = report.filter((r) => r.missing || r.diffPixels)
console.log(`${report.length} compared, ${bad.length} differ or are missing (threshold 0)`)
process.exit(bad.length ? 1 : 0)
