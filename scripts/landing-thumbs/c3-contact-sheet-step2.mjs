#!/usr/bin/env node
// JIN-191 (C3) step 2 contact sheets, composed with sharp (labels are SVG text).
//   contact-sheet-section-crop.png  step 1's section crop (card 1) and the three step-2 candidates (cards 2, 3, 4),
//                                   each drawn at 358 CSS px x DPR 2 (716 px) from the raw DPR-4 capture; the pick is marked.
//   contact-sheet-sections.png      the six landing sections (index + features x 3 images) from c3-verify.mjs shots:
//                                   390 x DPR 3 light and dark (drawn at DPR 1.5), then 1440 x DPR 2 light and dark (drawn at DPR 1).
// Usage: SHARP_MODULE=/tmp/jin190-tools/node_modules/sharp node scripts/landing-thumbs/c3-contact-sheet-step2.mjs \
//          --raw jin191-deliverables/raw --shots <c3-verify out>/shots-after --pick 4 --out jin191-deliverables/contact
import fs from "node:fs"
import path from "node:path"
import { createRequire } from "node:module"

const args = Object.fromEntries(process.argv.slice(2).reduce((a, v, i, all) => (v.startsWith("--") ? [...a, [v.slice(2), all[i + 1]]] : a), []))
const sharp = createRequire(import.meta.url)(process.env.SHARP_MODULE || "sharp")
const RAW = path.resolve(args.raw), SHOTS = path.resolve(args.shots), OUT = path.resolve(args.out), PICK = args.pick
fs.mkdirSync(OUT, { recursive: true })
const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;")
const text = (w, h, lines, size = 22, weight = 600) => Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}">${lines.map((l, i) => `<text x="0" y="${size + i * (size + 6)}" font-family="DejaVu Sans, sans-serif" font-size="${size}" font-weight="${i ? 400 : weight}" fill="#111">${esc(l)}</text>`).join("")}</svg>`)

async function sheet(file, title, rows, gap = 24) {
  // rows: [{ label, items: [{ buf, caption }] }]
  const pad = 32, capH = 64, labelH = 40
  let y = pad + 60, W = 1700 + 2 * pad
  const comps = [{ input: text(1700, 50, [title], 30), left: pad, top: pad }]
  for (const r of rows) {
    comps.push({ input: text(1700, labelH, [r.label], 24), left: pad, top: y }); y += labelH
    let x = pad, rowH = 0
    for (const it of r.items) {
      const m = await sharp(it.buf).metadata()
      if (it.mark) comps.push({ input: { create: { width: m.width + 12, height: m.height + 12, channels: 3, background: "#0a7d55" } }, left: x - 6, top: y - 6 })
      comps.push({ input: it.buf, left: x, top: y })
      comps.push({ input: text(Math.max(m.width, 200), capH, it.caption, 18), left: x, top: y + m.height + 10 })
      x += m.width + gap; rowH = Math.max(rowH, m.height + capH + 16)
    }
    W = Math.max(W, x + pad); y += rowH + gap
  }
  await sharp({ create: { width: W, height: y + pad, channels: 3, background: "#f2f2f0" } }).composite(comps).png().toFile(path.join(OUT, file))
  console.log("wrote", path.join(OUT, file))
}

const crop = async (f, w) => sharp(path.join(RAW, f)).resize(w, null, { kernel: "lanczos3" }).png().toBuffer()
const rep = JSON.parse(fs.readFileSync(path.join(RAW, "section-crop-report.json"), "utf8"))
const cands = [{ buf: await crop("step1-raw-section-patterns-crop.png", 716), caption: ["step 1 (card 1, Contact page header)", "region (16, 13, 358, 429) — rejected: empty preview top"] }]
for (const c of rep.candidates) cands.push({ buf: await crop(c.file, 716), mark: String(c.card) === String(PICK),
  caption: [`card ${c.card}: ${c.name}${String(c.card) === String(PICK) ? "  ← PICKED" : ""}`, `region (${c.region.x}, ${c.region.y}, ${c.region.w}, ${c.region.h}), preview slice ${c.previewSliceCss} CSS px`] })
await sheet("contact-sheet-section-crop.png", "JIN-191 C3 step 2: section-patterns phone crop candidates (390 viewport, DPR 4 capture, drawn at 358 CSS px x DPR 2)", [{ label: "Add a section dialog, All sections chip active", items: cands }])

const FAM = ["editor-blocks", "site-style", "section-patterns"]
const shot = async (pg, fam, spec, w) => { const f = path.join(SHOTS, `${pg}-${fam}-${spec}.png`); return fs.existsSync(f) ? { buf: await sharp(f).resize(w, null, { kernel: "lanczos3" }).png().toBuffer(), caption: [`${pg}.html ${fam}`, spec] } : null }
const rows = []
for (const spec of ["390x3-light", "390x3-dark"]) rows.push({ label: `390 x DPR 3 (${spec.split("-")[1]}), drawn at DPR 1.5`, items: (await Promise.all(["index", "features"].flatMap((pg) => FAM.map((f) => shot(pg, f, spec, 585))))).filter(Boolean) })
for (const pg of ["index", "features"]) for (const spec of ["1440x2-light", "1440x2-dark"]) rows.push({ label: `${pg}.html 1440 x DPR 2 (${spec.split("-")[1]}), drawn at DPR 0.5`, items: (await Promise.all(FAM.map((f) => shot(pg, f, spec, 1440)))).filter(Boolean) })
await sheet("contact-sheet-sections.png", "JIN-191 C3 step 2: the three product-frame sections on both landing pages, <picture> markup, enforced landing CSP", rows)
