#!/usr/bin/env node
// JIN-190 C2 Step A [M4]: contact sheet + distinctness table.
// - contact-sheet.png: the new 560 exports drawn at 260 and 420 CSS px, each row beside today's
//   landing/img/template-*.webp at the same size.
// - contact-sheet-labels.png: the same, with the landing's .showcase-label pill drawn over the
//   bottom-left of every thumbnail (left/bottom 12px, 13px/600 text), i.e. the area it covers.
// - distinctness.json: every template pair's 32x32 colour signature distance, computed in the
//   browser exactly as taste-skill consistency.mjs photo-repeat does (canvas 32x32 over #808080,
//   imageSmoothingQuality high; a cell differs when its max channel diff > 40; mean = sum/1024).
//
// Usage: node scripts/landing-thumbs/contact-sheet.mjs --new <exports dir> --old <dir of today's webp> --out <dir>
// Env: PLAYWRIGHT_MODULE.
import fs from 'node:fs'
import path from 'node:path'
import { TEMPLATES } from './config.mjs'

const args = Object.fromEntries(process.argv.slice(2).reduce((a, v, i, all) => (v.startsWith('--') ? [...a, [v.slice(2), all[i + 1]]] : a), []))
const newDir = path.resolve(args.new), oldDir = path.resolve(args.old), outDir = path.resolve(args.out)
fs.mkdirSync(outDir, { recursive: true })
const LABELS = { 'personal-tech': 'Personal &amp; Tech', resume: 'Résumé', musician: 'Musician &amp; Band', services: 'Professional Services', business: 'Business' }
const dataUrl = (f) => `data:image/webp;base64,${fs.readFileSync(f).toString('base64')}`
const sets = {
  new: TEMPLATES.map((t) => ({ stem: t.stem, src: dataUrl(path.join(newDir, `template-${t.stem}-560.webp`)) })),
  old: TEMPLATES.map((t) => ({ stem: t.stem, src: dataUrl(path.join(oldDir, `template-${t.stem}.webp`)) })),
}

const page = (labels) => `<!DOCTYPE html><html><head><meta charset="utf-8"><style>
body{margin:0;padding:32px;background:#e9eaee;font:14px/1.4 system-ui,sans-serif;color:#16171a}
h1{font-size:22px;margin:0 0 4px} p.note{margin:0 0 24px;color:#4a4d55}
h2{font-size:17px;margin:28px 0 10px} .row{display:flex;gap:16px;align-items:flex-start;margin-bottom:14px}
.tag{width:110px;flex:none;font-weight:600;padding-top:6px} .card{position:relative;flex:none;border-radius:10px;overflow:hidden;box-shadow:0 1px 2px rgb(0 0 0/.15),0 4px 14px rgb(0 0 0/.08);background:#fff}
.card img{display:block;width:100%;aspect-ratio:4/3;object-fit:cover}
.cap{font-size:12px;color:#4a4d55;margin-top:4px}
.showcase-label{position:absolute;left:12px;bottom:12px;padding:6px 12px;border-radius:999px;background:rgb(12 12 14/78%);color:#fff;font-size:13px;font-weight:600;line-height:1.2}
</style></head><body>
<h1>JIN-190 C2 contact sheet${labels ? ': label area covered' : ''}</h1>
<p class="note">New: C2 captures (template-*-560.webp, cleaned samples, pinned CSS, 1024×768 @2x). Today: landing/img/template-*.webp on origin/develop.${labels ? ' The landing’s .showcase-label pill is drawn bottom-left as on echo9.net.' : ''}</p>
${[260, 420].map((w) => `<h2>Drawn at ${w} px</h2>${['new', 'old'].map((k) => `<div class="row"><div class="tag">${k === 'new' ? 'New (C2)' : 'Today'}</div>${sets[k].map((s) => `<div><div class="card" style="width:${w}px"><img src="${s.src}" alt="">${labels ? `<span class="showcase-label">${LABELS[s.stem]}</span>` : ''}</div><div class="cap">${s.stem}</div></div>`).join('')}</div>`).join('')}`).join('')}
</body></html>`

const pw = await import(process.env.PLAYWRIGHT_MODULE || 'playwright')
const browser = await pw.chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 2400, height: 900 }, deviceScaleFactor: 1 })
const p = await ctx.newPage()
for (const [name, labels] of [['contact-sheet.png', false], ['contact-sheet-labels.png', true]]) {
  await p.setContent(page(labels), { waitUntil: 'load' })
  await p.evaluate(() => Promise.all([...document.images].map((i) => i.decode())))
  const w = await p.evaluate(() => Math.ceil(Math.max(...[...document.querySelectorAll('.row')].map((r) => r.scrollWidth))) + 64)
  await p.setViewportSize({ width: w, height: 900 })
  await p.screenshot({ path: path.join(outDir, name), fullPage: true })
}

// Distinctness: photo-repeat signature, pairwise within each set.
const result = await p.evaluate(async (sets) => {
  const sig = async (src) => {
    const i = new Image(); i.src = src; await i.decode()
    const c = document.createElement('canvas'); c.width = 32; c.height = 32
    const x = c.getContext('2d', { willReadFrequently: true }); x.imageSmoothingQuality = 'high'
    x.fillStyle = '#808080'; x.fillRect(0, 0, 32, 32); x.drawImage(i, 0, 0, 32, 32)
    return x.getImageData(0, 0, 32, 32).data
  }
  const cmp = (a, b) => {
    let strong = 0, sum = 0
    for (let k = 0; k < 1024; k++) { const d = Math.max(Math.abs(a[k * 4] - b[k * 4]), Math.abs(a[k * 4 + 1] - b[k * 4 + 1]), Math.abs(a[k * 4 + 2] - b[k * 4 + 2])); sum += d; if (d > 40) strong++ }
    return { cells: strong, mean: +(sum / 1024).toFixed(1), samePerChecker: strong <= 6 && sum / 1024 <= 8 }
  }
  const out = {}
  for (const k of Object.keys(sets)) {
    const sigs = await Promise.all(sets[k].map((s) => sig(s.src)))
    out[k] = []
    for (let a = 0; a < sigs.length; a++) for (let b = a + 1; b < sigs.length; b++) out[k].push({ a: sets[k][a].stem, b: sets[k][b].stem, ...cmp(sigs[a], sigs[b]) })
  }
  return out
}, sets)
await browser.close()
fs.writeFileSync(path.join(outDir, 'distinctness.json'), JSON.stringify(result, null, 2))
console.log('pair'.padEnd(26), 'new cells/mean'.padEnd(16), 'today cells/mean')
for (let i = 0; i < result.new.length; i++) {
  const n = result.new[i], o = result.old[i]
  console.log(`${n.a}↔${n.b}`.padEnd(26), `${n.cells}/${n.mean}`.padEnd(16), `${o.cells}/${o.mean}`)
}
