// Mocked API and Cognito for the app audit (ported from JIN-179's run.mjs).
//
// Nothing here talks to a real backend: every request to an API host (execute-api, or any /api/
// path) is answered from fixtures.mjs, Cognito answers only GetUser for the fake session, and
// any other non-GET request is aborted. No real credentials are used or needed.
import fs from "node:fs"
import path from "node:path"
import { execFileSync } from "node:child_process"
import { fileURLToPath } from "node:url"
import * as F from "./fixtures.mjs"

const HERE = path.dirname(fileURLToPath(import.meta.url))
const REPO = path.resolve(HERE, "../../..")

// Public Cognito config of the production app (same values the deployed bundle carries).
export const COGNITO = { region: "us-east-1", poolId: "us-east-1_pv7tjI5Fl", clientId: "3irqkpenutbh82giap472t876p" }

// The browser clock is pinned so relative dates ("2 days ago") and token expiry are stable,
// which keeps the 1440 screenshots pixel-comparable between runs.
export const FIXED_NOW = new Date("2026-12-15T12:00:00Z")

const b64u = (o) => Buffer.from(JSON.stringify(o)).toString("base64url")
const jwt = (p) => `${b64u({ kid: "mock", alg: "RS256" })}.${b64u(p)}.${Buffer.from("sig").toString("base64url")}`

export function sessionStorageSeed({ superadmin = false } = {}) {
  const iat = Math.floor(FIXED_NOW.getTime() / 1000) - 60
  const exp = iat + 3600 * 24 * 365
  const iss = `https://cognito-idp.${COGNITO.region}.amazonaws.com/${COGNITO.poolId}`
  const U = F.SUB
  const groups = superadmin ? { "cognito:groups": ["superadmin"] } : {}
  const idToken = jwt({ sub: U, "cognito:username": U, email: "maya@northwind.studio", email_verified: true, name: "Maya Chen", aud: COGNITO.clientId, iss, token_use: "id", auth_time: iat, iat, exp, ...groups })
  const accessToken = jwt({ sub: U, username: U, client_id: COGNITO.clientId, iss, token_use: "access", scope: "aws.cognito.signin.user.admin", auth_time: iat, iat, exp, ...groups })
  const pfx = `CognitoIdentityServiceProvider.${COGNITO.clientId}`
  return {
    [`${pfx}.LastAuthUser`]: U,
    [`${pfx}.${U}.idToken`]: idToken,
    [`${pfx}.${U}.accessToken`]: accessToken,
    [`${pfx}.${U}.refreshToken`]: "mock-refresh",
    [`${pfx}.${U}.clockDrift`]: "0",
    [`${pfx}.${U}.signInDetails`]: JSON.stringify({ loginId: "maya@northwind.studio", authFlowType: "USER_SRP_AUTH" }),
  }
}

// Template canvas CSS, generated from this repo's Python renderers (api/templates) on first use.
// Falls back to an empty stylesheet (and says so) when python3 can't import the renderers.
const cssCache = new Map()
let cssNote = null
export function templateCss(slug, cacheDir) {
  if (cssCache.has(slug)) return cssCache.get(slug)
  const file = path.join(cacheDir, `${slug.replace(/[^a-z0-9-]/gi, "")}.css`)
  if (!fs.existsSync(file)) {
    fs.mkdirSync(cacheDir, { recursive: true })
    try {
      const py = process.env.PYTHON || "python3"
      const code = "import sys\nfrom templates import get_renderer\nr = get_renderer(sys.argv[1]) or get_renderer('business-generic')\nsys.stdout.write(r.canvas_css(None, None))"
      fs.writeFileSync(file, execFileSync(py, ["-c", code, slug], { cwd: path.join(REPO, "api"), maxBuffer: 16 << 20 }))
    } catch (e) {
      cssNote = `template CSS not generated (${String(e.message).split("\n")[0]}); canvas previews are unstyled`
      fs.writeFileSync(file, "/* tap-audit: template CSS unavailable */")
    }
  }
  const css = fs.readFileSync(file, "utf8")
  cssCache.set(slug, css)
  return css
}
export const templateCssNote = () => cssNote

const SVG = (label, c) => `<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500"><rect width="100%" height="100%" fill="${c}"/><text x="50%" y="50%" font-family="sans-serif" font-size="40" fill="#fff" text-anchor="middle">${label}</text></svg>`

function apiResponse(method, p, search, { superadmin }) {
  const site = (id) => F.sites.find((s) => s.id === id)
  let m
  if (method === "GET") {
    if (p === "/api/tenants") return { tenants: F.tenants }
    if (p.startsWith("/api/admin")) {
      if (!superadmin) return [403, { error: "Forbidden" }]
      if (p === "/api/admin/tenants") return { tenants: F.adminTenants }
      if ((m = p.match(/^\/api\/admin\/tenants\/([^/]+)$/))) return F.adminTenantDetail(m[1]) ?? [404, { error: "Tenant not found" }]
      if (p === "/api/admin/stats") return F.adminStats
      if (p === "/api/admin/users") return F.adminUsers
      if (p === "/api/admin/edge-kvs") return F.edgeKvs
      if (p === "/api/admin/templates") return { templates: F.adminTemplates }
      if ((m = p.match(/^\/api\/admin\/templates\/([^/]+)$/))) return F.adminTemplateDetail(m[1]) ?? [404, { error: "Template not found" }]
      if ((m = p.match(/^\/api\/admin\/templates\/([^/]+)\/versions\/(\d+)$/))) return F.adminTemplateVersion(m[1], +m[2])
      return null
    }
    if (p === "/api/tenant") return F.tenantMeta
    if (p === "/api/tenant/sites") return { sites: F.sites.map(({ style, base_renderer, ...s }) => s) }
    if ((m = p.match(/^\/api\/tenant\/sites\/([^/]+)$/))) return site(m[1]) ? { site: site(m[1]) } : [404, { error: "Site not found" }]
    if ((m = p.match(/^\/api\/tenant\/sites\/([^/]+)\/pages$/))) return { pages: m[1] === F.sites[0].id ? F.pages.map(({ doc, ...x }) => x) : F.pages.slice(0, 2).map(({ doc, ...x }) => x) }
    if ((m = p.match(/^\/api\/tenant\/sites\/([^/]+)\/pages\/([^/]+)$/))) { const pg = F.pages.find((x) => x.path === decodeURIComponent(m[2])); return pg ? { page: pg } : [404, { error: "Page not found" }] }
    if (/^\/api\/tenant\/sites\/[^/]+\/posts$/.test(p)) return { posts: F.posts }
    if (/^\/api\/tenant\/sites\/[^/]+\/events$/.test(p)) return { events: F.events }
    if (/^\/api\/tenant\/sites\/[^/]+\/media$/.test(p)) return { media: F.media }
    if ((m = p.match(/^\/api\/tenant\/sites\/[^/]+\/media\/([^/]+)\/url$/))) return { url: `https://mock.invalid/img/${m[1]}.svg` }
    if ((m = p.match(/^\/api\/tenant\/sites\/([^/]+)\/preview$/))) { const s = site(m[1]); return s ? { preview: { id: s.id, name: s.name, slug: s.slug, status: s.status, template_slug: s.template_id, template_name: "Business", components: { pages: ["home", "about", "contact"], sections: {}, defaults: {} } } } : [404, { error: "Site not found" }] }
    if (p === "/api/templates") return { templates: F.templates }
    if (p === "/api/tenant/users") return { users: F.users }
    if (/^\/api\/tenant\/users\/[^/]+\/permissions$/.test(p)) return { permissions: { sites: true, domains: true, analytics: true, settings: false, users: false } }
    if (p === "/api/tenant/tusers") return { users: F.tusers }
    if (p === "/api/tenant/roles") return { roles: F.roles }
    if (p === "/api/tenant/domains") return { domains: F.domains }
    if (p === "/api/tenant/analytics") return F.analytics
    if (p === "/api/validate-slug") return { available: true, slug: search.get("slug") }
  }
  if (method === "POST" && /chrome-preview$/.test(p)) return JSON.parse(fs.readFileSync(path.join(HERE, "fixtures/chrome-preview.json"), "utf8"))
  return null
}

/**
 * Wire a browser context: seed (or clear) the fake session, mock the API, and block everything
 * that isn't the app itself or a font host. `log` collects unhandled/blocked requests.
 */
export async function installAppMocks(ctx, { base, auth = true, superadmin = false, theme = "light", cacheDir, log }) {
  const storage = auth ? sessionStorageSeed({ superadmin }) : {}
  await ctx.addInitScript(({ storage, theme }) => {
    try { if (window.top !== window) return; if (sessionStorage.getItem("__tapaudit_seeded")) return; sessionStorage.setItem("__tapaudit_seeded", "1") } catch { return }
    localStorage.clear()
    for (const [k, v] of Object.entries(storage)) localStorage.setItem(k, v)
    localStorage.setItem("9host-theme", theme)
  }, { storage, theme })
  const appHost = new URL(base).host
  await ctx.route("**/*", async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const method = req.method()
    if (url.hostname.startsWith("cognito-idp.")) {
      const target = req.headers()["x-amz-target"] || ""
      if (target.endsWith("GetUser") && auth) {
        return route.fulfill({ status: 200, contentType: "application/x-amz-json-1.1", body: JSON.stringify({ Username: F.SUB, UserAttributes: [{ Name: "sub", Value: F.SUB }, { Name: "email", Value: "maya@northwind.studio" }, { Name: "email_verified", Value: "true" }, { Name: "name", Value: "Maya Chen" }] }) })
      }
      log.blocked.add(`cognito ${target}`)
      return route.fulfill({ status: 400, contentType: "application/x-amz-json-1.1", body: JSON.stringify({ __type: "NotAuthorizedException", message: "mock" }) })
    }
    if (url.hostname.startsWith("cognito-identity.")) { log.blocked.add("cognito-identity"); return route.fulfill({ status: 400, body: "{}" }) }
    if (url.hostname === "mock.invalid") {
      const studio = url.pathname.includes("m_1")
      return route.fulfill({ status: 200, contentType: "image/svg+xml", body: SVG(studio ? "Studio" : "Harbor", studio ? "#3b6e5c" : "#8a5a2b") })
    }
    if (url.hostname.includes("execute-api") || url.pathname.startsWith("/api/")) {
      const cors = { "access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*" }
      if (method === "OPTIONS") return route.fulfill({ status: 204, headers: cors })
      const cm = url.pathname.match(/^\/api\/templates\/([^/]+)\/css$/)
      if (cm && method === "GET") return route.fulfill({ status: 200, headers: cors, contentType: "text/css; charset=utf-8", body: templateCss(decodeURIComponent(cm[1]), cacheDir) })
      const r = apiResponse(method, url.pathname, url.searchParams, { superadmin })
      if (r == null) {
        log.unhandled.add(`${method} ${url.pathname}`)
        if (method !== "GET") { log.blocked.add(`${method} ${url.pathname}`); return route.abort() }
        return route.fulfill({ status: 404, headers: cors, contentType: "application/json", body: JSON.stringify({ error: "Not found (mock)" }) })
      }
      const [status, body] = Array.isArray(r) ? r : [200, r]
      return route.fulfill({ status, headers: cors, contentType: "application/json", body: JSON.stringify(body) })
    }
    if (method !== "GET" && method !== "HEAD") { log.blocked.add(`${method} ${url.href}`); return route.abort() }
    if (url.host === appHost || /fonts\.(googleapis|gstatic)\.com|fonts\.bunny\.net/.test(url.hostname)) return route.continue()
    log.blocked.add(`GET ${url.hostname}`)
    return route.abort()
  })
}

/** Landing mode: the site itself only; anything third-party is blocked (the CSP allows none). */
export async function installLandingRoutes(ctx, { base, log }) {
  const host = new URL(base).host
  await ctx.route("**/*", (route) => {
    const url = new URL(route.request().url())
    if (url.host === host && ["GET", "HEAD"].includes(route.request().method())) return route.continue()
    log.blocked.add(`${route.request().method()} ${url.host}${url.pathname}`)
    return route.abort()
  })
}
