/// <reference types="node" />
/**
 * T-49: the menu and header/footer payloads the editor builds, checked by the backend's own
 * validators (api/site_nav.validate_nav, api/site_chrome.validate_site_header / _footer, spawned
 * once). The client checks (navErrors, headerErrors, footerErrors) must agree with Python on
 * accept / reject and on the first failing path; every editor operation must yield a valid menu.
 * A menu goes through the site PUT's save path: validate_nav, then site_nav.reject_save_controls
 * (T-59a F-6: C1 and bidi controls are rejected on save only, never at render).
 */
import { spawnSync } from "node:child_process"
import { existsSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"
import {
  addItem,
  fromAutoEntries,
  fromNav,
  indent,
  move,
  moveTo,
  navErrors,
  navPayload,
  outdent,
  remove,
  rename,
  toggleHidden,
  type MenuState,
} from "@/editor/site-nav"
import {
  footerErrors,
  footerPayload,
  footerWarnings,
  headerErrors,
  settingsBytes,
  type FooterOverride,
  type HeaderOverride,
} from "@/editor/site-chrome"
import { SOCIAL_NETWORKS } from "@/editor/new-block-spec"

const API_DIR = path.resolve(import.meta.dirname, "../../../api")
const PY_SCRIPT = `
import json, sys
from blocks import DocValidationError
from site_nav import reject_save_controls, validate_nav
from site_chrome import validate_site_header, validate_site_footer
def save_nav(value, key):
    out = validate_nav(value, key)
    reject_save_controls(value, key)
    return out
V = {"nav": save_nav, "header": validate_site_header, "footer": validate_site_footer}
out = []
for key, value in json.load(sys.stdin):
    try:
        V[key](value, key)
        out.append({"ok": True})
    except DocValidationError as e:
        out.append({"ok": False, "path": e.path, "message": e.message})
print(json.dumps(out))
`

// The stored values (each validator's output) measured as the PUT measures them.
const SIZE_SCRIPT = `
import json, sys
from site_style import validate_style
from site_nav import validate_nav
from site_chrome import settings_size, validate_site_header, validate_site_footer
V = {"style": validate_style, "header": validate_site_header, "footer": validate_site_footer, "nav": validate_nav}
print(json.dumps([settings_size({k: V[k](v, k) for k, v in combo.items()}) for combo in json.load(sys.stdin)]))
`

function python(): string {
  const candidates = [process.env.PYTHON, path.resolve(API_DIR, "../.venv/bin/python"), "python3", "python"]
  for (const c of candidates) {
    if (!c || (c.includes("/") && !existsSync(c))) continue
    if (spawnSync(c, ["-c", "import site_nav"], { cwd: API_DIR }).status === 0) return c
  }
  throw new Error("No Python with the api/ requirements found (set PYTHON=...)")
}

type Case = ["nav" | "header" | "footer", unknown]
function pyValidate(cases: Case[]): { ok: boolean; path?: string; message?: string }[] {
  const r = spawnSync(python(), ["-c", PY_SCRIPT], { cwd: API_DIR, input: JSON.stringify(cases), encoding: "utf8" })
  if (r.status !== 0) throw new Error(r.stderr)
  return JSON.parse(r.stdout)
}

const page = (p: string) => ({ kind: "page" as const, path: p })

// --- menus produced by every editor operation -----------------------------------------------------

function editedMenus(): MenuState[] {
  const base = fromNav({
    auto_add: true,
    items: [
      { link: page("about") },
      { label: "Services", children: [{ label: "Design", link: page("design") }] },
      { label: "Shop", link: { kind: "external", url: "https://shop.example.com", new_tab: true } },
      { link: page("old"), hidden: true },
      { link: { kind: "blog" } },
      { link: { kind: "page", path: "work", new_tab: true } },
    ],
  })
  const [about, services, shop, old, blog] = base.items.map((i) => i.id)
  const design = base.items[1].children![0].id
  const out: MenuState[] = [base]
  out.push(move(base, shop, -1), move(base, design, 1))
  out.push(moveTo(base, about, services, 1), moveTo(base, design, null, 0))
  out.push(rename(base, about, "  About  us "), rename(base, about, ""), rename(base, services, "What we do"))
  out.push(toggleHidden(base, services), toggleHidden(base, old), remove(base, design), remove(base, services))
  out.push(indent(base, shop), indent(base, old), indent(base, blog, { "page:old": "Old page" }))
  out.push(indent(indent(base, old), blog))
  out.push(outdent(base, design))
  out.push(addItem(base, { link: page("contact") }), addItem(base, { link: { kind: "gallery" } }))
  out.push(addItem(base, { label: "Mail", link: { kind: "external", url: "mailto:hi@example.com" } }))
  out.push(addItem(base, { label: "More", group: true }))
  out.push({ ...base, autoAdd: false }, fromNav(null))
  out.push(
    fromAutoEntries(
      ["/about/", "/team/", "/blog/", "/events/", "/gallery/"].map((href) => ({
        label: "x", href, source: "auto" as const, resolved: true, hidden: false, children: [],
      })),
    ),
  )
  // nesting at the limits
  const eight = fromNav({ items: [{ label: "G", children: Array.from({ length: 7 }, (_, i) => ({ link: page(`c${i}`) })) }, { link: page("x") }] })
  out.push(indent(eight, eight.items[1].id))
  return out
}

describe("every editor operation yields a menu validate_nav accepts", () => {
  it("Python accepts each one, and so does navErrors", () => {
    const menus = editedMenus()
    const py = pyValidate(menus.map((m) => ["nav", navPayload(m)]))
    py.forEach((r, i) => {
      expect(r, JSON.stringify(navPayload(menus[i]))).toEqual({ ok: true })
      expect(navErrors(menus[i])).toEqual([])
    })
  })
})

// --- rejected input: client and Python agree on the first failing path ----------------------------

const longLabel = "a".repeat(61)
const navCases: MenuState[] = [
  fromNav({ items: [{ label: "X", link: { kind: "external", url: "javascript:alert(1)" } }] }),
  fromNav({ items: [{ label: "X", link: { kind: "external", url: "example.com" } }] }),
  fromNav({ items: [{ label: "X", link: { kind: "external", url: "data:text/html,hi" } }] }),
  fromNav({ items: [{ label: "X", link: { kind: "external", url: "https://a b.example" } }] }),
  fromNav({ items: [{ link: { kind: "external", url: "https://x.example" } }] }),
  fromNav({ items: [{ link: { kind: "post", path: "hello" } }] }),
  fromNav({ items: [{ label: "  ", children: [] }] }),
  fromNav({ items: [{ link: page("") }] }),
  fromNav({ items: [{ link: page("Bad Path") }] }),
  fromNav({ items: [{ label: longLabel, link: page("x") }] }),
  fromNav({ items: [{ label: `${"a".repeat(30)}    ${"b".repeat(29)}`, link: page("x") }] }), // 60 after collapsing: OK
  fromNav({ items: [{ label: "a\tb", link: page("x") }] }),
  fromNav({ items: [{ label: "a\u001cb\u0085c", link: page("x") }] }),
  fromNav({ items: [{ label: "\ufeff", link: page("x") }] }),
  fromNav({ items: [{ label: "a\u007fb", link: page("x") }] }),
  // T-59a F-6: C1 and bidi controls are rejected on save; RTL marks, ZWJ and U+0085 (whitespace) are not
  fromNav({ items: [{ label: "A\u202eB", link: page("x") }] }),
  fromNav({ items: [{ label: "a\u009bb", link: page("x") }] }),
  fromNav({ items: [{ label: "a\u0080", link: page("x") }] }),
  fromNav({ items: [{ label: "G\u2066", children: [] }] }),
  fromNav({ items: [{ label: "G", children: [{ label: "c\u202a", link: page("x") }] }] }),
  fromNav({ items: [{ label: "X", link: { kind: "external", url: "https://a.example/\u202e" } }] }),
  fromNav({ items: [{ label: "X", link: { kind: "page", path: "about\u202e" } }] }),
  fromNav({ items: [{ label: "\u05e9\u05dc\u05d5\u05dd\u200f \u200e\u061c\u200d\u200c\u00ad", link: page("x") }] }),
  fromNav({ items: [{ label: "a\u0085\u0085b", link: page("x") }] }),
  fromNav({ items: Array.from({ length: 13 }, (_, i) => ({ link: page(`t${i}`) })) }),
  fromNav({ items: [{ label: "G", children: Array.from({ length: 9 }, (_, i) => ({ link: page(`c${i}`) })) }] }),
  fromNav({
    items: Array.from({ length: 7 }, (_, g) => ({
      label: `G${g}`,
      children: Array.from({ length: 8 }, (_, i) => ({ link: page(`g${g}c${i}`) })),
    })),
  }),
  fromNav({
    items: Array.from({ length: 12 }, (_, g) => ({
      label: `G${g}`,
      children: Array.from({ length: 4 }, (_, i) => ({ label: "x".repeat(60), link: { kind: "external" as const, url: `https://example.com/${"p".repeat(200)}/${g}/${i}` } })),
    })),
  }),
]

const headerCases: HeaderOverride[] = [
  {},
  { layout: "split", sticky: true },
  { show_logo: false },
  { show_logo: false, show_title: false },
]

const social = (network: string, url: string) => ({ network, url })
const footerCases: FooterOverride[] = [
  {},
  { layout: "columns", text: "Made in Vancouver", show_copyright: false },
  { text: "x".repeat(501) },
  { links: [{ label: "Privacy", link: page("privacy") }] },
  { links: [{ label: "x".repeat(101), link: page("privacy") }] },
  { links: [{ label: "Bad", link: { kind: "external", url: "javascript:x" } }] },
  { links: Array.from({ length: 21 }, () => ({ label: "a", link: { kind: "home" as const } })) },
  { columns: [{ heading: "Company", links: [{ label: "About", link: page("about") }] }] },
  { columns: Array.from({ length: 5 }, () => ({ heading: "h", links: [] })) },
  { columns: [{ heading: "h".repeat(61), links: [] }] },
  { columns: [{ heading: "h", links: Array.from({ length: 9 }, () => ({ label: "a", link: { kind: "home" as const } })) }] },
  { social: SOCIAL_NETWORKS.slice(0, 12).map((n) => social(n.key, n.key === "email" ? "mailto:a@b.example" : `https://x.example/${n.key}`)) },
  { social: [social("email", "mailto:hi@example.com"), social("github", "https://github.com/acme")] },
  { social: [social("instagram", "http://instagram.com/acme")] },
  { social: [social("instagram", "instagram.com/acme")] },
  { social: [social("email", "https://example.com")] },
  { social: [social("instagram", "javascript:alert(1)")] },
  { social: [social("instagram", "https://a.example"), social("instagram", "https://b.example")] },
  { social: [social("myspace", "https://myspace.com/x")] },
  { social: SOCIAL_NETWORKS.map((n) => social(n.key, n.key === "email" ? "mailto:a@b.example" : `https://x.example/${n.key}`)) },
  { links: [{ label: "Pri\u202evacy\u009b", link: page("privacy") }] }, // core.text strips them (T-59a F-6)
  { links: [{ label: "Shop", link: { kind: "external", url: "https://shop.example/\u202e" } }] },
  { links: [{ label: "About", link: { kind: "page", path: "about\u202e\u0001" } }] },
  { social: [social("github", "https://github.com/\u202eacme\u0001")] },
  { social: [social("github", "https://github.com/\u0085acme")] },
]

describe("client validation agrees with Python", () => {
  it("menus: same verdict and the same first failing path", () => {
    const py = pyValidate(navCases.map((m) => ["nav", navPayload(m)]))
    py.forEach((r, i) => {
      const client = navErrors(navCases[i])
      const label = JSON.stringify(navPayload(navCases[i])).slice(0, 200)
      expect(client.length === 0, label).toBe(r.ok)
      if (!r.ok) expect({ path: client[0].path, message: client[0].message }, label).toEqual({ path: r.path, message: r.message })
    })
  })

  it("header: same verdict and path", () => {
    const py = pyValidate(headerCases.map((h) => ["header", h]))
    py.forEach((r, i) => {
      const client = headerErrors(headerCases[i])
      expect(client.length === 0).toBe(r.ok)
      if (!r.ok) expect(client[0]).toEqual({ path: r.path, message: r.message })
    })
  })

  it("footer: same verdict and first failing path (no rule stricter than Python's)", () => {
    const py = pyValidate(footerCases.map((f) => ["footer", footerPayload(f)]))
    py.forEach((r, i) => {
      const client = footerErrors(footerCases[i])
      const label = JSON.stringify(footerCases[i]).slice(0, 200)
      expect(client.length === 0, label).toBe(r.ok)
      if (!r.ok) expect(client[0], label).toEqual({ path: r.path, message: r.message })
    })
  })

  it("footer links with no label or no target are accepted by Python, and only noted by the client", () => {
    const f: FooterOverride = { links: [{ label: "", link: page("about") }, { label: "Shop", link: null }] }
    expect(pyValidate([["footer", footerPayload(f)]])[0]).toEqual({ ok: true })
    expect(footerErrors(f)).toEqual([])
    expect(footerWarnings(f).map((w) => w.path)).toEqual(["footer.links[0].label", "footer.links[1].link"])
  })
})

describe("settingsBytes matches site_chrome.settings_size on what Python stores", () => {
  it("style + header + footer + nav, with dense links", () => {
    const menu = editedMenus()[0]
    const combos = [
      { nav: navPayload(menu) },
      { header: { layout: "split", sticky: true }, footer: footerPayload(footerCases[1]) },
      {
        style: { primary: "#1d4ed8", heading_font: "inter" },
        header: { show_logo: false },
        footer: footerPayload({ ...footerCases[7], ...footerCases[12], links: [{ label: "Privacy", link: { kind: "page", path: "privacy", new_tab: true } }] }),
        nav: navPayload(menu),
      },
      {
        nav: navPayload(
          fromNav({
            items: Array.from({ length: 6 }, (_, g) => ({
              label: `Grupo ${g} — ünïcode`,
              children: Array.from({ length: 8 }, (_, i) => ({ label: `Lien ${i}`, link: { kind: "external" as const, url: `https://example.com/${g}/${i}`, new_tab: i % 2 === 0 } })),
            })),
          }),
        ),
      },
    ]
    const r = spawnSync(python(), ["-c", SIZE_SCRIPT], { cwd: API_DIR, input: JSON.stringify(combos), encoding: "utf8" })
    if (r.status !== 0) throw new Error(r.stderr)
    const sizes: number[] = JSON.parse(r.stdout)
    combos.forEach((c, i) => expect(settingsBytes(c), JSON.stringify(c).slice(0, 120)).toBe(sizes[i]))
  })
})
