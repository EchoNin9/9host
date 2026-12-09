/**
 * Editor canvas derived colours (ADR-0004 §1.2, §5.4 item 7; T-45 follow-up): the canvas loads every
 * CSS module, sections included, so it needs --brand-tint, --brand-on-primary and --brand-primary-ink
 * the way Python's site_compiler._derived_colors emits them: site style, else legacy branding, then the
 * template's DEFAULT_COLORS (read from the canvas stylesheet's --template-primary/bg/text).
 */
import { afterEach, describe, expect, it } from "vitest"
import { act, render } from "@testing-library/react"
import legacy8 from "../../../api/tests/fixtures/site_style/legacy-8-digit-hex.json"
import legacy8Css from "../../../api/tests/fixtures/site_style/legacy-8-digit-hex.css?raw"
import { canvasDerivedColorsCss, templateDefaultColors } from "@/editor/canvas-colors"
import { CanvasCss } from "@/editor/canvas-css"

const BUSINESS = { primary: "#2563eb", bg: "#fafbfc", text: "#1f2937" }
const ROOT_VARS = ":root{--template-primary: #2563eb; --template-bg: #fafbfc; --template-text: #1f2937}"

afterEach(() => {
  document.head.querySelectorAll("style, link").forEach((n) => n.remove())
})

describe("canvasDerivedColorsCss", () => {
  it("matches the shared golden for legacy branding (forced derived block)", () => {
    const c = legacy8 as unknown as { style: null; legacy_branding: Record<string, string>; defaults: Record<string, string> }
    expect(canvasDerivedColorsCss({ style: c.style, branding: c.legacy_branding }, c.defaults)).toBe(legacy8Css)
  })

  // Every shared golden whose derived block Python emitted and that has no template tokens
  // (the canvas has no pinned-version tokens): the canvas block is the golden's derived prefix.
  const jsonFiles = import.meta.glob("../../../api/tests/fixtures/site_style/*.json", { eager: true, import: "default" })
  const cssFiles = import.meta.glob("../../../api/tests/fixtures/site_style/*.css", {
    eager: true,
    query: "?raw",
    import: "default",
  }) as Record<string, string>
  for (const [path, raw] of Object.entries(jsonFiles)) {
    const c = raw as { style: Record<string, unknown> | null; tokens: unknown; legacy_branding: Record<string, unknown> | null; defaults: Record<string, string> }
    const golden = cssFiles[path.replace(/\.json$/, ".css")]
    if (c.tokens !== null || !golden.startsWith("\n/* Derived colours")) continue
    it(`golden derived block: ${path.split("/").pop()}`, () => {
      const css = canvasDerivedColorsCss({ style: c.style, branding: c.legacy_branding }, c.defaults)
      expect(css).not.toBe("")
      expect(golden.startsWith(css)).toBe(true)
    })
  }

  it("uses the template defaults when the site sets no colours", () => {
    const css = canvasDerivedColorsCss(null, BUSINESS)
    expect(css).toContain("/* Derived colours (ADR-0004 §1.2) */")
    expect(css).toMatch(/:root\{--brand-on-primary:#[0-9a-f]{6};--brand-tint:#[0-9a-f]{6};--brand-primary-ink:#[0-9a-f]{6}\}/)
  })

  it("prefers site style over legacy branding and defaults", () => {
    const fromStyle = canvasDerivedColorsCss({ style: { primary: "#111111" }, branding: { primary_color: "#eeeeee" } }, BUSINESS)
    expect(fromStyle).toBe(canvasDerivedColorsCss({ style: { primary: "#111111" } }, BUSINESS))
    expect(fromStyle).not.toBe(canvasDerivedColorsCss(null, BUSINESS))
  })

  it("is empty when a colour cannot be resolved (never invents values)", () => {
    expect(canvasDerivedColorsCss(null, { primary: "#2563eb" })).toBe("")
  })
})

describe("templateDefaultColors", () => {
  it("reads --template-primary/bg/text from the canvas document", () => {
    const s = document.createElement("style")
    s.textContent = ROOT_VARS
    document.head.appendChild(s)
    expect(templateDefaultColors(document)).toEqual(BUSINESS)
  })
})

describe("CanvasCss", () => {
  it("adds the derived colours block after the template stylesheet loads", () => {
    const vars = document.createElement("style")
    vars.textContent = ROOT_VARS
    document.head.appendChild(vars)
    render(
      <CanvasCss doc={document} href="https://api.test/api/templates/business-generic/css" colors={null}>
        <p>canvas</p>
      </CanvasCss>
    )
    const link = document.head.querySelector<HTMLLinkElement>("link[rel=stylesheet]")!
    expect(link.href).toBe("https://api.test/api/templates/business-generic/css")
    expect(document.head.querySelector("style[data-derived-colors]")).toBeNull()
    act(() => {
      link.dispatchEvent(new Event("load"))
    })
    const derived = document.head.querySelector("style[data-derived-colors]")
    expect(derived?.textContent).toBe(canvasDerivedColorsCss(null, BUSINESS))
    expect(link.compareDocumentPosition(derived!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })
})
