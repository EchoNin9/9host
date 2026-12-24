// Screens and open states. An `action` puts the page into the state to measure and must throw
// if that state isn't reached, so an unreached state is reported instead of measuring the wrong
// thing. `auth: false` = signed out; `superadmin: true` = /api/admin/* answers as a platform admin.
import { sites } from "./fixtures.mjs"

const SITE = sites[0].id
const T = "/northwind"
const EDIT = `${T}/sites/${SITE}/edit`

const visible = async (loc, what) => {
  await loc.first().waitFor({ state: "visible", timeout: 6000 }).catch(() => { throw new Error(`${what} did not appear`) })
}

async function openNav(page) {
  await page.getByRole("button", { name: /toggle navigation/i }).first().click({ timeout: 6000 })
  await page.waitForTimeout(600)
  // Under 768 the sidebar is a drawer (a dialog); at 768+ the toggle collapses the rail to icons.
  const drawer = page.locator('[data-mobile="true"][data-sidebar="sidebar"], [role=dialog][data-slot=sheet-content]')
  if (await drawer.count()) return visible(drawer, "nav drawer")
  const collapsed = page.locator('[data-slot=sidebar][data-state=collapsed]')
  if (!(await collapsed.count())) throw new Error("nav neither opened as a drawer nor collapsed to the icon rail")
}

async function moreActions(page) {
  await page.getByRole("button", { name: /^More actions for About$/ }).click({ timeout: 6000 })
  await visible(page.getByRole("menu"), "More actions menu")
  await page.waitForTimeout(300)
}

async function confirmDialog(page) {
  await moreActions(page)
  await page.getByRole("menuitem", { name: /delete/i }).click({ timeout: 6000 })
  await visible(page.getByRole("alertdialog"), "confirm dialog")
  await page.waitForTimeout(400)
}

async function seoSheet(page) {
  await page.getByRole("button", { name: /^Search and social for About$/ }).click({ timeout: 6000 })
  await visible(page.getByRole("dialog"), "SEO sheet")
  await page.waitForTimeout(500)
}

// The site sub-nav (JIN-192): under its container-query threshold it's a "Site section: X" menu
// trigger; above it, a one-line row (the menu state is n/a there).
async function sectionMenu(page) {
  await visible(page.locator('nav[aria-label="Site sections"]'), "site sub-nav")
  // A display:none trigger isn't in the accessibility tree, so check the row first.
  if (await page.locator('nav[aria-label="Site sections"] ul').isVisible()) throw new Error("n/a: the site sub-nav is a one-line row at this width")
  const trigger = page.getByRole("button", { name: /^Site section:/ })
  await trigger.first().click({ timeout: 6000 })
  await visible(page.getByRole("menu"), "site section menu")
  await page.waitForTimeout(300)
}

async function puckMenuBar(page) {
  const btn = page.getByRole("button", { name: /toggle menu bar/i }).or(page.locator('button[title*="menu bar" i]'))
  await page.getByRole("button", { name: /^save$/i }).or(btn).first().waitFor({ timeout: 8000 }).catch(() => {})
  if (!(await btn.first().isVisible())) {
    // Puck shows the toggle only at narrow widths; wider, the menu bar is always open, so the
    // plain page-editor capture already measures it.
    if (await page.getByRole("button", { name: /^save$/i }).first().isVisible()) throw new Error("n/a: Puck's menu bar is always shown at this width (measured in page-editor)")
    throw new Error("Puck menu-bar toggle not found")
  }
  await btn.first().click({ timeout: 8000 })
  await page.waitForTimeout(600)
}

const newSiteStep = (n) => async (page) => {
  for (let i = 1; i < n; i++) {
    if (i === 1) await page.getByLabel(/site name/i).fill("Riverside Bakery")
    if (i === 2) await page.locator("[role=radio], input[type=radio] + *, button[aria-pressed]").first().click({ timeout: 6000 }).catch(async () => {
      await page.getByRole("button", { name: /business/i }).first().click({ timeout: 6000 })
    })
    await page.waitForTimeout(400)
    await page.getByRole("button", { name: /^(next|continue)/i }).first().click({ timeout: 6000 })
    await page.waitForTimeout(700)
  }
  // Phones show "Step n of 4"; from 640 px up the stepper is an <ol> with aria-current="step".
  const ok = await page.waitForFunction((n) => {
    const p = [...document.querySelectorAll("p")].find((x) => x.offsetParent && /^Step \d+ of/.test(x.textContent.trim()))
    if (p) return p.textContent.trim().startsWith(`Step ${n} of`)
    const li = document.querySelector("li[aria-current=step]")
    return !!li && li.offsetParent !== null && [...li.parentElement.children].indexOf(li) === n - 1
  }, n, { timeout: 6000 }).catch(() => null)
  if (!ok) throw new Error(`new-site step ${n} did not appear`)
}

export const APP_SCREENS = [
  // --- the 19 JIN-179 screens (same names) ---
  { name: "login", path: "/login", auth: false },
  { name: "signup", path: "/signup", auth: false },
  { name: "dashboard", path: T },
  { name: "dashboard-dark", path: T, theme: "dark" },
  { name: "dashboard-navopen", path: T, action: openNav },
  { name: "sites", path: `${T}/sites` },
  { name: "sites-dark", path: `${T}/sites`, theme: "dark" },
  { name: "site-edit", path: EDIT },
  { name: "site-template", path: `${T}/sites/${SITE}/template` },
  { name: "site-style", path: `${T}/sites/${SITE}/style` },
  { name: "site-menu", path: `${T}/sites/${SITE}/menu` },
  { name: "site-header-footer", path: `${T}/sites/${SITE}/header-footer` },
  { name: "page-editor", path: `${T}/sites/${SITE}/pages/about/edit` },
  { name: "page-editor-home", path: `${T}/sites/${SITE}/pages/_home/edit` },
  { name: "domains", path: `${T}/domains` },
  { name: "users", path: `${T}/users` },
  { name: "modules", path: `${T}/modules` },
  { name: "settings", path: `${T}/settings` },
  { name: "analytics", path: `${T}/analytics` },
  // --- routes JIN-179 never measured ---
  { name: "forgot-password", path: "/login/forgot", auth: false },
  { name: "auth-confirm", path: "/auth/confirm?email=maya%40northwind.studio", auth: false },
  { name: "site-login", path: "/login/site", auth: false },
  { name: "new-site-1-name", path: `${T}/sites?new=1`, action: newSiteStep(1) },
  { name: "new-site-2-template", path: `${T}/sites?new=1`, action: newSiteStep(2) },
  { name: "new-site-3", path: `${T}/sites?new=1`, action: newSiteStep(3) },
  { name: "new-site-4", path: `${T}/sites?new=1`, action: newSiteStep(4) },
  { name: "admin-dashboard", path: "/admin", superadmin: true },
  { name: "admin-tenants", path: "/admin/tenants", superadmin: true },
  { name: "admin-tenant", path: "/admin/tenants/northwind", superadmin: true },
  { name: "admin-tenant-site", path: `/admin/tenants/northwind/sites/${SITE}/edit`, superadmin: true },
  { name: "admin-tenant-site-style", path: `/admin/tenants/northwind/sites/${SITE}/style`, superadmin: true },
  { name: "admin-tenant-site-menu", path: `/admin/tenants/northwind/sites/${SITE}/menu`, superadmin: true },
  { name: "admin-users", path: "/admin/users", superadmin: true },
  { name: "admin-templates", path: "/admin/templates", superadmin: true },
  { name: "admin-template-editor", path: "/admin/templates/business-generic/edit", superadmin: true },
  { name: "admin-edge", path: "/admin/edge", superadmin: true },
  // --- open states ---
  { name: "site-edit--more-actions", path: EDIT, action: moreActions },
  { name: "site-edit--confirm-dialog", path: EDIT, action: confirmDialog },
  { name: "site-edit--seo-sheet", path: EDIT, action: seoSheet },
  // JIN-192: the content sections are URLs now (`edit?tab=`), not Radix tabs. Same names as D;
  // style/template aren't content tabs any more, so they show the Pages fallback (an unknown tab).
  { name: "site-edit--tab-pages", path: `${EDIT}?tab=pages` },
  { name: "site-edit--tab-posts", path: `${EDIT}?tab=posts` },
  { name: "site-edit--tab-events", path: `${EDIT}?tab=events` },
  { name: "site-edit--tab-media", path: `${EDIT}?tab=media` },
  { name: "site-edit--tab-style", path: `${EDIT}?tab=style` },
  { name: "site-edit--tab-template", path: `${EDIT}?tab=template` },
  { name: "site-edit--section-menu", path: EDIT, action: sectionMenu },
  // Puck 0.24's open menu bar (CSS-module class) overlays its viewport controls while open.
  { name: "page-editor--menu-bar", path: `${T}/sites/${SITE}/pages/about/edit`, action: puckMenuBar, overlay: '[class*="_MenuBar--menuOpen_"]' },
  // --- JIN-201: the Puck editors in the dark theme ---
  { name: "page-editor-dark", path: `${T}/sites/${SITE}/pages/about/edit`, theme: "dark" },
  { name: "page-editor-home-dark", path: `${T}/sites/${SITE}/pages/_home/edit`, theme: "dark" },
  { name: "admin-template-editor-dark", path: "/admin/templates/business-generic/edit", superadmin: true, theme: "dark" },
  { name: "page-editor--menu-bar-dark", path: `${T}/sites/${SITE}/pages/about/edit`, action: puckMenuBar, overlay: '[class*="_MenuBar--menuOpen_"]', theme: "dark" },
]

// The CSS-only burger menu (<details class=nav-menu>) only shows at narrow widths; where it
// isn't shown the state is reported as n/a rather than measured.
async function landingMenu(page) {
  const summary = page.locator("details.nav-menu > summary")
  if (!(await summary.isVisible())) throw new Error("n/a: the burger menu isn't shown at this width")
  await summary.click()
  await visible(page.locator("details.nav-menu[open] .nav-menu-list"), "burger menu")
  await page.waitForTimeout(300)
}

export const LANDING_SCREENS = [
  { name: "landing-index", path: "/" },
  { name: "landing-index--menu-open", path: "/", action: landingMenu, overlay: "details.nav-menu[open] .nav-menu-list" },
  { name: "landing-features", path: "/features.html" },
  { name: "landing-features--menu-open", path: "/features.html", action: landingMenu, overlay: "details.nav-menu[open] .nav-menu-list" },
  { name: "landing-website-builder", path: "/website-builder.html" },
  { name: "landing-custom-domain", path: "/custom-domain.html" },
  { name: "landing-musician-website", path: "/musician-website.html" },
  { name: "landing-404", path: "/404.html" },
]

export const VIEWPORTS = [
  { id: "390", width: 390, height: 844, coarse: true },
  { id: "320", width: 320, height: 640, coarse: true },
  { id: "744", width: 744, height: 1133, coarse: true },
  { id: "1024", width: 1024, height: 1366, coarse: true },
  { id: "1440", width: 1440, height: 900, coarse: false },
]
