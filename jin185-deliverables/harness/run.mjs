// JIN-179 app harness, extended for JIN-185 F1:
//   BASE=<origin>      target app (default https://app.echo9.net), e.g. a local `vite preview`
//   TOKEN=superadmin   access/id tokens carry cognito:groups ["superadmin"] and /api/admin/tenants
//                      answers 200; default token has no groups and the mock answers 403
//   TENANT_NAME=<name> overrides the tenant's display name (long-name switcher check)
//   WORK=<dir>         css/, chrome-preview.json and outputs (default /tmp/jin179-app)
//   PW=<path>          playwright index.mjs (default /tmp/jin179-pw/node_modules/playwright/index.mjs)
// Chromium runs with --no-sandbox. Per screen it records console errors, 403 console errors and
// the number of /api/admin/tenants requests; with TOKEN=superadmin it opens the user menu on the
// dashboard and records whether "Platform admin" (the superadmin console entry) is visible.
import fs from "node:fs"
import * as F from "./fixtures.mjs"

const PW = process.env.PW || "/tmp/jin179-pw/node_modules/playwright/index.mjs"
const { chromium } = await import(PW)
const BASE = (process.env.BASE || "https://app.echo9.net").replace(/\/$/, "")
const BASE_HOST = new URL(BASE).hostname
const VARIANT = process.env.TOKEN === "superadmin" ? "superadmin" : "default"
const WORK = process.env.WORK || "/tmp/jin179-app"
if (process.env.TENANT_NAME) {
  F.tenants[0].name = process.env.TENANT_NAME
  F.tenantMeta.name = process.env.TENANT_NAME
}
const CLIENT_ID = "3irqkpenutbh82giap472t876p"
const POOL = "us-east-1_pv7tjI5Fl"
const OUT = process.env.OUT || `${WORK}/shots`
const FINDINGS = `${WORK}/findings-${VARIANT}.json`
fs.mkdirSync(OUT, { recursive: true })
const ONLY = process.argv[2] ? process.argv[2].split(",") : null

const b64u = (o) => Buffer.from(JSON.stringify(o)).toString("base64url")
const exp = Math.floor(Date.now() / 1000) + 3600 * 24 * 30
const iat = Math.floor(Date.now() / 1000) - 60
const iss = `https://cognito-idp.us-east-1.amazonaws.com/${POOL}`
const jwt = (p) => `${b64u({ kid: "mock", alg: "RS256" })}.${b64u(p)}.${Buffer.from("sig").toString("base64url")}`
const USERNAME = F.SUB
const groups = VARIANT === "superadmin" ? { "cognito:groups": ["superadmin"] } : {}
const idToken = jwt({ ...groups, sub: F.SUB, "cognito:username": USERNAME, email: "maya@northwind.studio", email_verified: true, name: "Maya Chen", aud: CLIENT_ID, iss, token_use: "id", auth_time: iat, iat, exp })
const accessToken = jwt({ ...groups, sub: F.SUB, username: USERNAME, client_id: CLIENT_ID, iss, token_use: "access", scope: "aws.cognito.signin.user.admin", auth_time: iat, iat, exp })
const pfx = `CognitoIdentityServiceProvider.${CLIENT_ID}`
const storage = {
  [`${pfx}.LastAuthUser`]: USERNAME,
  [`${pfx}.${USERNAME}.idToken`]: idToken,
  [`${pfx}.${USERNAME}.accessToken`]: accessToken,
  [`${pfx}.${USERNAME}.refreshToken`]: "mock-refresh",
  [`${pfx}.${USERNAME}.clockDrift`]: "0",
  [`${pfx}.${USERNAME}.signInDetails`]: JSON.stringify({ loginId: "maya@northwind.studio", authFlowType: "USER_SRP_AUTH" }),
}

const SVG = (label, c) => `<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500"><rect width="100%" height="100%" fill="${c}"/><text x="50%" y="50%" font-family="sans-serif" font-size="40" fill="#fff" text-anchor="middle">${label}</text></svg>`

const unhandled = new Set()
function apiResponse(method, path, search) {
  const site = (id) => F.sites.find((s) => s.id === id)
  let m
  if (method === "GET") {
    if (path === "/api/tenants") return { tenants: F.tenants }
    if (path === "/api/admin/tenants") {
      return VARIANT === "superadmin"
        ? { tenants: [{ slug: "northwind", name: F.tenantMeta.name, tier: "pro" }, { slug: "harbor", name: "Harbor Coffee", tier: "free" }] }
        : [403, { error: "Forbidden" }]
    }
    if (path.startsWith("/api/admin")) return [403, { error: "Forbidden" }]
    if (path === "/api/tenant") return F.tenantMeta
    if (path === "/api/tenant/sites") return { sites: F.sites.map(({ style, base_renderer, ...s }) => s) }
    if ((m = path.match(/^\/api\/tenant\/sites\/([^/]+)$/))) return site(m[1]) ? { site: site(m[1]) } : [404, { error: "Site not found" }]
    if ((m = path.match(/^\/api\/tenant\/sites\/([^/]+)\/pages$/))) return { pages: m[1] === F.sites[0].id ? F.pages.map(({ doc, ...p }) => p) : F.pages.slice(0, 2).map(({ doc, ...p }) => p) }
    if ((m = path.match(/^\/api\/tenant\/sites\/([^/]+)\/pages\/([^/]+)$/))) { const p = F.pages.find((x) => x.path === decodeURIComponent(m[2])); return p ? { page: p } : [404, { error: "Page not found" }] }
    if ((m = path.match(/^\/api\/tenant\/sites\/([^/]+)\/posts$/))) return { posts: F.posts }
    if ((m = path.match(/^\/api\/tenant\/sites\/([^/]+)\/events$/))) return { events: F.events }
    if ((m = path.match(/^\/api\/tenant\/sites\/([^/]+)\/media$/))) return { media: F.media }
    if ((m = path.match(/^\/api\/tenant\/sites\/([^/]+)\/media\/([^/]+)\/url$/))) return { url: `https://mock.invalid/img/${m[2]}.svg` }
    if ((m = path.match(/^\/api\/tenant\/sites\/([^/]+)\/preview$/))) { const s = site(m[1]); return { preview: { id: s.id, name: s.name, slug: s.slug, status: s.status, template_slug: s.template_id, template_name: "Business", components: { pages: ["home", "about", "contact"], sections: {}, defaults: {} } } } }
    if (path === "/api/templates") return { templates: F.templates }
    if (path === "/api/tenant/users") return { users: F.users }
    if ((m = path.match(/^\/api\/tenant\/users\/([^/]+)\/permissions$/))) return { permissions: { sites: true, domains: true, analytics: true, settings: false, users: false } }
    if (path === "/api/tenant/tusers") return { users: F.tusers }
    if (path === "/api/tenant/roles") return { roles: F.roles }
    if (path === "/api/tenant/domains") return { domains: F.domains }
    if (path === "/api/tenant/analytics") return F.analytics
    if (path === "/api/validate-slug") return { available: true, slug: search.get("slug") }
  }
  if (method === "POST" && /chrome-preview$/.test(path)) return JSON.parse(fs.readFileSync(`${WORK}/chrome-preview.json`, "utf8"))
  return null
}

const findings = fs.existsSync(FINDINGS) && ONLY ? JSON.parse(fs.readFileSync(FINDINGS, "utf8")) : {}
const blocked = []

const SITE = F.sites[0].id
const T = "/northwind"
const screens = [
  { name: "login", path: "/login", auth: false },
  { name: "signup", path: "/signup", auth: false },
  { name: "dashboard", path: T, dark: true, nav: true },
  { name: "sites", path: `${T}/sites`, dark: true },
  { name: "site-edit", path: `${T}/sites/${SITE}/edit` },
  { name: "site-template", path: `${T}/sites/${SITE}/template` },
  { name: "site-style", path: `${T}/sites/${SITE}/style`, dark: true },
  { name: "site-menu", path: `${T}/sites/${SITE}/menu` },
  { name: "site-header-footer", path: `${T}/sites/${SITE}/header-footer` },
  { name: "page-editor", path: `${T}/sites/${SITE}/pages/about/edit` },
  { name: "page-editor-home", path: `${T}/sites/${SITE}/pages/_home/edit` },
  { name: "domains", path: `${T}/domains` },
  { name: "users", path: `${T}/users` },
  { name: "modules", path: `${T}/modules` },
  { name: "settings", path: `${T}/settings` },
  { name: "analytics", path: `${T}/analytics`, dark: true },
]

const browser = await chromium.launch({ args: ["--no-sandbox"] })

async function makePage(width, height, { auth = true, theme = "light" } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: width < 500 ? 2 : 1, colorScheme: theme === "dark" ? "dark" : "light", hasTouch: width < 500, isMobile: width < 500 })
  await ctx.addInitScript(({ storage, auth, theme }) => {
    try { if (window.top !== window) return; if (sessionStorage.getItem("__seeded")) return; sessionStorage.setItem("__seeded", "1") } catch { return }
    localStorage.clear()
    if (auth) for (const [k, v] of Object.entries(storage)) localStorage.setItem(k, v)
    localStorage.setItem("9host-theme", theme)
  }, { storage, auth, theme })
  const probes = { adminTenants: 0 }
  await ctx.route("**/*", async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const method = req.method()
    if (url.pathname === "/api/admin/tenants" && method === "GET") probes.adminTenants++
    if (url.hostname.startsWith("cognito-idp.")) {
      const target = req.headers()["x-amz-target"] || ""
      if (target.endsWith("GetUser") && auth) {
        return route.fulfill({ status: 200, contentType: "application/x-amz-json-1.1", body: JSON.stringify({ Username: USERNAME, UserAttributes: [{ Name: "sub", Value: F.SUB }, { Name: "email", Value: "maya@northwind.studio" }, { Name: "email_verified", Value: "true" }, { Name: "name", Value: "Maya Chen" }] }) })
      }
      blocked.push(`cognito ${target}`)
      return route.fulfill({ status: 400, contentType: "application/x-amz-json-1.1", body: JSON.stringify({ __type: "NotAuthorizedException", message: "mock" }) })
    }
    if (url.hostname.startsWith("cognito-identity.")) { blocked.push("cognito-identity"); return route.fulfill({ status: 400, body: "{}" }) }
    if (url.hostname === "mock.invalid") {
      return route.fulfill({ status: 200, contentType: "image/svg+xml", body: SVG(url.pathname.includes("m_1") ? "Studio" : "Harbor", url.pathname.includes("m_1") ? "#3b6e5c" : "#8a5a2b") })
    }
    if (url.hostname.includes("execute-api") || url.pathname.startsWith("/api/")) {
      const cors = { "access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*" }
      if (method === "OPTIONS") return route.fulfill({ status: 204, headers: cors })
      const cm = url.pathname.match(/^\/api\/templates\/([^/]+)\/css$/)
      if (cm && method === "GET") {
        const f = `${WORK}/css/${decodeURIComponent(cm[1])}.css`
        if (fs.existsSync(f)) return route.fulfill({ status: 200, headers: cors, contentType: "text/css; charset=utf-8", body: fs.readFileSync(f, "utf8") })
        return route.fulfill({ status: 200, headers: cors, contentType: "text/css; charset=utf-8", body: fs.readFileSync(`${WORK}/css/business-generic.css`, "utf8") })
      }
      const r = apiResponse(method, url.pathname, url.searchParams)
      if (r == null) {
        unhandled.add(`${method} ${url.pathname}`)
        if (method !== "GET") { blocked.push(`${method} ${url.pathname}`); return route.abort() }
        return route.fulfill({ status: 404, headers: cors, contentType: "application/json", body: JSON.stringify({ error: "Not found (mock)" }) })
      }
      const [status, body] = Array.isArray(r) ? r : [200, r]
      return route.fulfill({ status, headers: cors, contentType: "application/json", body: JSON.stringify(body) })
    }
    if (method !== "GET" && method !== "HEAD") { blocked.push(`${method} ${url.href}`); return route.abort() }
    if (url.hostname === BASE_HOST || /fonts\.(googleapis|gstatic)\.com|bunny/.test(url.hostname)) return route.continue()
    blocked.push(`GET ${url.hostname}`)
    return route.abort()
  })
  const page = await ctx.newPage()
  const errors = []
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 300)) })
  page.on("pageerror", (e) => errors.push("pageerror: " + String(e.message).slice(0, 300)))
  return { ctx, page, errors, probes }
}

const AUDIT = () => {
  const parse = (c) => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) { if (c.startsWith("color(srgb")) { const n = c.slice(11).split(/[ )\/]+/).filter(Boolean).map(Number); return [n[0] * 255, n[1] * 255, n[2] * 255, n[3] ?? 1] } return null } const p = m[1].split(/[ ,\/]+/).filter(Boolean).map(Number); return [p[0], p[1], p[2], p[3] ?? 1] }
  const toRgb = (c) => { // resolve oklch etc via canvas
    const cv = toRgb.cv || (toRgb.cv = document.createElement("canvas").getContext("2d", { willReadFrequently: true }))
    cv.clearRect(0, 0, 1, 1); cv.fillStyle = "#000"; cv.fillStyle = c; cv.fillRect(0, 0, 1, 1)
    const d = cv.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255]
  }
  const col = (c) => { const p = parse(c); if (p && !c.includes("oklch") && !c.includes("oklab")) return p; return toRgb(c) }
  const lum = ([r, g, b]) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4 }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b) }
  const blend = (fg, bg) => [0, 1, 2].map((i) => fg[i] * fg[3] + bg[i] * (1 - fg[3])).concat(1)
  const bgOf = (el) => {
    const stack = []
    for (let e = el; e; e = e.parentElement) { const cs = getComputedStyle(e); if (cs.backgroundImage !== "none" && !cs.backgroundImage.startsWith("linear-gradient(transparent")) return { img: true }; const c = col(cs.backgroundColor); if (c[3] > 0) { stack.push(c); if (c[3] >= 1) break } }
    let base = [255, 255, 255, 1]
    for (let i = stack.length - 1; i >= 0; i--) base = blend(stack[i], base)
    return { c: base }
  }
  const sel = (el) => { let s = el.tagName.toLowerCase(); if (el.id) s += "#" + el.id; const cl = [...el.classList].slice(0, 3).join("."); if (cl) s += "." + cl; return s }
  const low = []
  const seen = new Set()
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
  while (walker.nextNode()) {
    const t = walker.currentNode; const txt = t.textContent.trim(); if (!txt) continue
    const el = t.parentElement; if (!el || seen.has(el)) continue; seen.add(el)
    const cs = getComputedStyle(el); if (cs.visibility === "hidden" || cs.display === "none" || +cs.opacity === 0) continue
    const r = el.getBoundingClientRect(); if (r.width === 0 || r.height === 0) continue
    if (el.closest("[aria-hidden=true], .sr-only, iframe")) continue
    let op = 1; for (let e = el; e; e = e.parentElement) op *= +getComputedStyle(e).opacity
    const fg = col(cs.color); const bg = bgOf(el); if (bg.img) continue
    const fgb = blend([fg[0], fg[1], fg[2], fg[3] * op], bg.c)
    const L1 = lum(fgb), L2 = lum(bg.c); const ratio = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05)
    const size = parseFloat(cs.fontSize); const bold = +cs.fontWeight >= 700
    const large = size >= 24 || (bold && size >= 18.66)
    const need = large ? 3 : 4.5
    const disabled = el.closest("button:disabled, [aria-disabled=true], input:disabled")
    if (ratio < need) low.push({ text: txt.slice(0, 60), ratio: +ratio.toFixed(2), need, fontSize: size, el: sel(el), disabled: !!disabled })
  }
  const vw = document.documentElement.clientWidth
  const overflow = document.documentElement.scrollWidth > vw + 1
  const overflowEls = []
  if (overflow) for (const e of document.querySelectorAll("body *")) { const r = e.getBoundingClientRect(); if (r.right > vw + 1 && r.width > 0 && getComputedStyle(e).position !== "fixed") { let clipped = false; for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) { const o = getComputedStyle(p).overflowX; if (o !== "visible") { clipped = true; break } } if (!clipped) overflowEls.push({ el: sel(e), right: Math.round(r.right), text: (e.textContent || "").trim().slice(0, 40) }) } }
  const small = []
  for (const e of document.querySelectorAll("a[href], button, input:not([type=hidden]), select, textarea, [role=button], [role=tab], [role=menuitem], [role=checkbox], [role=switch], [role=combobox], [tabindex]:not([tabindex='-1']), label:has(input.sr-only)")) {
    const r = e.getBoundingClientRect(); if (r.width === 0 || r.height === 0) continue
    const cs = getComputedStyle(e); if (cs.visibility === "hidden") continue
    if (e.matches("input.sr-only, .sr-only")) continue
    if (r.width < 44 || r.height < 44) small.push({ el: sel(e), w: Math.round(r.width), h: Math.round(r.height), label: (e.getAttribute("aria-label") || e.textContent || e.getAttribute("placeholder") || "").trim().slice(0, 40) })
  }
  return { lowContrast: low, overflow: overflow ? { scrollWidth: document.documentElement.scrollWidth, vw, offenders: overflowEls.slice(0, 15) } : false, smallTargets: small }
}

const FOCUS = () => {
  const e = document.activeElement
  if (!e || e === document.body) return null
  const cs = getComputedStyle(e)
  const r = e.getBoundingClientRect()
  const sel = e.tagName.toLowerCase() + (e.id ? "#" + e.id : "") + ((e.getAttribute("aria-label") || e.textContent || "").trim() ? ` "${(e.getAttribute("aria-label") || e.textContent).trim().slice(0, 30)}"` : "")
  const outline = cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0 ? `${cs.outlineWidth} ${cs.outlineStyle} ${cs.outlineColor}` : null
  const ring = cs.boxShadow && cs.boxShadow !== "none" ? cs.boxShadow.slice(0, 80) : null
  const key = (c) => [c.outlineStyle, c.outlineWidth, c.outlineColor, c.boxShadow, c.backgroundColor, c.borderColor, c.textDecorationLine].join("|")
  const pre = window.__pre?.get(e)
  const now = key(cs)
  const changed = pre ? pre !== now : null
  const realRing = ring && /\d+px \d+px \d+px [1-9]/.test(ring.replace(/rgba\([^)]*,\s*0\)/g, "")) ? ring : null
  return { el: sel, outline, ringShadow: realRing ? cs.boxShadow.slice(0, 120) : null, styleChangedOnFocus: changed, visibleInViewport: r.bottom > 0 && r.top < innerHeight, indicator: !!outline || changed === true }
}
const SNAP = () => {
  window.__pre = new Map()
  for (const e of document.querySelectorAll("a, button, input, select, textarea, [tabindex]")) { const c = getComputedStyle(e); window.__pre.set(e, [c.outlineStyle, c.outlineWidth, c.outlineColor, c.boxShadow, c.backgroundColor, c.borderColor, c.textDecorationLine].join("|")) }
}

async function settle(page) {
  await page.waitForLoadState("networkidle").catch(() => {})
  await page.waitForTimeout(1200)
  await page.evaluate(() => document.fonts?.ready).catch(() => {})
}

async function capture(s, width, height, opts = {}) {
  const tag = `${s.name}${opts.suffix || ""}-${width}`
  const { ctx, page, errors, probes } = await makePage(width, height, { auth: s.auth !== false, theme: opts.theme || "light" })
  try {
    await page.goto(BASE + s.path, { waitUntil: "domcontentloaded", timeout: 30000 })
    await settle(page)
    if (opts.action) await opts.action(page)
    const finalUrl = new URL(page.url()).pathname
    const heading = await page.evaluate(() => [...document.querySelectorAll("h1,h2")].slice(0, 3).map((h) => h.textContent.trim()).join(" | "))
    await page.screenshot({ path: `${OUT}/${tag}.png` })
    await page.screenshot({ path: `${OUT}/${tag}-full.png`, fullPage: true })
    const audit = await page.evaluate(AUDIT)
    let superadminEntry
    let chartA11y
    if (s.name === "analytics") {
      // JIN-185: each chart is one role=img with a name and an outside text description, and no tab stops.
      chartA11y = await page.evaluate(() => [...document.querySelectorAll('[role="img"]')].filter((el) => el.querySelector("svg.recharts-surface")).map((el) => ({
        name: el.getAttribute("aria-label"),
        description: (el.getAttribute("aria-describedby") || "").split(/\s+/).filter(Boolean).map((id) => document.getElementById(id)?.textContent?.trim()).join(" "),
        descriptionOutside: (el.getAttribute("aria-describedby") || "").split(/\s+/).filter(Boolean).every((id) => !el.contains(document.getElementById(id))),
        svgRole: el.querySelector("svg.recharts-surface").getAttribute("role"),
        tabStops: [...el.querySelectorAll("[tabindex]")].filter((n) => n.tabIndex >= 0).length + (el.querySelector("svg.recharts-surface").tabIndex >= 0 ? 1 : 0),
      })))
    }
    if (VARIANT === "superadmin" && s.name === "dashboard" && width >= 1024 && !opts.theme) {
      // The superadmin console entry lives in the sidebar user menu.
      await page.locator('[data-sidebar="footer"] button').first().click({ timeout: 5000 })
      const item = page.getByRole("menuitem", { name: "Platform admin" })
      superadminEntry = await item.isVisible({ timeout: 3000 }).catch(() => false)
      await page.screenshot({ path: `${OUT}/${tag}-usermenu-${VARIANT}.png` })
      await page.keyboard.press("Escape")
    }
    let focus = []
    if (!opts.action) {
      await page.mouse.click(1, 1).catch(() => {})
      await page.evaluate(() => { document.activeElement?.blur(); window.scrollTo(0, 0) })
      await page.mouse.move(-10, -10).catch(() => {})
      await page.evaluate(SNAP)
      for (let i = 0; i < 6; i++) { await page.keyboard.press("Tab"); await page.waitForTimeout(120); focus.push(await page.evaluate(FOCUS)) }
    }
    findings[tag] = {
      url: s.path, finalUrl, heading, consoleErrors: errors,
      console403: errors.filter((e) => /\b403\b|Forbidden/.test(e)).length,
      adminTenantsRequests: probes.adminTenants,
      superadminEntry,
      chartA11y,
      lowContrast: audit.lowContrast,
      overflow: width < 500 ? audit.overflow : undefined,
      smallTargets: width < 500 ? audit.smallTargets : undefined,
      focus: focus.length ? focus : undefined,
    }
    console.log(tag, finalUrl, "|", heading, "| errs", errors.length, "| 403s", findings[tag].console403, "| admin/tenants", probes.adminTenants, superadminEntry === undefined ? "" : `| Platform admin visible ${superadminEntry}`, "| lowC", audit.lowContrast.length, width < 500 ? `| small ${audit.smallTargets.length} | overflow ${!!audit.overflow}` : "")
  } catch (e) {
    console.log(tag, "FAILED", e.message)
    findings[tag] = { url: s.path, failed: e.message, consoleErrors: errors }
  } finally {
    await ctx.close()
  }
}

for (const s of screens) {
  if (ONLY && !ONLY.includes(s.name)) continue
  for (const [w, h] of [[1440, 900], [390, 844]]) {
    await capture(s, w, h)
    if (s.dark) await capture(s, w, h, { theme: "dark", suffix: "-dark" })
  }
  if (s.nav) {
    // JIN-185: the sidebar in collapsed icon mode (tenant switcher must stay an icon).
    await capture(s, 1440, 900, { suffix: "-collapsed", action: async (page) => {
      await page.locator('[data-sidebar="trigger"]').first().click({ timeout: 5000 })
      await page.waitForTimeout(700)
    } })
    await capture(s, 390, 844, { suffix: "-navopen", action: async (page) => {
      const btn = page.locator('button[aria-label*="menu" i], button[aria-label*="navigation" i], button[aria-label*="sidebar" i]').first()
      await btn.click({ timeout: 5000 })
      await page.waitForTimeout(700)
    } })
  }
}

findings._meta = { base: BASE, variant: VARIANT, unhandledApi: [...unhandled], blockedRequests: [...new Set(blocked)] }
fs.writeFileSync(FINDINGS, JSON.stringify(findings, null, 2))
const tenantTags = Object.entries(findings).filter(([k, v]) => !k.startsWith("_") && v.url?.startsWith(T))
console.log(`\n[${VARIANT}] tenant screens: ${tenantTags.length}`,
  "| with a 403 console error:", tenantTags.filter(([, v]) => v.console403 > 0).map(([k]) => k),
  "| /api/admin/tenants per load:", [...new Set(tenantTags.map(([, v]) => v.adminTenantsRequests))])
console.log("unhandled", [...unhandled]); console.log("blocked", [...new Set(blocked)])
await browser.close()
