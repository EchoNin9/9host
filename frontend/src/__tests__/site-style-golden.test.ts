/**
 * Site style parity (ADR-0004 §1.2): the TypeScript mirror must emit exactly the CSS Python emits for
 * every shared golden (api/tests/fixtures/site_style/{name}.json -> .css), including derived colours.
 */
import { describe, expect, it } from "vitest"
import mathSweepJson from "../../../api/tests/fixtures/site_style_math.json"
import templatesJson from "../../../api/tests/fixtures/site_style_templates.json"
import {
  cleanStyle,
  contrast,
  derivePalette,
  derivedColorsCss,
  effectiveColors,
  mix,
  onColor,
  siteStyleCss,
  TEMPLATE_DEFAULT_COLORS,
  TEMPLATE_PALETTE_CSS,
  wantsDerivedColors,
  type Palette,
} from "@/editor/site-style"

const mathSweep = mathSweepJson as unknown as {
  mix: [string, string, number, string][]
  on: [string, string][]
  palette: [string, string, string, Palette][]
}

const jsonFiles = import.meta.glob("../../../api/tests/fixtures/site_style/*.json", { eager: true, import: "default" })
const cssFiles = import.meta.glob("../../../api/tests/fixtures/site_style/*.css", {
  eager: true,
  query: "?raw",
  import: "default",
}) as Record<string, string>

interface Case {
  template: string
  style: Record<string, unknown> | null
  tokens: Record<string, unknown> | null
  legacy_branding: Record<string, unknown> | null
  force_derived: boolean
  defaults: Record<string, string>
  palette_css: string
}

function goldenCss(c: Case): string {
  const style = cleanStyle(c.style)
  const eff = effectiveColors(style, c.legacy_branding, c.tokens, c.defaults)
  const derived = wantsDerivedColors(style) || c.force_derived ? derivedColorsCss(eff) : ""
  return derived + siteStyleCss(style, eff, c.tokens, c.palette_css)
}

describe("site style goldens shared with pytest", () => {
  const names = Object.keys(jsonFiles)
  it("has the ADR case list", () => {
    expect(names.length).toBeGreaterThanOrEqual(10)
  })
  for (const path of names) {
    it(path.split("/").pop()!, () => {
      const expected = cssFiles[path.replace(/\.json$/, ".css")]
      expect(expected).toBeTypeOf("string")
      expect(goldenCss(jsonFiles[path] as Case)).toBe(expected)
    })
  }
})

describe("colour maths", () => {
  it("matches the pinned reference values", () => {
    expect(contrast("#ffffff", "#000000")).toBeCloseTo(21)
    expect(mix("#000000", "#ffffff", 0.5)).toBe("#636363")
    expect(mix("#ff0000", "#0000ff", 0.5)).toBe("#8c53a2")
    expect(onColor("#facc15")).toBe("#111827")
    expect(onColor("#d9480f")).toBe("#ffffff")
  })

  it("agrees with Python over the shared maths sweep", () => {
    // api/tests/fixtures/site_style_math.json is written by pytest from the Python implementation.
    for (const [a, b, t, expected] of mathSweep.mix) expect(mix(a, b, t), `${a} ${b} ${t}`).toBe(expected)
    for (const [p, expected] of mathSweep.on) expect(onColor(p), p).toBe(expected)
    for (const [p, bg, text, expected] of mathSweep.palette)
      expect(derivePalette(p, bg, text), `${p} ${bg} ${text}`).toEqual(expected)
  })
})

describe("per-template defaults and palette_css shared with pytest", () => {
  const shared = templatesJson as Record<string, { defaults: Record<string, string>; palette_css: string }>
  it("TEMPLATE_DEFAULT_COLORS / TEMPLATE_PALETTE_CSS equal the Python renderers", () => {
    expect(TEMPLATE_DEFAULT_COLORS).toEqual(Object.fromEntries(Object.entries(shared).map(([k, v]) => [k, v.defaults])))
    expect(TEMPLATE_PALETTE_CSS).toEqual(Object.fromEntries(Object.entries(shared).map(([k, v]) => [k, v.palette_css])))
  })
  it("every golden case uses its template's palette_css and defaults", () => {
    for (const c of Object.values(jsonFiles) as Case[]) {
      expect(c.palette_css).toBe(TEMPLATE_PALETTE_CSS[c.template])
      expect(c.defaults).toEqual(TEMPLATE_DEFAULT_COLORS[c.template])
    }
  })
})
