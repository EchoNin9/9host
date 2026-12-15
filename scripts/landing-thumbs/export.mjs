#!/usr/bin/env node
// JIN-190 C2 Step A [m4]: WebP exports from the 2048x1536 masters.
// Per image it encodes lossless and lossy q70..75 with sharp_yuv (sharp's smartSubsample), then
// picks: lossless if it fits the budget (no chroma subsampling, so small coloured text stays
// crisp); otherwise the highest lossy quality within budget. Every candidate's size and PSNR
// against the resized reference is written to export-report.json.
//
// Usage: node scripts/landing-thumbs/export.mjs --masters <dir> --out <dir>
// Env: SHARP_MODULE (path to sharp's package dir; default 'sharp').
import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'
import { TEMPLATES, EXPORTS } from './config.mjs'

const args = Object.fromEntries(process.argv.slice(2).reduce((a, v, i, all) => (v.startsWith('--') ? [...a, [v.slice(2), all[i + 1]]] : a), []))
const mastersDir = path.resolve(args.masters), outDir = path.resolve(args.out)
fs.mkdirSync(outDir, { recursive: true })
const sharp = createRequire(import.meta.url)(process.env.SHARP_MODULE || 'sharp')

const QUALITIES = [75, 74, 73, 72, 71, 70]
async function psnr(ref, webp, width, height) {
  const dec = await sharp(webp).removeAlpha().raw().toBuffer()
  let se = 0
  for (let i = 0; i < ref.length; i++) { const d = ref[i] - dec[i]; se += d * d }
  const mse = se / ref.length
  return mse === 0 ? Infinity : +(10 * Math.log10((255 * 255) / mse)).toFixed(2)
}

const report = []
for (const t of TEMPLATES) {
  const master = path.join(mastersDir, `master-${t.stem}.png`)
  for (const e of EXPORTS) {
    if (e.stems !== 'all' && !e.stems.includes(t.stem)) continue
    const height = Math.round((e.width * 3) / 4)
    const resized = sharp(master).resize(e.width, height, { kernel: 'lanczos3' }).removeAlpha()
    const refPng = await resized.clone().png().toBuffer()
    const ref = await sharp(refPng).raw().toBuffer()
    const candidates = []
    const lossless = await sharp(refPng).webp({ lossless: true, effort: 6 }).toBuffer()
    candidates.push({ mode: 'lossless', bytes: lossless.length, psnr: Infinity, buf: lossless })
    for (const q of QUALITIES) {
      const buf = await sharp(refPng).webp({ quality: q, smartSubsample: true, effort: 6 }).toBuffer()
      candidates.push({ mode: `q${q}+sharp_yuv`, bytes: buf.length, psnr: await psnr(ref, buf, e.width, height), buf })
    }
    const fits = candidates.filter((c) => c.bytes <= e.budget)
    const pick = fits.find((c) => c.mode === 'lossless') || fits[0] || candidates[candidates.length - 1]
    const file = `template-${t.stem}-${e.width}.webp`
    fs.writeFileSync(path.join(outDir, file), pick.buf)
    report.push({ file, width: e.width, height, budget: e.budget, picked: pick.mode, bytes: pick.bytes, withinBudget: pick.bytes <= e.budget, candidates: candidates.map(({ buf, ...c }) => ({ ...c, psnr: c.psnr === Infinity ? 'lossless' : c.psnr })) })
    console.log(`${file}: ${pick.mode} ${(pick.bytes / 1024).toFixed(1)} KB / ${e.budget / 1024} KB ${pick.bytes <= e.budget ? 'ok' : 'OVER'}`)
  }
}
fs.writeFileSync(path.join(outDir, 'export-report.json'), JSON.stringify(report, null, 2))
