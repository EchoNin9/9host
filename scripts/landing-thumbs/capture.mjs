#!/usr/bin/env node
// JIN-190 C2 Step A: shoot each template's sample page (the same document the template pickers
// show) at 1024x768 CSS px, deviceScaleFactor 2, as a 2048x1536 PNG master per template.
//
// Offline: the pinned template CSS and the capture fonts are served from local files through
// Playwright request routing; every other request is aborted and reported. Light colour scheme.
// The fonts are injected into the capture document only (look-alike open fonts, D2); nothing ships.
//
// Usage (see README.md):
//   node scripts/landing-thumbs/capture.mjs --css <dir> --fonts <dir> --out <dir>
// Env: PLAYWRIGHT_MODULE (path to playwright's index.mjs; default 'playwright').
import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { TEMPLATES as BASE_TEMPLATES, FONT_FACES, ALLOWED_SWAPS } from './config.mjs'

const args = Object.fromEntries(process.argv.slice(2).reduce((a, v, i, all) => (v.startsWith('--') ? [...a, [v.slice(2), all[i + 1]]] : a), []))
for (const k of ['css', 'fonts', 'out']) if (!args[k]) throw new Error(`missing --${k}`)
// --palettes stem=id,...: apply a pre-approved swap (config.mjs ALLOWED_SWAPS) instead of the default palette.
const swaps = Object.fromEntries((args.palettes || '').split(',').filter(Boolean).map((kv) => kv.split('=')))
for (const [stem, id] of Object.entries(swaps)) if (ALLOWED_SWAPS[stem] !== id) throw new Error(`palette swap ${stem}=${id} is not an allowed swap`)
const TEMPLATES = BASE_TEMPLATES.map((t) => ({ ...t, palette: swaps[t.stem] ?? t.palette }))
const cssDir = path.resolve(args.css), fontDir = path.resolve(args.fonts), outDir = path.resolve(args.out)
fs.mkdirSync(outDir, { recursive: true })

const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const frontend = path.join(repo, 'frontend')

// 1. Build each document with the real frontend code (templateSampleDocument + previewCss), via Vite's SSR loader.
const require = createRequire(path.join(frontend, 'package.json'))
const { createServer } = await import(pathToFileURL(require.resolve('vite')).href)
const vite = await createServer({ root: frontend, configFile: path.join(frontend, 'vite.config.ts'), logLevel: 'error', server: { middlewareMode: true, hmr: false }, appType: 'custom', optimizeDeps: { noDiscovery: true, entries: [] } })
const samples = await vite.ssrLoadModule('/src/components/template-samples/index.ts')
const styleForm = await vite.ssrLoadModule('/src/editor/style-form.ts')
const presets = await vite.ssrLoadModule('/src/editor/style-presets.ts')
const fontsMod = await vite.ssrLoadModule('/src/editor/fonts.ts')
await vite.close()

const CSS_ORIGIN = 'https://pinned-css.capture.invalid'
const FONT_ORIGIN = 'https://fonts.capture.invalid'
const fontFaceCss = FONT_FACES.map((f) => `@font-face{font-family:"${f.family}";src:url("${FONT_ORIGIN}/${encodeURIComponent(f.file)}");font-weight:${f.weight};font-style:${f.style};font-display:block}`).join('\n')

// Catalogue web fonts (the @font-face rules previewCss emits) load from the doc origin at
// EDITOR_FONT_BASE (/fonts/{version}/), served here from the repo's api/fonts/files, as the SPA does.
const CATALOGUE_FONT_DIR = path.join(repo, 'api/fonts/files')
const FONT_BASE = fontsMod.EDITOR_FONT_BASE

const docs = {}
for (const t of TEMPLATES) {
  const palette = presets.PALETTES.find((p) => p.id === t.palette)
  const pairing = presets.PAIRINGS.find((p) => p.id === t.pairing)
  if (!palette || !pairing) throw new Error(`unknown preset ${t.palette}/${t.pairing}`)
  if (palette.id === 'sunflower') throw new Error('sunflower is out of the landing set')
  // As new-site-flow.test.tsx: the palette's five colours plus the pairing's two catalogue font keys.
  t.style = { ...palette.colors, heading_font: pairing.heading_font, body_font: pairing.body_font }
  const cssFile = `${t.slug}.v${t.version}.css`
  if (!fs.existsSync(path.join(cssDir, cssFile))) throw new Error(`missing pinned stylesheet ${cssFile}`)
  const html = samples.templateSampleDocument({
    renderer: t.slug,
    cssHref: `${CSS_ORIGIN}/${cssFile}`,
    css: styleForm.previewCss(t.style, null, t.slug),
    siteName: t.siteName,
  })
  // Capture-only fonts go first in <head>, so the template CSS and previewCss cascade exactly as in the picker.
  docs[t.slug] = html.replace('<head>', `<head><meta name="color-scheme" content="light"><style id="capture-fonts">${fontFaceCss}</style>`)
  fs.writeFileSync(path.join(outDir, `${t.stem}.html`), docs[t.slug])
}

// 2. Capture.
const pw = await import(process.env.PLAYWRIGHT_MODULE || 'playwright')
// `system-ui` (first in most template body stacks) is a CSS generic, so an @font-face can't
// rename it; Chromium on Linux resolves it through fontconfig. A capture-only fontconfig file
// points the generic (and sans-serif) at Selawik, the Segoe UI look-alike [D2].
const fcFile = path.join(outDir, 'capture-fonts.conf')
fs.writeFileSync(fcFile, `<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig>
<include ignore_missing="yes">/etc/fonts/fonts.conf</include><dir>${fontDir}</dir>
${['system-ui', 'sans-serif', 'sans'].map((f) => `<alias binding="strong"><family>${f}</family><prefer><family>Selawik</family></prefer></alias>`).join('\n')}
</fontconfig>\n`)
const browser = await pw.chromium.launch({ env: { ...process.env, FONTCONFIG_FILE: fcFile } })
const report = { capturedAt: new Date().toISOString(), chromium: browser.version(), viewport: '1024x768', deviceScaleFactor: 2, templates: [], blocked: [] }

const mime = { '.ttf': 'font/ttf', '.otf': 'font/otf', '.woff2': 'font/woff2', '.css': 'text/css' }
for (const t of TEMPLATES) {
  const ctx = await browser.newContext({ viewport: { width: 1024, height: 768 }, deviceScaleFactor: 2, colorScheme: 'light', reducedMotion: 'reduce', offline: false })
  const served = []
  await ctx.route('**/*', (route) => {
    const u = new URL(route.request().url())
    if (u.origin === 'https://doc.capture.invalid' && u.pathname.startsWith(FONT_BASE)) {
      const name = decodeURIComponent(u.pathname.slice(FONT_BASE.length))
      const file = path.join(CATALOGUE_FONT_DIR, name)
      if (!file.startsWith(CATALOGUE_FONT_DIR + path.sep) || !fs.existsSync(file)) { report.blocked.push(u.href); return route.fulfill({ status: 404, body: '' }) }
      served.push(name)
      return route.fulfill({ status: 200, contentType: 'font/woff2', body: fs.readFileSync(file) })
    }
    if (u.origin === 'https://doc.capture.invalid') return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: docs[t.slug] })
    const dir = u.origin === CSS_ORIGIN ? cssDir : u.origin === FONT_ORIGIN ? fontDir : null
    if (dir) {
      const file = path.join(dir, decodeURIComponent(u.pathname.slice(1)))
      if (!file.startsWith(dir + path.sep) || !fs.existsSync(file)) return route.fulfill({ status: 404, body: '' })
      served.push(path.basename(file))
      return route.fulfill({ status: 200, contentType: mime[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file), headers: { 'access-control-allow-origin': '*' } })
    }
    report.blocked.push(u.href)
    return route.abort()
  })
  const page = await ctx.newPage()
  await page.emulateMedia({ colorScheme: 'light', reducedMotion: 'reduce' })
  await page.goto(`https://doc.capture.invalid/${t.stem}.html`, { waitUntil: 'load' })
  // Load every declared face (catalogue fonts use font-display:swap), then wait for layout to settle.
  await page.evaluate(async () => { await Promise.all([...document.fonts].map((f) => f.load().catch(() => null))); await document.fonts.ready })
  await page.waitForTimeout(200)

  // Fold: C1's measurement (JIN-189 shots.mjs), plus the header row.
  const fold = await page.evaluate(() => {
    const main = document.querySelector('main.main-content')
    const blocks = [...main.children], hero = blocks[0], sig = blocks[1]
    const h = sig.querySelector('h2'), items = [...(sig.querySelector('ul')?.children ?? [])]
    const top0 = items[0].getBoundingClientRect().top
    const row = items.filter((el) => Math.abs(el.getBoundingClientRect().top - top0) < 2)
    const heading = hero.querySelector('.b-hero__heading'), hs = getComputedStyle(heading)
    const title = document.querySelector('.site-title'), ts = getComputedStyle(title), nav = document.querySelector('.site-nav')
    const tr = title.getBoundingClientRect(), nr = nav.getBoundingClientRect()
    return {
      hero: heading.textContent,
      heroLines: Math.round(heading.getBoundingClientRect().height / parseFloat(hs.lineHeight)),
      block: sig.className,
      headingBottom: Math.round(h.getBoundingClientRect().bottom),
      firstRowItems: row.length,
      firstRowBottom: Math.round(Math.max(...row.map((el) => el.getBoundingClientRect().bottom))),
      siteTitle: title.textContent,
      siteTitleLines: Math.round(tr.height / (parseFloat(ts.lineHeight) || parseFloat(ts.fontSize) * 1.2)),
      titleBesideNav: nr.left >= tr.right - 1 && Math.abs((nr.top + nr.bottom) / 2 - (tr.top + tr.bottom) / 2) < tr.height,
      headerBottom: Math.round(document.querySelector('.site-header').getBoundingClientRect().bottom),
      // The template sheet is cross-origin (no crossorigin attr, as in the picker), so its rules can't be
      // read; a computed value only it sets proves it applied.
      templateCssApplied: getComputedStyle(document.querySelector('.site-header')).display !== 'block' || getComputedStyle(document.body).margin === '0px',
      brandPrimary: getComputedStyle(document.documentElement).getPropertyValue('--brand-primary').trim(),
      colorScheme: matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light',
    }
  })

  // Fonts actually used (CDP CSS.getPlatformFontsForNode).
  const cdp = await ctx.newCDPSession(page)
  await cdp.send('DOM.enable'); await cdp.send('CSS.enable')
  const { root } = await cdp.send('DOM.getDocument', { depth: -1 })
  const fonts = {}
  for (const [label, selector] of [['site title', '.site-title'], ['hero heading', '.b-hero__heading'], ['body text', '.b-hero__subheading'], ['section heading', 'main > section:nth-child(2) h2'], ['card/item text', 'main > section:nth-child(2) li p, main > section:nth-child(2) li time, main > section:nth-child(2) li span']]) {
    const { nodeId } = await cdp.send('DOM.querySelector', { nodeId: root.nodeId, selector })
    if (!nodeId) { fonts[label] = null; continue }
    const { fonts: pf } = await cdp.send('CSS.getPlatformFontsForNode', { nodeId })
    const { computedStyle } = await cdp.send('CSS.getComputedStyleForNode', { nodeId })
    const get = (n) => computedStyle.find((p) => p.name === n)?.value
    fonts[label] = { declared: get('font-family'), weight: get('font-weight'), size: get('font-size'), used: pf.map((f) => `${f.familyName}${f.isCustomFont ? ' (@font-face)' : ' (system)'} x${f.glyphCount}`) }
  }

  const master = path.join(outDir, `master-${t.stem}.png`)
  await page.screenshot({ path: master, clip: { x: 0, y: 0, width: 1024, height: 768 } })
  report.templates.push({ slug: t.slug, version: t.version, stem: t.stem, siteName: t.siteName, palette: t.palette, pairing: t.pairing, style: t.style, master: path.basename(master), served: [...new Set(served)], fold, fonts })
  console.log(`${t.stem} [${t.palette} + ${t.pairing}]: heading ${fonts['hero heading']?.used.join('/')} body ${fonts['body text']?.used.join('/')}; fold ${fold.headingBottom}/${fold.firstRowBottom} (${fold.firstRowItems} in row), title ${fold.siteTitleLines} line(s), beside nav ${fold.titleBesideNav}`)
  await ctx.close()
}
await browser.close()
fs.writeFileSync(path.join(outDir, 'capture-report.json'), JSON.stringify(report, null, 2))
if (report.blocked.length) console.log('blocked requests:', report.blocked)
