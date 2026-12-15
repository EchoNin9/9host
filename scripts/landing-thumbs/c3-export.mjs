#!/usr/bin/env node
// JIN-191 (C3) step 1: WebP exports of the three product frames and their phone crops, from the raw
// captures written by c3-capture.mjs. Same approach as C2's export.mjs [m8]: per file, encode
// lossless and lossy q95..85 with sharp_yuv (sharp's smartSubsample); pick lossless if it fits the
// budget, otherwise the highest lossy quality within budget. Resizes are Lanczos-3 downscales only:
// the script refuses to enlarge (captured pixels >= exported pixels).
//
// Budgets (hard, 1 KB = 1000 bytes so the stricter reading): crop files <= 60 KB, 800w <= 40 KB, 1600w <= 90 KB.
// Usage: SHARP_MODULE=/tmp/jin190-tools/node_modules/sharp node scripts/landing-thumbs/c3-export.mjs --raw <dir> --out <dir>
import fs from "node:fs"
import path from "node:path"
import { createRequire } from "node:module"

const args = Object.fromEntries(process.argv.slice(2).reduce((a, v, i, all) => (v.startsWith("--") ? [...a, [v.slice(2), all[i + 1]]] : a), []))
const rawDir = path.resolve(args.raw), outDir = path.resolve(args.out)
fs.mkdirSync(outDir, { recursive: true })
const sharp = createRequire(import.meta.url)(process.env.SHARP_MODULE || "sharp")

const FRAMES = ["editor-blocks", "site-style", "section-patterns"]
const JOBS = FRAMES.flatMap((f) => [
  { file: `${f}-1600.webp`, src: `raw-${f}.png`, width: 1600, budget: 90_000 },
  { file: `${f}-800.webp`, src: `raw-${f}.png`, width: 800, budget: 40_000 },
  { file: `${f}-crop-1080.webp`, src: `raw-${f}-crop.png`, width: 1080, budget: 60_000 },
  { file: `${f}-crop-720.webp`, src: `raw-${f}-crop.png`, width: 720, budget: 60_000 },
])
const QUALITIES = [95, 94, 93, 92, 91, 90, 89, 88, 87, 86, 85]

async function psnr(ref, webp) {
  const dec = await sharp(webp).removeAlpha().raw().toBuffer()
  let se = 0
  for (let i = 0; i < ref.length; i++) { const d = ref[i] - dec[i]; se += d * d }
  const mse = se / ref.length
  return mse === 0 ? Infinity : +(10 * Math.log10((255 * 255) / mse)).toFixed(2)
}

const report = []
let failed = false
for (const j of JOBS) {
  const src = path.join(rawDir, j.src)
  const meta = await sharp(src).metadata()
  if (j.width > meta.width) throw new Error(`${j.file}: would enlarge ${meta.width} -> ${j.width}`)
  const height = Math.round((meta.height * j.width) / meta.width)
  const img = sharp(src).removeAlpha()
  const refPng = j.width === meta.width ? await img.png().toBuffer() : await img.resize(j.width, height, { kernel: "lanczos3" }).png().toBuffer()
  const ref = await sharp(refPng).raw().toBuffer()
  const candidates = []
  const lossless = await sharp(refPng).webp({ lossless: true, effort: 6 }).toBuffer()
  candidates.push({ mode: "lossless", bytes: lossless.length, psnr: Infinity, buf: lossless })
  for (const q of QUALITIES) {
    const buf = await sharp(refPng).webp({ quality: q, smartSubsample: true, effort: 6 }).toBuffer()
    candidates.push({ mode: `q${q}+sharp_yuv`, bytes: buf.length, psnr: await psnr(ref, buf), buf })
  }
  const fits = candidates.filter((c) => c.bytes <= j.budget)
  const pick = fits.find((c) => c.mode === "lossless") || fits[0]
  if (!pick) { failed = true; console.log(`${j.file}: nothing fits ${j.budget} B at q>=85 (smallest ${candidates.at(-1).bytes} B)`); continue }
  fs.writeFileSync(path.join(outDir, j.file), pick.buf)
  report.push({ file: j.file, source: j.src, sourcePx: `${meta.width}x${meta.height}`, px: `${j.width}x${height}`, budget: j.budget, picked: pick.mode, bytes: pick.bytes, psnr: pick.psnr === Infinity ? "lossless" : pick.psnr,
    candidates: candidates.map(({ buf, ...c }) => ({ ...c, psnr: c.psnr === Infinity ? "lossless" : c.psnr })) })
  console.log(`${j.file}: ${j.width}x${height} from ${meta.width}x${meta.height}, ${pick.mode}, ${pick.bytes} B / ${j.budget} B`)
}
fs.writeFileSync(path.join(outDir, "export-report.json"), JSON.stringify(report, null, 2))
if (failed) process.exit(1)
