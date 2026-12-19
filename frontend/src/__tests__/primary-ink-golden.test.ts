/**
 * Primary ink parity (T-60a, fix-list P14, ADR-0004 §1.2): the editor canvas must append exactly the
 * CSS Python's site_style.primary_ink_css appends to a published style.css, for every template x
 * palette, colour set vs unset, and button: outline. Driven by the shared fixture
 * api/tests/fixtures/primary_ink_css.json (pytest pins it to the Python renderers).
 */
import { describe, expect, it } from "vitest"
import inkJson from "../../../api/tests/fixtures/primary_ink_css.json"
import { canvasSiteCss } from "@/editor/canvas-colors"
import { previewCss } from "@/editor/style-form"
import {
  OUTLINE_BORDER_RULE,
  PRIMARY_INK_RULES,
  TEMPLATE_DEFAULT_COLORS,
  cleanStyle,
  effectiveColors,
  primaryInkCss,
  type EffectiveColors,
} from "@/editor/site-style"

interface InkCase {
  name: string
  template: string
  style: Record<string, unknown>
  eff: EffectiveColors
  css: string
}

const cases = inkJson as unknown as InkCase[]
const HEADER = "\n/* Primary ink (T-60a, ADR-0004 §1.2) */\n"

describe("primaryInkCss (shared fixture)", () => {
  it("covers all templates, colour set and unset, and outline", () => {
    expect(new Set(cases.map((c) => c.template)).size).toBe(Object.keys(TEMPLATE_DEFAULT_COLORS).length)
    expect(cases.some((c) => c.css === "")).toBe(true)
    expect(cases.some((c) => c.css === HEADER + OUTLINE_BORDER_RULE)).toBe(true)
    expect(cases.some((c) => c.css.includes(PRIMARY_INK_RULES) && c.css.endsWith(OUTLINE_BORDER_RULE))).toBe(true)
  })

  for (const c of cases) {
    it(c.name, () => {
      const clean = cleanStyle(c.style)
      const eff = effectiveColors(clean, null, null, TEMPLATE_DEFAULT_COLORS[c.template])
      expect(eff).toEqual(c.eff)
      expect(primaryInkCss(clean, eff, c.template)).toBe(c.css)
    })
  }

  it("is empty with no style (legacy sites) and with an empty style", () => {
    const eff = TEMPLATE_DEFAULT_COLORS["business-generic"] as unknown as EffectiveColors
    expect(primaryInkCss(null, eff, "business-generic")).toBe("")
    expect(primaryInkCss({}, eff, "business-generic")).toBe("")
  })

  it("emits only the shared rules for an unknown renderer (Python renderer=None)", () => {
    const eff = effectiveColors({ primary: "#facc15" }, null, null, TEMPLATE_DEFAULT_COLORS["business-generic"])
    expect(primaryInkCss({ primary: "#facc15" }, eff, null)).toBe(HEADER + PRIMARY_INK_RULES)
  })
})

describe("canvas and Site style preview append the primary ink rules", () => {
  const sunflower = cases.find((c) => c.name === "musician-band/sunflower")!
  const defaults = TEMPLATE_DEFAULT_COLORS["musician-band"]

  it("canvasSiteCss ends with the fixture CSS after the Site style rules", () => {
    const css = canvasSiteCss({ style: sunflower.style, renderer: "musician-band" }, defaults)
    expect(css.endsWith(sunflower.css)).toBe(true)
    expect(css.indexOf("/* Site style")).toBeLessThan(css.indexOf("/* Primary ink"))
  })

  it("canvasSiteCss puts section fonts after the primary ink rules (style.css items 8, 9)", () => {
    const css = canvasSiteCss({ style: sunflower.style, renderer: "musician-band" }, defaults, { heading: ["lora"], body: [] })
    expect(css.indexOf("/* Primary ink")).toBeLessThan(css.indexOf("/* Section fonts"))
  })

  it("canvasSiteCss adds nothing for sites that have not opted in", () => {
    for (const site of [null, { style: null, branding: { primary_color: "#facc15" } }, { style: { heading_font: "lora" } }]) {
      expect(canvasSiteCss({ ...site, renderer: "musician-band" }, defaults)).not.toContain("Primary ink")
    }
  })

  it("previewCss ends with the fixture CSS", () => {
    expect(previewCss(sunflower.style as never, null, "musician-band").endsWith(sunflower.css)).toBe(true)
    expect(previewCss(null, { primary_color: "#facc15" }, "musician-band")).not.toContain("Primary ink")
  })
})
