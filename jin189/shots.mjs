// JIN-189 C1 evidence: fold numbers + screenshots of both template pickers at 1440 and 390.
// Local `vite preview` built with VITE_API_URL=https://api.mock.test; API + Cognito mocked, template
// CSS = the real prod published CSS (GET /api/templates/{slug}/css?version=N, downloaded read-only).
// Usage: node shots.mjs <cssDir> <outDir>
import { chromium } from '/tmp/jin179-pw/node_modules/playwright/index.mjs'
import fs from 'node:fs'

const [cssDir, outDir] = process.argv.slice(2)
fs.mkdirSync(outDir, { recursive: true })
const BASE = 'http://localhost:4189'
const CLIENT = '3irqkpenutbh82giap472t876p'
const USER = 'shot-user'
const b64 = (o) => Buffer.from(JSON.stringify(o)).toString('base64url')
const now = Math.floor(Date.now() / 1000)
const jwt = (extra) =>
  `${b64({ alg: 'RS256', kid: 'mock' })}.${b64({ sub: 'u-123', username: USER, exp: now + 86400, iat: now, auth_time: now, token_use: 'access', client_id: CLIENT, ...extra })}.c2ln`
const iso = '2026-12-01T10:00:00Z'
const T = [
  ['musician-band', 'Musician / Band', 'Band/artist site: bio, discography, tour dates, media', 'FREE', 5],
  ['personal-resume', 'Personal Resume', 'Resume/CV: experience, skills, contact', 'FREE', 6],
  ['personal-tech', 'Personal Tech', 'Developer/tech portfolio: projects, blog, links', 'FREE', 5],
  ['professional-services', 'Professional Services', 'Consultant/agency: services, case studies, contact', 'PRO', 5],
  ['business-generic', 'Business Generic', 'Generic business: about, services, team, contact', 'BUSINESS', 5],
].map(([slug, name, description, tier_required, published_version]) => ({ slug, name, description, tier_required, base_renderer: slug, published_version }))
const SITES = [{ id: 's1', name: 'Northwind Studio', slug: 'northwind', status: 'draft', template_id: 'personal-tech', base_renderer: 'personal-tech', editor: 'blocks', created_at: iso, updated_at: iso }]
const features = Object.fromEntries(['advanced_analytics', 'custom_domains', 'custom_css', 'sso', 'api_access', 'white_label', 'priority_support', 'team_members', 'site_users'].map((k) => [k, true]))
const API = {
  'GET /api/tenants': { tenants: [{ slug: 't60-check', name: 'T60 check', role: 'admin' }] },
  'GET /api/tenant': { tenant_slug: 't60-check', name: 'T60 check', tier: 'VIP', owner_sub: 'u-123', resolved_features: features, created_at: iso, updated_at: iso },
  'GET /api/tenant/sites': { sites: SITES },
  'GET /api/tenant/sites/s1': { site: SITES[0] },
  'GET /api/templates': { templates: T },
  'GET /api/tenant/domains': { domains: [] },
  'GET /api/validate-slug': { available: true, slug: 'low-tide' },
}
const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*' }
const unmatched = new Set()
const cssRequests = []

const browser = await chromium.launch()
async function newCtx(viewport) {
  const ctx = await browser.newContext({ viewport, deviceScaleFactor: 1 })
  await ctx.route('https://api.mock.test/**', (route) => {
    const r = route.request(), u = new URL(r.url()), key = `${r.method()} ${u.pathname}`
    if (r.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    const m = /^GET \/api\/templates\/([^/]+)\/css$/.exec(key)
    if (m) {
      cssRequests.push(u.pathname + u.search)
      return route.fulfill({ status: 200, headers: { ...cors, 'content-type': 'text/css' }, body: fs.readFileSync(`${cssDir}/${m[1]}.css`, 'utf8') })
    }
    if (key in API) return route.fulfill({ status: 200, headers: { ...cors, 'content-type': 'application/json' }, body: JSON.stringify(API[key]) })
    unmatched.add(key)
    return route.fulfill({ status: 404, headers: { ...cors, 'content-type': 'application/json' }, body: '{"error":"mock"}' })
  })
  await ctx.route(/cognito-idp\..*amazonaws\.com/, (route) => {
    const target = route.request().headers()['x-amz-target'] || ''
    if (target.endsWith('GetUser'))
      return route.fulfill({ status: 200, headers: { ...cors, 'content-type': 'application/x-amz-json-1.1' }, body: JSON.stringify({ Username: USER, UserAttributes: [{ Name: 'email', Value: 'owner@example.com' }, { Name: 'sub', Value: 'u-123' }] }) })
    unmatched.add('cognito ' + target)
    return route.fulfill({ status: 400, headers: cors, body: '{}' })
  })
  await ctx.route((url) => !/^(http:\/\/localhost:4189|https:\/\/api\.mock\.test)/.test(url.href) && !/cognito-idp/.test(url.href) && !url.href.startsWith('data:') && !url.href.startsWith('about:'), (route) => {
    unmatched.add('external ' + route.request().url()); return route.abort()
  })
  await ctx.addInitScript(([CLIENT, USER, acc, id]) => {
    localStorage.setItem('9host-theme', 'light')
    const p = `CognitoIdentityServiceProvider.${CLIENT}`
    localStorage.setItem(`${p}.LastAuthUser`, USER)
    localStorage.setItem(`${p}.${USER}.accessToken`, acc)
    localStorage.setItem(`${p}.${USER}.idToken`, id)
    localStorage.setItem(`${p}.${USER}.clockDrift`, '0')
  }, [CLIENT, USER, jwt({}), jwt({ token_use: 'id', email: 'owner@example.com', aud: CLIENT })])
  return ctx
}

async function loadAllFrames(page) {
  const n = await page.locator('iframe').count()
  for (let i = 0; i < n; i++) {
    const el = page.locator('iframe').nth(i)
    await el.scrollIntoViewIfNeeded()
    const t0 = Date.now()
    const frame = await (await el.elementHandle()).contentFrame()
    await frame.waitForFunction(() => !!document.querySelector('main') && [...document.styleSheets].some((s) => s.href), null, { timeout: 10000 })
    console.log('  frame', i, 'loaded in', Date.now() - t0, 'ms')
  }
  await page.waitForTimeout(300)
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.waitForTimeout(400)
  return n
}

// Fold: inside each sample's own 1024x768 viewport.
// Off-screen sandboxed iframes aren't painted into a fullPage capture, so: per-card shots in the
// normal viewport, then a full-page shot with the viewport grown to the page height (width unchanged).
async function capture(page, name, viewport) {
  const cards = page.locator('iframe')
  const n = await cards.count()
  for (let i = 0; i < n; i++) {
    const card = cards.nth(i).locator('xpath=ancestor::*[self::article or self::label or self::li][1]')
    await card.scrollIntoViewIfNeeded()
    await page.waitForTimeout(250)
    await card.screenshot({ path: `${outDir}/${name}-card${i + 1}.png` })
  }
  const h = await page.evaluate(() => document.documentElement.scrollHeight)
  await page.setViewportSize({ width: viewport.width, height: h })
  await page.waitForTimeout(500)
  await page.screenshot({ path: `${outDir}/${name}.png` })
  await page.setViewportSize(viewport)
}

async function fold(page) {
  const rows = []
  for (const f of page.frames()) {
    if (f === page.mainFrame()) continue
    const r = await f.evaluate(() => {
      const main = document.querySelector('main.main-content')
      if (!main) return null
      const blocks = [...main.children]
      const hero = blocks[0], sig = blocks[1]
      const h = sig.querySelector('h2')
      const items = [...(sig.querySelector('ul')?.children ?? [])]
      const top0 = items[0].getBoundingClientRect().top
      const row = items.filter((el) => Math.abs(el.getBoundingClientRect().top - top0) < 2)
      const css = getComputedStyle(document.documentElement).getPropertyValue('--brand-primary').trim()
      return {
        viewport: `${innerWidth}x${innerHeight}`,
        hero: hero.querySelector('.b-hero__heading').textContent,
        heroLines: Math.round(hero.querySelector('.b-hero__heading').getBoundingClientRect().height / parseFloat(getComputedStyle(hero.querySelector('.b-hero__heading')).lineHeight)),
        block: sig.className,
        headingBottom: Math.round(h.getBoundingClientRect().bottom),
        firstRowItems: row.length,
        firstRowBottom: Math.round(Math.max(...row.map((el) => el.getBoundingClientRect().bottom))),
        stylesheetLoaded: [...document.styleSheets].some((s) => { try { return s.href && s.cssRules.length > 0 } catch { return !!s.href } }),
        brandPrimary: css,
      }
    })
    if (r) rows.push(r)
  }
  return rows
}

const out = { fold: {}, cssRequests, unmatched: [] }
for (const [vname, viewport] of [['1440', { width: 1440, height: 900 }], ['390', { width: 390, height: 844 }]]) {
  const ctx = await newCtx(viewport)
  const page = await ctx.newPage()
  // 1. Change template gallery
  await page.goto(`${BASE}/t60-check/sites/s1/template`, { waitUntil: 'networkidle' })
  await page.getByRole('heading', { name: 'Change template' }).waitFor()
  const n1 = await loadAllFrames(page)
  if (vname === '1440') out.fold.gallery = await fold(page)
  await capture(page, `gallery-${vname}`, viewport)
  console.log('gallery', vname, 'iframes', n1)
  // 2. New-site flow, Choose a template
  await page.goto(`${BASE}/t60-check/sites?new=1`, { waitUntil: 'networkidle' })
  await page.getByRole('textbox', { name: 'Site name' }).fill('Low Tide')
  await page.getByText(/^Available:/).waitFor({ timeout: 5000 })
  await page.getByRole('button', { name: /^Next:/ }).click()
  await page.getByRole('radio', { name: 'Musician / Band template' }).waitFor()
  const n2 = await loadAllFrames(page)
  if (vname === '1440') out.fold.newSite = await fold(page)
  await capture(page, `new-site-choose-template-${vname}`, viewport)
  console.log('new-site', vname, 'iframes', n2)
  await ctx.close()
}
out.unmatched = [...unmatched]
fs.writeFileSync(`${outDir}/fold.json`, JSON.stringify(out, null, 2))
console.log(JSON.stringify(out, null, 2))
await browser.close()
