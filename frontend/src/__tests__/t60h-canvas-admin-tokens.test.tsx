/**
 * T-60h (P15): Puck copies the admin stylesheet into the canvas iframe, and the admin declares
 * --brand-primary, --brand-accent (and more) on :root, with dark-theme overrides on .dark. The
 * published CSS reads those as "the site set a colour" (`var(--brand-primary, var(--template-primary))`),
 * so on a site with no Site style colours the canvas showed the admin's accent (terracotta at the
 * time; mint #0c7050, or #5fe3a8 in the dark theme, since JIN-186) where the published page shows the template's primary (#2563eb on
 * business-generic). The canvas reset puts every such name back to the guaranteed-invalid value,
 * under both admin theme selectors, so the template fallback applies exactly as on the published page.
 */
import fs from "node:fs"
import path from "node:path"
import { afterEach, describe, expect, it, vi } from "vitest"
import { cleanup, render } from "@testing-library/react"

// Puck (imported by the preset editor) measures itself at import; jsdom has no ResizeObserver.
vi.hoisted(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver
})
import { CANVAS_RESET_CSS } from "@/editor/canvas-css"
import { canvasSiteCss } from "@/editor/canvas-colors"
import { CanvasStyles } from "@/editor/template-preset-editor"

afterEach(() => {
  cleanup()
  document.head.innerHTML = ""
  document.body.innerHTML = ""
  document.documentElement.className = ""
})

const ROOT = path.resolve(__dirname, "../../..")
const ADMIN_CSS = fs.readFileSync(path.join(ROOT, "frontend/src/index.css"), "utf8")

function walk(dir: string, out: string[] = []): string[] {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name)
    if (e.isDirectory()) {
      if (e.name !== "tests" && e.name !== "__pycache__" && e.name !== "node_modules") walk(p, out)
    } else if (/\.(py|css)$/.test(e.name)) out.push(p)
  }
  return out
}

/** Custom properties the admin app declares anywhere in its stylesheet. */
const adminDeclared = new Set([...ADMIN_CSS.matchAll(/(--[a-z0-9-]+)\s*:/g)].map((m) => m[1]))
/** Custom properties the Python renderer's CSS reads. */
const siteRead = new Set(
  walk(path.join(ROOT, "api")).flatMap((f) => [...fs.readFileSync(f, "utf8").matchAll(/var\((--[a-z0-9-]+)/g)].map((m) => m[1]))
)
const colliding = [...adminDeclared].filter((n) => siteRead.has(n)).sort()
/** Every name the reset must clear: today's collisions plus all admin --brand-* (Python may read more later). */
const mustReset = [...new Set([...colliding, ...[...adminDeclared].filter((n) => n.startsWith("--brand-"))])].sort()
/**
 * Every hex value the admin assigns to a --brand-* token, in either theme, read from index.css so
 * the leak check below keeps guarding whatever the admin palette is (it once hardcoded the coral
 * values and would have silently passed after the JIN-186 mint switch).
 */
const adminBrandHexes = [
  ...new Set([...ADMIN_CSS.matchAll(/--brand-[a-z-]+\s*:\s*(#[0-9a-f]{3,8})\b/gi)].map((m) => m[1].toLowerCase())),
]

/** The admin's real token blocks (light :root and dark .dark), as Puck copies them into the iframe. */
function adminTokenBlocks(): string {
  const blocks = [...ADMIN_CSS.matchAll(/^(:root|\.dark)\s*\{[^}]*\}/gm)].map((m) => m[0])
  expect(blocks.map((b) => b.split(/\s*\{/)[0])).toEqual([":root", ".dark"])
  return blocks.join("\n")
}

/** business-generic's defaults, as its canvas stylesheet declares them (api/templates/business_generic.py). */
const TEMPLATE_CSS = ":root{--template-primary:#2563eb;--template-bg:#fafbfc;--template-text:#1f2937}"
const TEMPLATE_DEFAULTS = { primary: "#2563eb", bg: "#fafbfc", text: "#1f2937" }

/**
 * Builds the canvas head in iframe order (admin styles Puck copied, reset, template, site CSS) in a
 * fresh document, and returns what published `var(--brand-X, fallback)` reads resolve to.
 */
function canvas(theme: "light" | "dark", siteCss: string) {
  // getComputedStyle needs a document with a window; the test's own document stands in for the iframe.
  const doc = document
  const add = (css: string) => {
    const s = doc.createElement("style")
    s.textContent = css
    doc.head.append(s)
  }
  add(adminTokenBlocks())
  add(CANVAS_RESET_CSS)
  add(TEMPLATE_CSS)
  add(siteCss)
  if (theme === "dark") doc.documentElement.className = "dark"
  add(
    ".probe-primary{color:var(--brand-primary, var(--template-primary))}" +
      ".probe-accent{color:var(--brand-accent, rgb(1, 2, 3))}"
  )
  const probe = (cls: string) => {
    const el = doc.createElement("div")
    el.className = cls
    doc.body.append(el)
    return window.getComputedStyle(el).color
  }
  return { primary: probe("probe-primary"), accent: probe("probe-accent"), root: window.getComputedStyle(doc.documentElement) }
}

describe("canvas reset: admin tokens don't leak into the blocks", () => {
  it("finds the known collisions (guards the scan itself)", () => {
    expect(colliding).toEqual(expect.arrayContaining(["--brand-accent", "--brand-primary"]))
  })

  it("reads the admin's brand values from index.css (guards the leak check's value list)", () => {
    expect(adminBrandHexes).toEqual(expect.arrayContaining(["#0c7050", "#5fe3a8", "#3ddc97", "#e1f5ec", "#11271d"]))
  })

  it.each(mustReset)("resets %s to initial under :root and .dark, so var() falls back as on the published page", (name) => {
    expect(CANVAS_RESET_CSS).toMatch(new RegExp(`:root,\\.dark\\{[^}]*${name}:initial`))
  })

  it.each(["light", "dark"] as const)(
    "a template-default site's canvas resolves every colliding token from the template, not the %s admin theme",
    (theme) => {
      const c = canvas(theme, canvasSiteCss({ style: null, branding: null, renderer: "business-generic" }, TEMPLATE_DEFAULTS))
      expect(c.primary).toBe("rgb(37, 99, 235)") // #2563eb, not the admin's #0c7050 / #5fe3a8
      expect(c.accent).toBe("rgb(1, 2, 3)") // the fallback, not the admin's mint
      for (const name of colliding) {
        // Values the site CSS sets itself (derived colours) are fine; none may carry an admin value.
        const v = c.root.getPropertyValue(name).trim().toLowerCase()
        for (const hex of adminBrandHexes) expect(v, name).not.toContain(hex)
      }
    }
  )

  it.each(["light", "dark"] as const)("a styled site's own colours still win in the %s admin theme", (theme) => {
    const css = canvasSiteCss(
      { style: { primary: "#0f766e", accent: "#7c3aed" }, branding: null, renderer: "business-generic" },
      TEMPLATE_DEFAULTS
    )
    expect(css).toContain("--brand-primary:#0f766e")
    const c = canvas(theme, css)
    expect(c.primary).toBe("rgb(15, 118, 110)")
    expect(c.accent).toBe("rgb(124, 58, 237)")
  })

  it("the template preset editor canvas applies the same reset before the template stylesheet", () => {
    const doc = document.implementation.createHTMLDocument("canvas")
    render(<CanvasStyles doc={doc} href="https://example.test/t.css">x</CanvasStyles>)
    const nodes = [...doc.head.children]
    const reset = nodes.findIndex((n) => n.hasAttribute("data-canvas-reset"))
    const link = nodes.findIndex((n) => n.tagName === "LINK")
    expect(reset).toBeGreaterThanOrEqual(0)
    expect(link).toBeGreaterThan(reset)
    expect(nodes[reset].textContent).toContain(CANVAS_RESET_CSS)
  })
})
